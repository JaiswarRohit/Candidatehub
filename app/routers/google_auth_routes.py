"""Optional Google Sign-In (OpenID Connect, authorization-code flow + PKCE) for allowlisted HR users."""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from urllib.parse import urlencode

import jwt
import requests
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import JWT_ALGORITHM, create_access_token, hash_password, set_session_cookie
from app.config import Settings, get_settings
from app.database import get_db
from app.models import User

logger = logging.getLogger("candidatehub")
router = APIRouter(prefix="/api/auth/google", tags=["auth"])

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
STATE_COOKIE = "candidatehub_google_oauth"
STATE_COOKIE_PATH = "/api/auth/google"
STATE_TTL_SECONDS = 300


def _require_enabled() -> Settings:
    settings = get_settings()
    if not settings.is_google_sso_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Google sign-in is not configured.")
    return settings


def _redirect_uri(request: Request) -> str:
    # Must match an "Authorized redirect URI" in Google Cloud exactly (localhost and 127.0.0.1 differ).
    return str(request.url_for("google_callback"))


def _fail(reason: str) -> RedirectResponse:
    response = RedirectResponse(f"/login?error={reason}", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(STATE_COOKIE, path=STATE_COOKIE_PATH)
    return response


@router.get("/login")
def google_login(request: Request):
    """Send the browser to Google with a one-time state (CSRF) and PKCE challenge."""
    settings = _require_enabled()
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()

    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": _redirect_uri(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    response = RedirectResponse(f"{GOOGLE_AUTH_URL}?{urlencode(params)}", status_code=status.HTTP_302_FOUND)
    # Signed + expiring so the value cannot be forged or replayed later; Lax is still sent on Google's redirect back.
    flow_token = jwt.encode(
        {"state": state, "verifier": verifier, "exp": int(time.time()) + STATE_TTL_SECONDS},
        settings.app_secret_key,
        algorithm=JWT_ALGORITHM,
    )
    response.set_cookie(
        STATE_COOKIE,
        flow_token,
        max_age=STATE_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path=STATE_COOKIE_PATH,
    )
    return response


@router.get("/callback", name="google_callback")
def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    """Verify Google's answer, then sign in an existing or allowlisted HR user."""
    settings = _require_enabled()
    if error:
        return _fail("google_cancelled")

    try:
        flow = jwt.decode(request.cookies.get(STATE_COOKIE, ""), settings.app_secret_key, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return _fail("google_state")
    if not state or not code or not secrets.compare_digest(state, str(flow.get("state", ""))):
        return _fail("google_state")

    try:
        token_resp = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": _redirect_uri(request),
                "grant_type": "authorization_code",
                "code_verifier": flow.get("verifier", ""),
            },
            timeout=(10, 20),
        )
    except requests.RequestException:
        return _fail("google_unavailable")
    if token_resp.status_code != 200:
        return _fail("google_failed")

    try:
        # Signature check skipped on purpose: the token came straight from Google's token endpoint over TLS,
        # authenticated with our client secret (allowed by Google's OpenID Connect docs). Claims are still checked.
        claims = jwt.decode(token_resp.json().get("id_token", ""), options={"verify_signature": False})
    except (ValueError, jwt.PyJWTError):
        return _fail("google_failed")

    email = str(claims.get("email", "")).strip().lower()
    if (
        claims.get("iss") not in GOOGLE_ISSUERS
        or claims.get("aud") != settings.google_client_id
        or float(claims.get("exp", 0)) < time.time()
        or claims.get("email_verified") not in (True, "true")
        or not email
    ):
        return _fail("google_invalid")

    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        if email not in settings.google_allowed_emails:
            logger.info("Google sign-in rejected: account is not an authorized HR user")
            return _fail("not_authorized")
        name = " ".join(str(claims.get("name") or email.split("@")[0]).split())[:150] or "HR User"
        # Random unusable password: this account signs in with Google only.
        user = User(email=email, full_name=name, password_hash=hash_password(secrets.token_urlsafe(32)))
        db.add(user)
        try:
            db.commit()
        except IntegrityError:  # same account finishing two sign-ins at once
            db.rollback()
            user = db.scalar(select(User).where(User.email == email))
        else:
            db.refresh(user)
            logger.info("Created HR user id=%s via Google sign-in", user.id)

    response = RedirectResponse("/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(STATE_COOKIE, path=STATE_COOKIE_PATH)
    set_session_cookie(response, create_access_token(user.id, user.email))
    return response
