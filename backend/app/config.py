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

    frontend_url: str = Field(default="http://localhost:3000")

    # --- Authentication / sessions (Phase 1, FR-01) -------------------------
    # Session (JWT) lifetime. Deliberately bounded; refresh is re-login for the
    # prototype. The signing key is derived from APP_SECRET (see effective_secret).
    access_token_expire_minutes: int = Field(default=720)  # 12 hours
    password_reset_expire_minutes: int = Field(default=30)
    email_verification_expire_minutes: int = Field(default=1440)  # 24 hours

    # --- Database (REQUIRED) ------------------------------------------------
    database_url: str = Field(
        default="postgresql+psycopg://incidentiq:incidentiq@localhost:5432/incidentiq",
    )

    @property
    def effective_database_url(self) -> str:
        """Normalize the DATABASE_URL dialect for SQLAlchemy.

        Render and other providers use ``postgres://`` which SQLAlchemy does not
        recognize — it needs ``postgresql://``.
        """
        url = self.database_url
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql+psycopg://") and self.is_production:
            url = "postgresql://" + url[len("postgresql+psycopg://"):]
        return url

    # --- Worker -------------------------------------------------------------
    worker_poll_interval_seconds: float = Field(default=5.0)
    # Stable identifier for this worker process, recorded when it claims a task so
    # the audit trail shows which worker ran what (FR-34). Defaults to host+pid.
    worker_id: str = Field(default="")

    # --- Investigation execution budgets (Phase 3, FR-13, §6.8, NFR-13) -----
    # Per-investigation ceilings the orchestrator enforces so a run cannot loop or
    # spend unboundedly. Copied onto each Investigation row at creation.
    investigation_max_iterations: int = Field(default=10)
    investigation_max_model_calls: int = Field(default=20)
    investigation_max_tool_calls: int = Field(default=30)
    investigation_max_duration_seconds: int = Field(default=300)
    # Default bounded retries for a transient task failure (FR-35, NFR-03).
    agent_task_max_retries: int = Field(default=2)

    # --- AI provider: Gemini (optional) -------------------------------------
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-2.5-flash")

    # --- Monitoring: Sentry (optional) --------------------------------------
    sentry_webhook_secret: str = Field(default="")
    sentry_auth_token: str = Field(default="")

    # --- Source control: GitHub (optional) ----------------------------------
    github_token: str = Field(default="")

    # --- Risk assessment (Phase 5, FR-39/40, §4.7) --------------------------
    # Configurable factor weights (must total 100). Each is an integer
    # percentage. The engine validates the sum at calculation time.
    risk_weight_service_criticality: int = Field(default=25)
    risk_weight_user_impact: int = Field(default=25)
    risk_weight_error_rate: int = Field(default=20)
    risk_weight_availability_impact: int = Field(default=15)
    risk_weight_incident_duration: int = Field(default=10)
    risk_weight_dependency_impact: int = Field(default=5)

    # Priority thresholds — each is the lower bound of that tier's score range.
    risk_threshold_p1: int = Field(default=85)   # P1 Critical: 85–100
    risk_threshold_p2: int = Field(default=65)   # P2 High:     65–84
    risk_threshold_p3: int = Field(default=40)   # P3 Medium:   40–64
    # P4 Low: 0–39 (implicit — anything below P3 threshold)

    # Missing-data policy: "redistribute" | "midpoint" | "zero"
    risk_missing_data_policy: str = Field(default="redistribute")

    # Bumped when weight/threshold configuration changes so historical
    # assessments record which config produced them (NFR-15).
    risk_config_version: str = Field(default="1.0.0")

    # --- Anomaly detection (Phase 9, FR-30, §4.5, §13.3) --------------------
    anomaly_threshold: float = Field(default=2.0)
    anomaly_baseline_window_hours: int = Field(default=168)  # 7 days
    anomaly_min_baseline_points: int = Field(default=24)

    # --- Cloudinary (optional) — set all three to use cloud avatar storage ---
    cloudinary_cloud_name: str = Field(default="")
    cloudinary_api_key: str = Field(default="")
    cloudinary_api_secret: str = Field(default="")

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
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    # Fixed, non-secret development fallback used ONLY when APP_SECRET is blank in
    # a non-production environment. This keeps the local demo runnable with zero
    # configuration (AC-20, NFR-08) while production is forced to set a real
    # secret (see validate_required). It is not a credential — it protects
    # nothing in a throwaway local database.
    _DEV_SECRET_FALLBACK = "incidentiq-dev-insecure-secret-change-me"

    @property
    def effective_secret(self) -> str:
        """The key material used to sign session tokens and derive the
        integration-credential encryption key. Never returned to the browser."""
        return self.app_secret or self._DEV_SECRET_FALLBACK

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

    @property
    def cloudinary_configured(self) -> bool:
        return bool(self.cloudinary_cloud_name and self.cloudinary_api_key and self.cloudinary_api_secret)

    @property
    def risk_weights(self) -> dict[str, int]:
        """Factor name → integer weight (should total 100)."""
        return {
            "service_criticality": self.risk_weight_service_criticality,
            "user_impact": self.risk_weight_user_impact,
            "error_rate": self.risk_weight_error_rate,
            "availability_impact": self.risk_weight_availability_impact,
            "incident_duration": self.risk_weight_incident_duration,
            "dependency_impact": self.risk_weight_dependency_impact,
        }

    @property
    def risk_thresholds(self) -> dict[str, int]:
        """Priority tier → lower bound of its score range."""
        return {
            "P1": self.risk_threshold_p1,
            "P2": self.risk_threshold_p2,
            "P3": self.risk_threshold_p3,
        }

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
        # Phase 1 introduces authentication. A real APP_SECRET is mandatory in
        # production so session tokens and credential encryption are not keyed on
        # the public dev fallback (FR-01, §8.2). Local/dev runs stay zero-config.
        if self.is_production and not self.app_secret:
            problems.append("APP_SECRET is required when APP_ENV=production.")
        return problems


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings accessor used across the app and worker."""
    return Settings()
