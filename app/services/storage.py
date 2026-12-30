"""Where uploaded resume PDFs are kept: the local upload folder, or a private Supabase Storage bucket."""

from __future__ import annotations

import re
import uuid

import requests

from app.config import Settings

_STORED_NAME = re.compile(r"[0-9a-f]{32}\.pdf")  # only names save_pdf creates; blocks path tricks
SUPABASE_TIMEOUT_SECONDS = 30


class StorageError(Exception):
    """Raised when the PDF store cannot be reached or refuses a request."""


def _check_name(name: str) -> str:
    if not _STORED_NAME.fullmatch(name or ""):
        raise StorageError("Invalid stored PDF name.")
    return name


def _supabase_headers(settings: Settings) -> dict[str, str]:
    key = settings.supabase_secret_key
    return {"apikey": key, "Authorization": f"Bearer {key}"}


def _supabase_object(method: str, name: str, settings: Settings, **kwargs) -> requests.Response:
    url = f"{settings.supabase_url}/storage/v1/object/{settings.supabase_bucket}/{name}"
    headers = {**_supabase_headers(settings), **kwargs.pop("headers", {})}
    try:
        return requests.request(method, url, headers=headers, timeout=SUPABASE_TIMEOUT_SECONDS, **kwargs)
    except requests.RequestException as exc:
        raise StorageError("PDF storage is unreachable.") from exc


def save_pdf(content: bytes, settings: Settings) -> str:
    """Store the PDF under a random name and return that name."""
    name = f"{uuid.uuid4().hex}.pdf"
    if settings.uses_supabase_storage:
        resp = _supabase_object("POST", name, settings, data=content, headers={"Content-Type": "application/pdf"})
        if resp.status_code != 200:
            raise StorageError(f"PDF storage refused the upload (HTTP {resp.status_code}).")
    else:
        settings.upload_dir.mkdir(parents=True, exist_ok=True)
        (settings.upload_dir / name).write_bytes(content)
    return name


def read_pdf(name: str, settings: Settings) -> bytes | None:
    """Return the stored PDF bytes, or None when the file is gone."""
    _check_name(name)
    if settings.uses_supabase_storage:
        resp = _supabase_object("GET", name, settings)
        if resp.status_code == 200:
            return resp.content
        if resp.status_code in (400, 404):  # Storage answers 400 "not_found" for missing objects
            return None
        raise StorageError(f"PDF storage error (HTTP {resp.status_code}).")
    path = settings.upload_dir / name
    return path.read_bytes() if path.is_file() else None


def delete_pdf(name: str, settings: Settings) -> None:
    """Remove a stored PDF during cleanup; never raises, so a cleanup step cannot hide the real error."""
    try:
        _check_name(name)
        if settings.uses_supabase_storage:
            _supabase_object("DELETE", name, settings)
        else:
            (settings.upload_dir / name).unlink(missing_ok=True)
    except (StorageError, OSError):
        pass


def storage_ok(settings: Settings) -> bool:
    """Health check: the local folder is writable, or the Supabase bucket exists and is private."""
    if settings.uses_supabase_storage:
        try:
            resp = requests.get(
                f"{settings.supabase_url}/storage/v1/bucket/{settings.supabase_bucket}",
                headers=_supabase_headers(settings),
                timeout=10,
            )
            return resp.status_code == 200 and resp.json().get("public") is False
        except (requests.RequestException, ValueError):
            return False
    try:
        settings.upload_dir.mkdir(parents=True, exist_ok=True)
        probe = settings.upload_dir / f".probe-{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False
