"""Application configuration loaded from environment variables via Pydantic Settings."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for Fiscal Payroll Tracker."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = Field(default="Fiscal Payroll Tracker")
    app_env: Literal["development", "staging", "production", "test"] = Field(default="development")
    app_base_url: str = Field(
        default="http://localhost:8501",
        description="Public base URL used to build email verification links.",
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(default="INFO")

    # Persistence (SQLite for local/CI, PostgreSQL/Supabase for production)
    database_url: str = Field(
        default="sqlite:///./fiscal_payroll.db",
        description="SQLAlchemy database connection URI.",
    )

    # Authentication, RGPD Admin & Email Verification
    auth_provider: Literal["local", "supabase"] = Field(default="local")
    jwt_secret_key: str = Field(
        default="dev-only-insecure-secret-key-change-me-32chars!",
        min_length=32,
        description="HMAC signing secret for local JWT tokens.",
    )
    jwt_algorithm: str = Field(default="HS256")
    jwt_access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    email_verification_token_expire_hours: int = Field(default=24, ge=1, le=168)
    require_email_verification: bool = Field(default=True)
    admin_emails: str = Field(
        default="",
        description="Comma-separated list of emails granted RGPD-minimized admin role.",
    )

    # Outbound Email Delivery (Resend HTTPS API or SMTP STARTTLS)
    resend_api_key: str = Field(default="")
    email_from: str = Field(default="Fiscal Payroll Tracker <onboarding@resend.dev>")
    smtp_host: str = Field(default="")
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str = Field(default="")
    smtp_password: str = Field(default="")

    # Optional Supabase Auth configuration
    supabase_url: str = Field(default="")
    supabase_anon_key: str = Field(default="")
    supabase_jwt_secret: str = Field(default="")

    # Fiscal & upload controls
    default_annual_payments: Literal[12, 14] = Field(default=12)
    max_upload_size_mb: int = Field(default=10, ge=1, le=50)
    enable_demo_tools: bool = Field(
        default=True,
        description="Show synthetic demo PDF generators to non-admin users (ideal for showcases).",
    )

    # Bank-grade encryption at rest & WebAuthn / Passkeys
    data_encryption_keys: str = Field(
        default="",
        description=(
            "Comma-separated Fernet/AES-256 keys (newest first) for encrypting NIF & TOTP secrets."
        ),
    )
    blind_index_pepper: str = Field(
        default="",
        description="HMAC-SHA256 pepper for deterministic blind-indexing of NIF/NIE.",
    )
    webauthn_rp_id: str = Field(default="app.fiscaltracker.es")
    webauthn_rp_name: str = Field(default="FiscalTracker")
    webauthn_origin: str = Field(default="https://app.fiscaltracker.es")
    cookie_secure: bool = Field(default=True)

    # Google OAuth 2.0 & Drive Picker (optional; buttons auto-hide when unset)
    google_client_id: str = Field(default="")
    google_client_secret: str = Field(default="")
    google_api_key: str = Field(default="")

    # Optional Gemini AI Fallback Parser (Level 2 rescue only when local parser fails)
    gemini_api_key_ai_studio: str = Field(default="")
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-2.5-flash-lite")
    ai_parser_daily_limit: int = Field(default=15, ge=1, le=200)
    ai_advisor_daily_limit: int = Field(default=5, ge=1, le=100)

    # Monetization & Feature Flags (inactive by default when billing_enabled=False)
    billing_enabled: bool = Field(default=False)
    lemonsqueezy_webhook_secret: str = Field(default="")

    @field_validator("database_url")
    @classmethod
    def normalize_postgres_scheme(cls, value: str) -> str:
        """Ensure postgres:// URIs from PaaS providers use SQLAlchemy's psycopg3 dialect."""
        if value.startswith("postgres://"):
            return value.replace("postgres://", "postgresql+psycopg://", 1)
        if value.startswith("postgresql://") and "+psycopg" not in value:
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value

    @property
    def is_postgres(self) -> bool:
        """Return True when configured against a PostgreSQL/Supabase database."""
        return self.database_url.startswith("postgresql")

    @property
    def max_upload_size_bytes(self) -> int:
        """Return maximum allowed PDF upload size in bytes."""
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def admin_email_set(self) -> set[str]:
        """Return normalized lowercase set of authorized administrator emails."""
        return {item.strip().lower() for item in self.admin_emails.split(",") if item.strip()}

    @property
    def has_email_provider(self) -> bool:
        """Return True if either Resend API or SMTP credentials are configured."""
        return bool(
            self.resend_api_key.strip() or (self.smtp_host.strip() and self.smtp_user.strip())
        )

    @property
    def resolved_gemini_api_key(self) -> str:
        """Return configured Gemini API key (AI Studio var first, generic fallback second)."""
        return self.gemini_api_key_ai_studio.strip() or self.gemini_api_key.strip()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()
