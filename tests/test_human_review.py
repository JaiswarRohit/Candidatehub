"""End-to-end API tests for candidate upload, search/filtering, human review overrides, and PDF protection."""

from __future__ import annotations

import io
from types import SimpleNamespace

import requests
from fpdf import FPDF

from app.config import get_settings


def _pdf_bytes(lines: list[str]) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for line in lines:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(pdf.epw, 6, line)
    return bytes(pdf.output())


def _create_sample_job(auth_client, title: str = "Backend Python Engineer") -> dict:
    resp = auth_client.post(
        "/api/jobs",
        json={
            "title": title,
            "department": "Engineering",
            "location": "Remote",
            "min_experience_years": 3.0,
            "required_skills": ["Python", "FastAPI", "SQL"],
            "preferred_skills": ["Docker"],
            "required_weight": 75,
            "preferred_weight": 25,
        },
    )
    assert resp.status_code == 201
    return resp.json()


def _mock_gemini_response(monkeypatch, payload_dict: dict):
    import json

    serialized = json.dumps(payload_dict)
    monkeypatch.setenv("GEMINI_API_KEY", "unit-test-gemini-key")
    get_settings.cache_clear()

    def fake_post(url, headers=None, json=None, timeout=None):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"candidates": [{"content": {"parts": [{"text": serialized}]}}]},
        )

    monkeypatch.setattr(requests, "post", fake_post)


def test_unauthenticated_candidate_endpoints_return_401(client):
    assert client.get("/api/candidates").status_code == 401
    assert client.get("/api/candidates/stats").status_code == 401
    assert client.get("/api/candidates/1").status_code == 401
    assert client.patch("/api/candidates/1", json={"hr_notes": "note"}).status_code == 401
    assert client.patch("/api/candidates/1/evaluation", json={"skill_overrides": []}).status_code == 401
    assert client.post("/api/candidates/1/re-evaluate").status_code == 401
    assert client.get("/api/candidates/1/pdf").status_code == 401

    pdf_file = ("resume.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")
    assert client.post("/api/candidates/upload", data={"job_id": "1"}, files={"file": pdf_file}).status_code == 401


def test_upload_validation_and_orphan_cleanup_on_llm_error(auth_client, monkeypatch):
    job = _create_sample_job(auth_client)
    upload_dir = get_settings().upload_dir

    # 1. Non-PDF file fails cleanly with 422
    bad_upload = auth_client.post(
        "/api/candidates/upload",
        data={"job_id": str(job["id"])},
        files={"file": ("notes.txt", io.BytesIO(b"hello world"), "text/plain")},
    )
    assert bad_upload.status_code == 422
    assert list(upload_dir.glob("*.pdf")) == []

    # 2. Valid PDF fails cleanly with 503 when GEMINI_API_KEY is unset, leaving ZERO orphan PDFs or DB rows
    valid_pdf = _pdf_bytes(
        [
            "Riya Patel - Backend Developer",
            "Email: riya.patel@example.test | Experience: 4 years",
            "Built Python and FastAPI microservices using SQLite.",
        ]
    )
    no_key = auth_client.post(
        "/api/candidates/upload",
        data={"job_id": str(job["id"])},
        files={"file": ("riya.pdf", io.BytesIO(valid_pdf), "application/pdf")},
    )
    assert no_key.status_code == 503
    assert list(upload_dir.glob("*.pdf")) == []
    assert auth_client.get("/api/candidates").json() == []

    # 3. Closed job rejects upload with 400
    auth_client.patch(f"/api/jobs/{job['id']}/status", json={"status": "closed"})
    closed_resp = auth_client.post(
        "/api/candidates/upload",
        data={"job_id": str(job["id"])},
        files={"file": ("riya.pdf", io.BytesIO(valid_pdf), "application/pdf")},
    )
    assert closed_resp.status_code == 400


