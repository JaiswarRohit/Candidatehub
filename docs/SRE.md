# CandidateHub — Site Reliability Engineering (SRE) & Operations Guide

## 1. Reliability Principles
CandidateHub integrates an external LLM API (`Gemini`) and processes untrusted PDF uploads on top of a local SQLite database. Reliability focuses on three core ideas:
1. **Graceful degradation:** If the Gemini API is down, misconfigured, or rate-limited (`429`), HR users can still log in, manage jobs, search/filter candidates, view stored PDFs, edit fields, and update statuses without disruption.
2. **Fail-closed security:** Unauthenticated requests never access candidate records, evaluations, or PDF files. Secrets stay strictly server-side.
3. **No silent corruption:** Failed PDF parses or invalid LLM JSON never insert half-baked candidate records into SQLite.

---

## 2. Health Checks & Observability
### Readiness Endpoint (`GET /health`)
- Unauthenticated lightweight endpoint for uptime checks and local smoke testing.
- Checks:
  1. SQLite database connectivity (`SELECT 1`)
  2. `UPLOAD_DIR` exists and is writable
  3. Whether `LLM_PROVIDER` has a key/URL configured (returns boolean `llm_configured: true/false` — **never** returns secret values)
- Returns HTTP `200` when DB and storage are healthy, or `503` if the database or disk storage check fails.

### Structured Application Logging
- Standard Python `logging` configured at startup (`INFO` default) with timestamps, HTTP method, path, status code, and latency in ms.
- **PII / Secret Scrubbing Rule:** Logs must never print `GEMINI_API_KEY`, `APP_SECRET_KEY`, user passwords, JWT tokens, or full resume text. Log candidate IDs and error reasons only.

---

## 3. External LLM API Resilience
### Timeouts & Bounded Retries
- Every outbound HTTP request to Gemini (or optional Groq/Ollama) enforces an explicit connect/read timeout (e.g., `timeout=(10, 45)` seconds) so worker threads never hang indefinitely.
- Transient `429 Too Many Requests` or `503 Service Unavailable` responses perform at most **1–2 short retries** with exponential backoff (e.g., 1s, 2s), respecting free-tier rate limits without stalling the browser request beyond ~60s.
- Non-retryable `400` / `401` / `403` / `404` responses fail fast and return a clear actionable error message to the UI.

### Schema & Output Validation
- Gemini is prompted to return strict JSON (`responseMimeType: "application/json"`).
- Responses are parsed and validated against Pydantic models (`LLMResumeAnalysis`).
- Missing optional candidate fields default cleanly to `null` or `[]` rather than raising crashes; completely malformed JSON raises a clean `502 Bad Gateway` error without leaving orphan PDF files on disk.

---

## 4. Storage, Upload Safety & Database Integrity
### PDF Upload Guardrails
- **Size limit:** Reject uploads over `MAX_UPLOAD_MB` (default `10 MB`) with HTTP `413` before writing permanently to disk.
- **Type & magic-byte validation:** Require `.pdf` filename extension AND verify file contents begin with `%PDF-` magic header.
- **Path traversal prevention:** Uploaded files are never stored under user-supplied filenames. Each file is saved under `UPLOAD_DIR` with a generated UUID filename (`<uuid>.pdf`), while the original display filename is stored separately in SQLite.
- **Orphan cleanup:** If text extraction (`pypdf`) fails, the PDF contains zero selectable text (scanned image PDF), or the DB/LLM transaction aborts, the newly saved PDF file is deleted immediately in a cleanup block.
- **Protected serving:** `UPLOAD_DIR` is never mounted as a public static directory; PDFs are served only via authenticated `GET /api/candidates/{id}/pdf`.

### SQLite Configuration & Concurrency
- Enable `PRAGMA foreign_keys = ON` on every connection so relational integrity is enforced at the database layer.
- Enable `PRAGMA journal_mode = WAL` and `PRAGMA busy_timeout = 5000` so concurrent read queries (dashboard/search) do not immediately fail with `database is locked` while a candidate evaluation writes.
- Use explicit SQLAlchemy session rollback on exceptions.

### Backup & Recovery
- Since state lives in `data/candidatehub.db` and `uploads/`, consistent backups can be taken using SQLite's online backup API (or copying after stopping Uvicorn) paired with `uploads/`.

---

## 5. Security Controls
- **Passwords:** Hashed with `bcrypt` (cost factor default `12`), capped at 72 UTF-8 bytes on registration, and verified against a dummy bcrypt hash on unknown login emails to reduce timing leaks; never stored or logged in plaintext.
- **Registration Guard:** Once the initial HR account exists, `/api/auth/register` requires an authenticated HR session (unless `ALLOW_SELF_REGISTRATION=true` is explicitly configured). **First-run note:** On a completely empty database, whoever registers first claims the initial HR account—run `scripts/seed_demo.py` (or create your HR account) before exposing the app on a shared network.
- **Sessions:** Signed HS256 JWT (`exp` and `sub` required) stored in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` flag enabled automatically when running in production HTTPS).
- **Startup secret check:** Warn loudly in logs if `APP_SECRET_KEY` is still the placeholder default from `.env.example`, and fail fast with `RuntimeError` in `APP_ENV=production`.
- **API Docs Exposure:** `/docs`, `/redoc`, and `/openapi.json` are enabled in `development` for debugging and automatically disabled (`404`) when `APP_ENV=production`.
- **Google Sign-In (optional):** Enabled only when `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set. Google proves identity, not authorization: only existing HR users or emails in `GOOGLE_ALLOWED_EMAILS` get a session, and unknown Google accounts are never auto-created. The flow uses a random `state` plus PKCE in a signed 5-minute `HttpOnly` cookie, and requires `email_verified`, the Google issuer, our client ID as audience, and an unexpired token. The ID token signature is not re-verified because it is received directly from Google's token endpoint over TLS, authenticated with the client secret (allowed by Google's OpenID Connect docs).
- **v1 Auth Limitation:** Single-process v1 does not enforce per-IP login attempt rate limiting inside FastAPI; deploy behind a reverse proxy rate limiter for internet-facing use.

---

## 6. Operations Runbook (Common Failure Modes)

| Symptom | Likely Cause | Operator Action |
| :--- | :--- | :--- |
| Upload returns `503: GEMINI_API_KEY not configured` | Missing key in `.env` | Create `.env` from `.env.example`, add free Gemini key from Google AI Studio, restart Uvicorn |
| Upload returns `429: LLM rate limit reached` | Exceeded Gemini free-tier RPM/TPM/RPD | Wait 30–60s and retry, or switch `GEMINI_MODEL` in `.env` to `gemini-3.5-flash-lite` |
| Upload returns `422: PDF contains no extractable text` | Scanned/image-only or encrypted PDF | Ask candidate for a text-based PDF (OCR is intentionally out of scope in v1; documented in README) |
| Requests redirect to `/login` or return `401` | Session expired or unauthenticated | Sign back in at `/login` |
| `database is locked` during heavy testing | Multiple parallel writers on SQLite | Check `WAL` mode active in `/health` / logs; for multi-user prod scale, swap `DATABASE_URL` to PostgreSQL |
