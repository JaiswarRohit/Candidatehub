# CandidateHub — Step-by-Step Build & Task Plan

This document tracks the build of **CandidateHub** step by step. Each step is completed, documented, and verified before starting the next one.

---

## Step 1 — Project Planning Docs, SRE Spec & Environment Setup [DONE]
**Goal:** Establish project specs, reliability standards, git hygiene, and an isolated Python virtual environment.

- [x] `.gitignore` — Ignore `.venv/`, `.env`, `data/`, `uploads/`, `sample_resumes/`, and cache files
- [x] `.env.example` — Environment template (Gemini default, optional Groq/Ollama, app secret, DB/upload settings)
- [x] `requirements.txt` — Pinned dependencies for Python 3.15 (test tools in `requirements-dev.txt`)
- [x] `docs/SRS.md` — Software Requirements Specification (functional, non-functional, acceptance matrix)
- [x] `docs/TASKS.md` — Living step-by-step build checklist (this file)
- [x] `docs/SPEC.md` — Technical spec, DB schema, and API surface
- [x] `docs/SRE.md` — Reliability, health checks, LLM resilience, storage safety, and runbook
- [x] `scripts/export_docs_pdf.py` + `docs/*.pdf` — Exported `SRS.pdf`, `TASKS.pdf`, `SPEC.pdf`, and `SRE.pdf` (re-exported on doc updates)
- [x] Create `.venv` and verify all packages install and import cleanly (`ALL_IMPORTS_OK`)

---

## Step 2 — Configuration, Database Models & Health Endpoint [DONE]
**Goal:** Set up configuration loading, SQLite persistence with safe pragmas, ORM models, and the FastAPI app skeleton.

- [x] `app/__init__.py`
- [x] `app/config.py` — `Settings` class & `get_settings()` (reads `.env`, resolves paths safely)
- [x] `app/database.py` — SQLite `engine` (WAL mode + foreign keys), `SessionLocal`, `get_db()`, `init_db()`, `check_db_health()`
- [x] `app/models.py` — `User`, `Job`, `Candidate`, `Evaluation`, `AuditLog`
- [x] `app/main.py` — FastAPI app factory, startup `init_db()`, structured request logging, `/health` endpoint
- [x] `tests/test_health.py` — Verified `data/candidatehub.db` schema, WAL/foreign keys, and `GET /health` -> `200 OK`

---

## Step 3 — HR Authentication & Access Control [DONE]
**Goal:** Protect all candidate, job, and PDF routes behind authenticated HR sessions.

- [x] `app/auth.py` — `hash_password()`, `verify_password()`, `get_dummy_password_hash()`, `create_access_token()`, `decode_access_token()` (`require: exp, sub`), cookie + Bearer fallback
- [x] `app/schemas.py` — `RegisterRequest` (72 UTF-8 byte password check), `LoginRequest`, `UserResponse`, `AuthResponse`
- [x] `app/models.py` — Added `UTCDateTime` (timezone-aware SQLite datetimes) and `NestedMutableList`/`MutableDict` so nested JSON dict/list edits persist
- [x] `app/routers/__init__.py` & `app/routers/auth_routes.py` — Bootstrap/authenticated-only `/register` (`IntegrityError` -> `409`), timing-safe `/login`, `/logout`, `/me`
- [x] `app/main.py` — Wired `auth_router` & injectable `db_engine` so tests never touch `data/candidatehub.db`
- [x] `tests/conftest.py`, `tests/test_health.py`, `tests/test_models.py`, & `tests/test_auth.py` — Verified password hashing, 72-byte UTF-8 cap, bootstrap lock, JWT tampering/expiry/claims, nested JSON persistence, and DB isolation

---

## Step 4 — Job Openings Management & Match Weight Config [DONE]
**Goal:** Let HR users create, view, edit, and archive job openings with required/preferred skills and configurable match weights.

- [x] `app/schemas.py` — `clean_skill_list()`, `validate_skill_disjointness()`, `JobCreate`, `JobUpdate`, `JobStatusUpdate`, `JobResponse`
- [x] `app/routers/job_routes.py` — `GET /api/jobs`, `POST /api/jobs`, `GET /api/jobs/{id}`, `PUT /api/jobs/{id}`, `PATCH /api/jobs/{id}/status` + audit logs
- [x] `app/main.py` — Mounted `job_router` and disabled `/docs`/`/redoc`/`/openapi.json` in `APP_ENV=production`
- [x] `tests/test_jobs.py` — Verified `401` guards, skill deduplication, disjointness, weight `== 100` validation, filtering, status toggles, and prod OpenAPI disablement

