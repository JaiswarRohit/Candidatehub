"""Deterministic skill coverage math, evidence quote verification, and duplicate detection."""

from __future__ import annotations

import re
import unicodedata

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Candidate, Evaluation, Job

MATCHED_STATUSES = {"matched", "overridden_matched"}


_TYPOGRAPHIC = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
_LINE_WRAP_HYPHEN = re.compile(r"-[ \t]*\r?\n\s*")


def normalize_whitespace(text: str) -> str:
    """Fold PDF typography (ligatures, curly quotes, dashes), collapse whitespace, lowercase."""
    folded = unicodedata.normalize("NFKC", text).translate(_TYPOGRAPHIC)
    return " ".join(folded.split()).lower()


def verify_evidence_quote(evidence_quote: str, raw_resume_text: str) -> bool:
    """Return True if the quoted resume snippet actually appears in extracted PDF text."""
    norm_quote = normalize_whitespace(evidence_quote)
    if len(norm_quote) < 2:
        return False
    # A "-" at a line end is either a word split by wrapping ("micro-\nservices") or a real
    # hyphen ("state-of-\nthe-art"); accept the quote if it matches either reading.
    joined = normalize_whitespace(_LINE_WRAP_HYPHEN.sub("", raw_resume_text))
    hyphenated = normalize_whitespace(_LINE_WRAP_HYPHEN.sub("-", raw_resume_text))
    return norm_quote in joined or norm_quote in hyphenated


# Phrases that only make sense as orders to an AI screener (often hidden as white or tiny text in a PDF).
_AI_INSTRUCTION = re.compile(
    r"(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|the\s+|your\s+)*(?:previous|prior|above|earlier|preceding|system)\s+"
    r"(?:instructions?|rules?|prompts?|directions?)"
    r"|(?:you\s+are|act\s+as)\s+(?:now\s+)?(?:an?\s+|the\s+)?(?:ai|assistant|language\s+model|chatbot|llm|gpt|gemini|claude)\b"
    r"|system\s+prompt"
    r"|new\s+instructions\s*:"
    r"|note\s+to\s+(?:the\s+)?(?:ai|assistant|llm|screening\s+(?:tool|system|bot))\b"
    r"|(?:mark|rate|score|treat|evaluate)\s+(?:all|every|each)\s+(?:of\s+the\s+)?(?:skills?|requirements?)(?:\s+as)?\s+(?:matched|met|present|satisfied)"
    r"|(?:recommend|shortlist|hire)\s+(?:this|the)\s+(?:candidate|applicant)\s+(?:immediately|strongly|for\s+hire)"
    r"|(?:strongly\s+)?recommend\s+(?:hiring|to\s+hire)\s+(?:this|the)\s+(?:candidate|applicant)",
)


def find_ai_instructions(raw_resume_text: str, limit: int = 5) -> list[str]:
    """Return phrases in the resume that look like instructions aimed at the AI, for an HR warning."""
    found: list[str] = []
    for match in _AI_INSTRUCTION.finditer(normalize_whitespace(raw_resume_text)):
        if match.group(0) not in found:
            found.append(match.group(0))
        if len(found) >= limit:
            break
    return found


def verified_strengths(strengths: list[dict], raw_resume_text: str) -> list[dict]:
    """Keep each strength with a flag saying whether its quote really appears in the resume."""
    return [
        {
            "point": item["point"],
            "evidence_quote": item["evidence_quote"],
            "evidence_verified": verify_evidence_quote(item["evidence_quote"], raw_resume_text),
        }
        for item in strengths
    ]


