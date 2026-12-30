"""Tests for HTML pages, auth redirects, open-redirect safety, CSP headers, XSS escaping, and seed_demo."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.models import Candidate, Job, User
from app.routers.page_routes import sanitize_next_url
from scripts.seed_demo import seed_demo


def test_html_pages_redirect_to_login_when_logged_out(client):
    for path in ("/dashboard", "/jobs", "/candidates", "/candidates/1"):
        resp = client.get(path, follow_redirects=False)
        assert resp.status_code == 303
        assert resp.headers["location"].startswith("/login?next=")


def test_landing_page_is_public_and_never_shows_candidate_data(client):
    with client.db_session_factory() as db:
        user = User(email="hr.owner@example.test", full_name="Hr Owner", password_hash="x")
        db.add(user)
        db.flush()
        job = Job(title="Secret Staff Role", required_skills_json=["Python"], created_by=user.id)
        db.add(job)
        db.flush()
        db.add(Candidate(
            job_id=job.id, full_name="Zelda Realperson", email="zelda@example.test",
            raw_resume_text="Python", original_filename="z.pdf", stored_pdf_path="z.pdf",
            file_sha256="e" * 64, text_sha256="f" * 64, uploaded_by=user.id,
        ))
        db.commit()

    page = client.get("/", follow_redirects=False)
    assert page.status_code == 200
    assert 'href="/login"' in page.text and 'href="/dashboard"' not in page.text
    for secret in ("Zelda", "zelda@example.test", "Secret Staff Role"):
        assert secret not in page.text
    assert "style=" not in page.text  # the CSP blocks inline styles
    assert client.get("/static/img/landing-dashboard.png").status_code == 200


def test_landing_page_offers_dashboard_when_signed_in(auth_client):
    page = auth_client.get("/")
    assert page.status_code == 200
    assert 'href="/dashboard"' in page.text and 'href="/login"' not in page.text


def test_sanitize_next_url_blocks_open_redirects():
    assert sanitize_next_url("/candidates") == "/candidates"
    assert sanitize_next_url("/candidates/2") == "/candidates/2"
    assert sanitize_next_url(None) == "/dashboard"
    assert sanitize_next_url("//evil.com") == "/dashboard"
    assert sanitize_next_url("/\\evil.com") == "/dashboard"
    assert sanitize_next_url("/%2fevil.com") == "/dashboard"
    assert sanitize_next_url("/%5cevil.com") == "/dashboard"
    assert sanitize_next_url("/\t/evil.com") == "/dashboard"
    assert sanitize_next_url("/\x00/evil.com") == "/dashboard"
    assert sanitize_next_url("https://evil.com") == "/dashboard"


def test_security_headers_and_login_google_sso_rendering(client, monkeypatch):
    # Without Google SSO configured: button is hidden, CSP + nosniff + Referrer-Policy present
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "/api/auth/google/login" not in resp.text
    csp = resp.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'self'" in csp
    assert "form-action 'self'" in csp
    assert "frame-ancestors 'self'" in csp
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "same-origin"

    # Static JS/CSS must revalidate so browsers never keep running an old version after an update.
    assert client.get("/static/js/api.js").headers["cache-control"] == "no-cache"

    # Unknown ?error= value is never echoed raw into the HTML
    unknown_err = client.get("/login", params={"error": "<script>alert(9)</script>"})
    assert "<script>alert(9)</script>" not in unknown_err.text

    # Known ?error=not_authorized shows fixed message
    not_auth = client.get("/login", params={"error": "not_authorized"})
    assert "not an authorized HR user" in not_auth.text

    # When Google SSO is enabled, button renders cleanly
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-secret")
    get_settings.cache_clear()
    sso_resp = client.get("/login")
    assert "/api/auth/google/login" in sso_resp.text


def test_authenticated_html_pages_404_and_xss_escaping(auth_client):
    for path in ("/dashboard", "/jobs", "/candidates"):
        page = auth_client.get(path)
        assert page.status_code == 200
        assert "CandidateHub" in page.text

    missing = auth_client.get("/candidates/99999")
    assert missing.status_code == 404
    assert "Not Found" in missing.text

    # Create a candidate with an XSS payload in full_name and ensure HTML escapes it cleanly.
    with auth_client.db_session_factory() as db:
        user = db.scalar(select(User))
        job = Job(
            title="Security Test Role",
            required_skills_json=["Python"],
            created_by=user.id,
        )
        db.add(job)
        db.flush()
        cand = Candidate(
            job_id=job.id,
            full_name="<script>alert(1)</script>",
            raw_resume_text="Python developer",
            original_filename="xss.pdf",
            stored_pdf_path="xss.pdf",
            file_sha256="c" * 64,
            text_sha256="d" * 64,
            uploaded_by=user.id,
        )
        db.add(cand)
        db.commit()
        cand_id = cand.id

    detail_page = auth_client.get(f"/candidates/{cand_id}")
    assert detail_page.status_code == 200
    assert "<script>alert(1)</script>" not in detail_page.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in detail_page.text or "\\u003cscript\\u003ealert(1)" in detail_page.text


def test_seed_demo_is_idempotent_and_refuses_production(client, tmp_path, monkeypatch):
    cfg = get_settings()
    sample_dir = tmp_path / "sample_resumes"

    with client.db_session_factory() as db:
        first = seed_demo(db=db, settings=cfg, sample_dir=sample_dir)
        assert first == {"users_created": 1, "jobs_created": 3, "candidates_created": 5}

        # Generated PDFs pin CreationDate so file_sha256 is deterministic across separate seconds.
        seeded_pdf_bytes = (sample_dir / "riya_patel_resume.pdf").read_bytes()
        assert b"20260101000000" in seeded_pdf_bytes

        # Running a second time leaves all counts unchanged (idempotent)
        second = seed_demo(db=db, settings=cfg, sample_dir=sample_dir)
        assert second == {"users_created": 0, "jobs_created": 0, "candidates_created": 0}

        assert db.scalar(select(func.count(User.id))) == 1
        assert db.scalar(select(func.count(Job.id))) == 3
        assert db.scalar(select(func.count(Candidate.id))) == 5

        # Verify both verified and deliberately unverified quote states exist in seeded demo
        riya = db.scalar(select(Candidate).where(Candidate.original_filename == "riya_patel_resume.pdf"))
        assert riya is not None and riya.evaluation is not None
        verified_flags = {m["skill"]: m["evidence_verified"] for m in riya.evaluation.skill_matches_json}
        assert verified_flags["Python"] is True
        assert verified_flags["SQL"] is False
        assert len(riya.duplicate_warnings_json) >= 1

    # Refuses APP_ENV=production both programmatically and via CLI exit code
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_SECRET_KEY", "prod-test-strong-secret-key-at-least-32-chars")
    get_settings.cache_clear()
    prod_cfg = get_settings()

    with client.db_session_factory() as db:
        with pytest.raises(RuntimeError):
            seed_demo(db=db, settings=prod_cfg, sample_dir=sample_dir)

    cli_proc = subprocess.run(
        [sys.executable, "scripts/seed_demo.py"],
        cwd=str(Path(__file__).resolve().parent.parent),
        capture_output=True,
        text=True,
        env={
            **dict(__import__("os").environ),
            "APP_ENV": "production",
            "APP_SECRET_KEY": "prod-test-strong-secret-key-at-least-32-chars",
        },
    )
    assert cli_proc.returncode != 0
    assert "production" in cli_proc.stderr.lower()


def test_seed_demo_does_not_add_default_user_when_real_user_exists(client, tmp_path):
    cfg = get_settings()
    with client.db_session_factory() as db:
        from app.auth import hash_password

        real_hr = User(
            email="real.recruiter@company.test",
            full_name="Real Recruiter",
            password_hash=hash_password("RealPass!2026"),
        )
        db.add(real_hr)
        db.commit()

        result = seed_demo(db=db, settings=cfg, sample_dir=tmp_path / "sample_resumes")
        assert result == {"users_created": 0, "jobs_created": 3, "candidates_created": 5}
        assert db.scalar(select(func.count(User.id))) == 1
        assert db.scalar(select(User).where(User.email == "hr@candidatehub.local")) is None


def test_sidebar_collapsed_state_is_rendered_from_cookie(auth_client):
    assert "sidebar-collapsed" not in auth_client.get("/dashboard").text.split("<body", 1)[1].split(">", 1)[0]
    auth_client.cookies.set("ch_sidebar", "collapsed")
    body_tag = auth_client.get("/jobs").text.split("<body", 1)[1].split(">", 1)[0]
    assert "sidebar-collapsed" in body_tag
    auth_client.cookies.set("ch_sidebar", "<script>")  # any other value is ignored, never echoed
    assert "<script>" not in auth_client.get("/jobs").text.split("<body", 1)[1].split(">", 1)[0]


def test_dark_theme_is_rendered_from_cookie_on_every_page_type(auth_client):
    def html_tag(path):
        return auth_client.get(path).text.split("<html", 1)[1].split(">", 1)[0]

    for path in ("/", "/dashboard", "/jobs"):
        assert 'data-theme="light"' in html_tag(path)
        assert "data-theme-toggle" in auth_client.get(path).text
    auth_client.cookies.set("ch_theme", "dark")
    for path in ("/", "/dashboard", "/jobs"):
        assert 'data-theme="dark"' in html_tag(path)
    assert 'aria-pressed="true"' in auth_client.get("/dashboard").text
    auth_client.cookies.set("ch_theme", '"><script>')  # any other value falls back to light, never echoed
    assert 'data-theme="light"' in html_tag("/dashboard")


def test_login_page_has_theme_toggle(client):
    client.cookies.set("ch_theme", "dark")
    page = client.get("/login").text
    assert 'data-theme="dark"' in page and "data-theme-toggle" in page


def test_pages_and_api_are_never_cached_by_a_cdn(auth_client):
    # Behind Firebase Hosting a cacheable response could be shown to another user.
    for path in ("/dashboard", "/api/candidates", "/login", "/"):
        assert auth_client.get(path).headers["cache-control"] == "private, no-store", path
    assert auth_client.get("/static/js/theme.js").headers["cache-control"] == "no-cache"


def test_session_cookie_is_the_one_firebase_hosting_forwards(client):
    from app.auth import COOKIE_NAME

    assert COOKIE_NAME == "__session"
