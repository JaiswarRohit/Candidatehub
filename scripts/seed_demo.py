"""Idempotent synthetic demo seed script (refuses APP_ENV=production)."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from fpdf import FPDF
from sqlalchemy import select
from sqlalchemy.orm import Session

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.auth import hash_password
from app.config import Settings, get_settings
from app.database import SessionLocal, init_db
from app.models import AuditLog, Candidate, Evaluation, Job, User
from app.services.matching import (
    add_reciprocal_warnings,
    assess_experience_fit,
    calculate_skill_coverage,
    detect_likely_duplicates,
    reconcile_skill_matches,
    verified_strengths,
)
from app.services.pdf_parser import (
    compute_file_sha256,
    compute_text_sha256,
    extract_text_from_pdf,
)
from app.services.storage import save_pdf


def _render_resume_pdf(lines: list[str]) -> bytes:
    """Build a deterministic text-based synthetic PDF resume in memory."""
    pdf = FPDF()
    # Pin creation timestamp so repeated seed runs produce identical file SHA-256 hashes.
    pdf.set_creation_date(datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc))
    pdf.add_page()
    pdf.set_margins(16, 16, 16)
    for idx, line in enumerate(lines):
        pdf.set_x(pdf.l_margin)
        if idx == 0:
            pdf.set_font("Helvetica", "B", 15)
            pdf.multi_cell(pdf.epw, 8, line)
        elif line.isupper() and len(line) < 40:
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 11)
            pdf.multi_cell(pdf.epw, 6, line)
        else:
            pdf.set_font("Helvetica", "", 10.5)
            pdf.multi_cell(pdf.epw, 5.5, line)
    return bytes(pdf.output())


DEMO_JOBS = [
    {
        "title": "Backend Python Engineer",
        "department": "Platform Engineering",
        "location": "Remote",
        "employment_type": "Full-time",
        "min_experience_years": 3.0,
        "description": "Design REST APIs, data validation layers, and reliable backend services.",
        "required_skills": ["Python", "FastAPI", "SQL", "Git"],
        "preferred_skills": ["Docker", "Pytest"],
        "required_weight": 75,
        "preferred_weight": 25,
    },
    {
        "title": "Frontend Product Engineer",
        "department": "Product Engineering",
        "location": "Hybrid - Austin",
        "employment_type": "Full-time",
        "min_experience_years": 2.0,
        "description": "Build accessible, fast web interfaces with semantic HTML, CSS, and TypeScript.",
        "required_skills": ["JavaScript", "TypeScript", "CSS", "HTML"],
        "preferred_skills": ["Accessibility", "Testing"],
        "required_weight": 80,
        "preferred_weight": 20,
    },
    {
        "title": "Data & Analytics Engineer",
        "department": "Data Platform",
        "location": "Remote",
        "employment_type": "Full-time",
        "min_experience_years": 3.0,
        "description": "Own SQL data models, ETL pipelines, and reliable warehouse transformations.",
        "required_skills": ["Python", "SQL", "ETL", "Data Modeling"],
        "preferred_skills": ["Airflow"],
        "required_weight": 70,
        "preferred_weight": 30,
    },
]


DEMO_CANDIDATES = [
    {
        "job_title": "Backend Python Engineer",
        "filename": "riya_patel_resume.pdf",
        "full_name": "Riya Patel",
        "email": "riya.patel@example.test",
        "phone": "+1 (555) 010-2000",
        "location": "Austin, TX",
        "links": ["https://github.com/riya-patel-demo"],
        "total_experience_years": 4.0,
        "experience_entries": [
            {
                "company": "Northwind Cloud Systems",
                "role": "Backend Engineer",
                "duration": "2022-2026",
                "highlights": "Built REST APIs in Python and FastAPI; maintained PostgreSQL schemas.",
            }
        ],
        "education": [{"degree": "B.Tech Computer Science", "institution": "State Engineering Institute", "year": "2021"}],
        "extracted_skills": ["Python", "FastAPI", "PostgreSQL", "Git", "Pytest"],
        "application_status": "New",
        "hr_notes": "Review PostgreSQL SQL depth during intro call.",
        "human_reviewed": False,
        "pdf_lines": [
            "Riya Patel",
            "Backend Software Engineer | Austin, TX",
            "Email: riya.patel@example.test | Phone: +1 (555) 010-2000",
            "GitHub: https://github.com/riya-patel-demo",
            "EXPERIENCE",
            "Northwind Cloud Systems - Backend Engineer (2022-2026)",
            "- Built REST APIs in Python and FastAPI serving internal billing workflows.",
            "- Maintained PostgreSQL schemas and automated CI checks using Git pull-request workflows.",
            "- Wrote automated integration test suites with Pytest across API endpoints.",
            "EDUCATION",
            "B.Tech Computer Science, State Engineering Institute (2021)",
            "SKILLS",
            "Python, FastAPI, PostgreSQL, Git, Pytest",
        ],
        "skill_matches": [
            {"skill": "Python", "category": "required", "status": "matched", "evidence_quote": "Built REST APIs in Python and FastAPI"},
            {"skill": "FastAPI", "category": "required", "status": "matched", "evidence_quote": "Built REST APIs in Python and FastAPI"},
            # Deliberately unverified quote on a matched skill so reviewers can see the Unverified Quote badge.
            {"skill": "SQL", "category": "required", "status": "matched", "evidence_quote": "Proficient with relational SQL databases"},
            {"skill": "Git", "category": "required", "status": "matched", "evidence_quote": "Git pull-request workflows"},
            {"skill": "Docker", "category": "preferred", "status": "missing", "evidence_quote": ""},
            {"skill": "Pytest", "category": "preferred", "status": "matched", "evidence_quote": "automated integration test suites with Pytest"},
        ],
        "summary": "Candidate demonstrates 4 years of backend engineering with Python, FastAPI, Git, and Pytest. SQL is inferred from PostgreSQL work and needs manual verification; Docker was not stated.",
        "strengths": [
            {"point": "Production REST API delivery with Python and FastAPI", "evidence_quote": "Built REST APIs in Python and FastAPI"},
            {"point": "Automated test coverage with Pytest", "evidence_quote": "automated integration test suites with Pytest"},
        ],
        "gaps": [{"point": "No containerization or Docker workflow stated in resume", "missing_skill": "Docker"}],
        "interview_questions": [
            {"question": "Can you walk through how you design raw SQL queries and indexes in PostgreSQL?", "focus_area": "SQL", "rationale": "Verify direct SQL depth behind PostgreSQL mention"},
            {"question": "How were your FastAPI services packaged and deployed in production?", "focus_area": "Docker", "rationale": "Explore missing preferred containerization skill"},
        ],
    },
    {
        "job_title": "Data & Analytics Engineer",
        "filename": "david_kim_resume.pdf",
        "full_name": "David Kim",
        "email": "david.kim@example.test",
        "phone": "+1 (555) 010-3100",
        "location": "Seattle, WA",
        "links": ["https://github.com/david-kim-demo"],
        "total_experience_years": 5.0,
        "experience_entries": [
            {
                "company": "Cascade Retail Analytics",
                "role": "Data Engineer",
                "duration": "2021-2026",
                "highlights": "Built Python ETL jobs, warehouse SQL models, and Airflow DAGs.",
            }
        ],
        "education": [{"degree": "B.S. Data Science", "institution": "Pacific Northwest University", "year": "2021"}],
        "extracted_skills": ["Python", "SQL", "ETL", "Data Modeling", "Airflow"],
        "application_status": "Shortlisted",
        "hr_notes": "Confirmed dimensional data modeling examples on intro screen.",
        "human_reviewed": True,
        "pdf_lines": [
            "David Kim",
            "Data & Analytics Engineer | Seattle, WA",
            "Email: david.kim@example.test | Phone: +1 (555) 010-3100",
            "GitHub: https://github.com/david-kim-demo",
            "EXPERIENCE",
            "Cascade Retail Analytics - Data Engineer (2021-2026)",
            "- Engineered daily Python and SQL ETL pipelines processing 40M+ order events.",
            "- Designed dimensional star-schema Data Modeling tables for finance reporting.",
            "- Scheduled and monitored batch workflows with Apache Airflow.",
            "EDUCATION",
            "B.S. Data Science, Pacific Northwest University (2021)",
            "SKILLS",
            "Python, SQL, ETL, Data Modeling, Airflow",
        ],
        "skill_matches": [
            {"skill": "Python", "category": "required", "status": "matched", "evidence_quote": "Engineered daily Python and SQL ETL pipelines"},
            {"skill": "SQL", "category": "required", "status": "matched", "evidence_quote": "Engineered daily Python and SQL ETL pipelines"},
            {"skill": "ETL", "category": "required", "status": "matched", "evidence_quote": "Python and SQL ETL pipelines"},
            {"skill": "Data Modeling", "category": "required", "status": "matched", "evidence_quote": "dimensional star-schema Data Modeling tables"},
            {"skill": "Airflow", "category": "preferred", "status": "matched", "evidence_quote": "batch workflows with Apache Airflow"},
        ],
        "summary": "5 years of data engineering experience covering Python, SQL ETL pipelines, dimensional modeling, and Airflow orchestration.",
        "strengths": [
            {"point": "High-volume ETL pipelines in Python and SQL", "evidence_quote": "Engineered daily Python and SQL ETL pipelines"},
            {"point": "Production orchestration with Airflow", "evidence_quote": "batch workflows with Apache Airflow"},
        ],
        "gaps": [],
        "interview_questions": [
            {"question": "How did you handle late-arriving data and idempotency in your Airflow ETL pipelines?", "focus_area": "ETL & Airflow", "rationale": "Explore production reliability depth"},
            {"question": "Walk through a star-schema change that required zero-downtime backfills.", "focus_area": "Data Modeling", "rationale": "Assess schema evolution judgment"},
        ],
    },
    {
        "job_title": "Frontend Product Engineer",
        "filename": "elena_gomez_resume.pdf",
        "full_name": "Elena Gomez",
        "email": "elena.gomez@example.test",
        "phone": "+1 (555) 010-4200",
        "location": "Denver, CO",
        "links": ["https://github.com/elena-gomez-demo"],
        "total_experience_years": 3.0,
        "experience_entries": [
            {
                "company": "Brightleaf Studio",
                "role": "Frontend Developer",
                "duration": "2023-2026",
                "highlights": "Built responsive dashboards in JavaScript, TypeScript, HTML, and CSS.",
            }
        ],
        "education": [{"degree": "B.A. Interactive Media", "institution": "Colorado Metro College", "year": "2022"}],
        "extracted_skills": ["JavaScript", "TypeScript", "CSS", "HTML", "Accessibility"],
        "application_status": "In Review",
        "hr_notes": "",
        "human_reviewed": False,
        "pdf_lines": [
            "Elena Gomez",
            "Frontend Product Engineer | Denver, CO",
            "Email: elena.gomez@example.test | Phone: +1 (555) 010-4200",
            "GitHub: https://github.com/elena-gomez-demo",
            "EXPERIENCE",
            "Brightleaf Studio - Frontend Developer (2023-2026)",
            "- Delivered accessible customer portals with semantic HTML, CSS, and TypeScript.",
            "- Maintained shared JavaScript UI components and WCAG keyboard Accessibility audits.",
            "EDUCATION",
            "B.A. Interactive Media, Colorado Metro College (2022)",
            "SKILLS",
            "JavaScript, TypeScript, CSS, HTML, Accessibility",
        ],
        "skill_matches": [
            {"skill": "JavaScript", "category": "required", "status": "matched", "evidence_quote": "shared JavaScript UI components"},
            {"skill": "TypeScript", "category": "required", "status": "matched", "evidence_quote": "semantic HTML, CSS, and TypeScript"},
            {"skill": "CSS", "category": "required", "status": "matched", "evidence_quote": "semantic HTML, CSS, and TypeScript"},
            {"skill": "HTML", "category": "required", "status": "matched", "evidence_quote": "semantic HTML, CSS, and TypeScript"},
            {"skill": "Accessibility", "category": "preferred", "status": "matched", "evidence_quote": "WCAG keyboard Accessibility audits"},
            {"skill": "Testing", "category": "preferred", "status": "missing", "evidence_quote": ""},
        ],
        "summary": "3 years building frontend interfaces using JavaScript, TypeScript, HTML, CSS, and WCAG accessibility practices. Automated frontend testing is not evidenced.",
        "strengths": [
            {"point": "Strong semantic HTML/CSS/TypeScript foundation", "evidence_quote": "semantic HTML, CSS, and TypeScript"},
            {"point": "Hands-on accessibility auditing", "evidence_quote": "WCAG keyboard Accessibility audits"},
        ],
        "gaps": [{"point": "Automated UI testing frameworks not listed", "missing_skill": "Testing"}],
        "interview_questions": [
            {"question": "What automated testing strategy would you put around complex form flows?", "focus_area": "Testing", "rationale": "Explore missing preferred Testing skill"},
            {"question": "Which WCAG keyboard navigation bugs were hardest to fix in your portals?", "focus_area": "Accessibility", "rationale": "Verify hands-on accessibility depth"},
        ],
    },
    {
        "job_title": "Backend Python Engineer",
        "filename": "marcus_reed_resume.pdf",
        "full_name": "Marcus Reed",
        "email": "marcus.reed@example.test",
        "phone": "+1 (555) 010-5300",
        "location": "Chicago, IL",
        "links": [],
        "total_experience_years": 2.0,
        "experience_entries": [
            {
                "company": "Lakeshore Logistics",
                "role": "Junior Software Developer",
                "duration": "2024-2026",
                "highlights": "Developed Python scripts, SQL reporting queries, and Docker containers.",
            }
        ],
        "education": [{"degree": "B.S. Information Systems", "institution": "Midwest State University", "year": "2024"}],
        "extracted_skills": ["Python", "SQL", "Docker", "Git"],
        "application_status": "Interview",
        "hr_notes": "2 yrs experience vs 3+ requested; strong SQL + Docker fundamentals.",
        "human_reviewed": False,
        "pdf_lines": [
            "Marcus Reed",
            "Software Developer | Chicago, IL",
            "Email: marcus.reed@example.test | Phone: +1 (555) 010-5300",
            "EXPERIENCE",
            "Lakeshore Logistics - Junior Software Developer (2024-2026)",
            "- Wrote Python automation tools and SQL warehouse reporting queries.",
            "- Containerized internal batch workers with Docker and collaborated via Git.",
            "EDUCATION",
            "B.S. Information Systems, Midwest State University (2024)",
            "SKILLS",
            "Python, SQL, Docker, Git",
        ],
        "skill_matches": [
            {"skill": "Python", "category": "required", "status": "matched", "evidence_quote": "Wrote Python automation tools"},
            {"skill": "FastAPI", "category": "required", "status": "missing", "evidence_quote": ""},
            {"skill": "SQL", "category": "required", "status": "matched", "evidence_quote": "SQL warehouse reporting queries"},
            {"skill": "Git", "category": "required", "status": "matched", "evidence_quote": "collaborated via Git"},
            {"skill": "Docker", "category": "preferred", "status": "matched", "evidence_quote": "Containerized internal batch workers with Docker"},
            {"skill": "Pytest", "category": "preferred", "status": "missing", "evidence_quote": ""},
        ],
        "summary": "2 years of backend scripting and SQL experience with Docker and Git; FastAPI and Pytest are not mentioned in the resume.",
        "strengths": [
            {"point": "Hands-on SQL and containerization with Docker", "evidence_quote": "Containerized internal batch workers with Docker"},
        ],
        "gaps": [
            {"point": "No FastAPI experience stated", "missing_skill": "FastAPI"},
            {"point": "No Pytest experience stated", "missing_skill": "Pytest"},
        ],
        "interview_questions": [
            {"question": "What Python web frameworks or HTTP APIs have you built outside batch jobs?", "focus_area": "FastAPI", "rationale": "Assess API transferability since FastAPI is missing"},
            {"question": "How do you currently test your Python automation scripts before merging?", "focus_area": "Pytest", "rationale": "Check testing habits"},
        ],
    },
    {
        # Intentional likely duplicate of Candidate #1 (Riya Patel) with a slightly updated filename/phone format.
        "job_title": "Backend Python Engineer",
        "filename": "riya_patel_updated_resume.pdf",
        "full_name": "Riya Patel",
        "email": "riya.patel@example.test",
        "phone": "555-010-2000",
        "location": "Austin, TX",
        "links": ["https://github.com/riya-patel-demo"],
        "total_experience_years": 4.0,
        "experience_entries": [
            {
                "company": "Northwind Cloud Systems",
                "role": "Backend Engineer",
                "duration": "2022-2026",
                "highlights": "Built REST APIs in Python and FastAPI; maintained PostgreSQL schemas.",
            }
        ],
        "education": [{"degree": "B.Tech Computer Science", "institution": "State Engineering Institute", "year": "2021"}],
        "extracted_skills": ["Python", "FastAPI", "PostgreSQL", "Git", "Pytest"],
        "application_status": "New",
        "hr_notes": "",
        "human_reviewed": False,
        "pdf_lines": [
            "Riya Patel",
            "Backend Software Engineer | Austin, TX",
            "Email: riya.patel@example.test | Phone: 555-010-2000",
            "GitHub: https://github.com/riya-patel-demo",
            "EXPERIENCE",
            "Northwind Cloud Systems - Backend Engineer (2022-2026)",
            "- Built REST APIs in Python and FastAPI serving internal billing workflows.",
            "- Maintained PostgreSQL schemas and automated CI checks using Git pull-request workflows.",
            "- Wrote automated integration test suites with Pytest across API endpoints.",
            "EDUCATION",
            "B.Tech Computer Science, State Engineering Institute (2021)",
            "SKILLS",
            "Python, FastAPI, PostgreSQL, Git, Pytest",
        ],
        "skill_matches": [
            {"skill": "Python", "category": "required", "status": "matched", "evidence_quote": "Built REST APIs in Python and FastAPI"},
            {"skill": "FastAPI", "category": "required", "status": "matched", "evidence_quote": "Built REST APIs in Python and FastAPI"},
            {"skill": "SQL", "category": "required", "status": "missing", "evidence_quote": ""},
            {"skill": "Git", "category": "required", "status": "matched", "evidence_quote": "Git pull-request workflows"},
            {"skill": "Docker", "category": "preferred", "status": "missing", "evidence_quote": ""},
            {"skill": "Pytest", "category": "preferred", "status": "matched", "evidence_quote": "automated integration test suites with Pytest"},
        ],
        "summary": "Updated copy of Riya Patel's resume showing 4 years of Python, FastAPI, Git, and Pytest experience.",
        "strengths": [
            {"point": "Production REST API delivery with Python and FastAPI", "evidence_quote": "Built REST APIs in Python and FastAPI"},
        ],
        "gaps": [{"point": "Docker not stated", "missing_skill": "Docker"}],
        "interview_questions": [
            {"question": "How have you written SQL migrations alongside FastAPI?", "focus_area": "SQL", "rationale": "Clarify SQL proficiency"},
        ],
    },
]


def seed_demo(
    db: Session | None = None,
    settings: Settings | None = None,
    sample_dir: Path | None = None,
) -> dict[str, int]:
    """Create demo HR user, 3 synthetic jobs, and 5 synthetic PDF candidates idempotently."""
    cfg = settings or get_settings()
    if cfg.is_production:
        raise RuntimeError("Refusing to run demo seed script when APP_ENV=production.")

    own_session = db is None
    if own_session:
        init_db()
        db = SessionLocal()

    assert db is not None
    export_dir = sample_dir or (ROOT_DIR / "sample_resumes")
    export_dir.mkdir(parents=True, exist_ok=True)

    counts = {"users_created": 0, "jobs_created": 0, "candidates_created": 0}

    try:
        demo_email = os.getenv("DEMO_HR_EMAIL", "hr@candidatehub.local").strip().lower()
        demo_password = os.getenv("DEMO_HR_PASSWORD", "CandidateHub!2026").strip()

        user = db.scalar(select(User).where(User.email == demo_email))
        if user is None:
            # Never add a default-password demo login if real HR accounts already exist.
            existing_user = db.scalar(select(User).order_by(User.id.asc()))
            if existing_user is not None:
                user = existing_user
            else:
                user = User(
                    email=demo_email,
                    full_name="Alex Morgan",
                    password_hash=hash_password(demo_password),
                )
                db.add(user)
                db.flush()
                counts["users_created"] += 1

        jobs_by_title: dict[str, Job] = {}
        for jspec in DEMO_JOBS:
            # shortcut: looks up demo jobs by title only; assumes real jobs do not share these exact titles.
            existing_job = db.scalar(select(Job).where(Job.title == jspec["title"]))
            if existing_job is None:
                existing_job = Job(
                    title=jspec["title"],
                    department=jspec["department"],
                    location=jspec["location"],
                    employment_type=jspec["employment_type"],
                    min_experience_years=jspec["min_experience_years"],
                    description=jspec["description"],
                    required_skills_json=list(jspec["required_skills"]),
                    preferred_skills_json=list(jspec["preferred_skills"]),
                    required_weight=jspec["required_weight"],
                    preferred_weight=jspec["preferred_weight"],
                    status="open",
                    created_by=user.id,
                )
                db.add(existing_job)
                db.flush()
                db.add(
                    AuditLog(
                        user_id=user.id,
                        entity_type="job",
                        entity_id=existing_job.id,
                        action="created",
                        details=f"Seeded demo job '{existing_job.title}'",
                    )
                )
                counts["jobs_created"] += 1
            jobs_by_title[existing_job.title] = existing_job

        for cspec in DEMO_CANDIDATES:
            job = jobs_by_title[cspec["job_title"]]
            pdf_bytes = _render_resume_pdf(cspec["pdf_lines"])
            (export_dir / cspec["filename"]).write_bytes(pdf_bytes)

            raw_text = extract_text_from_pdf(pdf_bytes)
            text_sha = compute_text_sha256(raw_text)
            file_sha = compute_file_sha256(pdf_bytes)
            existing_cand = db.scalar(
                select(Candidate).where(
                    Candidate.job_id == job.id,
                    (Candidate.file_sha256 == file_sha) | (Candidate.text_sha256 == text_sha),
                )
            )
            if existing_cand is not None:
                continue

            stored_filename = save_pdf(pdf_bytes, cfg)

            duplicate_warnings = detect_likely_duplicates(
                db=db,
                job_id=job.id,
                file_sha256=file_sha,
                text_sha256=text_sha,
                email=cspec["email"],
                phone=cspec["phone"],
                full_name=cspec["full_name"],
            )

            cand = Candidate(
                job_id=job.id,
                full_name=cspec["full_name"],
                email=cspec["email"],
                phone=cspec["phone"],
                location=cspec["location"],
                links_json=list(cspec["links"]),
                total_experience_years=cspec["total_experience_years"],
                experience_entries_json=list(cspec["experience_entries"]),
                education_json=list(cspec["education"]),
                extracted_skills_json=list(cspec["extracted_skills"]),
                raw_resume_text=raw_text,
                original_filename=cspec["filename"],
                stored_pdf_path=stored_filename,
                file_sha256=file_sha,
                text_sha256=text_sha,
                application_status=cspec["application_status"],
                hr_notes=cspec["hr_notes"],
                human_corrected=False,
                duplicate_warnings_json=duplicate_warnings,
                uploaded_by=user.id,
            )
            db.add(cand)
            db.flush()

            add_reciprocal_warnings(db, cand, job, duplicate_warnings)

            reconciled = reconcile_skill_matches(
                llm_matches=cspec["skill_matches"],
                required_skills=list(job.required_skills_json),
                preferred_skills=list(job.preferred_skills_json),
                raw_resume_text=raw_text,
            )
            cov_pct, breakdown = calculate_skill_coverage(
                reconciled,
                required_weight=job.required_weight,
                preferred_weight=job.preferred_weight,
            )
            exp_fit = assess_experience_fit(cand.total_experience_years, job.min_experience_years)

            ev = Evaluation(
                candidate_id=cand.id,
                job_id=job.id,
                skill_matches_json=reconciled,
                skill_coverage_pct=cov_pct,
                coverage_breakdown_json=breakdown,
                experience_fit=exp_fit,
                summary=cspec["summary"],
                strengths_json=verified_strengths(cspec["strengths"], raw_text),
                gaps_json=list(cspec["gaps"]),
                interview_questions_json=list(cspec["interview_questions"]),
                evaluation_source="seeded_demo",
                model_name="synthetic-seed",
                human_reviewed=cspec["human_reviewed"],
            )
            db.add(ev)
            db.add(
                AuditLog(
                    user_id=user.id,
                    entity_type="candidate",
                    entity_id=cand.id,
                    action="created",
                    details=f"Seeded synthetic resume '{cspec['filename']}' for '{job.title}'",
                )
            )
            counts["candidates_created"] += 1

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        if own_session:
            db.close()

    return counts


if __name__ == "__main__":
    try:
        summary = seed_demo()
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    demo_email = os.getenv("DEMO_HR_EMAIL", "hr@candidatehub.local").strip().lower()
    print(
        f"Seed complete: {summary['users_created']} user(s), "
        f"{summary['jobs_created']} job(s), {summary['candidates_created']} candidate(s) added."
    )
    with SessionLocal() as check_db:
        has_demo_user = check_db.scalar(select(User.id).where(User.email == demo_email)) is not None
    if summary["users_created"] or has_demo_user:
        print(f"Demo HR login email: {demo_email} (password from DEMO_HR_PASSWORD in .env/.env.example)")
    print("Sample PDF copies also saved under sample_resumes/ for manual upload testing.")