def test_full_upload_duplicate_detection_search_human_edits_and_pdf_stream(auth_client, monkeypatch):
    job = _create_sample_job(auth_client)

    pdf1 = _pdf_bytes(
        [
            "Riya Patel",
            "Email: riya.patel@example.test | Phone: +1 555-010-2000 | Austin, TX",
            "4 years of backend engineering experience.",
            "Built REST services in Python and FastAPI with PostgreSQL.",
        ]
    )
    _mock_gemini_response(
        monkeypatch,
        {
            "full_name": "Riya Patel",
            "email": "riya.patel@example.test",
            "phone": "+1 555-010-2000",
            "location": "Austin, TX",
            "links": ["https://github.com/riya-test"],
            "total_experience_years": 4.0,
            "experience_entries": [
                {"company": "Northwind", "role": "Backend Dev", "duration": "2022-2026", "highlights": "Python/FastAPI"}
            ],
            "education": [{"degree": "B.Tech CS", "institution": "Tech Univ", "year": "2021"}],
            "extracted_skills": ["Python", "FastAPI", "PostgreSQL"],
            "skill_matches": [
                {
                    "skill": "Python",
                    "category": "required",
                    "status": "matched",
                    "evidence_quote": "Built REST services in Python and FastAPI",
                },
                {
                    "skill": "FastAPI",
                    "category": "required",
                    "status": "matched",
                    "evidence_quote": "Built REST services in Python and FastAPI",
                },
                {
                    "skill": "SQL",
                    "category": "required",
                    "status": "missing",
                    "evidence_quote": "",
                },
            ],
            "summary": "4 years of Python and FastAPI development.",
            "strengths": [
                {"point": "REST API delivery", "evidence_quote": "Built REST services in Python and FastAPI"}
            ],
            "gaps": [{"point": "Docker not stated", "missing_skill": "Docker"}],
            "interview_questions": [
                {
                    "question": "How did you structure database transactions in FastAPI?",
                    "focus_area": "SQL & FastAPI",
                    "rationale": "Explore SQL depth",
                }
            ],
        },
    )

    up1 = auth_client.post(
        "/api/candidates/upload",
        data={"job_id": str(job["id"])},
        files={"file": ("riya_resume.pdf", io.BytesIO(pdf1), "application/pdf")},
    )
    assert up1.status_code == 201
    c1 = up1.json()
    assert c1["full_name"] == "Riya Patel"
    assert c1["application_status"] == "New"
    assert c1["duplicate_warnings"] == []
    # 2/3 required @ 75% + 0/1 preferred @ 25% = 50.0%
    assert c1["evaluation"]["skill_coverage_pct"] == 50.0
    assert c1["evaluation"]["skill_matches"][0]["evidence_verified"] is True

    # Upload a second resume with same email/file -> triggers non-blocking duplicate warning!
    up2 = auth_client.post(
        "/api/candidates/upload",
        data={"job_id": str(job["id"])},
        files={"file": ("riya_copy.pdf", io.BytesIO(pdf1), "application/pdf")},
    )
    assert up2.status_code == 201
    c2 = up2.json()
    assert len(c2["duplicate_warnings"]) == 1
    assert c2["duplicate_warnings"][0]["candidate_id"] == c1["id"]

    # Directory lists newest first (chronological, NOT ranked by score)
    listed = auth_client.get("/api/candidates").json()
    assert [row["id"] for row in listed] == [c2["id"], c1["id"]]

    # Filter by duplicates_only, skill, and keyword q
    assert [r["id"] for r in auth_client.get("/api/candidates", params={"duplicates_only": "true"}).json()] == [c2["id"], c1["id"]]  # warnings are two-way
    assert len(auth_client.get("/api/candidates", params={"skill": "FastAPI"}).json()) == 2
    assert len(auth_client.get("/api/candidates", params={"q": "PostgreSQL"}).json()) == 2

    # Human field correction + status update + notes (PATCH /api/candidates/{id})
    edited = auth_client.patch(
        f"/api/candidates/{c1['id']}",
        json={
            "full_name": "Riya P. Patel",
            "total_experience_years": 5.0,
            "extracted_skills": ["Python", "FastAPI", "PostgreSQL", "Docker"],
            "application_status": "Shortlisted",
            "hr_notes": "Confirmed SQL and Docker during intro call.",
        },
    )
    assert edited.status_code == 200
    c1_edited = edited.json()
    assert c1_edited["full_name"] == "Riya P. Patel"
    assert c1_edited["human_corrected"] is True
    assert c1_edited["application_status"] == "Shortlisted"
    assert "5 yrs stated" in c1_edited["evaluation"]["experience_fit"]

    # Filter by updated status
    shortlisted = auth_client.get("/api/candidates", params={"status": "Shortlisted"}).json()
    assert [r["id"] for r in shortlisted] == [c1["id"]]

    # Human skill override (PATCH /api/candidates/{id}/evaluation)
    override_resp = auth_client.patch(
        f"/api/candidates/{c1['id']}/evaluation",
        json={
            "skill_overrides": [
                {
                    "skill": "SQL",
                    "status": "overridden_matched",
                    "evidence_quote": "with PostgreSQL.",
                    "reviewer_note": "PostgreSQL demonstrates SQL proficiency",
                },
                {
                    "skill": "Docker",
                    "status": "overridden_matched",
                    "reviewer_note": "Confirmed on phone screen",
                },
            ],
            "summary": "Verified 5 years Python/FastAPI/SQL experience.",
        },
    )
    assert override_resp.status_code == 200
    c1_overridden = override_resp.json()
    # Now 3/3 required (75%) + 1/1 preferred (25%) = 100.0%
    assert c1_overridden["evaluation"]["skill_coverage_pct"] == 100.0
    assert c1_overridden["evaluation"]["human_reviewed"] is True
    matches_map = {m["skill"]: m for m in c1_overridden["evaluation"]["skill_matches"]}
    assert matches_map["SQL"]["source"] == "human_verified"
    assert matches_map["SQL"]["evidence_verified"] is True
    assert matches_map["Docker"]["status"] == "overridden_matched"

    # Unknown skill override rejected with 422
    bad_override = auth_client.patch(
        f"/api/candidates/{c1['id']}/evaluation",
        json={"skill_overrides": [{"skill": "COBOL", "status": "overridden_matched"}]},
    )
    assert bad_override.status_code == 422

    # Re-evaluate preserves human_verified overrides while updating AI summary/questions
    _mock_gemini_response(
        monkeypatch,
        {
            "full_name": "Riya Patel",
            "extracted_skills": ["Python", "FastAPI"],
            "skill_matches": [
                {"skill": "Python", "category": "required", "status": "matched", "evidence_quote": "Python"},
                {"skill": "FastAPI", "category": "required", "status": "matched", "evidence_quote": "FastAPI"},
                {"skill": "SQL", "category": "required", "status": "missing", "evidence_quote": ""},
            ],
            "summary": "Updated AI summary after re-evaluation.",
            "interview_questions": [
                {"question": "Walk through your PostgreSQL indexing approach.", "focus_area": "SQL", "rationale": "Depth"}
            ],
        },
    )
    reeval = auth_client.post(f"/api/candidates/{c1['id']}/re-evaluate")
    assert reeval.status_code == 200
    reeval_data = reeval.json()
    assert reeval_data["evaluation"]["summary"] == "Updated AI summary after re-evaluation."
    reeval_map = {m["skill"]: m for m in reeval_data["evaluation"]["skill_matches"]}
    assert reeval_map["SQL"]["status"] == "overridden_matched"
    assert reeval_map["Docker"]["status"] == "overridden_matched"
    assert reeval_data["evaluation"]["skill_coverage_pct"] == 100.0

    # Dashboard stats endpoint reflects accurate counts (both c1 and c2 detect each other after c1 update)
    stats = auth_client.get("/api/candidates/stats").json()
    assert stats["open_jobs_count"] == 1
    assert stats["total_candidates"] == 2
    assert stats["candidates_with_duplicates"] == 2
    assert stats["human_reviewed_count"] == 1
    assert stats["status_counts"]["Shortlisted"] == 1

    # Dismissing duplicate warning on c2 drops count to 1
    dismiss = auth_client.patch(
        f"/api/candidates/{c2['id']}",
        json={"dismiss_duplicate_warnings": True},
    )
    assert dismiss.status_code == 200
    assert dismiss.json()["duplicate_warnings"] == []
    assert auth_client.get("/api/candidates/stats").json()["candidates_with_duplicates"] == 1

    # Protected PDF download works when logged in and blocks after logout
    pdf_ok = auth_client.get(f"/api/candidates/{c1['id']}/pdf")
    assert pdf_ok.status_code == 200
    assert pdf_ok.headers["content-type"].startswith("application/pdf")
    assert pdf_ok.content.startswith(b"%PDF-")

    # Missing candidate returns 404 cleanly
    assert auth_client.get("/api/candidates/99999").status_code == 404
    assert auth_client.get("/api/candidates/99999/pdf").status_code == 404

    auth_client.post("/api/auth/logout")
    assert auth_client.get(f"/api/candidates/{c1['id']}/pdf").status_code == 401


def test_oversized_upload_rejected_from_content_length(auth_client):
    job = _create_sample_job(auth_client)
    limit = get_settings().max_upload_bytes
    resp = auth_client.post(
        "/api/candidates/upload",
        data={"job_id": str(job["id"])},
        files={"file": ("big.pdf", b"%PDF-1.4" + b"0" * (limit + 128 * 1024), "application/pdf")},
    )
    assert resp.status_code == 413
