# CandidateHub — AI-Powered Resume Screening & Recruitment Platform

CandidateHub is an internal HR recruitment workspace built with **FastAPI**, **SQLite** (local) or **Supabase Postgres** (online), and **Google Gemini**. It helps HR reviewers manage job openings, upload PDF resumes, extract candidate profiles and evidence-backed skill matches, spot likely duplicate resumes, and review or override every field manually.

> **Decision Support Only:** CandidateHub assists human review—it never automatically rejects candidates or ranks candidates as a final hiring decision.

---

## Key Features
- **HR Authentication & Access Control:** `bcrypt` password hashing, signed `HttpOnly` JWT session cookies, bootstrap-locked registration (first HR user only; subsequent HR accounts created by signed-in HR users), sign-in lockout after repeated wrong passwords, server-side logout (copied cookies stop working), plus optional **Google Sign-In (OAuth + PKCE + `.env` email allowlist)**.
- **Job Openings & Configurable Match Weights:** Create, edit, and open/close job openings with required skills, preferred skills, minimum experience, and configurable skill-coverage weights (summing to `100%`).
- **PDF Resume Processing & Guardrails:** Rejects non-`.pdf` files, missing `%PDF-` magic headers, empty/corrupted/encrypted/image-only PDFs, oversized files (`MAX_UPLOAD_MB`), and resumes longer than 5 pages, saving PDFs under UUID filenames in a private folder or private Supabase Storage bucket, never a public static mount.
- **Evidence-Grounded Gemini Extraction:** Extracts candidate details, matched vs. missing skills with verbatim resume quotes, neutral summaries, strengths/gaps, and 4–6 role-specific interview questions.
- **Quote Verification & Transparent Coverage %:** Python verifies whether each AI quote appears in the extracted PDF text (handling PDF ligatures and line-wrap hyphens) and calculates coverage % deterministically from the verified/overridden skill matrix.
- **Human Review & Audit Trail:** Inline-edit extracted candidate fields, override any skill match (`overridden_matched` / `overridden_missing` with reviewer notes), view original PDFs behind authentication, track status across 6 stages (`New`, `In Review`, `Shortlisted`, `Interview`, `On Hold`, `Archived`), and inspect every edit in `audit_logs`.
- **Likely Duplicate Detection:** Non-blocking warnings across file SHA-256, normalized text SHA-256, email, phone digits, and same-job names; warnings are kept on both candidates and update when either one is edited, dismissed, or deleted.
- **Hidden-Instruction Warning:** Resume text that tries to instruct the AI (for example white text saying "ignore previous instructions") is flagged to HR with a red banner on the candidate page.
- **Public Info Page & Dark Mode:** `/` explains the product with fake demo screenshots only; every page has a light/dark theme toggle.

---