---

## Step 5 — PDF Processing, Gemini Extraction & Matching Engine [DONE]
**Goal:** Build the backend resume pipeline—PDF validation & extraction, Gemini structured evaluation with evidence quotes, deterministic skill-coverage math, and duplicate detection.

- [x] Step 4 polish — Added skill count/length bounds (`app/schemas.py`), detailed changed-field audit logs (`app/routers/job_routes.py`), and automatic evaluation refresh on job edits
- [x] `app/services/__init__.py` & `app/services/pdf_parser.py` — `validate_pdf_upload()`, `compute_file_sha256()`, `compute_text_sha256()`, `extract_text_from_pdf()` (storage moved to `app/services/storage.py` in Step 10)
- [x] `app/services/llm.py` — `analyze_resume()`, `build_evaluation_prompt()`, Pydantic `LLMResumeAnalysis`, Gemini REST call (`x-goog-api-key` header, bounded `429`/`503` retries) + optional Groq/Ollama support
- [x] `app/services/matching.py` — `verify_evidence_quote()`, `reconcile_skill_matches()`, `calculate_skill_coverage()`, `assess_experience_fit()`, `detect_likely_duplicates()`, `refresh_job_candidate_evaluations()`
- [x] `tests/test_pdf_and_matching.py` & `tests/test_jobs.py` — Verified PDF checks, mocked Gemini client, quote verification, coverage math, duplicate detection, and job-edit refresh

---

## Step 6 — Candidate APIs & Human Review Endpoints [DONE]
**Goal:** Expose candidate upload, search/filter, human field correction, skill match override, status workflow, interview question regeneration, and protected PDF streaming.

- [x] `app/schemas.py` — `CandidateSummaryResponse`, `EvaluationResponse`, `AuditLogResponse`, `CandidateDetailResponse`, `CandidateUpdateRequest`, `SkillOverrideItem`, `EvaluationUpdateRequest`, `DashboardStatsResponse`
- [x] `app/routers/candidate_routes.py` — `GET /api/candidates/stats`, `POST /api/candidates/upload`, `GET /api/candidates`, `GET /api/candidates/{id}`, `PATCH /api/candidates/{id}`, `PATCH /api/candidates/{id}/evaluation`, `POST /api/candidates/{id}/re-evaluate`, `DELETE /api/candidates/{id}`, `GET /api/candidates/{id}/pdf`
- [x] `app/main.py` — Mounted `candidate_router`
- [x] `tests/conftest.py` & `tests/test_human_review.py` — Verified `401` guards on all routes & PDFs, orphan file cleanup on LLM error, duplicate warnings, chronological directory filtering, inline HR edits, skill overrides, and re-evaluation override preservation

---

## Step 7 — HR Web UI, Synthetic Demo Seed & Submission Docs [DONE]
**Goal:** Build a clean, practical internal ATS frontend, generate synthetic sample data/PDFs, run the full test suite, and complete the submission `README.md`.

- [x] `app/routers/page_routes.py` — Public info page `/`, protected HTML pages (`/dashboard`, `/jobs`, `/candidates`, `/candidates/{id}`, clean `404`), `/login` with Google SSO button + fixed error mapping, `sanitize_next_url()` open-redirect protection
- [x] `app/main.py` — Mounted `app/static` at `/static`, wired `page_router`, added `Content-Security-Policy`, `X-Content-Type-Options`, and `Referrer-Policy` headers
- [x] `app/templates/` & `app/static/` — Clean ATS UI (`base.html`, `landing.html` (public info page at `/`), `login.html`, `dashboard.html`, `jobs.html`, `candidates.html`, `candidate_detail.html`, `404.html`, `app.css`, `landing.css`, `api.js`, `login.js`, `dashboard.js`, `jobs.js`, `candidates.js`, `candidate_detail.js`) with zero inline styles/scripts and DOM-safe quote highlighting
- [x] `scripts/seed_demo.py` — Idempotent synthetic demo seed (3 jobs, 5 synthetic PDFs including duplicate pair + verified/unverified quote demo; refuses `APP_ENV=production`)
- [x] `tests/test_pages_and_seed.py` — Verified auth redirects, `?next=` control-char/backslash protection, CSP/security headers, `404`, XSS escaping, and idempotent seed
- [x] `README.md` — Prerequisites, clean-clone setup, Google SSO guide, architecture/DB overview, AI tool disclosure, and known v1 limitations

