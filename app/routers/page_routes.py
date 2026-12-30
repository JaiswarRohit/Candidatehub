"""Server-rendered HTML pages with session redirects, open-redirect safety, and autoescaping."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import get_current_user_optional
from app.config import get_settings
from app.database import get_db
from app.models import User
from app.routers.candidate_routes import _build_candidate_detail, _get_candidate_or_404

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

GOOGLE_ERROR_MESSAGES: dict[str, str] = {
    "not_authorized": "This Google account is not an authorized HR user.",
    "google_state": "Sign-in check failed, please try again.",
    "google_invalid": "Sign-in check failed, please try again.",
    "google_cancelled": "Google sign-in was cancelled.",
    "google_failed": "Google sign-in failed. Please try again.",
    "google_unavailable": "Google sign-in is temporarily unavailable.",
}

router = APIRouter(tags=["pages"], include_in_schema=False)


DEFAULT_AFTER_LOGIN = "/dashboard"


def sanitize_next_url(raw_next: str | None) -> str:
    """Allow only safe single-slash relative redirect targets; otherwise fall back to the dashboard."""
    if not raw_next:
        return DEFAULT_AFTER_LOGIN
    decoded = unquote(raw_next).strip()
    # Reject control/whitespace chars (e.g. "/\t/evil.com") that browsers strip into "//evil.com".
    if not decoded.startswith("/") or any(ord(ch) < 0x21 or ch == "\x7f" for ch in decoded):
        return DEFAULT_AFTER_LOGIN
    if len(decoded) > 1 and decoded[1] in ("/", "\\"):
        return DEFAULT_AFTER_LOGIN
    return decoded


def _redirect_to_login(request: Request) -> RedirectResponse:
    target = request.url.path
    if request.url.query:
        target = f"{target}?{request.url.query}"
    safe_target = sanitize_next_url(target)
    return RedirectResponse(f"/login?next={quote(safe_target, safe='/?=&')}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    next: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
):
    """Render HR sign-in page (or redirect cleanly if already signed in)."""
    safe_next = sanitize_next_url(next)
    if current_user is not None:
        return RedirectResponse(safe_next, status_code=status.HTTP_303_SEE_OTHER)

    settings = get_settings()
    user_count = db.scalar(select(func.count(User.id))) or 0
    allow_bootstrap = user_count == 0 or settings.allow_self_registration

    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "next_url": safe_next,
            "google_sso_enabled": settings.is_google_sso_enabled,
            "error_message": GOOGLE_ERROR_MESSAGES.get((error or "").strip(), ""),
            "allow_bootstrap": allow_bootstrap,
            "has_users": user_count > 0,
        },
    )


@router.get("/", response_class=HTMLResponse)
def landing_page(
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
):
    """Public product info page. Static content only: it must never read candidate data."""
    return templates.TemplateResponse(
        request,
        "landing.html",
        {"signed_in": current_user is not None, "max_upload_mb": get_settings().max_upload_mb},
    )


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
):
    """Render HR overview dashboard."""
    if current_user is None:
        return _redirect_to_login(request)
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {"user": current_user, "active_page": "dashboard"},
    )


@router.get("/jobs", response_class=HTMLResponse)
def jobs_page(
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
):
    """Render job openings and PDF upload workspace."""
    if current_user is None:
        return _redirect_to_login(request)
    return templates.TemplateResponse(
        request,
        "jobs.html",
        {"user": current_user, "active_page": "jobs"},
    )


@router.get("/candidates", response_class=HTMLResponse)
def candidates_page(
    request: Request,
    current_user: User | None = Depends(get_current_user_optional),
):
    """Render candidate search & filter directory."""
    if current_user is None:
        return _redirect_to_login(request)
    return templates.TemplateResponse(
        request,
        "candidates.html",
        {"user": current_user, "active_page": "candidates"},
    )


@router.get("/candidates/{candidate_id}", response_class=HTMLResponse)
def candidate_detail_page(
    candidate_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
):
    """Render candidate human review workspace or a clean 404 page if missing."""
    if current_user is None:
        return _redirect_to_login(request)

    try:
        candidate = _get_candidate_or_404(db, candidate_id)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            return templates.TemplateResponse(
                request,
                "404.html",
                {
                    "user": current_user,
                    "active_page": "candidates",
                    "message": "Candidate record not found.",
                },
                status_code=status.HTTP_404_NOT_FOUND,
            )
        raise

    detail = _build_candidate_detail(db, candidate)
    return templates.TemplateResponse(
        request,
        "candidate_detail.html",
        {
            "user": current_user,
            "active_page": "candidates",
            "candidate": detail,
            "candidate_data": detail.model_dump(mode="json"),
        },
    )
