"""SQLAlchemy 2.0 ORM models and Pydantic v2 schemas for multi-tenant payroll data."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from src.security import validate_spanish_nif


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for all ORM entities."""


class UserProfile(Base):
    """Tenant profile table bound to an immutable user_id and verified Spanish NIF/NIE."""

    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint("annual_payments IN (12, 14)", name="ck_user_annual_payments"),
        CheckConstraint("role IN ('user', 'admin')", name="ck_user_profiles_role"),
        CheckConstraint(
            "dependents_count >= 0 AND dependents_count <= 10", name="ck_user_dependents_count"
        ),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    nif: Mapped[str] = mapped_column(String(16), nullable=False, unique=True, index=True)
    nif_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    nif_blind_index: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, index=True, default=None
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    oauth_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="local")
    google_sub: Mapped[str | None] = mapped_column(
        String(128), nullable=True, unique=True, default=None
    )
    is_email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    totp_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    totp_secret_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    totp_recovery_hashes: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    annual_payments: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=12)
    autonomous_region: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Estatal (Referencia)"
    )
    is_beckham_regime: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dependents_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    payrolls: Mapped[list[Payroll]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AuditLog(Base):
    """Privacy-preserving audit trail (stores UUIDs and action codes only — zero PII/salaries)."""

    __tablename__ = "audit_logs"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    actor_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    details: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )


class LoginAttempt(Base):
    """Persistent privacy-safe brute-force tracker (stores SHA-256 email hash only)."""

    __tablename__ = "login_attempts"
    __table_args__ = (Index("idx_login_attempts_hash_time", "email_hash", "attempted_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    email_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Payroll(Base):
    """Monthly/extra payroll record strictly isolated by immutable user_id."""

    __tablename__ = "payrolls"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "year",
            "month",
            "company_name",
            "is_extra_pay",
            name="uq_payroll_tenant_period_company",
        ),
        CheckConstraint("year >= 2000 AND year <= 2100", name="ck_payroll_year"),
        CheckConstraint("month >= 1 AND month <= 12", name="ck_payroll_month"),
        CheckConstraint("gross_salary >= 0", name="ck_payroll_gross_non_negative"),
        CheckConstraint("ss_contribution >= 0", name="ck_payroll_ss_non_negative"),
        CheckConstraint("irpf_rate >= 0 AND irpf_rate <= 60", name="ck_payroll_irpf_rate"),
        CheckConstraint("irpf_amount >= 0", name="ck_payroll_irpf_amount_non_negative"),
        CheckConstraint("net_salary >= 0", name="ck_payroll_net_non_negative"),
        Index("idx_payrolls_user_year_month", "user_id", "year", "month"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    company_cif: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    employee_nif: Mapped[str] = mapped_column(String(16), nullable=False)
    year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    month: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_extra_pay: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    gross_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ss_contribution: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    irpf_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    irpf_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    net_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    flexible_exempt_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    variable_concepts_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    user: Mapped[UserProfile] = relationship(back_populates="payrolls")


class ActiveSession(Base):
    """Revocable JWT session registry (supports logout-all-devices)."""

    __tablename__ = "active_sessions"

    jti: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_agent_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )


class WebAuthnCredential(Base):
    """Registered FIDO2 / Passkey credential (FaceID, TouchID, Windows Hello)."""

    __tablename__ = "webauthn_credentials"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    credential_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    public_key: Mapped[str] = mapped_column(Text, nullable=False)
    sign_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    transports: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    device_name: Mapped[str] = mapped_column(String(100), nullable=False, default="Passkey")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )


