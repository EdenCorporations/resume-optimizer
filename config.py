"""Runtime settings, read from the environment each time ``Settings.load`` runs."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from src import providers

load_dotenv()

MIN_SECRET_LENGTH = 32


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gateway_api_key: str = ""
    gateway_base_url: str = "https://ai-gateway.vercel.sh/v1"
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    brave_api_key: str = ""
    firecrawl_api_key: str = ""

    redis_url: str = ""
    redis_token: str = ""
    key_encryption_secret: str = ""
    # Off by default: every provider's terms restrict lending keys in some way. See README.md.
    donations_enabled: bool = False
    key_providers: tuple[str, ...] = providers.DEFAULT_ENABLED
    cron_secret: str = ""
    production: bool = False
    on_vercel: bool = False

    # Vercel rejects request bodies above 4.5 MB, so stay below that.
    max_upload_bytes: int = 4 * 1024 * 1024
    max_pages: int = 8
    max_resume_chars: int = 30_000
    max_jd_chars: int = 15_000

    # One stage must finish well inside the 60 second function limit.
    stage_budget_seconds: float = 45.0
    attempt_timeout_seconds: float = 25.0
    max_attempts: int = 6
    max_donated_keys: int = 500

    @staticmethod
    def _providers(raw: str) -> tuple[str, ...]:
        """KEY_PROVIDERS replaces the default list. A list with no known name means Groq only, so that
        a typing mistake never switches on a company the owner did not choose."""
        asked = {name.strip().lower() for name in raw.split(",") if name.strip()}
        if not asked:
            return providers.DEFAULT_ENABLED
        return tuple(name for name in providers.BY_ID if name in asked) or ("groq",)

    @classmethod
    def load(cls) -> "Settings":
        env = os.getenv
        on_vercel = bool(env("VERCEL", ""))
        return cls(
            groq_api_key=env("GROQ_API_KEY", "").strip(),
            groq_base_url=(env("GROQ_BASE_URL", "") or cls.groq_base_url).rstrip("/"),
            gateway_api_key=(env("AI_GATEWAY_API_KEY", "") or env("VERCEL_OIDC_TOKEN", "")).strip(),
            openrouter_api_key=env("OPENROUTER_API_KEY", "").strip(),
            brave_api_key=env("BRAVE_API_KEY", "").strip(),
            firecrawl_api_key=env("FIRECRAWL_API_KEY", "").strip(),
            redis_url=(env("UPSTASH_REDIS_REST_URL", "") or env("KV_REST_API_URL", "")).strip().rstrip("/"),
            redis_token=(env("UPSTASH_REDIS_REST_TOKEN", "") or env("KV_REST_API_TOKEN", "")).strip(),
            key_encryption_secret=env("KEY_ENCRYPTION_SECRET", ""),
            donations_enabled=_flag("DONATIONS_ENABLED"),
            key_providers=cls._providers(env("KEY_PROVIDERS", "")),
            cron_secret=env("CRON_SECRET", "").strip(),
            # Every Vercel deployment runs on several instances, so in-memory
            # storage is never good enough there, previews included.
            production=on_vercel or env("APP_ENV", "").lower() == "production",
            on_vercel=on_vercel,
            max_upload_bytes=_int("MAX_UPLOAD_BYTES", cls.max_upload_bytes),
            max_pages=_int("MAX_PAGES", cls.max_pages),
        )

    @property
    def redis_configured(self) -> bool:
        return bool(self.redis_url and self.redis_token)

    @property
    def donations_blocked_reason(self) -> str:
        """Why donations are off, or an empty string when they can be accepted."""
        if not self.donations_enabled:
            return "This site does not take lent keys."
        if self.key_encryption_secret and len(self.key_encryption_secret) < MIN_SECRET_LENGTH:
            return f"KEY_ENCRYPTION_SECRET must be at least {MIN_SECRET_LENGTH} characters."
        if not self.production:
            return ""
        if not self.redis_configured:
            return "Key storage is not configured on this deployment."
        if not self.key_encryption_secret:
            return "Key encryption is not configured on this deployment."
        return ""
