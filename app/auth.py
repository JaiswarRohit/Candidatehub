"""Password hashing, JWT session cookies, and FastAPI auth dependencies."""

from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import RevokedToken, User

COOKIE_NAME = "__session"  # Firebase Hosting forwards only a cookie with exactly this name to Cloud Run
JWT_ALGORITHM = "HS256"


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    encoded = plain_password.encode("utf-8")
    if len(encoded) > 72:
        raise ValueError("Password must not exceed 72 UTF-8 bytes.")
    hashed = bcrypt.hashpw(encoded, bcrypt.gensalt(rounds=12))
    return hashed.decode("utf-8")


@lru_cache(maxsize=1)
def get_dummy_password_hash() -> str:
    """Return a cached bcrypt hash used to equalize timing when login email is missing."""
    return hash_password("candidatehub-timing-dummy")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    encoded = plain_password.encode("utf-8")
    if len(encoded) > 72:
        return False
    try:
        return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int, email: str) -> str:
    """Sign a short-lived HS256 JWT containing the user ID and email."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "email": email,
        "iat": now,
        "exp": now + timedelta(hours=settings.access_token_expire_hours),
        "jti": secrets.token_hex(16),  # lets logout revoke exactly this session
    }
    return jwt.encode(payload, settings.app_secret_key, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict | None:
    """Decode and verify a JWT token; return None if invalid, expired, or missing claims."""
    settings = get_settings()
    try:
        return jwt.decode(
            token,
            settings.app_secret_key,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub", "jti"]},
        )
    except jwt.PyJWTError:
        return None


def set_session_cookie(response: Response, token: str) -> None:
    """Attach the signed session JWT as an HttpOnly cookie."""
    settings = get_settings()
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        max_age=settings.access_token_expire_hours * 3600,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Expire the session cookie on logout."""
    response.delete_cookie(key=COOKIE_NAME, path="/")


def extract_session_tokens(request: Request) -> list[str]:
    """Collect candidate tokens from cookie and Authorization Bearer header."""
    tokens: list[str] = []
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token:
        tokens.append(cookie_token)

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        bearer_token = auth_header.removeprefix("Bearer ").strip()
        if bearer_token and bearer_token not in tokens:
            tokens.append(bearer_token)
    return tokens


def get_current_user_optional(request: Request, db: Session = Depends(get_db)) -> User | None:
    """Return the authenticated User if a valid cookie or Bearer token exists."""
    for token in extract_session_tokens(request):
        payload = decode_access_token(token)
        if not payload:
            continue
        try:
            user_id = int(payload["sub"])
        except (KeyError, TypeError, ValueError):
            continue
        if db.get(RevokedToken, str(payload["jti"])) is not None:
            continue  # signed out
        user = db.get(User, user_id)
        if user is not None:
            return user
    return None


def get_current_user(user: User | None = Depends(get_current_user_optional)) -> User:
    """Require an authenticated HR user for protected API routes."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in.",
        )
    return user


class LoginAttemptLimiter:
    """Blocks sign-in after too many failures per email or per client IP within a sliding window."""

    # shortcut: counts live in this process's memory and assume one server process seeing real client IPs;
    # with several workers or a reverse proxy, move them to the DB/Redis and read the forwarded IP.

    def __init__(self, max_per_email: int = 5, max_per_ip: int = 20, window_seconds: int = 900) -> None:
        self.limits = {"email": max_per_email, "ip": max_per_ip}
        self.window = window_seconds
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        hits = self._failures.get(key, deque())
        while hits and now - hits[0] > self.window:
            hits.popleft()
        if not hits:
            self._failures.pop(key, None)
        return hits

    def retry_after(self, email: str, ip: str) -> int:
        """Seconds until this email/IP may try again; 0 means allowed now."""
        now = time.monotonic()
        with self._lock:
            for kind, value in (("email", email), ("ip", ip)):
                hits = self._recent(f"{kind}:{value}", now)
                if len(hits) >= self.limits[kind]:
                    return int(self.window - (now - hits[0])) + 1
        return 0

    def record_failure(self, email: str, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._failures) > 10_000:  # drop stale keys so random emails cannot grow memory forever
                for key in list(self._failures):
                    self._recent(key, now)
            for key in (f"email:{email}", f"ip:{ip}"):
                self._failures.setdefault(key, deque()).append(now)

    def reset_email(self, email: str) -> None:
        with self._lock:
            self._failures.pop(f"email:{email}", None)