---

## Step 8 — Optional Google Sign-In (SSO) for HR [DONE]
**Goal:** Let authorized HR reviewers sign in with Google while password login keeps working without any Google setup.

- [x] `app/config.py` — `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_ALLOWED_EMAILS` (comma-separated, case-insensitive), `is_google_sso_enabled`
- [x] `app/routers/google_auth_routes.py` — `GET /api/auth/google/login` (state + PKCE S256, signed 5-minute flow cookie) and `GET /api/auth/google/callback` (checks state, `iss`, `aud`, `exp`, `email_verified`; signs in existing HR users or creates allowlisted ones; unknown accounts redirect to `/login?error=not_authorized`)
- [x] `.env.example` — Empty Google keys (real emails stay in `.env` only)
- [x] `tests/test_google_sso.py` — Hidden when unconfigured, PKCE, allowlist, existing users, rejected claims, forged state, cancel
- **Step 7 UI note:** Show "Sign in with Google" on `/login` only when `is_google_sso_enabled`, and show a message for each `?error=` value (`not_authorized`, `google_state`, `google_invalid`, `google_cancelled`, `google_failed`, `google_unavailable`).

---

## Step 9 — Security Hardening, Dark Mode & Cleanup [DONE]
**Goal:** Close the gaps found in the end-to-end audit and polish the UI.

- [x] `app/auth.py` & `app/routers/auth_routes.py` — `LoginAttemptLimiter` (5 failures per email / 20 per IP in 15 minutes -> `429` + `Retry-After`); tokens carry a `jti`, logout stores it in `revoked_tokens`
- [x] `app/services/pdf_parser.py` — `MAX_PDF_PAGES = 5`
- [x] `app/services/llm.py` — Prompt rule 0 (resume text is untrusted data), `"""` stripped from resume text, non-JSON `200` replies -> clean `502`
- [x] `app/services/matching.py` — `add_reciprocal_warnings()`, `remove_warnings_pointing_to()` (two-sided duplicate warnings), `find_ai_instructions()` (hidden-instruction banner), `verified_strengths()`
- [x] `app/templates/_theme_toggle.html`, `app/static/js/theme.js`, `app/static/css/app.css` — Light/dark theme from the `ch_theme` cookie and `localStorage`, applied in `<head>` (no flash), toggle on every page; animated login background
- [x] `requirements-dev.txt` (test tools split out), `.gitattributes` (LF line endings)
- [x] Tests in `tests/test_auth.py`, `tests/test_pdf_and_matching.py`, `tests/test_human_review.py`, `tests/test_pages_and_seed.py`

---

## Step 10 — Online Deployment (Render / Cloud Run + Supabase) [DONE, live test pending]
**Goal:** Run the same app online with data kept outside the container.

- [x] `app/services/storage.py` — `save_pdf()`, `read_pdf()`, `delete_pdf()`, `storage_ok()`: local `UPLOAD_DIR`, or a private Supabase Storage bucket when `SUPABASE_URL` + `SUPABASE_SECRET_KEY` are set
- [x] `app/config.py` & `app/database.py` — Supabase `postgres://` URLs use `psycopg` 3; `pool_pre_ping`; pooler-safe prepared statements; row level security enabled on Postgres tables; `TRUSTED_PROXY_HOPS`
- [x] `app/routers/auth_routes.py` — Behind proxies, the lockout uses the `X-Forwarded-For` entry written by the first trusted proxy (`TRUSTED_PROXY_HOPS`)
- [x] `app/auth.py`, `app/main.py`, `app/static/js/theme.js` — Sign-in cookie named `__session` (the only cookie Firebase Hosting forwards), theme kept in `localStorage`, `Cache-Control: private, no-store` on all non-static responses
- [x] `firebase.json` & `firebase-public/` — Hosting rewrites every path to the `candidatehub` Cloud Run service
- [x] `app/services/llm.py` & `app/services/pdf_parser.py` — Values longer than their column are dropped/shortened (Postgres enforces lengths)
- [x] `Dockerfile`, `.dockerignore`, `.gcloudignore` — Single-worker image; secrets and local data never uploaded
- [x] `README.md` — "Deploy Online" guides for Render + Supabase (free, no card) and Firebase Hosting + Cloud Run
- [ ] First deploy: `/health` reports `ok` for database and storage, sign-in works, and one fake resume uploads and downloads