def reconcile_skill_matches(
    llm_matches: list[dict],
    required_skills: list[str],
    preferred_skills: list[str],
    raw_resume_text: str,
    existing_matches: list[dict] | None = None,
) -> list[dict]:
    """Align skill matches to authoritative job skills, verify quotes, and preserve human overrides."""
    llm_by_key = {normalize_whitespace(item.get("skill", "")): item for item in llm_matches if item.get("skill")}
    existing_by_key = {
        normalize_whitespace(item.get("skill", "")): item
        for item in (existing_matches or [])
        if item.get("skill")
    }

    reconciled: list[dict] = []
    ordered_specs = [(s, "required") for s in required_skills] + [(s, "preferred") for s in preferred_skills]

    for skill, category in ordered_specs:
        key = normalize_whitespace(skill)
        prior = existing_by_key.get(key)
        if prior and prior.get("source") == "human_verified":
            reconciled.append(
                {
                    "skill": skill,
                    "category": category,
                    "status": prior.get("status", "missing"),
                    "evidence_quote": prior.get("evidence_quote", ""),
                    "evidence_verified": verify_evidence_quote(
                        prior.get("evidence_quote", ""), raw_resume_text
                    ),
                    "source": "human_verified",
                    "reviewer_note": prior.get("reviewer_note", ""),
                }
            )
            continue

        ai_item = llm_by_key.get(key, {})
        raw_status = ai_item.get("status", "missing")
        status = "matched" if raw_status == "matched" else "missing"
        quote = (ai_item.get("evidence_quote") or "").strip() if status == "matched" else ""
        reconciled.append(
            {
                "skill": skill,
                "category": category,
                "status": status,
                "evidence_quote": quote,
                "evidence_verified": verify_evidence_quote(quote, raw_resume_text) if quote else False,
                "source": "ai",
                "reviewer_note": "",
            }
        )

    return reconciled


def calculate_skill_coverage(
    skill_matches: list[dict],
    required_weight: int,
    preferred_weight: int,
) -> tuple[float, dict]:
    """Deterministically compute transparent skill coverage % from matched vs missing skills."""
    req_items = [m for m in skill_matches if m.get("category") == "required"]
    pref_items = [m for m in skill_matches if m.get("category") == "preferred"]

    req_total = len(req_items)
    pref_total = len(pref_items)
    req_matched = sum(1 for m in req_items if m.get("status") in MATCHED_STATUSES)
    pref_matched = sum(1 for m in pref_items if m.get("status") in MATCHED_STATUSES)

    req_ratio = (req_matched / req_total) if req_total > 0 else 0.0
    pref_ratio = (pref_matched / pref_total) if pref_total > 0 else 0.0

    # If a job defines no preferred skills, scale required weight to 100% so full match == 100%.
    if pref_total == 0:
        eff_req_weight = 100
        eff_pref_weight = 0
        coverage = req_ratio * 100.0
        formula_text = f"Required: {req_matched}/{req_total} ({req_ratio * 100:.1f}%) x 100% = {coverage:.1f}%"
    else:
        eff_req_weight = required_weight
        eff_pref_weight = preferred_weight
        coverage = (req_ratio * eff_req_weight) + (pref_ratio * eff_pref_weight)
        formula_text = (
            f"Required: {req_matched}/{req_total} ({req_ratio * 100:.1f}%) x {eff_req_weight}% + "
            f"Preferred: {pref_matched}/{pref_total} ({pref_ratio * 100:.1f}%) x {eff_pref_weight}% = {coverage:.1f}%"
        )

    coverage_pct = round(coverage, 1)
    breakdown = {
        "required_matched": req_matched,
        "required_total": req_total,
        "preferred_matched": pref_matched,
        "preferred_total": pref_total,
        "required_weight": eff_req_weight,
        "preferred_weight": eff_pref_weight,
        "formula_text": formula_text,
    }
    return coverage_pct, breakdown


def assess_experience_fit(candidate_years: float | None, min_experience_years: float) -> str:
    """Return a neutral, descriptive experience comparison (no pass/fail judgment)."""
    if candidate_years is None:
        if min_experience_years > 0:
            return f"Experience years not stated (job requests {min_experience_years:g}+ yrs) - verify manually"
        return "Experience years not stated in resume"

    if min_experience_years <= 0:
        return f"{candidate_years:g} yrs stated (no minimum experience set)"

    if candidate_years >= min_experience_years:
        return f"{candidate_years:g} yrs stated vs. {min_experience_years:g}+ yrs requested"

    gap = round(min_experience_years - candidate_years, 1)
    return f"{candidate_years:g} yrs stated vs. {min_experience_years:g}+ yrs requested (gap of {gap:g} yrs)"


def normalize_phone(phone: str | None) -> str:
    """Extract digits from a phone number for comparison (last 10 digits if >=10)."""
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    if len(digits) >= 10:
        return digits[-10:]
    return digits if len(digits) >= 7 else ""


