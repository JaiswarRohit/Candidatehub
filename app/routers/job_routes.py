"""Job opening CRUD endpoints with weight validation and audit logging."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import AuditLog, Candidate, JOB_STATUSES, Job, User
from app.schemas import (
    JobCreate,
    JobResponse,
    JobStatusUpdate,
    JobUpdate,
    validate_skill_disjointness,
)
from app.services.matching import refresh_job_candidate_evaluations

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def job_to_response(job: Job, candidate_count: int = 0) -> JobResponse:
    """Map a Job ORM object to the public JobResponse schema."""
    return JobResponse(
        id=job.id,
        title=job.title,
        department=job.department,
        location=job.location,
        employment_type=job.employment_type,
        min_experience_years=job.min_experience_years,
        description=job.description,
        required_skills=list(job.required_skills_json),
        preferred_skills=list(job.preferred_skills_json),
        required_weight=job.required_weight,
        preferred_weight=job.preferred_weight,
        status=job.status,
        created_by=job.created_by,
        candidate_count=candidate_count,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _get_job_or_404(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job opening not found.")
    return job


def _record_job_audit(db: Session, user_id: int, job_id: int, action: str, details: str) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            entity_type="job",
            entity_id=job_id,
            action=action,
            details=details,
        )
    )


@router.get("", response_model=list[JobResponse])
def list_jobs(
    status_filter: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    """List job openings ordered newest first, with optional status and text search."""
    stmt = select(Job).order_by(Job.created_at.desc(), Job.id.desc())
    if status_filter:
        normalized_status = status_filter.strip().lower()
        if normalized_status not in JOB_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid job status '{status_filter}'. Use 'open' or 'closed'.",
            )
        stmt = stmt.where(Job.status == normalized_status)

    jobs = list(db.scalars(stmt).all())
    if q and q.strip():
        needle = q.strip().lower()
        jobs = [
            j
            for j in jobs
            if needle in j.title.lower()
            or needle in j.department.lower()
            or needle in j.location.lower()
            or any(needle in s.lower() for s in j.required_skills_json)
            or any(needle in s.lower() for s in j.preferred_skills_json)
        ]

    if not jobs:
        return []

    counts_rows = db.execute(
        select(Candidate.job_id, func.count(Candidate.id))
        .where(Candidate.job_id.in_([j.id for j in jobs]))
        .group_by(Candidate.job_id)
    ).all()
    counts_by_job = {job_id: count for job_id, count in counts_rows}

    return [job_to_response(j, counts_by_job.get(j.id, 0)) for j in jobs]


@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
def create_job(
    payload: JobCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new job opening with required/preferred skills and match weights."""
    job = Job(
        title=payload.title,
        department=payload.department,
        location=payload.location,
        employment_type=payload.employment_type,
        min_experience_years=payload.min_experience_years,
        description=payload.description,
        required_skills_json=list(payload.required_skills),
        preferred_skills_json=list(payload.preferred_skills),
        required_weight=payload.required_weight,
        preferred_weight=payload.preferred_weight,
        status="open",
        created_by=current_user.id,
    )
    db.add(job)
    db.flush()
    _record_job_audit(db, current_user.id, job.id, "created", f"Created job '{job.title}'")
    db.commit()
    db.refresh(job)
    return job_to_response(job, candidate_count=0)


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    """Fetch a single job opening by ID."""
    job = _get_job_or_404(db, job_id)
    count = db.scalar(select(func.count(Candidate.id)).where(Candidate.job_id == job.id)) or 0
    return job_to_response(job, candidate_count=count)


@router.put("/{job_id}", response_model=JobResponse)
def update_job(
    job_id: int,
    payload: JobUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a job opening and validate merged weights and disjoint skill lists."""
    job = _get_job_or_404(db, job_id)

    new_required = (
        list(payload.required_skills)
        if payload.required_skills is not None
        else list(job.required_skills_json)
    )
    new_preferred = (
        list(payload.preferred_skills)
        if payload.preferred_skills is not None
        else list(job.preferred_skills_json)
    )
    new_req_weight = (
        payload.required_weight if payload.required_weight is not None else job.required_weight
    )
    new_pref_weight = (
        payload.preferred_weight if payload.preferred_weight is not None else job.preferred_weight
    )

    if new_req_weight + new_pref_weight != 100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="required_weight and preferred_weight must sum to 100.",
        )

    try:
        validate_skill_disjointness(new_required, new_preferred)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))

    changed_fields: list[str] = []
    field_updates = {
        "title": payload.title,
        "department": payload.department,
        "location": payload.location,
        "employment_type": payload.employment_type,
        "min_experience_years": payload.min_experience_years,
        "description": payload.description,
    }
    for field_name, new_val in field_updates.items():
        if new_val is not None and getattr(job, field_name) != new_val:
            setattr(job, field_name, new_val)
            changed_fields.append(field_name)

    if list(job.required_skills_json) != new_required:
        job.required_skills_json = new_required
        changed_fields.append("required_skills")
    if list(job.preferred_skills_json) != new_preferred:
        job.preferred_skills_json = new_preferred
        changed_fields.append("preferred_skills")
    if job.required_weight != new_req_weight:
        job.required_weight = new_req_weight
        changed_fields.append("required_weight")
    if job.preferred_weight != new_pref_weight:
        job.preferred_weight = new_pref_weight
        changed_fields.append("preferred_weight")

    if any(
        f in changed_fields
        for f in (
            "min_experience_years",
            "required_skills",
            "preferred_skills",
            "required_weight",
            "preferred_weight",
        )
    ):
        refresh_job_candidate_evaluations(db, job)

    summary = ", ".join(changed_fields) if changed_fields else "no field changes"
    _record_job_audit(
        db, current_user.id, job.id, "updated_fields", f"Updated job '{job.title}' ({summary})"
    )
    db.commit()
    db.refresh(job)

    count = db.scalar(select(func.count(Candidate.id)).where(Candidate.job_id == job.id)) or 0
    return job_to_response(job, candidate_count=count)


@router.patch("/{job_id}/status", response_model=JobResponse)
def update_job_status(
    job_id: int,
    payload: JobStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Toggle a job opening between 'open' and 'closed'."""
    job = _get_job_or_404(db, job_id)
    previous = job.status
    job.status = payload.status
    _record_job_audit(
        db,
        current_user.id,
        job.id,
        "changed_status",
        f"Job status changed from '{previous}' to '{payload.status}'",
    )
    db.commit()
    db.refresh(job)

    count = db.scalar(select(func.count(Candidate.id)).where(Candidate.job_id == job.id)) or 0
    return job_to_response(job, candidate_count=count)
