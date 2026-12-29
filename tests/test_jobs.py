"""Tests for job openings CRUD, skill/weight validation, status toggles, and prod /docs guard."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database import _build_engine, get_db, init_db
from app.main import create_app
from app.models import AuditLog


def test_unauthenticated_job_endpoints_return_401(client):
    assert client.get("/api/jobs").status_code == 401
    assert (
        client.post(
            "/api/jobs",
            json={"title": "Backend Engineer", "required_skills": ["Python"]},
        ).status_code
        == 401
    )
    assert client.get("/api/jobs/1").status_code == 401
    assert client.put("/api/jobs/1", json={"title": "Updated"}).status_code == 401
    assert client.patch("/api/jobs/1/status", json={"status": "closed"}).status_code == 401


def test_create_job_deduplicates_skills_and_logs_audit(auth_client):
    resp = auth_client.post(
        "/api/jobs",
        json={
            "title": "  Backend   Python Engineer ",
            "department": "Engineering",
            "location": "Remote",
            "employment_type": "Full-time",
            "min_experience_years": 3.0,
            "description": "Build APIs and resume parsing services.",
            "required_skills": ["Python", "python ", "FastAPI", "SQL", ""],
            "preferred_skills": ["Docker", "docker", "Pytest"],
            "required_weight": 80,
            "preferred_weight": 20,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["title"] == "Backend Python Engineer"
    assert data["required_skills"] == ["Python", "FastAPI", "SQL"]
    assert data["preferred_skills"] == ["Docker", "Pytest"]
    assert data["required_weight"] == 80
    assert data["preferred_weight"] == 20
    assert data["status"] == "open"
    assert data["candidate_count"] == 0
    assert data["created_at"].endswith("Z") or data["created_at"].endswith("+00:00")

    with auth_client.db_session_factory() as db:
        audit = db.scalar(
            select(AuditLog).where(
                AuditLog.entity_type == "job",
                AuditLog.entity_id == data["id"],
                AuditLog.action == "created",
            )
        )
        assert audit is not None


def test_create_job_validation_rejects_bad_weights_overlap_and_empty_skills(auth_client):
    # Empty / blank required skills
    assert (
        auth_client.post(
            "/api/jobs",
            json={"title": "Role A", "required_skills": ["  ", ""]},
        ).status_code
        == 422
    )

    # Weights don't sum to 100
    assert (
        auth_client.post(
            "/api/jobs",
            json={
                "title": "Role B",
                "required_skills": ["Python"],
                "required_weight": 70,
                "preferred_weight": 20,
            },
        ).status_code
        == 422
    )

    # required_weight cannot be 0
    assert (
        auth_client.post(
            "/api/jobs",
            json={
                "title": "Role C",
                "required_skills": ["Python"],
                "required_weight": 0,
                "preferred_weight": 100,
            },
        ).status_code
        == 422
    )

    # Skill listed in both required and preferred
    assert (
        auth_client.post(
            "/api/jobs",
            json={
                "title": "Role D",
                "required_skills": ["Python", "SQL"],
                "preferred_skills": ["python", "Docker"],
            },
        ).status_code
        == 422
    )

    # Negative experience
    assert (
        auth_client.post(
            "/api/jobs",
            json={
                "title": "Role E",
                "required_skills": ["Python"],
                "min_experience_years": -1,
            },
        ).status_code
        == 422
    )

    # Skill too long (> 80 chars)
    assert (
        auth_client.post(
            "/api/jobs",
            json={"title": "Role F", "required_skills": ["x" * 81]},
        ).status_code
        == 422
    )

    # Too many skills (> 50)
    assert (
        auth_client.post(
            "/api/jobs",
            json={"title": "Role G", "required_skills": [f"Skill{i}" for i in range(51)]},
        ).status_code
        == 422
    )


def test_list_search_update_and_status_toggle(auth_client):
    j1 = auth_client.post(
        "/api/jobs",
        json={
            "title": "Backend Engineer",
            "department": "Platform",
            "required_skills": ["Python", "FastAPI"],
            "preferred_skills": ["Redis"],
        },
    ).json()
    j2 = auth_client.post(
        "/api/jobs",
        json={
            "title": "Frontend Engineer",
            "department": "Product",
            "required_skills": ["JavaScript", "CSS"],
        },
    ).json()

    # Search by skill / title
    search_resp = auth_client.get("/api/jobs", params={"q": "fastapi"})
    assert search_resp.status_code == 200
    assert [j["id"] for j in search_resp.json()] == [j1["id"]]

    # Partial update: valid weights & skills
    upd = auth_client.put(
        f"/api/jobs/{j1['id']}",
        json={
            "min_experience_years": 4.5,
            "required_skills": ["Python", "FastAPI", "SQLite"],
            "required_weight": 70,
            "preferred_weight": 30,
        },
    )
    assert upd.status_code == 200
    assert upd.json()["min_experience_years"] == 4.5
    assert upd.json()["required_skills"] == ["Python", "FastAPI", "SQLite"]
    assert upd.json()["required_weight"] == 70
    assert upd.json()["preferred_weight"] == 30

    with auth_client.db_session_factory() as db:
        upd_audit = db.scalar(
            select(AuditLog).where(
                AuditLog.entity_type == "job",
                AuditLog.entity_id == j1["id"],
                AuditLog.action == "updated_fields",
            )
        )
        assert upd_audit is not None
        assert "min_experience_years" in upd_audit.details
        assert "required_skills" in upd_audit.details
        assert "required_weight" in upd_audit.details

    # Partial weight update without matching preferred_weight fails (60 + 30 != 100)
    bad_upd = auth_client.put(f"/api/jobs/{j1['id']}", json={"required_weight": 60})
    assert bad_upd.status_code == 422

    # Overlapping skills on update fails
    overlap_upd = auth_client.put(
        f"/api/jobs/{j1['id']}",
        json={"preferred_skills": ["python"]},
    )
    assert overlap_upd.status_code == 422

    # Toggle status open -> closed and filter
    closed = auth_client.patch(f"/api/jobs/{j2['id']}/status", json={"status": "closed"})
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"

    open_jobs = auth_client.get("/api/jobs", params={"status": "open"}).json()
    closed_jobs = auth_client.get("/api/jobs", params={"status": "closed"}).json()
    assert [j["id"] for j in open_jobs] == [j1["id"]]
    assert [j["id"] for j in closed_jobs] == [j2["id"]]

    assert auth_client.get("/api/jobs", params={"status": "archived"}).status_code == 422
    assert auth_client.patch(f"/api/jobs/{j2['id']}/status", json={"status": "archived"}).status_code == 422
    assert auth_client.get("/api/jobs/99999").status_code == 404


def test_openapi_docs_disabled_in_production(tmp_path, monkeypatch):
    db_path = tmp_path / "prod_test.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_SECRET_KEY", "prod-test-strong-secret-key-at-least-32-chars")
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    get_settings.cache_clear()

    prod_engine = _build_engine(f"sqlite:///{db_path.as_posix()}")
    ProdSession = sessionmaker(autocommit=False, autoflush=False, bind=prod_engine, future=True)
    init_db(prod_engine)

    prod_app = create_app(db_engine=prod_engine)
    prod_app.dependency_overrides[get_db] = lambda: (yield from _yield_session(ProdSession))

    with TestClient(prod_app) as prod_client:
        assert prod_client.get("/health").status_code == 200
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/redoc").status_code == 404
        assert prod_client.get("/openapi.json").status_code == 404

    prod_app.dependency_overrides.clear()
    prod_engine.dispose()
    get_settings.cache_clear()


def _yield_session(session_factory):
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
