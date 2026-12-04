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
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(default="INFO")

    # Persistence (SQLite for local/CI, PostgreSQL/Supabase for production)
    database_url: str = Field(
        default="sqlite:///./fiscal_payroll.db",
        description="SQLAlchemy database connection URI.",
    )

    # Authentication & JWT
    auth_provider: Literal["local", "supabase"] = Field(default="local")
    jwt_secret_key: str = Field(
        default="dev-only-insecure-secret-key-change-me-32chars!",
        min_length=32,
        description="HMAC signing secret for local JWT tokens.",
    )
    jwt_algorithm: str = Field(default="HS256")
    jwt_access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)

    # Optional Supabase Auth configuration
    supabase_url: str = Field(default="")
    supabase_anon_key: str = Field(default="")
    supabase_jwt_secret: str = Field(default="")

    # Fiscal & upload controls
    default_annual_payments: Literal[12, 14] = Field(default=12)
    max_upload_size_mb: int = Field(default=10, ge=1, le=50)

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()
