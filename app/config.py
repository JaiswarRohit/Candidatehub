"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SECRET_PLACEHOLDER = "change-me-to-a-random-32-byte-secret"

# Load local .env if present; real environment variables still take precedence.
load_dotenv(ROOT_DIR / ".env", override=False)


def _resolve_path(raw_path: str) -> Path:
    """Resolve relative storage paths relative to the repository root."""
    path = Path(raw_path)
    return path if path.is_absolute() else (ROOT_DIR / path).resolve()


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for CandidateHub."""

    app_env: str
    app_secret_key: str
    access_token_expire_hours: int
    allow_self_registration: bool
    database_url: str
    upload_dir: Path
    max_upload_mb: int
    llm_provider: str
    gemini_api_key: str
    gemini_model: str
    groq_api_key: str
    groq_model: str
    ollama_base_url: str
    ollama_model: str
    google_client_id: str = ""
    google_client_secret: str = ""
    google_allowed_emails: frozenset[str] = frozenset()
    supabase_url: str = ""
    supabase_secret_key: str = ""
    supabase_bucket: str = "resumes"
    trusted_proxy_hops: int = 0

    @property
    def uses_supabase_storage(self) -> bool:
        return bool(self.supabase_url and self.supabase_secret_key)

    @property
    def is_google_sso_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def is_default_secret(self) -> bool:
        return not self.app_secret_key or self.app_secret_key == DEFAULT_SECRET_PLACEHOLDER

    def is_llm_configured(self) -> bool:
        """Check if the active LLM provider has credentials or endpoint configured."""
        provider = self.llm_provider.lower()
        if provider == "gemini":
            return bool(self.gemini_api_key.strip())
        if provider == "groq":
            return bool(self.groq_api_key.strip())
        if provider == "ollama":
            return bool(self.ollama_base_url.strip())
        return False


def _encode_raw_password(db_url: str) -> str:
    """Percent-encode a password pasted raw into the URL (e.g. Supabase's string with '@' or '/' in it).

    The host follows the last '@'; an '@', '/', '?' or '#' before it can only be part of a raw password.
    """
    scheme, sep, rest = db_url.partition("://")
    userinfo, at, host_and_path = rest.rpartition("@")
    if not sep or not at or not any(ch in userinfo for ch in "@/?#"):
        return db_url
    user, colon, password = userinfo.partition(":")
    return f"{scheme}://{user}{colon}{quote(password, safe='')}@{host_and_path}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Build and cache application settings from environment variables."""
    raw_db_url = os.getenv("DATABASE_URL", "sqlite:///./data/candidatehub.db").strip()
    # Normalize relative sqlite paths so running from any working directory works cleanly.
    if raw_db_url.startswith("sqlite:///./"):
        rel = raw_db_url.removeprefix("sqlite:///./")
        abs_db = (ROOT_DIR / rel).resolve()
        raw_db_url = f"sqlite:///{abs_db.as_posix()}"
    # Supabase hands out postgres:// or postgresql:// URLs; use the installed psycopg 3 driver for both.
    for prefix in ("postgres://", "postgresql://"):
        if raw_db_url.startswith(prefix):
            raw_db_url = "postgresql+psycopg://" + raw_db_url.removeprefix(prefix)
    raw_db_url = _encode_raw_password(raw_db_url)

    return Settings(
        app_env=os.getenv("APP_ENV", "development").strip(),
        app_secret_key=os.getenv("APP_SECRET_KEY", DEFAULT_SECRET_PLACEHOLDER).strip(),
        access_token_expire_hours=int(os.getenv("ACCESS_TOKEN_EXPIRE_HOURS", "24")),
        allow_self_registration=os.getenv("ALLOW_SELF_REGISTRATION", "false").strip().lower()
        in {"1", "true", "yes"},
        database_url=raw_db_url,
        upload_dir=_resolve_path(os.getenv("UPLOAD_DIR", "./uploads").strip()),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "10")),
        llm_provider=os.getenv("LLM_PROVIDER", "gemini").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3-flash-preview").strip(),
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip(),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip(),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1").strip(),
        google_client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
        google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
        google_allowed_emails=frozenset(
            e.strip().lower() for e in os.getenv("GOOGLE_ALLOWED_EMAILS", "").split(",") if e.strip()
        ),
        supabase_url=os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
        supabase_secret_key=os.getenv("SUPABASE_SECRET_KEY", "").strip(),
        supabase_bucket=os.getenv("SUPABASE_BUCKET", "resumes").strip() or "resumes",
        trusted_proxy_hops=max(0, int(os.getenv("TRUSTED_PROXY_HOPS", "0").strip() or "0")),
    )
