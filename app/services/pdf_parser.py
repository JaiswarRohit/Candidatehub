"""Safe PDF upload validation, hashing, and text extraction (storage lives in app.services.storage)."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

from pypdf import PdfReader

MIN_EXTRACTABLE_CHARS = 20
MAX_PDF_PAGES = 5  # resumes are short; also stops a huge PDF from tying up the server


class PDFValidationError(Exception):
    """Raised when an uploaded PDF fails type, size, or text-extraction checks."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def compute_file_sha256(content: bytes) -> str:
    """Return hex SHA-256 digest of raw PDF bytes."""
    return hashlib.sha256(content).hexdigest()


def compute_text_sha256(text: str) -> str:
    """Return hex SHA-256 digest of whitespace- and case-normalized resume text."""
    normalized = " ".join(text.split()).lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def validate_pdf_upload(filename: str | None, content: bytes, max_bytes: int) -> str:
    """Validate filename extension, non-empty size, max byte cap, and %PDF- magic header."""
    safe_name = Path(filename or "").name.strip()
    if not safe_name.lower().endswith(".pdf"):
        raise PDFValidationError(422, "Only .pdf resume files are accepted.")

    if not content:
        raise PDFValidationError(422, "Uploaded PDF file is empty.")

    if len(content) > max_bytes:
        max_mb = max(1, max_bytes // (1024 * 1024))
        raise PDFValidationError(413, f"PDF exceeds maximum allowed size of {max_mb} MB.")

    stripped_header = content.lstrip(b"\xef\xbb\xbf\r\n\t ")
    if not stripped_header.startswith(b"%PDF-"):
        raise PDFValidationError(422, "File content is not a valid PDF document (%PDF- header missing).")

    if len(safe_name) > 255:  # column limit; Postgres rejects longer values instead of storing them
        safe_name = safe_name[:251] + ".pdf"
    return safe_name


def extract_text_from_pdf(content: bytes) -> str:
    """Extract clean page-by-page text from a PDF; reject encrypted, image-only or over-long files."""
    try:
        reader = PdfReader(io.BytesIO(content))
    except Exception:  # pypdf raises many types for broken files
        raise PDFValidationError(422, "Could not parse PDF file. It may be corrupted.")

    if reader.is_encrypted:
        try:
            decrypt_result = reader.decrypt("")
            if decrypt_result == 0:
                raise PDFValidationError(
                    422, "PDF is password-protected. Please upload an unlocked PDF."
                )
        except PDFValidationError:
            raise
        except Exception:
            raise PDFValidationError(
                422, "PDF is encrypted or password-protected. Please upload an unlocked PDF."
            )

    try:
        page_count = len(reader.pages)
    except Exception:
        raise PDFValidationError(422, "Could not parse PDF file. It may be corrupted.")
    if page_count > MAX_PDF_PAGES:
        raise PDFValidationError(
            422, f"Resume has {page_count} pages; the limit is {MAX_PDF_PAGES}. Please upload a shorter PDF."
        )

    pages_text: list[str] = []
    for page in reader.pages:
        try:
            raw_page = page.extract_text() or ""
        except Exception:
            raw_page = ""
        cleaned_lines = [line.rstrip() for line in raw_page.splitlines() if line.strip()]
        if cleaned_lines:
            pages_text.append("\n".join(cleaned_lines))

    combined = "\n\n".join(pages_text).strip()
    non_ws_len = len("".join(combined.split()))
    if non_ws_len < MIN_EXTRACTABLE_CHARS:
        raise PDFValidationError(
            422,
            "PDF contains no selectable text (it may be a scanned image). Please upload a text-based PDF.",
        )

    return combined
