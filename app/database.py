"""Database engine setup (SQLite locally, Postgres e.g. Supabase online), session dependency, and initialization."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def _build_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine configured cleanly for SQLite or standard SQL."""
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite:///"):
        connect_args["check_same_thread"] = False
        db_file = database_url.removeprefix("sqlite:///")
        if db_file and db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)

    is_sqlite = database_url.startswith("sqlite")
    if database_url.startswith("postgresql+psycopg"):
        # Supabase's pooler (transaction mode) cannot keep server-side prepared statements.
        connect_args["prepare_threshold"] = None
    # pre_ping: the pooler drops idle connections; test each one before use instead of failing a request.
    eng = create_engine(database_url, connect_args=connect_args, pool_pre_ping=not is_sqlite, future=True)

    if is_sqlite:
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON;")
            cursor.execute("PRAGMA journal_mode = WAL;")
            cursor.execute("PRAGMA busy_timeout = 5000;")
            cursor.close()

    return eng


settings = get_settings()
engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped database session and ensure it closes after the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(target_engine: Engine | None = None) -> None:
    """Create all database tables if they do not already exist."""
    # Import models locally so Base.metadata knows every table before create_all.
    import app.models  # noqa: F401

    get_settings().upload_dir.mkdir(parents=True, exist_ok=True)
    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    if eng.dialect.name == "postgresql":
        # Supabase also serves tables in the public schema through its Data API. Row level security with
        # no policies blocks that path; the app connects as the table owner, which RLS does not restrict.
        with eng.begin() as conn:
            for table in Base.metadata.sorted_tables:
                conn.execute(text(f'ALTER TABLE "{table.name}" ENABLE ROW LEVEL SECURITY'))


def check_db_health(db: Session) -> bool:
    """Verify database connectivity with a lightweight SELECT 1 query."""
    try:
        db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
