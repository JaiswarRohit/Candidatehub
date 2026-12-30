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
git clone https://github.com/JaiswarRohit/Candidatehub.git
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

## Deploy Online (Render + Supabase — Free, No Credit Card)

**Render** runs the Python/FastAPI app from the `Dockerfile`; **Supabase** keeps your data persistently (Postgres database + private PDF bucket). Locally nothing changes: without these settings the app uses SQLite and `uploads/`.

**1. Supabase (database & private PDF storage)**
- Create a free project at **supabase.com** (e.g. EU West or US East). In **Storage**, create a bucket named `resumes` and keep **Public bucket OFF (Private)**.
- In **Project Settings > Data API**, turn the Data API off. The app uses SQLAlchemy directly and also enables Row Level Security on all tables on boot.
- Copy: **Connect > Direct (Connection string) > Type: URI > Method: Session pooler** (fill in your DB password), **Project URL** (`SUPABASE_URL`), and server **Secret key** (`SUPABASE_SECRET_KEY`, never `anon` or `publishable`).

**2. Render (Docker web host — no card)**
- Generate a fresh production secret locally: `python -c "import secrets; print(secrets.token_hex(32))"`.
- At **render.com**, click **+ New > Web Service**, connect `JaiswarRohit/Candidatehub` (`main`), set **Language / Runtime** to **`Docker`**, pick a region near your Supabase project (e.g. Frankfurt for `eu-west-1`), and pick the **Free** plan.
- Add Environment Variables: `APP_ENV=production`, `APP_SECRET_KEY`, `DATABASE_URL` (Session pooler string), `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `SUPABASE_BUCKET=resumes`, `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3-flash-preview`. Set Health Check Path to `/health` (`TRUSTED_PROXY_HOPS=1` is already set in `Dockerfile`).
- Open `https://<your-service>.onrender.com/health` (`database` and `storage` must both say `ok`), then **immediately** open `/login` and click **Create HR Account** to register Account #1 before locking self-registration.

---

### Alternative: Firebase Hosting + Google Cloud Run + Supabase (Blaze Plan Required)

If you prefer a `web.app` URL and have a billing card on Firebase's **Blaze** plan (monthly free quota applies; set a budget alert):

**1. Firebase CLI setup:** create a project on Blaze, install `gcloud` + `firebase-tools`, then run `gcloud auth login`, `gcloud config set project <project-id>`, `firebase login`, `firebase use --add <project-id>`.
**2. Create `cloudrun.env.yaml`** in the project folder (git-ignored and `.gcloudignore`-excluded):
```yaml
APP_ENV: production
APP_SECRET_KEY: "<new 64-char random hex secret>"
DATABASE_URL: "<Supabase session pooler string>"
SUPABASE_URL: "https://<ref>.supabase.co"
SUPABASE_SECRET_KEY: "<Supabase secret key>"
SUPABASE_BUCKET: resumes
LLM_PROVIDER: gemini
GEMINI_API_KEY: "<your key>"
TRUSTED_PROXY_HOPS: "2"
```
**3. Deploy & verify:**
```powershell
gcloud run deploy candidatehub --source . --region us-central1 --allow-unauthenticated --max-instances 1 --env-vars-file cloudrun.env.yaml
firebase deploy --only hosting
```
Open `https://<project-id>.web.app/health` and register your HR account at `/login`.

**Hosting notes**
- **Google Sign-In on `web.app`:** Firebase Hosting forwards only `__session` and drops the OAuth flow cookie, so use email/password on `web.app` (Google Sign-In works directly on Render).
- **Sleep / pause limits:** Render free sleeps after 15 min idle (~50s wake-up); Cloud Run scales to zero cleanly; Supabase pauses free projects after 7 days with zero activity; Firebase Hosting times out requests at 60s.
- Resumes contain personal data: they are stored in Supabase and sent to the configured AI provider.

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
- **Deployment (`Dockerfile`, `firebase.json`, `.dockerignore`, `.gcloudignore`):** single-worker container deployable on Render (no card) or Google Cloud Run behind Firebase Hosting; secrets and local data are never copied into the image or uploaded.
- Detailed specs and diagrams live in [docs/SRS.md](docs/SRS.md), [docs/SPEC.md](docs/SPEC.md), [docs/SRE.md](docs/SRE.md), and [docs/TASKS.md](docs/TASKS.md). PDF copies can be generated locally with `scripts/export_docs_pdf.py` (not committed).

---

## AI Tools Used
- **Antigravity & Claude (via Orca multi-agent review):** Used for step-by-step architecture planning, FastAPI/SQLite/UI implementation, security & edge-case code reviews (`skimmer`), test generation, and documentation export. Every route, validator, matching formula, and UI view was verified by automated tests and live execution.

---

## Known Limitations & Assumptions
1. **Text-based PDFs only (No OCR):** Image-only scanned PDFs or encrypted PDFs are rejected cleanly with HTTP `422` rather than returning empty or guessed data. Resumes over 5 pages are rejected too.
2. **No automated migrations (v1):** Tables are created on startup, but changes to existing tables are not migrated. Locally, delete `data/candidatehub.db` and restart; on Supabase, change the table by hand or start a fresh database.
3. **Single instance only:** Login lockout counts live in memory, so run one worker locally, on Render Free, or `--max-instances 1` on Cloud Run. Counts reset when the app restarts. If using Firebase Hosting in front of Cloud Run, the `*.run.app` address also stays reachable and requests sent there directly can fake the IP used for the per-IP limit (the per-email limit still applies).
4. **Gemini free-tier privacy & prompt injection:** Google AI Studio free-tier inputs may be used for model improvement (use synthetic/sample resumes, or a paid plan for real ones). Resume text is untrusted input: the prompt tells the AI to treat it as data only, hidden instructions are flagged to HR, and strict JSON schema parsing, quote verification, `clean_links()`, CSP headers, and HTML/DOM escaping prevent injected markup or links from executing in the HR UI.
5. **Audit log detail granularity:** `audit_logs` records which fields changed and action summaries, not full before/after field diffs.
6. **Not yet tested on a live Supabase project:** the Postgres schema and queries are checked against the Postgres dialect, and Supabase Storage calls are covered by mocked tests; run the `/health` check and one fake upload after the first deploy.
