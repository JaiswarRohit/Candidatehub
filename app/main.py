"""FastAPI application entrypoint, startup checks, logging, and health check."""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.auth import LoginAttemptLimiter
from app.config import get_settings
from app.database import check_db_health, engine as default_engine, get_db, init_db
from app.routers.auth_routes import router as auth_router
from app.routers.candidate_routes import router as candidate_router
from app.routers.google_auth_routes import router as google_auth_router
from app.routers.job_routes import router as job_router
from app.routers.page_routes import router as page_router
from app.services.storage import storage_ok

STATIC_DIR = Path(__file__).resolve().parent / "static"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("candidatehub")


def create_app(db_engine: Engine | None = None) -> FastAPI:
    """Construct and configure the CandidateHub FastAPI application."""
    settings = get_settings()
    target_engine = db_engine or default_engine

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        """Initialize SQLite tables and verify baseline configuration on boot."""
        boot_settings = get_settings()
        init_db(target_engine)
        if boot_settings.is_default_secret:
            if boot_settings.is_production:
                raise RuntimeError("APP_SECRET_KEY must be set to a strong secret in production.")
            logger.warning(
                "APP_SECRET_KEY is using the placeholder default from .env.example; "
                "set a random secret in .env before sharing or deploying."
            )
        if not boot_settings.is_llm_configured():
            logger.info(
                "LLM provider '%s' has no API key configured yet; "
                "existing candidate review and search remain available.",
                boot_settings.llm_provider,
            )
        yield

    application = FastAPI(
        title="CandidateHub",
        description="Human-in-the-loop resume screening and recruitment decision-support API.",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
    )

    application.state.login_limiter = LoginAttemptLimiter()

    @application.middleware("http")
    async def reject_oversized_uploads(request: Request, call_next):
        """Starlette spools the whole multipart body to disk before the route runs; refuse big ones up front."""
        # shortcut: trusts Content-Length; a chunked body without it is still capped by the route's bounded read.
        length = request.headers.get("content-length", "")
        if (
            request.url.path == "/api/candidates/upload"
            and length.isdigit()
            and int(length) > settings.max_upload_bytes + 64 * 1024  # room for multipart headers
        ):
            return JSONResponse(
                status_code=413,
                content={"detail": f"PDF exceeds maximum allowed size of {settings.max_upload_mb} MB."},
            )
        return await call_next(request)

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        """Attach baseline security headers and strict CSP on application responses."""
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")

        path = request.url.path
        if path.startswith("/static/"):
            # Revalidate with the ETag on every load so HR never runs stale JS/CSS after an update.
            response.headers.setdefault("Cache-Control", "no-cache")
        else:
            # Pages, API data and PDFs are per-user: a CDN (Firebase Hosting) or shared cache must never keep them.
            response.headers.setdefault("Cache-Control", "private, no-store")
        if path in ("/docs", "/redoc"):
            return response
        if path.startswith("/api/candidates/") and path.endswith("/pdf"):
            # Allow embedded PDF viewer inside our same-origin iframe without object-src 'none' blocking it.
            response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'self'")
        else:
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'",
            )
        return response

    @application.middleware("http")
    async def log_requests(request: Request, call_next):
        """Log request method, path, status, and latency without leaking headers or bodies."""
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s -> %s (%.1fms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    @application.get("/health", tags=["system"])
    def health_check(db: Session = Depends(get_db)):
        """Return readiness status for database, upload storage, and LLM configuration."""
        settings = get_settings()
        db_ok = check_db_health(db)
        storage_healthy = storage_ok(settings)
        healthy = db_ok and storage_healthy

        payload = {
            "status": "ok" if healthy else "degraded",
            "database": "ok" if db_ok else "error",
            "storage": "ok" if storage_healthy else "error",
            "llm_provider": settings.llm_provider,
            "llm_configured": settings.is_llm_configured(),
        }
        return JSONResponse(status_code=200 if healthy else 503, content=payload)

    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    application.include_router(page_router)
    application.include_router(auth_router)
    application.include_router(google_auth_router)
    application.include_router(job_router)
    application.include_router(candidate_router)

    return application


app = create_app()
