"""SQLAlchemy ORM models for CandidateHub."""

from __future__ import annotations

from datetime import datetime, timezone

from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, TypeDecorator
from sqlalchemy.ext.mutable import MutableDict, MutableList
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

APPLICATION_STATUSES = (
    "New",
    "In Review",
    "Shortlisted",
    "Interview",
    "On Hold",
    "Archived",
)

JOB_STATUSES = ("open", "closed")


def utc_now() -> datetime:
    """Return current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Store UTC datetimes and re-attach UTC tzinfo when loading from SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class _ChildDict(MutableDict):
    """Dict item inside a JSON list that propagates mutations up to its parent container."""

    def __init__(self, initial: dict[str, Any] | None = None, parent: Any = None) -> None:
        self._parent = parent
        super().__init__({k: _wrap_nested(v, self) for k, v in (initial or {}).items()})

    def changed(self) -> None:
        super().changed()
        if self._parent is not None:
            self._parent.changed()

    def __setitem__(self, key: str, value: Any) -> None:
        super().__setitem__(key, _wrap_nested(value, self))


class _ChildList(MutableList):
    """List item nested inside a JSON dict that propagates mutations to its parent."""

    def __init__(self, initial: list[Any] | None = None, parent: Any = None) -> None:
        self._parent = parent
        super().__init__([_wrap_nested(item, self) for item in (initial or [])])

    def changed(self) -> None:
        super().changed()
        if self._parent is not None:
            self._parent.changed()

    def append(self, value: Any) -> None:
        super().append(_wrap_nested(value, self))

    def __setitem__(self, index: Any, value: Any) -> None:
        super().__setitem__(index, _wrap_nested(value, self))


def _wrap_nested(value: Any, parent: Any) -> Any:
    """Wrap nested dicts/lists so in-place mutations always mark the ORM column dirty."""
    if isinstance(value, dict) and not isinstance(value, _ChildDict):
        return _ChildDict(value, parent=parent)
    if isinstance(value, list) and not isinstance(value, _ChildList):
        return _ChildList(value, parent=parent)
    return value


class NestedMutableList(MutableList):
    """Top-level JSON list that tracks both list edits and nested dict/list mutations."""

    @classmethod
    def coerce(cls, key: str, value: Any):
        if isinstance(value, cls):
            return value
        if isinstance(value, list):
            instance = cls()
            # Populate via list.__init__ equivalent without triggering dirty state on load.
            for item in value:
                list.append(instance, _wrap_nested(item, instance))
            return instance
        return super().coerce(key, value)

    def append(self, value: Any) -> None:
        super().append(_wrap_nested(value, self))

    def insert(self, index: int, value: Any) -> None:
        super().insert(index, _wrap_nested(value, self))

    def extend(self, values) -> None:
        super().extend(_wrap_nested(v, self) for v in values)

    def __setitem__(self, index: Any, value: Any) -> None:
        if isinstance(index, slice):
            super().__setitem__(index, [_wrap_nested(v, self) for v in value])
        else:
            super().__setitem__(index, _wrap_nested(value, self))


class User(Base):
    """Authenticated HR reviewer account."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    jobs: Mapped[list["Job"]] = relationship(back_populates="creator")
    uploaded_candidates: Mapped[list["Candidate"]] = relationship(back_populates="uploader")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="user")


class Job(Base):
    """Job opening with required/preferred skills and configurable match weights."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    department: Mapped[str] = mapped_column(String(120), default="General", nullable=False)
    location: Mapped[str] = mapped_column(String(150), default="Remote", nullable=False)
    employment_type: Mapped[str] = mapped_column(String(60), default="Full-time", nullable=False)
    min_experience_years: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    required_skills_json: Mapped[list[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    preferred_skills_json: Mapped[list[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    required_weight: Mapped[int] = mapped_column(Integer, default=75, nullable=False)
    preferred_weight: Mapped[int] = mapped_column(Integer, default=25, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="open", index=True, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )

    creator: Mapped["User"] = relationship(back_populates="jobs")
    candidates: Mapped[list["Candidate"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    evaluations: Mapped[list["Evaluation"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class Candidate(Base):
    """Uploaded resume record with extracted details and human review metadata."""

    __tablename__ = "candidates"
    __table_args__ = {"sqlite_autoincrement": True}  # never reuse ids of deleted candidates (new DBs only)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True, nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), index=True, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(60), nullable=True)
    location: Mapped[str | None] = mapped_column(String(150), nullable=True)
    links_json: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    total_experience_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    experience_entries_json: Mapped[list[dict]] = mapped_column(
        NestedMutableList.as_mutable(JSON), default=list, nullable=False
    )
    education_json: Mapped[list[dict]] = mapped_column(
        NestedMutableList.as_mutable(JSON), default=list, nullable=False
    )
    extracted_skills_json: Mapped[list[str]] = mapped_column(
        NestedMutableList.as_mutable(JSON), default=list, nullable=False
    )
    raw_resume_text: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_pdf_path: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    text_sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    application_status: Mapped[str] = mapped_column(String(40), default="New", index=True, nullable=False)
    hr_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    human_corrected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duplicate_warnings_json: Mapped[list[dict]] = mapped_column(
        NestedMutableList.as_mutable(JSON), default=list, nullable=False
    )
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )

    job: Mapped["Job"] = relationship(back_populates="candidates")
    uploader: Mapped["User"] = relationship(back_populates="uploaded_candidates")
    evaluation: Mapped["Evaluation | None"] = relationship(
        back_populates="candidate", uselist=False, cascade="all, delete-orphan"
    )


class Evaluation(Base):
    """Evidence-backed skill comparison, summary, and interview questions for a candidate."""

    __tablename__ = "evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False)
    skill_matches_json: Mapped[list[dict]] = mapped_column(
        NestedMutableList.as_mutable(JSON), default=list, nullable=False
    )
    skill_coverage_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    coverage_breakdown_json: Mapped[dict] = mapped_column(
        MutableDict.as_mutable(JSON), default=dict, nullable=False
    )
    experience_fit: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    strengths_json: Mapped[list[dict]] = mapped_column(
        NestedMutableList.as_mutable(JSON), default=list, nullable=False
    )
    gaps_json: Mapped[list[dict]] = mapped_column(
        NestedMutableList.as_mutable(JSON), default=list, nullable=False
    )
    interview_questions_json: Mapped[list[dict]] = mapped_column(
        NestedMutableList.as_mutable(JSON), default=list, nullable=False
    )
    evaluation_source: Mapped[str] = mapped_column(String(40), default="gemini", nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    human_reviewed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )

    candidate: Mapped["Candidate"] = relationship(back_populates="evaluation")
    job: Mapped["Job"] = relationship(back_populates="evaluations")


class AuditLog(Base):
    """Audit trail recording human edits, overrides, and status changes."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    details: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    user: Mapped["User"] = relationship(back_populates="audit_logs")


class RevokedToken(Base):
    """Session token IDs signed out before they expired; checked on every request."""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True, nullable=False)
