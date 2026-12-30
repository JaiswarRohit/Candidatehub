"""Candidate resume upload, search/filter, human review/correction, override, and PDF streaming APIs."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.auth import get_current_user
from app.config import get_settings
from app.database import get_db
from app.models import APPLICATION_STATUSES, AuditLog, Candidate, Evaluation, Job, User
from app.routers.job_routes import job_to_response
from app.schemas import (
    AuditLogResponse,
    CandidateDetailResponse,
    CandidateSummaryResponse,
    CandidateUpdateRequest,
    DashboardStatsResponse,
    EvaluationResponse,
    EvaluationUpdateRequest,
    MAX_SKILL_LENGTH,
    MAX_SKILLS_PER_LIST,
    clean_links,
)
from app.services.llm import LLMServiceError, analyze_resume
from app.services.matching import (
    add_reciprocal_warnings,
    assess_experience_fit,
    calculate_skill_coverage,
    detect_likely_duplicates,
    find_ai_instructions,
    normalize_whitespace,
    reconcile_skill_matches,
    remove_warnings_pointing_to,
    verified_strengths,
    verify_evidence_quote,
)
from app.services.pdf_parser import (
    PDFValidationError,
    compute_file_sha256,
    compute_text_sha256,
    extract_text_from_pdf,
    validate_pdf_upload,
)
from app.services.storage import StorageError, delete_pdf, read_pdf, save_pdf

router = APIRouter(prefix="/api/candidates", tags=["candidates"])


def _sanitize_extracted_skills(raw_skills: list[str]) -> list[str]:
    """Clean LLM-extracted skill tags safely without failing on long noisy tokens."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in raw_skills:
        item = " ".join(str(raw).split())
        if not item:
            continue
        if len(item) > MAX_SKILL_LENGTH:
            item = item[:MAX_SKILL_LENGTH].rstrip()
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
        if len(cleaned) >= MAX_SKILLS_PER_LIST:
            break
    return cleaned


def _candidate_to_summary(candidate: Candidate) -> CandidateSummaryResponse:
    ev = candidate.evaluation
    breakdown = ev.coverage_breakdown_json if ev else {}
    return CandidateSummaryResponse(
        id=candidate.id,
        job_id=candidate.job_id,
        job_title=candidate.job.title if candidate.job else f"Job #{candidate.job_id}",
        full_name=candidate.full_name,
        email=candidate.email,
        phone=candidate.phone,
        location=candidate.location,
        total_experience_years=candidate.total_experience_years,
        extracted_skills=list(candidate.extracted_skills_json),
        original_filename=candidate.original_filename,
        application_status=candidate.application_status,
        human_corrected=candidate.human_corrected,
        duplicate_count=len(candidate.duplicate_warnings_json),
        skill_coverage_pct=ev.skill_coverage_pct if ev else 0.0,
        required_matched=int(breakdown.get("required_matched", 0)),
        required_total=int(breakdown.get("required_total", 0)),
        human_reviewed=ev.human_reviewed if ev else False,
        created_at=candidate.created_at,
        updated_at=candidate.updated_at,
    )


def _evaluation_to_response(ev: Evaluation) -> EvaluationResponse:
    return EvaluationResponse(
        id=ev.id,
        candidate_id=ev.candidate_id,
        job_id=ev.job_id,
        skill_matches=list(ev.skill_matches_json),
        skill_coverage_pct=ev.skill_coverage_pct,
        coverage_breakdown=dict(ev.coverage_breakdown_json),
        experience_fit=ev.experience_fit,
        summary=ev.summary,
        strengths=list(ev.strengths_json),
        gaps=list(ev.gaps_json),
        interview_questions=list(ev.interview_questions_json),
        evaluation_source=ev.evaluation_source,
        model_name=ev.model_name,
        human_reviewed=ev.human_reviewed,
        created_at=ev.created_at,
        updated_at=ev.updated_at,
    )


