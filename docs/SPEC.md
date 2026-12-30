# CandidateHub — Technical Specification & Architecture

## 1. Purpose & Core Design Rule
**CandidateHub** is an internal HR recruitment workspace that organizes job openings and compares PDF resumes against job requirements.

**Non-negotiable product rule:**
> The system provides **decision support only**. It must never automatically reject candidates or produce an automated final hiring ranking. Every extracted field, matched/missing skill, and application status can be inspected, corrected, or overridden by an HR reviewer.

---

## 2. Challenge Requirements Traceability

| Requirement | Implementation |
| :--- | :--- |
| HR login & dashboard | `app/auth.py`, `app/routers/auth_routes.py`, `dashboard.html` |
| Create & manage job openings | `Job` model, `app/routers/job_routes.py`, `jobs.html` |
| PDF resume upload | `POST /api/candidates/upload`, `app/services/pdf_parser.py` (validation, 5-page limit), `app/services/storage.py` (local folder or private Supabase bucket) |
| Extract candidate details (name, contact, experience, skills) | `app/services/llm.py` (`analyze_resume`) + Pydantic schema validation |
| Compare skills & show matched/missing with evidence | `app/services/matching.py` + `verify_evidence_quotes()` |
| Display candidate profiles & application status | `Candidate` model (`New`, `In Review`, `Shortlisted`, `Interview`, `On Hold`, `Archived`), `candidate_detail.html` |
| Search & filter by job, skills, and status | `GET /api/candidates?job_id=&status=&skill=&q=`, `candidates.html` |
| Readable evaluation summary with evidence | `Evaluation.summary` + `Evaluation.strengths_json` / `gaps_json` |
| **[Bonus / Acceptance]** HR review & correction of extracted fields and matches | `PATCH /api/candidates/{id}` + `PATCH /api/candidates/{id}/evaluation` |
| **[Bonus]** Role-specific interview questions | `Evaluation.interview_questions_json` |
| **[Bonus]** Detect likely duplicate resumes | `detect_likely_duplicates()` (file hash, text hash, email/phone, name), kept on both candidates via `add_reciprocal_warnings()` / `remove_warnings_pointing_to()` |
| Prompt-injection visibility | `find_ai_instructions()` flags hidden AI instructions in resume text; red banner on `candidate_detail.html` |
| **[Bonus]** Transparent, configurable skills-match percentage | Deterministic formula using per-job `required_weight` / `preferred_weight` |

---

## 3. Database Schema (SQLAlchemy: SQLite locally, PostgreSQL / Supabase online)

### `users`
- `id` (PK, integer)
- `email` (unique, string, indexed)
- `full_name` (string)
- `password_hash` (string, bcrypt)
- `created_at` (datetime UTC)

### `jobs`
- `id` (PK, integer)
- `title` (string)
- `department` (string)
- `location` (string)
- `employment_type` (string, default `Full-time`)
- `min_experience_years` (float, default `0`)
- `description` (text)
- `required_skills_json` (JSON list of strings)
- `preferred_skills_json` (JSON list of strings)
- `required_weight` (integer, default `75`)
- `preferred_weight` (integer, default `25`)
- `status` (string: `open` | `closed`)
- `created_by` (FK -> `users.id`)
- `created_at`, `updated_at` (datetime UTC)

### `candidates`
- `id` (PK, integer)
- `job_id` (FK -> `jobs.id`, indexed)
- `full_name` (string, nullable until confirmed)
- `email` (string, nullable, indexed)
- `phone` (string, nullable)
- `location` (string, nullable)
- `links_json` (JSON list of URLs)
- `total_experience_years` (float, nullable)
- `experience_entries_json` (JSON list of `{company, role, duration, highlights}`)
- `education_json` (JSON list of `{degree, institution, year}`)
- `extracted_skills_json` (JSON list of strings)
- `raw_resume_text` (text)
- `original_filename` (string)
- `stored_pdf_path` (string, UUID name `<32 hex>.pdf` inside `UPLOAD_DIR` or the private Supabase bucket)
- `file_sha256` (string, indexed)
- `text_sha256` (string, indexed)
- `application_status` (string: `New`, `In Review`, `Shortlisted`, `Interview`, `On Hold`, `Archived`)
- `hr_notes` (text)
- `human_corrected` (boolean, default `False`)
- `duplicate_warnings_json` (JSON list of `{candidate_id, candidate_name, job_title, reasons}`)
- `uploaded_by` (FK -> `users.id`)
- `created_at`, `updated_at` (datetime UTC)

### `evaluations`
- `id` (PK, integer)
- `candidate_id` (FK -> `candidates.id`, unique)
- `job_id` (FK -> `jobs.id`)
- `skill_matches_json` (JSON list of `{skill, category, status, evidence_quote, evidence_verified, source, reviewer_note}`)
- `skill_coverage_pct` (float — deterministic calculation)
- `coverage_breakdown_json` (JSON `{required_matched, required_total, preferred_matched, preferred_total, required_weight, preferred_weight, formula_text}`)
- `experience_fit` (string, e.g. `Meets threshold (4.0 yrs vs 3+ yrs required)`)
- `summary` (text)
- `strengths_json` (JSON list of `{point, evidence_quote}`)
- `gaps_json` (JSON list of `{point, missing_skill}`)
- `interview_questions_json` (JSON list of `{question, focus_area, rationale}`)
- `evaluation_source` (string: `gemini` | `groq` | `ollama` | `seeded_demo`)
- `model_name` (string)
- `human_reviewed` (boolean, default `False`)
- `created_at`, `updated_at` (datetime UTC)

### `audit_logs`
- `id` (PK, integer)
- `user_id` (FK -> `users.id`)
- `entity_type` (string: `job` | `candidate` | `evaluation`)
- `entity_id` (integer)
- `action` (string: `created` | `updated_fields` | `overrode_skills` | `changed_status` | `re_evaluated`)
- `details` (text)
- `created_at` (datetime UTC)

### `revoked_tokens`
- `jti` (PK, string: the signed-out session's token ID)
- `expires_at` (datetime UTC, indexed; rows past this time are deleted on the next logout)

---

## 4. Transparent Skill-Coverage Formula
Instead of letting an LLM invent an opaque score, Python computes coverage deterministically from the verified/overridden skill matrix:

- Let `R` = fraction of `required_skills` currently marked `matched` (or `overridden_matched`).
- Let `P` = fraction of `preferred_skills` currently marked `matched` (or `overridden_matched`).
- If a job defines both required and preferred skills:
  $$\text{Coverage \%} = (R \times \text{required\_weight}) + (P \times \text{preferred\_weight})$$
- If a job has only required skills (no preferred skills), `required_weight` normalizes to `100%` for that calculation so a candidate matching all required skills reaches `100%`.

---

## 5. Evidence Quote Verification Rule
Whenever the LLM returns a matched skill with an `evidence_quote`, the backend normalizes whitespace and casing in both the quote and `raw_resume_text` to check whether the quote actually appears in the resume:
- Exact substring match -> `evidence_verified = true`
- Otherwise -> `evidence_verified = false` (still shown to HR with a visual indicator to double-check the source PDF)
