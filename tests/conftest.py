"""Shared pytest fixtures using isolated temporary SQLite databases and upload directories."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database import _build_engine, get_db, init_db
from app.main import create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """Provide a FastAPI TestClient wired to a fresh temp SQLite DB and upload folder."""
    db_path = tmp_path / "test_candidatehub.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("APP_SECRET_KEY", "test-secret-key-for-automated-tests-only")
    monkeypatch.setenv("ALLOW_SELF_REGISTRATION", "false")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "")
    monkeypatch.setenv("GOOGLE_ALLOWED_EMAILS", "")
    get_settings.cache_clear()

    test_engine = _build_engine(f"sqlite:///{db_path.as_posix()}")
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine, future=True)
    init_db(test_engine)

    app = create_app(db_engine=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        test_client.db_session_factory = TestingSessionLocal  # type: ignore[attr-defined]
        test_client.test_engine = test_engine  # type: ignore[attr-defined]
        yield test_client

    app.dependency_overrides.clear()
    test_engine.dispose()
    get_settings.cache_clear()


@pytest.fixture()
def auth_client(client):
    """Return a TestClient logged in as the bootstrapped synthetic HR reviewer."""
    resp = client.post(
        "/api/auth/register",
        json={
            "full_name": "Alex Morgan",
            "email": "alex.morgan@candidatehub.local",
            "password": "StrongPassword!123",
        },
    )
    assert resp.status_code == 201
    return client
