# CandidateHub — Software Requirements Specification (SRS)

## 1. Introduction

### 1.1 Purpose
This document defines the functional, non-functional, security, and acceptance requirements for **CandidateHub**, an internal HR resume-screening and recruitment decision-support application.

### 1.2 Product Scope
CandidateHub helps HR reviewers organize job openings, upload candidate resumes in PDF format, extract structured candidate details using Google Gemini, compare candidate skills against job requirements with exact resume evidence, and manually review, correct, and track application statuses.

**Scope boundary:** CandidateHub is strictly a **human-in-the-loop decision-support tool**. It does not make automated hiring or rejection decisions, and it does not rank candidates into an automated final hiring order.

### 1.3 Target Users & Definitions
- **HR Reviewer (Authenticated User):** Internal recruiter or hiring coordinator who creates jobs, uploads resumes, verifies/corrects extracted profiles, overrides skill matches, updates application status, and logs notes.
- **Unauthenticated Visitor:** Anyone without a valid HR session; restricted to `/login` and `/health`.
- **Skill Coverage %:** Deterministic percentage calculated from matched required and preferred skills using configurable job weights.

---

## 2. Overall Description

### 2.1 System Context
CandidateHub runs as a FastAPI web application backed by SQLite locally or PostgreSQL (Supabase) online (via SQLAlchemy), with uploaded PDFs on local disk or in a private Supabase Storage bucket, serving a clean HTML/CSS/JavaScript HR interface directly from the server. Outbound AI calls go strictly from the backend to the configured LLM API (`gemini` by default).

### 2.2 Operating Environment
- Runtime: Python 3.15+ (Windows / Linux / macOS)
- Database: SQLite 3 locally (WAL mode, foreign keys enforced) or PostgreSQL (Supabase) online
- Hosting: Docker container (single instance) on Render, Google Cloud Run / Firebase Hosting, or any host that runs the `Dockerfile`
- Browser: Any modern desktop browser (Chrome, Edge, Firefox)

### 2.3 Design Constraints & Policies
1. **No Automated Decisions:** No auto-reject thresholds, no pass/fail labels, and no default ranking leaderboard by AI score.
2. **Synthetic Data Only (Challenge Policy):** Demo and test runs use synthetic candidate resumes and fictional job openings; real personal PII must not be committed.
3. **Server-Side Secrets Only:** API keys (`GEMINI_API_KEY`, `APP_SECRET_KEY`) reside only in `.env` and never appear in client-side JS, templates, or Git history.

### 2.4 Assumptions & Dependencies
- Uploaded resumes are text-selectable PDFs (image-only scanned PDFs without OCR are rejected clearly with HTTP `422` rather than returning empty/hallucinated output).
- Live AI extraction requires a valid `GEMINI_API_KEY` (or configured `groq`/`ollama` provider); all search, viewing, editing, status, and override features operate independently if the LLM API is unavailable.

### 2.5 End-to-End Application Flow

```mermaid
flowchart TD
    A["HR User Opens App"] --> B{"Authenticated Session?"}
    B -- "No" --> C["Login / Register (/login)"]
    C --> B
    B -- "Yes" --> D["HR Dashboard & Jobs (/jobs)"]
    D --> E["Create or Select Job Opening (Skills & Weights)"]
    E --> F["Upload PDF Resume"]
    F --> G{"Valid PDF <= 10MB & Extractable Text?"}
    G -- "No" --> H["Return 413/422 Error & Cleanup Temp File"]
    G -- "Yes" --> I["Compute File & Text SHA-256 + Check Duplicates"]
    I --> J["Call Gemini API (Structured JSON + Evidence Quotes)"]
    J --> K{"Valid JSON & API OK?"}
    K -- "No (429/502/503)" --> L["Return Actionable Error & Cleanup Temp File"]
    K -- "Yes" --> M["Verify Evidence Quotes + Calculate Deterministic Coverage %"]
    M --> N["Save Candidate, Evaluation & Duplicate Warnings (Status: New)"]
    N --> O["Human Review Workspace (/candidates/id)"]
    O --> P["HR Inspects Resume, Edits Fields & Overrides Skill Matches"]
    P --> Q["Recalculate Coverage % & Write Audit Log"]
    Q --> R["HR Manually Sets Status (Shortlisted / Interview / On Hold / Archived)"]
```

---

## 3. Functional Requirements

