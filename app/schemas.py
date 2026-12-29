"""Pydantic request and response schemas for CandidateHub."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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

    status: Literal["open", "closed"]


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
