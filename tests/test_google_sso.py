"""Google Sign-In: only allowlisted or existing HR users get in; every claim and the state are checked."""

from __future__ import annotations

import base64
import hashlib
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
import requests
from sqlalchemy import func, select

from app.auth import COOKIE_NAME
from app.config import get_settings
from app.models import User

CLIENT_ID = "test-client.apps.googleusercontent.com"
ALLOWED = "hr.lead@candidatehub.test"


@pytest.fixture()
def sso(client, monkeypatch):
    """Enable Google SSO and fake Google's token endpoint; returns a helper that runs one sign-in."""
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("GOOGLE_ALLOWED_EMAILS", f" {ALLOWED.upper()} , other@candidatehub.test")
    get_settings.cache_clear()

    calls: list[dict] = []

    def run(claims_overrides: dict | None = None, state_override: str | None = None):
        start = client.get("/api/auth/google/login", follow_redirects=False)
        assert start.status_code == 302
        query = parse_qs(urlparse(start.headers["location"]).query)
        claims = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "exp": int(time.time()) + 600,
            "email": ALLOWED,
            "email_verified": True,
            "name": "Hr Lead",
            **(claims_overrides or {}),
        }

        def fake_post(url, data=None, timeout=None):
            calls.append(data)
            return SimpleNamespace(status_code=200, json=lambda: {"id_token": jwt.encode(claims, "fake-google-signing-key-32-bytes-long!", "HS256")})

        monkeypatch.setattr(requests, "post", fake_post)
        state = state_override if state_override is not None else query["state"][0]
        resp = client.get("/api/auth/google/callback", params={"code": "auth-code", "state": state}, follow_redirects=False)
        return resp, query

    run.calls = calls
    return run


def _user_count(client) -> int:
    with client.db_session_factory() as db:
        return db.scalar(select(func.count(User.id)))


def test_google_sso_hidden_when_not_configured(client):
    assert client.get("/api/auth/google/login", follow_redirects=False).status_code == 404
    assert client.get("/api/auth/google/callback", params={"code": "x", "state": "y"}).status_code == 404


def test_login_redirect_uses_state_and_pkce(sso):
    resp, query = sso()
    assert query["client_id"] == [CLIENT_ID]
    assert query["scope"] == ["openid email profile"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"][0].endswith("/api/auth/google/callback")
    verifier = sso.calls[0]["code_verifier"]
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert query["code_challenge"] == [expected]
    assert sso.calls[0]["client_secret"] == "test-client-secret"


def test_allowlisted_email_becomes_hr_user_once(sso, client):
    resp, _ = sso()
    assert resp.status_code == 303 and resp.headers["location"] == "/dashboard"
    assert COOKIE_NAME in resp.cookies
    me = client.get("/api/auth/me").json()
    assert me["email"] == ALLOWED and me["full_name"] == "Hr Lead"

    client.cookies.clear()
    sso()  # second sign-in reuses the same account
    assert _user_count(client) == 1


def test_unknown_google_account_is_rejected_and_not_created(sso, client):
    resp, _ = sso({"email": "stranger@example.test"})
    assert resp.headers["location"] == "/login?error=not_authorized"
    assert COOKIE_NAME not in resp.cookies
    assert _user_count(client) == 0


def test_existing_hr_user_can_use_google_without_allowlist(sso, client):
    client.post(
        "/api/auth/register",
        json={"full_name": "Pat Doe", "email": "pat@candidatehub.test", "password": "Password!123"},
    )
    client.cookies.clear()
    resp, _ = sso({"email": "Pat@CandidateHub.test"})
    assert resp.headers["location"] == "/dashboard"
    assert client.get("/api/auth/me").json()["email"] == "pat@candidatehub.test"
    assert _user_count(client) == 1


@pytest.mark.parametrize(
    "bad_claims",
    [
        {"email_verified": False},
        {"aud": "someone-elses-client"},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 5},
        {"email": ""},
    ],
)
def test_invalid_google_claims_are_rejected(sso, client, bad_claims):
    resp, _ = sso(bad_claims)
    assert resp.headers["location"] == "/login?error=google_invalid"
    assert COOKIE_NAME not in resp.cookies
    assert _user_count(client) == 0


def test_state_mismatch_never_calls_google(sso, client):
    resp, _ = sso(state_override="forged-state")
    assert resp.headers["location"] == "/login?error=google_state"
    assert sso.calls == []
    assert _user_count(client) == 0


def test_callback_without_login_cookie_is_rejected(sso, client):
    client.get("/api/auth/google/login", follow_redirects=False)
    client.cookies.clear()
    resp = client.get("/api/auth/google/callback", params={"code": "c", "state": "s"}, follow_redirects=False)
    assert resp.headers["location"] == "/login?error=google_state"


def test_user_cancelling_at_google_returns_to_login(sso, client):
    client.get("/api/auth/google/login", follow_redirects=False)
    resp = client.get("/api/auth/google/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert resp.headers["location"] == "/login?error=google_cancelled"