| ID | Requirement | Description & Validation Rules | Priority |
| :--- | :--- | :--- | :--- |
| **FR-1** | **HR Authentication & Access Control** | First HR user bootstraps via `/api/auth/register` (on a fresh DB, initialize/seed your HR account before exposing the app); once a user exists, registration requires an authenticated HR session (unless `ALLOW_SELF_REGISTRATION=true`). Passwords use bcrypt (<= 72 UTF-8 bytes). Valid login sets an `HttpOnly` JWT cookie (`exp` + `sub` + `jti` required). All app pages (except `/login` and the public product info page at `/`, which shows only static content and fake demo screenshots, never candidate data; the dashboard lives at `/dashboard`), API endpoints (except `/health` and `/api/auth/login`), and candidate PDFs require authentication (`401` / redirect). | Core |
| **FR-2** | **HR Dashboard** | Displays summary counts of open jobs, total candidates, candidates grouped by status, duplicate alerts needing review, and recent uploads. | Core |
| **FR-3** | **Job Openings CRUD** | HR can create, view, edit, and open/close job openings with title, department, location, employment type, minimum years of experience, required skills, preferred skills, and configurable match weights (`required_weight + preferred_weight == 100`). | Core |
| **FR-4** | **PDF Resume Upload & Validation** | Accepts `.pdf` uploads up to `MAX_UPLOAD_MB` (10 MB) and at most 5 pages (longer PDFs get `422`). Validates `.pdf` extension, `%PDF-` magic header, and extractable non-empty text via `pypdf`. Stores safely with UUID filename (local folder or private Supabase bucket; display names over 255 characters are shortened); deletes the stored file if parsing/LLM fails. | Core |
| **FR-5** | **Candidate Detail Extraction** | Extracts `full_name`, `email`, `phone`, `location`, `links`, `total_experience_years`, `experience_entries`, `education`, and `extracted_skills` via Gemini strict JSON output. Missing details remain `null` / `[]` (no guessing); contact values longer than their database column are dropped for HR to fill in. | Core |
| **FR-6** | **Skill Comparison & Evidence Grounding** | Compares candidate skills against job `required_skills` and `preferred_skills`. Lists matched and missing skills. Every matched skill includes a verbatim `evidence_quote` from the resume, checked by backend string matching (`evidence_verified`). | Core |
| **FR-7** | **Candidate Profile & Status Tracking** | Displays full candidate profile alongside raw resume text / PDF preview. HR manually sets `application_status` (`New`, `In Review`, `Shortlisted`, `Interview`, `On Hold`, `Archived`) and saves private HR review notes. | Core |
| **FR-8** | **Search & Filtering** | Filters candidates by `job_id`, `status`, `skill`, and keyword query `q` (searching name, email, location, and resume text). Default order is newest first (`created_at DESC`). | Core |
| **FR-9** | **Evaluation Summary with Evidence** | Generates a neutral, readable narrative summary highlighting evidence-backed strengths and missing gaps without recommending "Hire" or "Reject". | Core |
| **FR-10** | **Human Review & Field/Match Correction** | HR can inline-edit any extracted field and manually override any job skill match (`overridden_matched` / `overridden_missing` with `source="human_verified"`) with an optional reviewer note. Updates flag `human_corrected` / `human_reviewed`, record an `AuditLog` entry, and recompute match metrics. | Core / Acceptance |
| **FR-11** | **Transparent Configurable Skills-Match %** | Computes skill coverage deterministically in Python from verified/overridden skill statuses and job weights, displaying the exact breakdown (`X/Y required`, `A/B preferred`, formula text). | Bonus |
| **FR-12** | **Duplicate Detection & Interview Questions** | Detects likely duplicate resumes using file SHA-256, normalized text SHA-256, email/phone, and name overlap, showing non-blocking warnings on both candidates; dismissing, editing, or deleting either one updates the other. Generates 4–6 role-specific interview questions targeting resume claims and skill gaps. | Bonus |

---

## 4. Non-Functional Requirements

- **NFR-1 Security & Privacy:** Passwords hashed with `bcrypt`; sign-in is blocked for 15 minutes after 5 failed attempts per email or 20 per client IP (`429`); logout revokes the session token server-side (`revoked_tokens`), so a copied cookie stops working; JWT tokens stored in `HttpOnly`, `SameSite=Lax` cookies; PDFs served only through authenticated `GET /api/candidates/{id}/pdf`; no PII or API keys written to application logs; resume text that tries to instruct the AI is flagged to HR; on Supabase the PDF bucket must be private (checked by `/health`) and tables have row level security enabled.
- **NFR-2 Reliability & Error Handling:** Outbound Gemini API calls use explicit timeouts (`10s` connect, `45s` read) and bounded retries on `429`/`503`. Invalid inputs return clear `400`/`422`/`413` responses; SQLite runs in WAL mode with foreign keys enabled; Postgres connections are checked before use.
- **NFR-3 Explainability & Auditability:** Every AI match links to verbatim evidence; overrides and edits are persisted in `audit_logs` with user ID and timestamp.
- **NFR-4 Maintainability:** Clean separation between API routers, services (`pdf_parser`, `storage`, `llm`, `matching`), ORM models, and UI templates/scripts; full automated `pytest` coverage across auth, validation, matching math, and human corrections.

---

## 5. Acceptance Criteria Matrix

| Acceptance ID | Criterion (from Challenge Brief) | Verification Method |
| :--- | :--- | :--- |
| **AC-1** | HR can create a job and upload a PDF resume | Automated test + live UI test creating a job and uploading a synthetic `.pdf` |
| **AC-2** | Extracted fields can be reviewed and corrected | `PATCH /api/candidates/{id}` and `PATCH /api/candidates/{id}/evaluation` persist edits and mark human verification |
| **AC-3** | Skill matches show evidence used and identify missing requirements | Evaluation displays verbatim resume quotes (`evidence_verified`) alongside explicit missing skills list |
| **AC-4** | Candidate data is accessible only to authorized users | Unauthenticated calls to `/api/candidates`, `/api/jobs`, and `/api/candidates/{id}/pdf` return `401`; HTML routes redirect to `/login` |
| **AC-5** | Tool presents decision support only and does not auto-reject or rank candidates | No auto-reject logic exists; default listing sorts chronologically; match % is explicitly labeled advisory skill coverage |
