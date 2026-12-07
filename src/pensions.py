"""Spanish Pension Plan (Plan de Pensiones) LIRPF reduction & tax-savings module."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from src.database import DatabaseManager
from src.engine import estimate_annual_irpf_liability
from src.models import PensionContribution
from src.security import TenantAccessError

INDIVIDUAL_PENSION_CAP_EUR = Decimal("1500.00")
EMPLOYER_PENSION_EXTRA_CAP_EUR = Decimal("8500.00")
COMBINED_PENSION_CAP_EUR = Decimal("10000.00")
_TWO_PLACES = Decimal("0.01")


def _q(val: Decimal) -> Decimal:
    return val.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


class PensionCreateSchema(BaseModel):
    """Input payload for logging a pension contribution."""

    fiscal_year: int = Field(ge=2000, le=2100)
    contribution_date: date
    plan_type: str = Field(default="individual", pattern="^(individual|employer_promoted)$")
    amount: Decimal = Field(gt=Decimal("0.00"))
    provider_name: str = Field(default="", max_length=150)
    notes: str = Field(default="", max_length=255)


class PensionReadSchema(BaseModel):
    """Serializable pension contribution."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    fiscal_year: int
    contribution_date: date
    plan_type: str
    amount: Decimal
    provider_name: str
    notes: str


@dataclass(frozen=True, slots=True)
class PensionTaxSummary:
    """Annual pension deduction & marginal IRPF savings calculation."""

    fiscal_year: int
    individual_contributed: Decimal
    employer_contributed: Decimal
    total_contributed: Decimal
    deductible_amount: Decimal
    remaining_individual_margin: Decimal
    estimated_tax_savings_eur: Decimal
    beckham_warning: bool


def compute_pension_tax_summary(
    *,
    fiscal_year: int,
    contributions: Sequence[PensionReadSchema],
    projected_annual_gross: Decimal,
    projected_annual_ss: Decimal,
    autonomous_region: str = "Estatal (Referencia)",
    is_beckham_regime: bool = False,
    dependents_count: int = 0,
    flexible_exempt_total: Decimal = Decimal("0.00"),
) -> PensionTaxSummary:
    """Calculate LIRPF Arts. 51-52 deductible pension reduction and exact IRPF savings."""
    year_items = [c for c in contributions if c.fiscal_year == fiscal_year]
    indiv = _q(sum((c.amount for c in year_items if c.plan_type == "individual"), Decimal("0.00")))
    empl = _q(
        sum((c.amount for c in year_items if c.plan_type == "employer_promoted"), Decimal("0.00"))
    )
    total = _q(indiv + empl)

    if is_beckham_regime:
        return PensionTaxSummary(
            fiscal_year=fiscal_year,
            individual_contributed=indiv,
            employer_contributed=empl,
            total_contributed=total,
            deductible_amount=Decimal("0.00"),
            remaining_individual_margin=Decimal("0.00"),
            estimated_tax_savings_eur=Decimal("0.00"),
            beckham_warning=True,
        )

    net_work = max(
        Decimal("0.00"), projected_annual_gross - projected_annual_ss - flexible_exempt_total
    )
    thirty_pct_limit = (
        _q(net_work * Decimal("0.30")) if net_work > Decimal("0.00") else COMBINED_PENSION_CAP_EUR
    )

    deductible_indiv = min(indiv, INDIVIDUAL_PENSION_CAP_EUR)
    deductible_empl = min(empl, EMPLOYER_PENSION_EXTRA_CAP_EUR)
    deductible_total = _q(
        min(deductible_indiv + deductible_empl, COMBINED_PENSION_CAP_EUR, thirty_pct_limit)
    )

    remaining_indiv = _q(max(Decimal("0.00"), INDIVIDUAL_PENSION_CAP_EUR - indiv))

    if projected_annual_gross <= Decimal("0.00") or deductible_total <= Decimal("0.00"):
        savings = Decimal("0.00")
    else:
        quota_before = estimate_annual_irpf_liability(
            projected_annual_gross,
            projected_annual_ss,
            autonomous_region=autonomous_region,
            is_beckham_regime=False,
            dependents_count=dependents_count,
            flexible_exempt_total=flexible_exempt_total,
            pension_deduction=Decimal("0.00"),
        )
        quota_after = estimate_annual_irpf_liability(
            projected_annual_gross,
            projected_annual_ss,
            autonomous_region=autonomous_region,
            is_beckham_regime=False,
            dependents_count=dependents_count,
            flexible_exempt_total=flexible_exempt_total,
            pension_deduction=deductible_total,
        )
        savings = _q(max(Decimal("0.00"), quota_before - quota_after))

    return PensionTaxSummary(
        fiscal_year=fiscal_year,
        individual_contributed=indiv,
        employer_contributed=empl,
        total_contributed=total,
        deductible_amount=deductible_total,
        remaining_individual_margin=remaining_indiv,
        estimated_tax_savings_eur=savings,
        beckham_warning=False,
    )


class PensionRepository:
    """Tenant-isolated persistence for pension contributions."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def create(self, user_id: UUID, payload: PensionCreateSchema) -> PensionReadSchema:
        with self._db.session(tenant_user_id=user_id) as session:
            row = PensionContribution(user_id=user_id, **payload.model_dump())
            session.add(row)
            session.flush()
            return PensionReadSchema.model_validate(row)

    def list_for_user(
        self, user_id: UUID, *, fiscal_year: int | None = None
    ) -> list[PensionReadSchema]:
        with self._db.session(tenant_user_id=user_id) as session:
            stmt = select(PensionContribution).where(PensionContribution.user_id == user_id)
            if fiscal_year is not None:
                stmt = stmt.where(PensionContribution.fiscal_year == fiscal_year)
            stmt = stmt.order_by(PensionContribution.contribution_date.desc())
            rows = session.scalars(stmt).all()
            return [PensionReadSchema.model_validate(r) for r in rows]

    def update(
        self, user_id: UUID, contribution_id: UUID, payload: PensionCreateSchema
    ) -> PensionReadSchema:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(PensionContribution).where(
                    PensionContribution.id == contribution_id,
                    PensionContribution.user_id == user_id,
                )
            )
            if row is None:
                raise TenantAccessError("Aportación no encontrada.")
            for field, value in payload.model_dump().items():
                setattr(row, field, value)
            session.flush()
            return PensionReadSchema.model_validate(row)

    def delete(self, user_id: UUID, contribution_id: UUID) -> None:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(PensionContribution).where(
                    PensionContribution.id == contribution_id,
                    PensionContribution.user_id == user_id,
                )
            )
            if row is None:
                raise TenantAccessError("Aportación no encontrada.")
            session.delete(row)