def _build_candidate_detail(db: Session, candidate: Candidate) -> CandidateDetailResponse:
    job_count = db.scalar(select(func.count(Candidate.id)).where(Candidate.job_id == candidate.job_id)) or 0
    audit_rows = db.execute(
        select(AuditLog, User.full_name)
        .join(User, AuditLog.user_id == User.id)
        .where(
            AuditLog.entity_type == "candidate",
            AuditLog.entity_id == candidate.id,
            # SQLite may reuse a deleted candidate's id; never show the old person's history.
            AuditLog.created_at >= candidate.created_at,
        )
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    ).all()

    return CandidateDetailResponse(
        id=candidate.id,
        job_id=candidate.job_id,
        job=job_to_response(candidate.job, candidate_count=job_count),
        full_name=candidate.full_name,
        email=candidate.email,
        phone=candidate.phone,
        location=candidate.location,
        links=list(candidate.links_json),
        total_experience_years=candidate.total_experience_years,
        experience_entries=list(candidate.experience_entries_json),
        education=list(candidate.education_json),
        extracted_skills=list(candidate.extracted_skills_json),
        raw_resume_text=candidate.raw_resume_text,
        original_filename=candidate.original_filename,
        application_status=candidate.application_status,
        hr_notes=candidate.hr_notes,
        human_corrected=candidate.human_corrected,
        duplicate_warnings=list(candidate.duplicate_warnings_json),
        suspicious_instructions=find_ai_instructions(candidate.raw_resume_text),
        evaluation=_evaluation_to_response(candidate.evaluation) if candidate.evaluation else None,
        audit_logs=[
            AuditLogResponse(
                id=log.id,
                user_id=log.user_id,
                user_name=user_name,
                entity_type=log.entity_type,
                entity_id=log.entity_id,
                action=log.action,
                details=log.details,
                created_at=log.created_at,
            )
            for log, user_name in audit_rows
        ],
        created_at=candidate.created_at,
        updated_at=candidate.updated_at,
    )


def _get_candidate_or_404(db: Session, candidate_id: int) -> Candidate:
    candidate = db.scalar(
        select(Candidate)
        .options(joinedload(Candidate.job), joinedload(Candidate.evaluation))
        .where(Candidate.id == candidate_id)
    )
    if candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate not found.")
    return candidate


def _record_candidate_audit(
    db: Session, user_id: int, candidate_id: int, action: str, details: str
) -> None:
    db.add(
        AuditLog(
            user_id=user_id,
            entity_type="candidate",
            entity_id=candidate_id,
            action=action,
            details=details,
        )
    )


