"""Environment configuration loading and validation (Phase 0, task 6).

All secrets stay server-side (NFR-01, SRS §8.2). The settings object is the
single place env vars are read; nothing here is ever serialized to the browser.

Design choices for Phase 0:
  - DATABASE_URL is the only value required to boot and ships with a default
    that matches the bundled docker-compose Postgres, so the skeleton runs with
    zero manual configuration (AC-20, NFR-08).
  - Provider credentials (Gemini / Sentry / GitHub / Slack / SMTP) are OPTIONAL
    so the system is demonstrable without live providers (SRS §8.1). Code should
    branch on `settings.<provider>_configured` rather than assuming presence.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo-root `.env` resolved relative to this file, so loading works no matter
# which directory the API or worker process is launched from.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Core application ---------------------------------------------------
    app_env: str = Field(default="development")
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)
    frontend_origins: str = Field(default="http://localhost:3000")
    app_secret: str = Field(default="")

    # --- Database (REQUIRED) ------------------------------------------------
    database_url: str = Field(
        default="postgresql+psycopg://incidentiq:incidentiq@localhost:5432/incidentiq",
    )

    # --- Worker -------------------------------------------------------------
    worker_poll_interval_seconds: float = Field(default=5.0)

    # --- AI provider: Gemini (optional) -------------------------------------
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-2.5-flash")

    # --- Monitoring: Sentry (optional) --------------------------------------
    sentry_webhook_secret: str = Field(default="")
    sentry_auth_token: str = Field(default="")

    # --- Source control: GitHub (optional) ----------------------------------
    github_token: str = Field(default="")

    # --- Notifications (optional, Phase 8) ----------------------------------
    slack_bot_token: str = Field(default="")
    slack_signing_secret: str = Field(default="")
    smtp_host: str = Field(default="")
    smtp_port: str = Field(default="")
    smtp_username: str = Field(default="")
    smtp_password: str = Field(default="")
    smtp_from_address: str = Field(default="")

    # --- Derived helpers ----------------------------------------------------
    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.frontend_origins.split(",") if o.strip()]

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def sentry_configured(self) -> bool:
        return bool(self.sentry_webhook_secret)

    @property
    def github_configured(self) -> bool:
        return bool(self.github_token)

    @property
    def slack_configured(self) -> bool:
        return bool(self.slack_bot_token and self.slack_signing_secret)

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host)

    def provider_status(self) -> dict[str, bool]:
        """Booleans only — NEVER the secret values (NFR-01)."""
        return {
            "gemini": self.gemini_configured,
            "sentry": self.sentry_configured,
            "github": self.github_configured,
            "slack": self.slack_configured,
            "smtp": self.smtp_configured,
        }

    def validate_required(self) -> list[str]:
        """Return a list of human-readable problems with required config.

        Phase 0 requires only DATABASE_URL. Provider keys are intentionally
        optional (SRS §8.1). Returns an empty list when configuration is valid.
        """
        problems: list[str] = []
        if not self.database_url:
            problems.append("DATABASE_URL is required but not set.")
        return problems


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings accessor used across the app and worker."""
    return Settings()