class OnCallRateConfig(Base):
    """Per-user Spanish on-call & overtime tariff configuration."""

    __tablename__ = "oncall_rate_configs"

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    base_annual_salary: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("36000.00")
    )
    annual_convention_hours: Mapped[Decimal] = mapped_column(
        Numeric(7, 2), nullable=False, default=Decimal("1760.00")
    )
    overtime_weekday_multiplier: Mapped[Decimal] = mapped_column(
        Numeric(4, 2), nullable=False, default=Decimal("1.75")
    )
    overtime_saturday_multiplier: Mapped[Decimal] = mapped_column(
        Numeric(4, 2), nullable=False, default=Decimal("1.75")
    )
    overtime_holiday_multiplier: Mapped[Decimal] = mapped_column(
        Numeric(4, 2), nullable=False, default=Decimal("2.00")
    )
    standby_billing_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="daily")
    standby_weekday_rate: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), nullable=False, default=Decimal("30.00")
    )
    standby_hourly_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0.00")
    )
    standby_saturday_rate: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), nullable=False, default=Decimal("45.00")
    )
    standby_sunday_holiday_rate: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), nullable=False, default=Decimal("60.00")
    )
    standby_special_holiday_rate: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), nullable=False, default=Decimal("90.00")
    )
    payroll_lag_months: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class OnCallShift(Base):
    """Registered standby or scheduled overtime shift (manual or .ics import)."""

    __tablename__ = "oncall_shifts"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    shift_type: Mapped[str] = mapped_column(String(32), nullable=False, default="standby")
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    external_uid: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    notes: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class OnCallCallout(Base):
    """Active incident intervention (call-out) occurring during an on-call shift."""

    __tablename__ = "oncall_callouts"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    shift_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("oncall_shifts.id", ondelete="SET NULL"),
        nullable=True,
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_billable_overtime: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    resolution_notes: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PensionContribution(Base):
    """Pension plan contribution per fiscal year (Arts. 51-52 LIRPF)."""

    __tablename__ = "pension_contributions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fiscal_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    contribution_date: Mapped[date] = mapped_column(Date, nullable=False)
    plan_type: Mapped[str] = mapped_column(String(32), nullable=False, default="individual")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    provider_name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    notes: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class UserSubscription(Base):
    """Subscription state for future Freemium monetization (inactive when BILLING_ENABLED=false)."""

    __tablename__ = "user_subscriptions"

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    plan_tier: Mapped[str] = mapped_column(String(16), nullable=False, default="free")
    provider: Mapped[str] = mapped_column(String(24), nullable=False, default="lemonsqueezy")
    external_customer_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    external_subscription_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class UserLocalHoliday(Base):
    """User-configured optional municipality holidays (max 2 per year) for calendar & on-call."""

    __tablename__ = "user_local_holidays"
    __table_args__ = (
        UniqueConstraint("user_id", "fiscal_year", "holiday_date", name="uq_user_local_holiday"),
        Index("idx_local_holidays_user_year", "user_id", "fiscal_year"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    fiscal_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class UserTaxDeductions(Base):
    """Per-user per-year Spanish IRPF tax relief & regional deduction inputs."""

    __tablename__ = "user_tax_deductions"
    __table_args__ = (
        UniqueConstraint("user_id", "fiscal_year", name="uq_user_tax_deductions_year"),
        Index("idx_tax_deductions_user_year", "user_id", "fiscal_year"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    fiscal_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    deductions_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


# ==============================================================================
# Pydantic v2 Domain & API Schemas
# ==============================================================================


class UserRegisterSchema(BaseModel):
    """Input payload for registering a new tenant profile."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=150)
    nif: str = Field(min_length=9, max_length=16)
    annual_payments: Literal[12, 14] = Field(default=12)
    autonomous_region: str = Field(default="Estatal (Referencia)", max_length=64)
    is_beckham_regime: bool = Field(default=False)
    dependents_count: int = Field(default=0, ge=0, le=10)
    website: str = Field(default="", max_length=128)  # Anti-bot honeypot field

    @field_validator("nif")
    @classmethod
    def check_spanish_nif(cls, value: str) -> str:
        return validate_spanish_nif(value)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).lower().strip()


class UserProfileRead(BaseModel):
    """Safe tenant profile representation (never exposes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    email: EmailStr
    full_name: str
    nif: str
    role: Literal["user", "admin"] = "user"
    oauth_provider: str = "local"
    is_email_verified: bool = False
    email_verified_at: datetime | None = None
    annual_payments: int
    autonomous_region: str
    is_beckham_regime: bool = False
    dependents_count: int = 0
    totp_enabled: bool = False
    created_at: datetime


class RegistrationResult(BaseModel):
    """Result of registering a new tenant account."""

    profile: UserProfileRead
    requires_verification: bool
    access_token: str | None = None
    verification_token: str | None = None


class AdminUserSummary(BaseModel):
    """RGPD-minimized user directory row (Art. 5.1.c): NEVER includes full NIF or salary figures."""

    user_id: UUID
    email: EmailStr
    masked_nif: str
    role: Literal["user", "admin"]
    is_email_verified: bool
    payrolls_count: int
    created_at: datetime


class AdminPlatformMetrics(BaseModel):
    """Aggregated non-personal platform metrics for RGPD-compliant administration."""

    total_users: int
    verified_users: int
    unverified_users: int
    total_payrolls_stored: int


class AuditLogRead(BaseModel):
    """Privacy-safe audit log event."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_user_id: UUID | None
    action: str
    target_user_id: UUID | None
    details: str
    created_at: datetime


class ParsedPayroll(BaseModel):
    """Structured output returned by the Spanish PDF payroll parser."""

    company_name: str = Field(min_length=1, max_length=200)
    company_cif: str = Field(default="", max_length=16)
    employee_nif: str | None = Field(default=None, max_length=16)
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    is_extra_pay: bool = Field(default=False)
    gross_salary: Decimal = Field(ge=Decimal("0.00"))
    ss_contribution: Decimal = Field(ge=Decimal("0.00"))
    irpf_rate: Decimal = Field(ge=Decimal("0.00"), le=Decimal("60.00"))
    irpf_amount: Decimal = Field(ge=Decimal("0.00"))
    net_salary: Decimal = Field(ge=Decimal("0.00"))
    flexible_exempt_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    variable_concepts_json: str = Field(default="[]")
    detected_format: str = Field(default="Estándar ES")
    source_filename: str = Field(default="")
    document_sha256: str = Field(default="")
    warnings: list[str] = Field(default_factory=list)


class PayrollCreate(BaseModel):
    """Validated payload required to persist a payroll for a specific tenant."""

    company_name: str = Field(min_length=1, max_length=200)
    company_cif: str = Field(default="", max_length=16)
    employee_nif: str = Field(min_length=9, max_length=16)
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    is_extra_pay: bool = Field(default=False)
    gross_salary: Decimal = Field(ge=Decimal("0.00"))
    ss_contribution: Decimal = Field(ge=Decimal("0.00"))
    irpf_rate: Decimal = Field(ge=Decimal("0.00"), le=Decimal("60.00"))
    irpf_amount: Decimal = Field(ge=Decimal("0.00"))
    net_salary: Decimal = Field(ge=Decimal("0.00"))
    flexible_exempt_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    variable_concepts_json: str = Field(default="[]")
    source_filename: str = Field(default="", max_length=255)
    document_sha256: str = Field(default="", max_length=64)

    @field_validator("employee_nif")
    @classmethod
    def check_employee_nif(cls, value: str) -> str:
        return validate_spanish_nif(value)


class PayrollUpdate(BaseModel):
    """Validated payload for partial or full update of an existing payroll record."""

    company_name: str | None = Field(default=None, min_length=1, max_length=200)
    company_cif: str | None = Field(default=None, max_length=16)
    year: int | None = Field(default=None, ge=2000, le=2100)
    month: int | None = Field(default=None, ge=1, le=12)
    is_extra_pay: bool | None = None
    gross_salary: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    ss_contribution: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    irpf_rate: Decimal | None = Field(default=None, ge=Decimal("0.00"), le=Decimal("60.00"))
    irpf_amount: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    net_salary: Decimal | None = Field(default=None, ge=Decimal("0.00"))
    flexible_exempt_amount: Decimal | None = Field(default=None, ge=Decimal("0.00"))


class PayrollRead(BaseModel):
    """Serializable payroll entity returned to the UI and fiscal engine."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    company_name: str
    company_cif: str = ""
    employee_nif: str
    year: int
    month: int
    is_extra_pay: bool
    gross_salary: Decimal
    ss_contribution: Decimal
    irpf_rate: Decimal
    irpf_amount: Decimal
    net_salary: Decimal
    flexible_exempt_amount: Decimal = Decimal("0.00")
    variable_concepts_json: str = "[]"
    source_filename: str
    document_sha256: str
    created_at: datetime


class RetentionStatus(StrEnum):
    """Traffic-light health indicator for end-of-year IRPF alignment."""

    GREEN = "GREEN"
    AMBER = "AMBER"
    RED = "RED"


class FiscalSummary(BaseModel):
    """Year-To-Date fiscal aggregation and end-of-year IRPF projection."""

    year: int
    autonomous_region: str = "Estatal (Referencia)"
    is_beckham_regime: bool = False
    dependents_count: int = 0
    payrolls_count: int
    months_covered: int
    total_gross: Decimal
    total_ss: Decimal
    total_irpf: Decimal
    total_net: Decimal
    effective_irpf_rate: Decimal
    net_work_income_pre_reductions: Decimal
    projected_annual_gross: Decimal
    projected_annual_ss: Decimal
    projected_annual_irpf_withheld: Decimal
    estimated_annual_irpf_liability: Decimal
    projected_effective_rate_needed: Decimal
    projected_renta_delta: Decimal  # Positive = a devolver, Negative = a ingresar (pagar)
    retention_status: RetentionStatus
    retention_label: str
    retention_advice: str
    # Spanish multi-payer (Art. 96 LIRPF) & HR remaining-month adjustment fields
    distinct_payers: int = 0
    secondary_payers_gross: Decimal = Decimal("0.00")
    renta_filing_required: bool = False
    multi_payer_alert: str | None = None
    recommended_remaining_irpf_rate: Decimal | None = None
    deductions_savings_eur: Decimal = Decimal("0.00")
    deductions_breakdown: dict[str, Any] | None = None
    payroll_audit_alerts: list[str] = Field(default_factory=list)


class WhatIfSimulationResult(BaseModel):
    """Output of an interactive salary/bonus/IRPF adjustment simulation."""

    simulated_annual_gross: Decimal
    simulated_annual_ss: Decimal
    simulated_annual_irpf_withheld: Decimal
    simulated_irpf_liability: Decimal
    simulated_annual_net: Decimal
    simulated_renta_delta: Decimal
    simulated_effective_rate: Decimal
    retention_status: RetentionStatus
    retention_label: str
