"""Authentication endpoints for HR sign-up, sign-in, logout, and session check."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    clear_session_cookie,
    create_access_token,
    decode_access_token,
    extract_session_tokens,
    get_current_user,
    get_current_user_optional,
    get_dummy_password_hash,
    hash_password,
    set_session_cookie,
    verify_password,
)
from app.config import get_settings
from app.database import get_db
from app.models import RevokedToken, User
from app.schemas import AuthResponse, LoginRequest, RegisterRequest, UserResponse

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
):
    """Create an HR account (bootstrap first user, signed-in HR user, or self-reg when enabled)."""
    settings = get_settings()
    user_count = db.scalar(select(func.count(User.id))) or 0

    if user_count > 0 and not settings.allow_self_registration and current_user is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is restricted to authorized HR users once an account exists.",
        )

    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    db.refresh(user)

    # Keep the existing HR admin's session if they created a colleague account;
    # otherwise sign the newly bootstrapped/self-registered user in.
    if current_user is None:
        token = create_access_token(user.id, user.email)
        set_session_cookie(response, token)
    return AuthResponse(message="Account created.", user=UserResponse.model_validate(user))


def _client_ip(request: Request) -> str:
    """Visitor IP for the login lockout."""
    hops = get_settings().trusted_proxy_hops
    entries = [e.strip() for e in request.headers.get("x-forwarded-for", "").split(",") if e.strip()]
    if hops and entries:
        # Each trusted proxy appends one entry, so the visitor is `hops` from the end
        # (1 = Cloud Run directly, 2 = Firebase Hosting -> Cloud Run); earlier entries are visitor-supplied.
        return entries[-hops] if len(entries) >= hops else entries[0]
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Authenticate an HR user by email and password and issue a session cookie."""
    limiter = request.app.state.login_limiter
    client_ip = _client_ip(request)
    wait = limiter.retry_after(payload.email, client_ip)
    if wait:
        minutes = max(1, round(wait / 60))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed sign-in attempts. Try again in about {minutes} minute(s).",
            headers={"Retry-After": str(wait)},
        )

    user = db.scalar(select(User).where(User.email == payload.email))
    # Unknown emails still run bcrypt against a dummy hash so they don't return noticeably faster.
    password_ok = verify_password(payload.password, user.password_hash if user else get_dummy_password_hash())
    if user is None or not password_ok:
        limiter.record_failure(payload.email, client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    limiter.reset_email(payload.email)
    token = create_access_token(user.id, user.email)
    set_session_cookie(response, token)
    return AuthResponse(message="Signed in.", user=UserResponse.model_validate(user))


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Revoke the presented session token(s) so a copied cookie stops working, then clear the cookie."""
    now = datetime.now(timezone.utc)
    db.execute(delete(RevokedToken).where(RevokedToken.expires_at < now))  # expired tokens are dead anyway
    for token in extract_session_tokens(request):
        payload = decode_access_token(token)
        if payload and db.get(RevokedToken, str(payload["jti"])) is None:
            db.add(RevokedToken(jti=str(payload["jti"]), expires_at=datetime.fromtimestamp(payload["exp"], timezone.utc)))
    db.commit()
    clear_session_cookie(response)
    return {"message": "Signed out."}


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated HR user."""
    return UserResponse.model_validate(current_user)
