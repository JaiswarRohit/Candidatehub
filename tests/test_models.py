"""Regression tests for SQLAlchemy nested JSON mutation persistence and UTC datetimes."""

from __future__ import annotations

from datetime import timezone

from app.auth import hash_password
from app.models import Candidate, Evaluation, Job, User


def test_nested_json_dict_mutations_persist_across_sessions(client):
    with client.db_session_factory() as db:
        user = User(
            email="reviewer@candidatehub.local",
            full_name="Reviewer",
            password_hash=hash_password("ValidPass!2026"),
        )
        db.add(user)
        db.flush()

        job = Job(
            title="Backend Engineer",
            required_skills_json=["Python", "FastAPI"],
            preferred_skills_json=["Docker"],
            created_by=user.id,
        )
        db.add(job)
        db.flush()

        candidate = Candidate(
            job_id=job.id,
            full_name="Sam Rivera",
            raw_resume_text="Python and FastAPI experience.",
            original_filename="sam.pdf",
            stored_pdf_path="sam.pdf",
            file_sha256="a" * 64,
            text_sha256="b" * 64,
            experience_entries_json=[{"company": "Acme", "role": "Dev", "duration": "2y"}],
            duplicate_warnings_json=[{"candidate_id": 99, "reasons": ["Same email"]}],
            uploaded_by=user.id,
        )
        db.add(candidate)
        db.flush()

        evaluation = Evaluation(
            candidate_id=candidate.id,
            job_id=job.id,
            skill_matches_json=[
                {"skill": "Python", "category": "required", "status": "missing", "evidence_quote": ""}
            ],
            strengths_json=[{"point": "Strong backend APIs", "evidence_quote": "FastAPI"}],
        )
        db.add(evaluation)
        db.commit()
        candidate_id = candidate.id
        eval_id = evaluation.id

    # Mutate nested dicts/lists in place inside a second session, commit, and reload in a third.
    with client.db_session_factory() as db:
        cand = db.get(Candidate, candidate_id)
        ev = db.get(Evaluation, eval_id)
        assert cand is not None and ev is not None

        ev.skill_matches_json[0]["status"] = "matched"
        ev.skill_matches_json[0]["evidence_quote"] = "Python and FastAPI"
        ev.strengths_json[0]["point"] = "Verified backend APIs"
        ev.skill_matches_json.append(
            {"skill": "FastAPI", "category": "required", "status": "missing", "evidence_quote": ""}
        )
        # Mutate the newly appended item right away too.
        ev.skill_matches_json[1]["status"] = "matched"

        cand.experience_entries_json[0]["role"] = "Senior Dev"
        cand.duplicate_warnings_json[0]["reasons"].append("Same text hash")
        db.commit()

    with client.db_session_factory() as db:
        cand = db.get(Candidate, candidate_id)
        ev = db.get(Evaluation, eval_id)
        assert cand is not None and ev is not None

        assert ev.skill_matches_json[0]["status"] == "matched"
        assert ev.skill_matches_json[0]["evidence_quote"] == "Python and FastAPI"
        assert ev.skill_matches_json[1]["status"] == "matched"
        assert ev.strengths_json[0]["point"] == "Verified backend APIs"
        assert cand.experience_entries_json[0]["role"] == "Senior Dev"
        assert cand.duplicate_warnings_json[0]["reasons"] == ["Same email", "Same text hash"]
        assert cand.created_at.tzinfo == timezone.utc
        assert ev.created_at.tzinfo == timezone.utc
