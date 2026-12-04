"""SQLAlchemy 2.0 ORM models and Pydantic v2 schemas for multi-tenant payroll data."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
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
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    nif: Mapped[str] = mapped_column(String(16), nullable=False, unique=True, index=True)
    annual_payments: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=12)
    autonomous_region: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Estatal (Referencia)"
    )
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
    employee_nif: Mapped[str] = mapped_column(String(16), nullable=False)
    year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    month: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_extra_pay: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    gross_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    ss_contribution: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    irpf_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    irpf_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    net_salary: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    user: Mapped[UserProfile] = relationship(back_populates="payrolls")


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
    annual_payments: int
    autonomous_region: str
    created_at: datetime


class ParsedPayroll(BaseModel):
    """Structured output returned by the Spanish PDF payroll parser."""

    company_name: str = Field(min_length=1, max_length=200)
    employee_nif: str | None = Field(default=None, max_length=16)
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    is_extra_pay: bool = Field(default=False)
    gross_salary: Decimal = Field(ge=Decimal("0.00"))
    ss_contribution: Decimal = Field(ge=Decimal("0.00"))
    irpf_rate: Decimal = Field(ge=Decimal("0.00"), le=Decimal("60.00"))
    irpf_amount: Decimal = Field(ge=Decimal("0.00"))
    net_salary: Decimal = Field(ge=Decimal("0.00"))
    detected_format: str = Field(default="Estándar ES")
    source_filename: str = Field(default="")
    document_sha256: str = Field(default="")
    warnings: list[str] = Field(default_factory=list)


class PayrollCreate(BaseModel):
    """Validated payload required to persist a payroll for a specific tenant."""

    company_name: str = Field(min_length=1, max_length=200)
    employee_nif: str = Field(min_length=9, max_length=16)
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    is_extra_pay: bool = Field(default=False)
    gross_salary: Decimal = Field(ge=Decimal("0.00"))
    ss_contribution: Decimal = Field(ge=Decimal("0.00"))
    irpf_rate: Decimal = Field(ge=Decimal("0.00"), le=Decimal("60.00"))
    irpf_amount: Decimal = Field(ge=Decimal("0.00"))
    net_salary: Decimal = Field(ge=Decimal("0.00"))
    source_filename: str = Field(default="", max_length=255)
    document_sha256: str = Field(default="", max_length=64)

    @field_validator("employee_nif")
    @classmethod
    def check_employee_nif(cls, value: str) -> str:
        return validate_spanish_nif(value)


class PayrollRead(BaseModel):
    """Serializable payroll entity returned to the UI and fiscal engine."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    company_name: str
    employee_nif: str
    year: int
    month: int
    is_extra_pay: bool
    gross_salary: Decimal
    ss_contribution: Decimal
    irpf_rate: Decimal
    irpf_amount: Decimal
    net_salary: Decimal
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
