"""Pydantic request and response schemas for CandidateHub."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import APPLICATION_STATUSES, JOB_STATUSES

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_SKILLS_PER_LIST = 50
MAX_SKILL_LENGTH = 80


def clean_skill_list(skills: list[str]) -> list[str]:
    """Trim whitespace, drop blanks, enforce length/count caps, and dedupe case-insensitively."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in skills:
        normalized = " ".join(raw.split())
        if not normalized:
            continue
        if len(normalized) > MAX_SKILL_LENGTH:
            raise ValueError(f"Skill '{normalized[:30]}...' exceeds {MAX_SKILL_LENGTH} characters.")
        key = normalized.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(normalized)
    if len(cleaned) > MAX_SKILLS_PER_LIST:
        raise ValueError(f"At most {MAX_SKILLS_PER_LIST} skills are allowed per list.")
    return cleaned


def clean_links(links: list[str]) -> list[str]:
    """Keep only http(s) URLs: resume text is untrusted, and a javascript: link would run in the HR UI."""
    cleaned: list[str] = []
    for link in links:
        url = str(link).strip()
        if url.lower().startswith(("http://", "https://")) and url not in cleaned:
            cleaned.append(url)
    return cleaned


def validate_skill_disjointness(required: list[str], preferred: list[str]) -> None:
    """Reject overlap between required and preferred skill lists."""
    req_keys = {s.lower() for s in required}
    overlap = [s for s in preferred if s.lower() in req_keys]
    if overlap:
        raise ValueError(f"Skills cannot appear in both required and preferred lists: {', '.join(overlap)}")


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not EMAIL_PATTERN.match(cleaned):
        raise ValueError("Please enter a valid email address.")
    return cleaned


class RegisterRequest(BaseModel):
    """Payload to register a new HR user account."""

    full_name: str = Field(..., min_length=2, max_length=150)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=72)

    @field_validator("full_name")
    @classmethod
    def clean_full_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must not exceed 72 UTF-8 bytes.")
        return value


class LoginRequest(BaseModel):
    """Payload to sign in with email and password."""

    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=72)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must not exceed 72 UTF-8 bytes.")
        return value


