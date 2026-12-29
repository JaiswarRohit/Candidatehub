"""Authentication endpoints for HR sign-up, sign-in, logout, and session check."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    clear_session_cookie,
    create_access_token,
    get_current_user,
    get_current_user_optional,
    get_dummy_password_hash,
    hash_password,
    set_session_cookie,
    verify_password,
)
from app.config import get_settings
from app.database import get_db
from app.models import User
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


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """Authenticate an HR user by email and password and issue a session cookie."""
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None:
        # Run bcrypt against a dummy hash so unknown emails don't return noticeably faster.
        verify_password(payload.password, get_dummy_password_hash())
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(user.id, user.email)
    set_session_cookie(response, token)
    return AuthResponse(message="Signed in.", user=UserResponse.model_validate(user))


@router.post("/logout")
def logout(response: Response):
    """Clear the session cookie."""
    clear_session_cookie(response)
    return {"message": "Signed out."}


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated HR user."""
    return UserResponse.model_validate(current_user)