## Prerequisites
- **Python 3.15+** (tested on Python 3.15.2 on Windows)
- A free **Google Gemini API key** from [Google AI Studio](https://aistudio.google.com) (required only for live PDF analysis; seeded demo data, search, viewing, and human edits work without an API key)

---

## Setup & Local Run Instructions

### 1. Clone & Create Virtual Environment
```powershell
git clone <your-repo-url>
cd ZzInterview_Project
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```
*(On Linux/macOS, use `.venv/bin/python` instead of `.\.venv\Scripts\python.exe`.)*

### 2. Configure Environment Variables (`.env`)
Copy `.env.example` to `.env` (**never rename or delete `.env.example`**, and never commit `.env`):
```powershell
Copy-Item .env.example .env
```
Generate a random `APP_SECRET_KEY`:
```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```
Open `.env` and set:
```env
APP_SECRET_KEY=<paste-64-char-hex-secret>
GEMINI_API_KEY=<paste-your-google-ai-studio-key>
GEMINI_MODEL=gemini-3-flash-preview
```

### 3. Seed Synthetic Demo Data (Recommended Before First Launch)
> **Important:** On a brand-new empty database, the first account created via `/api/auth/register` claims the initial HR account. Run the demo seed script (or create your first HR account) before exposing the app on a network.

```powershell
.\.venv\Scripts\python.exe scripts\seed_demo.py
```
This idempotent script creates:
- Synthetic HR login: `hr@candidatehub.local` / `CandidateHub!2026` (from `DEMO_HR_EMAIL` / `DEMO_HR_PASSWORD`)
- 3 synthetic job openings and 5 realistic synthetic PDF resumes stored in `uploads/` (plus copies in `sample_resumes/` for manual upload testing)

### 4. Start the Application
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```
Open **http://localhost:8000** in your browser: `/` is the public product info page and the HR dashboard is at `/dashboard` (matching the default Google SSO callback URI `http://localhost:8000/api/auth/google/callback`; health check at `/health` and interactive API docs at `/docs` in development).

### 5. Run Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt   # test tools (pytest, httpx)
.\.venv\Scripts\python.exe -m pytest -v
```
Tests run against isolated temporary SQLite databases and temporary upload directories (`tmp_path`) so your local `data/candidatehub.db` is never modified.

---

## Deploy Online (Google Cloud Run + Supabase)

Cloud Run runs the app from the `Dockerfile`; Supabase keeps the data (Postgres database + private PDF bucket). Locally nothing changes: without the Supabase settings the app uses SQLite and `uploads/`.

**1. Supabase (data)**
- Create a project (pick a region near your Cloud Run region). In **Storage**, create a bucket named `resumes` and keep it **private**.
- In **Project Settings > Data API**, turn the Data API off. The app does not use it, and it also enables row level security on its tables as a second lock.
- Copy: **Connect > Session pooler** connection string (fill in the database password), the **Project URL**, and a **secret key** (Project Settings > API Keys).

**2. Google Cloud (hosting)**
- Create a project and turn on billing (the pay-as-you-go plan, called Blaze in Firebase). Small apps stay inside Cloud Run's monthly free quota, but **set a budget alert** (Billing > Budgets & alerts) so a surprise shows up early.
- Install the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install), then `gcloud auth login` and `gcloud config set project <project-id>`.

**3. Settings file** — create `cloudrun.env.yaml` in the project folder. It is git-ignored and never uploaded by `gcloud`:
```yaml
APP_ENV: production
APP_SECRET_KEY: "<new random value from the command below>"
DATABASE_URL: "<Supabase session pooler string>"
SUPABASE_URL: "https://<ref>.supabase.co"
SUPABASE_SECRET_KEY: "<Supabase secret key>"
SUPABASE_BUCKET: resumes
LLM_PROVIDER: gemini
GEMINI_API_KEY: "<your key>"
```
New secret: `python -c "import secrets; print(secrets.token_hex(32))"`. Never reuse your local one.

**4. Deploy** (from the project folder; Cloud Build builds the `Dockerfile` for you, no local Docker needed):
```powershell
gcloud run deploy candidatehub --source . --region <region> --allow-unauthenticated --max-instances 1 --env-vars-file cloudrun.env.yaml
```
- `--allow-unauthenticated` makes the site reachable; the app's own login still protects all candidate data.
- `--max-instances 1` is required: login lockout counts are kept in memory.
- Open `https://<service-url>/health`: `storage` must say `ok` (it reports an error if the bucket is public or the key is wrong).

**5. Right after the first deploy, register your HR account.** On an empty database the first registration becomes HR.

**6. Optional Google Sign-In:** add `https://<service-url>/api/auth/google/callback` as a redirect URI, and add the `GOOGLE_*` keys to `cloudrun.env.yaml`, then deploy again.

Notes: Cloud Run stops the app when idle, so the first visit after a quiet period takes a few seconds. Supabase's free plan pauses a project after a week without activity. Each deploy stores a new image in Artifact Registry; delete old ones to stay inside its free storage. Resumes are personal data: they are stored in Supabase and sent to the AI provider.

## Optional: Google Sign-In (SSO) Setup
Password login works with no extra setup. To enable the **"Sign in with Google"** button on `/login`:
1. In **Google Cloud Console -> APIs & Services -> Credentials**, create an **OAuth client ID** of type **Web application**.
2. Add the authorized redirect URI: `http://localhost:8000/api/auth/google/callback` (note: `localhost` and `127.0.0.1` are treated as distinct URIs by Google).
3. Under **OAuth consent screen -> Audience**, add approved test user emails while in **Testing** mode.
4. Set these three keys in `.env` (keep real emails in `.env` only):
   ```env
   GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=your-client-secret
   GOOGLE_ALLOWED_EMAILS=recruiter@example.test,hiring.lead@example.test
   ```
**Authorization rule:** Google only proves identity. Only emails already present in `users` or listed in `GOOGLE_ALLOWED_EMAILS` can sign in; unknown Google accounts are rejected and never auto-created.

---

## Architecture & Database Schema Overview
- **API & Web Layer (`app/main.py`, `app/routers/`):** `auth_routes.py`, `google_auth_routes.py`, `job_routes.py`, `candidate_routes.py`, `page_routes.py`
- **Services (`app/services/`):**
  - `pdf_parser.py` — Upload validation, SHA-256 hashing, `pypdf` extraction (5-page limit)
  - `storage.py` — PDF storage under UUID names: local `UPLOAD_DIR`, or a private Supabase Storage bucket when `SUPABASE_URL` is set
  - `llm.py` — Gemini REST client (`x-goog-api-key` header, bounded `429`/`503` retries, lenient Pydantic JSON recovery, optional Groq/Ollama support)
  - `matching.py` — Typography-aware quote verification, deterministic skill coverage math, two-sided duplicate detection, hidden AI-instruction detection, and job-edit recalculation
- **Database (`app/models.py`, `app/database.py`):** SQLite in `WAL` mode with foreign keys enabled locally, or PostgreSQL (Supabase) when `DATABASE_URL` points there (`users`, `jobs`, `candidates`, `evaluations`, `audit_logs`, `revoked_tokens`).
- **Deployment (`Dockerfile`, `.dockerignore`, `.gcloudignore`):** single-worker container for Google Cloud Run; secrets and local data are never copied into the image or uploaded.
- Detailed specs and diagrams live in [docs/SRS.md](docs/SRS.md), [docs/SPEC.md](docs/SPEC.md), [docs/SRE.md](docs/SRE.md), and [docs/TASKS.md](docs/TASKS.md). PDF copies can be generated locally with `scripts/export_docs_pdf.py` (not committed).

---

## AI Tools Used
- **Antigravity & Claude (via Orca multi-agent review):** Used for step-by-step architecture planning, FastAPI/SQLite/UI implementation, security & edge-case code reviews (`skimmer`), test generation, and documentation export. Every route, validator, matching formula, and UI view was verified by automated tests and live execution.

---

## Known Limitations & Assumptions
1. **Text-based PDFs only (No OCR):** Image-only scanned PDFs or encrypted PDFs are rejected cleanly with HTTP `422` rather than returning empty or guessed data. Resumes over 5 pages are rejected too.
2. **No automated migrations (v1):** Tables are created on startup, but changes to existing tables are not migrated. Locally, delete `data/candidatehub.db` and restart; on Supabase, change the table by hand or start a fresh database.
3. **Single instance only:** Login lockout counts live in memory, so run one worker locally and `--max-instances 1` on Cloud Run. Counts reset when the app restarts.
4. **Gemini free-tier privacy & prompt injection:** Google AI Studio free-tier inputs may be used for model improvement (use synthetic/sample resumes, or a paid plan for real ones). Resume text is untrusted input: the prompt tells the AI to treat it as data only, hidden instructions are flagged to HR, and strict JSON schema parsing, quote verification, `clean_links()`, CSP headers, and HTML/DOM escaping prevent injected markup or links from executing in the HR UI.
5. **Audit log detail granularity:** `audit_logs` records which fields changed and action summaries, not full before/after field diffs.
6. **Not yet tested on a live Supabase project:** the Postgres schema and queries are checked against the Postgres dialect, and Supabase Storage calls are covered by mocked tests; run the `/health` check and one fake upload after the first deploy.