class UserResponse(BaseModel):
    """Safe public representation of an HR user (never exposes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    created_at: datetime


class AuthResponse(BaseModel):
    """Response returned on successful registration or login."""

    message: str
    user: UserResponse


class JobCreate(BaseModel):
    """Payload to create a new job opening."""

    title: str = Field(..., min_length=2, max_length=200)
    department: str = Field(default="General", min_length=1, max_length=120)
    location: str = Field(default="Remote", min_length=1, max_length=150)
    employment_type: str = Field(default="Full-time", min_length=1, max_length=60)
    min_experience_years: float = Field(default=0.0, ge=0.0, le=50.0)
    description: str = Field(default="", max_length=10000)
    required_skills: list[str] = Field(..., min_length=1)
    preferred_skills: list[str] = Field(default_factory=list)
    required_weight: int = Field(default=75, ge=1, le=100)
    preferred_weight: int = Field(default=25, ge=0, le=99)

    @field_validator("title", "department", "location", "employment_type")
    @classmethod
    def clean_short_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str) -> str:
        return value.strip()

    @field_validator("required_skills")
    @classmethod
    def validate_required_skills(cls, value: list[str]) -> list[str]:
        cleaned = clean_skill_list(value)
        if not cleaned:
            raise ValueError("At least one non-empty required skill is needed.")
        return cleaned

    @field_validator("preferred_skills")
    @classmethod
    def validate_preferred_skills(cls, value: list[str]) -> list[str]:
        return clean_skill_list(value)

    @model_validator(mode="after")
    def validate_weights_and_skills(self) -> "JobCreate":
        if self.required_weight + self.preferred_weight != 100:
            raise ValueError("required_weight and preferred_weight must sum to 100.")
        validate_skill_disjointness(self.required_skills, self.preferred_skills)
        return self


class JobUpdate(BaseModel):
    """Payload to update an existing job opening (supports partial or full updates)."""

    title: str | None = Field(default=None, min_length=2, max_length=200)
    department: str | None = Field(default=None, min_length=1, max_length=120)
    location: str | None = Field(default=None, min_length=1, max_length=150)
    employment_type: str | None = Field(default=None, min_length=1, max_length=60)
    min_experience_years: float | None = Field(default=None, ge=0.0, le=50.0)
    description: str | None = Field(default=None, max_length=10000)
    required_skills: list[str] | None = None
    preferred_skills: list[str] | None = None
    required_weight: int | None = Field(default=None, ge=1, le=100)
    preferred_weight: int | None = Field(default=None, ge=0, le=99)

    @field_validator("title", "department", "location", "employment_type")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_optional_description(cls, value: str | None) -> str | None:
        return None if value is None else value.strip()

    @field_validator("required_skills")
    @classmethod
    def clean_optional_required_skills(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = clean_skill_list(value)
        if not cleaned:
            raise ValueError("At least one non-empty required skill is needed.")
        return cleaned

    @field_validator("preferred_skills")
    @classmethod
    def clean_optional_preferred_skills(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else clean_skill_list(value)


class JobStatusUpdate(BaseModel):
    """Payload to open or close a job opening."""

    status: Literal[JOB_STATUSES]


class JobResponse(BaseModel):
    """Serialized job opening returned by the API."""

    id: int
    title: str
    department: str
    location: str
    employment_type: str
    min_experience_years: float
    description: str
    required_skills: list[str]
    preferred_skills: list[str]
    required_weight: int
    preferred_weight: int
    status: str
    created_by: int
    candidate_count: int = 0
    created_at: datetime
    updated_at: datetime


ApplicationStatusLiteral = Literal[APPLICATION_STATUSES]

SkillStatusLiteral = Literal["matched", "missing", "overridden_matched", "overridden_missing"]


class CandidateSummaryResponse(BaseModel):
    """Compact candidate row returned by directory search and dashboard endpoints."""

    id: int
    job_id: int
    job_title: str
    full_name: str | None
    email: str | None
    phone: str | None
    location: str | None
    total_experience_years: float | None
    extracted_skills: list[str]
    original_filename: str
    application_status: str
    human_corrected: bool
    duplicate_count: int
    skill_coverage_pct: float
    required_matched: int
    required_total: int
    human_reviewed: bool
    created_at: datetime
    updated_at: datetime


class EvaluationResponse(BaseModel):
    """Evidence-backed skill matrix, coverage breakdown, summary, and interview questions."""

    id: int
    candidate_id: int
    job_id: int
    skill_matches: list[dict]
    skill_coverage_pct: float
    coverage_breakdown: dict
    experience_fit: str
    summary: str
    strengths: list[dict]
    gaps: list[dict]
    interview_questions: list[dict]
    evaluation_source: str
    model_name: str
    human_reviewed: bool
    created_at: datetime
    updated_at: datetime


class AuditLogResponse(BaseModel):
    """Audit trail item returned on candidate detail pages."""

    id: int
    user_id: int
    user_name: str
    entity_type: str
    entity_id: int
    action: str
    details: str
    created_at: datetime


class CandidateDetailResponse(BaseModel):
    """Complete candidate profile, job context, evaluation, raw text, and audit history."""

    id: int
    job_id: int
    job: JobResponse
    full_name: str | None
    email: str | None
    phone: str | None
    location: str | None
    links: list[str]
    total_experience_years: float | None
    experience_entries: list[dict]
    education: list[dict]
    extracted_skills: list[str]
    raw_resume_text: str
    original_filename: str
    application_status: str
    hr_notes: str
    human_corrected: bool
    duplicate_warnings: list[dict]
    suspicious_instructions: list[str] = []  # resume phrases that look like orders to the AI
    evaluation: EvaluationResponse | None
    audit_logs: list[AuditLogResponse]
    created_at: datetime
    updated_at: datetime


class CandidateUpdateRequest(BaseModel):
    """Human edits to extracted candidate fields, application status, and HR notes."""

    full_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=60)
    location: str | None = Field(default=None, max_length=150)
    links: list[str] | None = Field(default=None, max_length=20)
    total_experience_years: float | None = Field(default=None, ge=0.0, le=60.0)
    clear_total_experience: bool = False
    extracted_skills: list[str] | None = None
    experience_entries: list[dict] | None = Field(default=None, max_length=30)
    education: list[dict] | None = Field(default=None, max_length=20)
    application_status: ApplicationStatusLiteral | None = None
    hr_notes: str | None = Field(default=None, max_length=10000)
    dismiss_duplicate_warnings: bool = False

    @field_validator("email")
    @classmethod
    def validate_optional_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return ""
        return _normalize_email(cleaned)

    @field_validator("extracted_skills")
    @classmethod
    def validate_optional_skills(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else clean_skill_list(value)

    @field_validator("links")
    @classmethod
    def clean_links(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else clean_links(value)


class SkillOverrideItem(BaseModel):
    """HR override for an individual job skill match."""

    skill: str = Field(..., min_length=1, max_length=80)
    status: SkillStatusLiteral
    evidence_quote: str | None = Field(default=None, max_length=500)
    reviewer_note: str = Field(default="", max_length=500)


class EvaluationUpdateRequest(BaseModel):
    """Human skill overrides and optional summary correction for an evaluation."""

    skill_overrides: list[SkillOverrideItem] = Field(default_factory=list)
    summary: str | None = Field(default=None, max_length=5000)
    mark_human_reviewed: bool = True


class DashboardStatsResponse(BaseModel):
    """Aggregate overview metrics for the HR dashboard."""

    open_jobs_count: int
    closed_jobs_count: int
    total_candidates: int
    status_counts: dict[str, int]
    candidates_with_duplicates: int
    human_reviewed_count: int
