"""Tests for HR registration, login, logout, password hashing, JWT checks, and access control."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from sqlalchemy import select

from app.auth import COOKIE_NAME, JWT_ALGORITHM, create_access_token
from app.config import get_settings
from app.models import User


def test_register_hashes_password_sets_cookie_and_returns_utc_timestamp(client):
    resp = client.post(
        "/api/auth/register",
        json={
            "full_name": "Priya Nair",
            "email": "Priya.Nair@CandidateHub.local ",
            "password": "SecurePass!2026",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["user"]["email"] == "priya.nair@candidatehub.local"
    assert data["user"]["full_name"] == "Priya Nair"
    assert "password" not in data["user"]
    assert "password_hash" not in data["user"]
    # Verify serialized timestamp includes UTC timezone info (not naive).
    assert data["user"]["created_at"].endswith("Z") or data["user"]["created_at"].endswith("+00:00")
    assert COOKIE_NAME in resp.cookies

    with client.db_session_factory() as db:
        user = db.scalar(select(User).where(User.email == "priya.nair@candidatehub.local"))
        assert user is not None
        assert user.password_hash != "SecurePass!2026"
        assert user.password_hash.startswith("$2")


def test_register_locks_after_first_user_unless_authenticated(client):
    first = client.post(
        "/api/auth/register",
        json={
            "full_name": "First Admin",
            "email": "first@candidatehub.local",
            "password": "FirstPassword!2026",
        },
    )
    assert first.status_code == 201

    # Logout so the next call simulates an unauthenticated stranger.
    client.post("/api/auth/logout")
    stranger = client.post(
        "/api/auth/register",
        json={
            "full_name": "Stranger",
            "email": "stranger@candidatehub.local",
            "password": "StrangerPassword!2026",
        },
    )
    assert stranger.status_code == 403


def test_authenticated_hr_user_can_create_colleague_without_losing_session(auth_client):
    resp = auth_client.post(
        "/api/auth/register",
        json={
            "full_name": "Colleague HR",
            "email": "colleague@candidatehub.local",
            "password": "ColleaguePass!2026",
        },
    )
    assert resp.status_code == 201
    # Admin's active session stays Alex Morgan rather than silently switching.
    me = auth_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "alex.morgan@candidatehub.local"


def test_duplicate_email_registration_returns_409(auth_client):
    resp = auth_client.post(
        "/api/auth/register",
        json={
            "full_name": "Duplicate User",
            "email": "alex.morgan@candidatehub.local",
            "password": "AnotherPassword!123",
        },
    )
    assert resp.status_code == 409


def test_non_ascii_password_over_72_utf8_bytes_returns_422_not_500(client):
    # 40 accented 'é' characters = 40 chars, 80 UTF-8 bytes (> bcrypt 72-byte limit).
    resp = client.post(
        "/api/auth/register",
        json={
            "full_name": "Unicode Test",
            "email": "unicode@candidatehub.local",
            "password": "é" * 40,
        },
    )
    assert resp.status_code == 422


def test_unauthenticated_me_returns_401(client):
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_login_logout_unknown_email_and_bearer_fallback(client):
    client.post(
        "/api/auth/register",
        json={
            "full_name": "Jordan Lee",
            "email": "jordan@candidatehub.local",
            "password": "JordanPass!2026",
        },
    )
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401

    unknown_login = client.post(
        "/api/auth/login",
        json={"email": "nobody@candidatehub.local", "password": "SomePassword!1"},
    )
    assert unknown_login.status_code == 401

    bad_login = client.post(
        "/api/auth/login",
        json={"email": "jordan@candidatehub.local", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/auth/login",
        json={"email": "jordan@candidatehub.local", "password": "JordanPass!2026"},
    )
    assert good_login.status_code == 200
    user_id = client.get("/api/auth/me").json()["id"]

    client.post("/api/auth/logout")
    token = create_access_token(user_id=user_id, email="jordan@candidatehub.local")

    # Even if a stale/bad cookie is attached, a valid Bearer token still works.
    client.cookies.set(COOKIE_NAME, "stale.invalid.cookie")
    bearer_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert bearer_resp.status_code == 200
    assert bearer_resp.json()["email"] == "jordan@candidatehub.local"


def test_jwt_rejects_tampered_expired_wrong_secret_and_missing_claims(auth_client):
    settings = get_settings()
    user_id = auth_client.get("/api/auth/me").json()["id"]
    auth_client.post("/api/auth/logout")
    auth_client.cookies.clear()

    valid_token = create_access_token(user_id=user_id, email="alex.morgan@candidatehub.local")
    header, payload, sig = valid_token.split(".")
    tampered_sig = sig[:-1] + ("A" if sig[-1] != "A" else "B")
    tampered_token = f"{header}.{payload}.{tampered_sig}"
    assert (
        auth_client.get("/api/auth/me", headers={"Authorization": f"Bearer {tampered_token}"}).status_code
        == 401
    )

    expired_token = jwt.encode(
        {
            "sub": str(user_id),
            "email": "alex.morgan@candidatehub.local",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        },
        settings.app_secret_key,
        algorithm=JWT_ALGORITHM,
    )
    assert (
        auth_client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"}).status_code
        == 401
    )

    wrong_secret_token = jwt.encode(
        {
            "sub": str(user_id),
            "email": "alex.morgan@candidatehub.local",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        "completely-different-secret-key-not-valid",
        algorithm=JWT_ALGORITHM,
    )
    assert (
        auth_client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {wrong_secret_token}"}
        ).status_code
        == 401
    )

    missing_exp_token = jwt.encode(
        {"sub": str(user_id), "email": "alex.morgan@candidatehub.local"},
        settings.app_secret_key,
        algorithm=JWT_ALGORITHM,
    )
    assert (
        auth_client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {missing_exp_token}"}
        ).status_code
        == 401
    )


def test_invalid_registration_inputs_return_422(client):
    bad_email = client.post(
        "/api/auth/register",
        json={"full_name": "Test User", "email": "not-an-email", "password": "ValidPassword!1"},
    )
    assert bad_email.status_code == 422

    short_pw = client.post(
        "/api/auth/register",
        json={"full_name": "Test User", "email": "ok@candidatehub.local", "password": "123"},
    )
    assert short_pw.status_code == 422


def test_login_locks_after_five_failures_and_success_resets(auth_client):
    auth_client.post("/api/auth/logout")
    creds = {"email": "alex.morgan@candidatehub.local", "password": "wrong-password"}
    for _ in range(4):
        assert auth_client.post("/api/auth/login", json=creds).status_code == 401
    # A correct password before the limit still works and clears the count.
    good = {"email": "alex.morgan@candidatehub.local", "password": "StrongPassword!123"}
    assert auth_client.post("/api/auth/login", json=good).status_code == 200
    for _ in range(5):
        assert auth_client.post("/api/auth/login", json=creds).status_code == 401
    locked = auth_client.post("/api/auth/login", json=good)  # even the right password waits now
    assert locked.status_code == 429
    assert int(locked.headers["retry-after"]) > 0
    assert "Too many failed sign-in attempts" in locked.json()["detail"]


def test_login_ip_limit_stops_password_spraying_across_emails(client):
    for i in range(20):
        r = client.post("/api/auth/login", json={"email": f"user{i}@example.test", "password": "guess-123"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"email": "user99@example.test", "password": "guess-123"})
    assert r.status_code == 429


def test_logout_revokes_a_copied_session_cookie(auth_client):
    copied = auth_client.cookies.get(COOKIE_NAME)
    assert auth_client.get("/api/auth/me").status_code == 200
    auth_client.post("/api/auth/logout")
    auth_client.cookies.set(COOKIE_NAME, copied)  # attacker replays the stolen cookie
    assert auth_client.get("/api/auth/me").status_code == 401
    assert auth_client.get("/dashboard", follow_redirects=False).status_code == 303


def test_token_without_jti_is_rejected(auth_client):
    settings = get_settings()
    user_id = auth_client.get("/api/auth/me").json()["id"]
    auth_client.cookies.clear()
    old_style = jwt.encode(
        {"sub": str(user_id), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        settings.app_secret_key,
        algorithm=JWT_ALGORITHM,
    )
    assert auth_client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_style}"}).status_code == 401


def test_proxy_hops_lockout_uses_ip_the_proxy_wrote_not_a_spoofed_one(client, monkeypatch):
    from app.config import get_settings

    # Firebase Hosting -> Cloud Run: "<visitor-supplied...>, <visitor (written by Hosting)>, <Firebase edge>"
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    get_settings.cache_clear()
    try:
        for i in range(20):  # attacker rotates a fake first entry; the proxy-written entries stay the same
            r = client.post(
                "/api/auth/login",
                json={"email": f"user{i}@example.test", "password": "guess-123"},
                headers={"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.7, 35.0.0.{i}"},
            )
            assert r.status_code == 401
        blocked = client.post(
            "/api/auth/login",
            json={"email": "other@example.test", "password": "guess-123"},
            headers={"X-Forwarded-For": "10.9.9.9, 203.0.113.7, 35.0.0.99"},
        )
        assert blocked.status_code == 429
        other_visitor = client.post(  # same Firebase edge, different visitor: not blocked
            "/api/auth/login",
            json={"email": "other@example.test", "password": "guess-123"},
            headers={"X-Forwarded-For": "198.51.100.4, 35.0.0.99"},
        )
        assert other_visitor.status_code == 401
    finally:
        get_settings.cache_clear()