@router.get("/stats", response_model=DashboardStatsResponse)
def get_dashboard_stats(
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    """Return aggregate HR dashboard counters (the recent list comes from GET /api/candidates)."""
    open_jobs = db.scalar(select(func.count(Job.id)).where(Job.status == "open")) or 0
    closed_jobs = db.scalar(select(func.count(Job.id)).where(Job.status == "closed")) or 0

    # Counts run in SQL so the dashboard never loads every resume's full text.
    status_counts = {st: 0 for st in APPLICATION_STATUSES}
    for app_status, count in db.execute(
        select(Candidate.application_status, func.count(Candidate.id)).group_by(Candidate.application_status)
    ).all():
        status_counts[app_status] = count
    dup_count = db.scalar(
        select(func.count(Candidate.id)).where(func.json_array_length(Candidate.duplicate_warnings_json) > 0)
    ) or 0
    reviewed_count = db.scalar(select(func.count(Evaluation.id)).where(Evaluation.human_reviewed.is_(True))) or 0

    return DashboardStatsResponse(
        open_jobs_count=open_jobs,
        closed_jobs_count=closed_jobs,
        total_candidates=sum(status_counts.values()),
        status_counts=status_counts,
        candidates_with_duplicates=dup_count,
        human_reviewed_count=reviewed_count,
    )


@router.post("/upload", response_model=CandidateDetailResponse, status_code=status.HTTP_201_CREATED)
def upload_resume(
    job_id: int = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a PDF resume, validate guardrails, extract via Gemini, verify evidence, and save."""
    settings = get_settings()
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job opening not found.")
    if job.status != "open":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot upload resumes to a closed job opening.",
        )

    # Read bounded bytes (+1) so oversized files trigger 413 without buffering gigabytes into memory.
    content = file.file.read(settings.max_upload_bytes + 1)
    try:
        safe_filename = validate_pdf_upload(file.filename, content, settings.max_upload_bytes)
        raw_text = extract_text_from_pdf(content)
    except PDFValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    file_sha = compute_file_sha256(content)
    text_sha = compute_text_sha256(raw_text)
    try:
        stored_filename = save_pdf(content, settings)
    except StorageError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))

    try:
        parsed, provider, model_name = analyze_resume(
            resume_text=raw_text,
            job_title=job.title,
            min_experience_years=job.min_experience_years,
            required_skills=list(job.required_skills_json),
            preferred_skills=list(job.preferred_skills_json),
            job_description=job.description,
            settings=settings,
        )
    except LLMServiceError as exc:
        delete_pdf(stored_filename, settings)
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except Exception:
        delete_pdf(stored_filename, settings)
        raise

    reconciled_matches = reconcile_skill_matches(
        llm_matches=[item.model_dump() for item in parsed.skill_matches],
        required_skills=list(job.required_skills_json),
        preferred_skills=list(job.preferred_skills_json),
        raw_resume_text=raw_text,
    )
    coverage_pct, breakdown = calculate_skill_coverage(
        reconciled_matches,
        required_weight=job.required_weight,
        preferred_weight=job.preferred_weight,
    )
    experience_fit = assess_experience_fit(parsed.total_experience_years, job.min_experience_years)

    duplicate_warnings = detect_likely_duplicates(
        db=db,
        job_id=job.id,
        file_sha256=file_sha,
        text_sha256=text_sha,
        email=parsed.email,
        phone=parsed.phone,
        full_name=parsed.full_name,
    )

    candidate = Candidate(
        job_id=job.id,
        full_name=parsed.full_name.strip() if parsed.full_name else None,
        email=parsed.email.strip().lower() if parsed.email else None,
        phone=parsed.phone.strip() if parsed.phone else None,
        location=parsed.location.strip() if parsed.location else None,
        links_json=clean_links(parsed.links),
        total_experience_years=parsed.total_experience_years,
        experience_entries_json=[entry.model_dump() for entry in parsed.experience_entries],
        education_json=[edu.model_dump() for edu in parsed.education],
        extracted_skills_json=_sanitize_extracted_skills(parsed.extracted_skills),
        raw_resume_text=raw_text,
        original_filename=safe_filename,
        stored_pdf_path=stored_filename,
        file_sha256=file_sha,
        text_sha256=text_sha,
        application_status="New",
        duplicate_warnings_json=duplicate_warnings,
        uploaded_by=current_user.id,
    )

    try:
        db.add(candidate)
        db.flush()

        add_reciprocal_warnings(db, candidate, job, duplicate_warnings)

        evaluation = Evaluation(
            candidate_id=candidate.id,
            job_id=job.id,
            skill_matches_json=reconciled_matches,
            skill_coverage_pct=coverage_pct,
            coverage_breakdown_json=breakdown,
            experience_fit=experience_fit,
            summary=parsed.summary.strip(),
            strengths_json=verified_strengths([p.model_dump() for p in parsed.strengths], raw_text),
            gaps_json=[g.model_dump() for g in parsed.gaps],
            interview_questions_json=[q.model_dump() for q in parsed.interview_questions],
            evaluation_source=provider,
            model_name=model_name,
            human_reviewed=False,
        )
        db.add(evaluation)
        _record_candidate_audit(
            db,
            current_user.id,
            candidate.id,
            "created",
            f"Uploaded '{safe_filename}' for job '{job.title}' via {provider}",
        )
        db.commit()
    except Exception:
        db.rollback()
        delete_pdf(stored_filename, settings)
        raise

    loaded = _get_candidate_or_404(db, candidate.id)
    return _build_candidate_detail(db, loaded)


@router.get("", response_model=list[CandidateSummaryResponse])
def list_candidates(
    job_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    skill: str | None = Query(default=None),
    q: str | None = Query(default=None),
    duplicates_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    """Search and filter candidates chronologically (never ranked as automated hiring decisions)."""
    stmt = (
        select(Candidate)
        .options(joinedload(Candidate.job), joinedload(Candidate.evaluation))
        .order_by(Candidate.created_at.desc(), Candidate.id.desc())
    )

    if job_id is not None:
        stmt = stmt.where(Candidate.job_id == job_id)

    if status_filter:
        cleaned_status = status_filter.strip()
        if cleaned_status not in APPLICATION_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid application status '{status_filter}'.",
            )
        stmt = stmt.where(Candidate.application_status == cleaned_status)

    # shortcut: skill/q/duplicate filters run in Python over all rows of the job/status;
    # move them to SQL (LIKE / json_each) if one job passes ~2k candidates.
    candidates = list(db.scalars(stmt).all())

    if duplicates_only:
        candidates = [c for c in candidates if c.duplicate_warnings_json]

    if skill and skill.strip():
        skill_needle = skill.strip().lower()
        filtered: list[Candidate] = []
        for cand in candidates:
            in_extracted = any(skill_needle in s.lower() for s in cand.extracted_skills_json)
            in_matched = bool(
                cand.evaluation
                and any(
                    skill_needle in item.get("skill", "").lower()
                    and item.get("status") in {"matched", "overridden_matched"}
                    for item in cand.evaluation.skill_matches_json
                )
            )
            if in_extracted or in_matched:
                filtered.append(cand)
        candidates = filtered

    if q and q.strip():
        needle = q.strip().lower()
        candidates = [
            c
            for c in candidates
            if needle in (c.full_name or "").lower()
            or needle in (c.email or "").lower()
            or needle in (c.location or "").lower()
            or needle in c.original_filename.lower()
            or needle in c.raw_resume_text.lower()
            or needle in c.hr_notes.lower()
            or any(needle in s.lower() for s in c.extracted_skills_json)
        ]

    return [_candidate_to_summary(c) for c in candidates]


@router.get("/{candidate_id}", response_model=CandidateDetailResponse)
def get_candidate(
    candidate_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    """Fetch complete candidate profile, evaluation, raw text, and audit history."""
    candidate = _get_candidate_or_404(db, candidate_id)
    return _build_candidate_detail(db, candidate)


@router.patch("/{candidate_id}", response_model=CandidateDetailResponse)
def update_candidate(
    candidate_id: int,
    payload: CandidateUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Allow HR users to correct extracted candidate fields, update status, and save notes."""
    candidate = _get_candidate_or_404(db, candidate_id)
    changed_extracted: list[str] = []
    other_changes: list[str] = []

    if payload.full_name is not None:
        cleaned_name = " ".join(payload.full_name.split()) or None
        if candidate.full_name != cleaned_name:
            candidate.full_name = cleaned_name
            changed_extracted.append("full_name")

    if payload.email is not None:
        cleaned_email = payload.email.strip().lower() or None
        if candidate.email != cleaned_email:
            candidate.email = cleaned_email
            changed_extracted.append("email")

    if payload.phone is not None:
        cleaned_phone = payload.phone.strip() or None
        if candidate.phone != cleaned_phone:
            candidate.phone = cleaned_phone
            changed_extracted.append("phone")

    if payload.location is not None:
        cleaned_loc = " ".join(payload.location.split()) or None
        if candidate.location != cleaned_loc:
            candidate.location = cleaned_loc
            changed_extracted.append("location")

    if payload.links is not None and list(candidate.links_json) != payload.links:
        candidate.links_json = list(payload.links)
        changed_extracted.append("links")

    if payload.clear_total_experience:
        if candidate.total_experience_years is not None:
            candidate.total_experience_years = None
            changed_extracted.append("total_experience_years")
    elif payload.total_experience_years is not None:
        if candidate.total_experience_years != payload.total_experience_years:
            candidate.total_experience_years = payload.total_experience_years
            changed_extracted.append("total_experience_years")

    if payload.extracted_skills is not None and list(candidate.extracted_skills_json) != payload.extracted_skills:
        candidate.extracted_skills_json = list(payload.extracted_skills)
        changed_extracted.append("extracted_skills")

    if payload.experience_entries is not None and list(candidate.experience_entries_json) != payload.experience_entries:
        candidate.experience_entries_json = list(payload.experience_entries)
        changed_extracted.append("experience_entries")

    if payload.education is not None and list(candidate.education_json) != payload.education:
        candidate.education_json = list(payload.education)
        changed_extracted.append("education")

    if changed_extracted:
        candidate.human_corrected = True
        if "total_experience_years" in changed_extracted and candidate.evaluation is not None:
            candidate.evaluation.experience_fit = assess_experience_fit(
                candidate.total_experience_years, candidate.job.min_experience_years
            )

    # Duplicate warnings live on both candidates, so every change here updates the other side too.
    if payload.dismiss_duplicate_warnings:
        candidate.duplicate_warnings_json = []
        remove_warnings_pointing_to(db, candidate.id)
        other_changes.append("dismissed_duplicate_warnings")
    elif any(f in changed_extracted for f in ("full_name", "email", "phone")):
        remove_warnings_pointing_to(db, candidate.id)
        candidate.duplicate_warnings_json = detect_likely_duplicates(
            db=db,
            job_id=candidate.job_id,
            file_sha256=candidate.file_sha256,
            text_sha256=candidate.text_sha256,
            email=candidate.email,
            phone=candidate.phone,
            full_name=candidate.full_name,
            exclude_candidate_id=candidate.id,
        )
        add_reciprocal_warnings(db, candidate, candidate.job, list(candidate.duplicate_warnings_json))

    if payload.application_status is not None and candidate.application_status != payload.application_status:
        prev_status = candidate.application_status
        candidate.application_status = payload.application_status
        _record_candidate_audit(
            db,
            current_user.id,
            candidate.id,
            "changed_status",
            f"Status changed from '{prev_status}' to '{payload.application_status}'",
        )

    if payload.hr_notes is not None and candidate.hr_notes != payload.hr_notes.strip():
        candidate.hr_notes = payload.hr_notes.strip()
        other_changes.append("hr_notes")

    all_field_changes = changed_extracted + other_changes
    if all_field_changes:
        _record_candidate_audit(
            db,
            current_user.id,
            candidate.id,
            "updated_fields",
            f"Updated candidate fields: {', '.join(all_field_changes)}",
        )

    db.commit()
    refreshed = _get_candidate_or_404(db, candidate.id)
    return _build_candidate_detail(db, refreshed)


@router.patch("/{candidate_id}/evaluation", response_model=CandidateDetailResponse)
def override_evaluation(
    candidate_id: int,
    payload: EvaluationUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Allow HR users to override skill match results, edit summary, and recalculate coverage %."""
    candidate = _get_candidate_or_404(db, candidate_id)
    ev = candidate.evaluation
    if ev is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate does not have an evaluation yet.",
        )

    current_matches = [dict(item) for item in ev.skill_matches_json]
    by_key = {normalize_whitespace(item["skill"]): idx for idx, item in enumerate(current_matches)}
    override_notes: list[str] = []

    for override in payload.skill_overrides:
        key = normalize_whitespace(override.skill)
        if key not in by_key:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Skill '{override.skill}' is not part of this job's requirements.",
            )
        idx = by_key[key]
        existing_item = current_matches[idx]
        normalized_status = (
            "overridden_matched"
            if override.status in {"matched", "overridden_matched"}
            else "overridden_missing"
        )
        quote = (
            override.evidence_quote.strip()
            if override.evidence_quote is not None
            else existing_item.get("evidence_quote", "")
        )
        if normalized_status == "overridden_missing" and override.evidence_quote is None:
            quote = ""

        current_matches[idx] = {
            "skill": existing_item["skill"],
            "category": existing_item["category"],
            "status": normalized_status,
            "evidence_quote": quote,
            "evidence_verified": verify_evidence_quote(quote, candidate.raw_resume_text)
            if quote
            else False,
            "source": "human_verified",
            "reviewer_note": override.reviewer_note.strip(),
        }
        override_notes.append(f"{existing_item['skill']} -> {normalized_status}")

    coverage_pct, breakdown = calculate_skill_coverage(
        current_matches,
        required_weight=candidate.job.required_weight,
        preferred_weight=candidate.job.preferred_weight,
    )
    ev.skill_matches_json = current_matches
    ev.skill_coverage_pct = coverage_pct
    ev.coverage_breakdown_json = breakdown

    if payload.summary is not None:
        ev.summary = payload.summary.strip()
        override_notes.append("summary edited")

    ev.human_reviewed = payload.mark_human_reviewed

    detail_msg = ", ".join(override_notes) if override_notes else "Marked evaluation human-reviewed"
    _record_candidate_audit(db, current_user.id, candidate.id, "overrode_skills", detail_msg)

    db.commit()
    refreshed = _get_candidate_or_404(db, candidate.id)
    return _build_candidate_detail(db, refreshed)


@router.post("/{candidate_id}/re-evaluate", response_model=CandidateDetailResponse)
def re_evaluate_candidate(
    candidate_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Run a fresh Gemini evaluation on stored resume text while preserving human overrides."""
    settings = get_settings()
    candidate = _get_candidate_or_404(db, candidate_id)
    job = candidate.job

    try:
        parsed, provider, model_name = analyze_resume(
            resume_text=candidate.raw_resume_text,
            job_title=job.title,
            min_experience_years=job.min_experience_years,
            required_skills=list(job.required_skills_json),
            preferred_skills=list(job.preferred_skills_json),
            job_description=job.description,
            settings=settings,
        )
    except LLMServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    prior_matches = list(candidate.evaluation.skill_matches_json) if candidate.evaluation else []
    reconciled = reconcile_skill_matches(
        llm_matches=[item.model_dump() for item in parsed.skill_matches],
        required_skills=list(job.required_skills_json),
        preferred_skills=list(job.preferred_skills_json),
        raw_resume_text=candidate.raw_resume_text,
        existing_matches=prior_matches,
    )
    coverage_pct, breakdown = calculate_skill_coverage(
        reconciled,
        required_weight=job.required_weight,
        preferred_weight=job.preferred_weight,
    )
    experience_fit = assess_experience_fit(candidate.total_experience_years, job.min_experience_years)

    if candidate.evaluation is None:
        ev = Evaluation(candidate_id=candidate.id, job_id=job.id)
        db.add(ev)
    else:
        ev = candidate.evaluation

    ev.skill_matches_json = reconciled
    ev.skill_coverage_pct = coverage_pct
    ev.coverage_breakdown_json = breakdown
    ev.experience_fit = experience_fit
    ev.summary = parsed.summary.strip()
    ev.strengths_json = verified_strengths([p.model_dump() for p in parsed.strengths], candidate.raw_resume_text)
    ev.gaps_json = [g.model_dump() for g in parsed.gaps]
    ev.interview_questions_json = [q.model_dump() for q in parsed.interview_questions]
    ev.evaluation_source = provider
    ev.model_name = model_name

    _record_candidate_audit(
        db,
        current_user.id,
        candidate.id,
        "re_evaluated",
        f"Re-evaluated candidate via {provider} ({model_name}); preserved human overrides",
    )
    db.commit()

    refreshed = _get_candidate_or_404(db, candidate.id)
    return _build_candidate_detail(db, refreshed)


@router.delete("/{candidate_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_candidate(
    candidate_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Permanently delete a candidate, its evaluation, its stored PDF, and warnings pointing at it."""
    settings = get_settings()
    candidate = _get_candidate_or_404(db, candidate_id)
    stored_pdf = candidate.stored_pdf_path
    job_title = candidate.job.title if candidate.job else f"job #{candidate.job_id}"

    remove_warnings_pointing_to(db, candidate_id)

    # No name/email in the audit entry: a deletion may be a privacy erasure request.
    _record_candidate_audit(
        db, current_user.id, candidate_id, "deleted", f"Deleted candidate #{candidate_id} from '{job_title}'"
    )
    db.delete(candidate)  # evaluation goes with it (cascade)
    db.commit()

    # Remove the file only after the rows are gone, so a failed commit never loses the PDF.
    delete_pdf(stored_pdf, settings)
    return Response(status_code=status.HTTP_204_NO_CONTENT)  # empty body, no JSON content-type


@router.get("/{candidate_id}/pdf")
def download_candidate_pdf(
    candidate_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    """Stream the original uploaded PDF only to authenticated HR users."""
    settings = get_settings()
    candidate = _get_candidate_or_404(db, candidate_id)

    try:
        pdf_bytes = read_pdf(candidate.stored_pdf_path, settings)
    except StorageError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))

    if pdf_bytes is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Original PDF file not found.")

    safe_download_name = Path(candidate.original_filename).name.replace('"', "").replace("\r", "").replace("\n", "")
    # Non-ASCII names go in filename* (RFC 5987); latin-1 headers cannot carry them directly.
    ascii_name = safe_download_name.encode("ascii", "ignore").decode() or "resume.pdf"
    disposition = f'inline; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(safe_download_name or "resume.pdf")}'
    return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": disposition})