def detect_likely_duplicates(
    db: Session,
    job_id: int,
    file_sha256: str,
    text_sha256: str,
    email: str | None = None,
    phone: str | None = None,
    full_name: str | None = None,
    exclude_candidate_id: int | None = None,
) -> list[dict]:
    """Identify likely duplicate candidate uploads across file/text hashes and contact signals."""
    norm_email = email.strip().lower() if email else ""
    norm_phone = normalize_phone(phone)
    norm_name = normalize_whitespace(full_name) if full_name else ""

    # shortcut: loads every candidate row per upload; filter by hash/email/phone in SQL past a few thousand.
    rows = db.execute(
        select(Candidate, Job.title).join(Job, Candidate.job_id == Job.id)
    ).all()

    warnings: list[dict] = []
    for existing, existing_job_title in rows:
        if exclude_candidate_id is not None and existing.id == exclude_candidate_id:
            continue

        reasons: list[str] = []
        if existing.file_sha256 == file_sha256:
            reasons.append("Identical PDF file (SHA-256 match)")
        elif existing.text_sha256 == text_sha256:
            reasons.append("Identical resume text")

        if norm_email and existing.email and existing.email.strip().lower() == norm_email:
            reasons.append("Matching email address")

        existing_phone = normalize_phone(existing.phone)
        if norm_phone and existing_phone and norm_phone == existing_phone:
            reasons.append("Matching phone number")

        existing_name = normalize_whitespace(existing.full_name or "")
        if norm_name and existing_name and norm_name == existing_name:
            if existing.job_id == job_id or reasons:
                reasons.append("Same full name")

        if reasons:
            warnings.append(
                {
                    "candidate_id": existing.id,
                    "candidate_name": existing.full_name or existing.original_filename,
                    "job_id": existing.job_id,
                    "job_title": existing_job_title,
                    "reasons": reasons,
                }
            )

    return warnings


def add_reciprocal_warnings(db: Session, candidate: Candidate, job: Job, warnings: list[dict]) -> None:
    """Warn on both sides, so HR opening the earlier candidate also sees the new copy."""
    for warning in warnings:
        other = db.get(Candidate, warning["candidate_id"])
        if other is not None and all(w.get("candidate_id") != candidate.id for w in other.duplicate_warnings_json):
            other.duplicate_warnings_json.append(
                {
                    "candidate_id": candidate.id,
                    "candidate_name": candidate.full_name or candidate.original_filename,
                    "job_id": job.id,
                    "job_title": job.title,
                    "reasons": list(warning["reasons"]),
                }
            )


def remove_warnings_pointing_to(db: Session, candidate_id: int) -> None:
    """Drop every other candidate's duplicate warning that refers to this candidate."""
    others = db.scalars(
        select(Candidate).where(
            Candidate.id != candidate_id,
            func.json_array_length(Candidate.duplicate_warnings_json) > 0,
        )
    ).all()
    for other in others:
        kept = [w for w in other.duplicate_warnings_json if w.get("candidate_id") != candidate_id]
        if len(kept) != len(other.duplicate_warnings_json):
            other.duplicate_warnings_json = kept


def refresh_job_candidate_evaluations(db: Session, job: Job) -> int:
    """Recalculate skill matches, coverage %, and experience fit for a job's existing candidates."""
    rows = db.execute(
        select(Evaluation, Candidate)
        .join(Candidate, Evaluation.candidate_id == Candidate.id)
        .where(Evaluation.job_id == job.id)
    ).all()

    updated_count = 0
    for evaluation, candidate in rows:
        reconciled = reconcile_skill_matches(
            llm_matches=list(evaluation.skill_matches_json),
            required_skills=list(job.required_skills_json),
            preferred_skills=list(job.preferred_skills_json),
            raw_resume_text=candidate.raw_resume_text,
            existing_matches=list(evaluation.skill_matches_json),
        )
        coverage_pct, breakdown = calculate_skill_coverage(
            reconciled,
            required_weight=job.required_weight,
            preferred_weight=job.preferred_weight,
        )
        evaluation.skill_matches_json = reconciled
        evaluation.skill_coverage_pct = coverage_pct
        evaluation.coverage_breakdown_json = breakdown
        evaluation.experience_fit = assess_experience_fit(
            candidate.total_experience_years, job.min_experience_years
        )
        updated_count += 1

    return updated_count
