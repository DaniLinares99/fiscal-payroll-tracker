"""Spanish IRPF & Social Security fiscal aggregation and Renta projection engine."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from src.models import FiscalSummary, PayrollRead, RetentionStatus

_TWO_PLACES = Decimal("0.01")
_HUNDRED = Decimal("100")

# AEAT Reference General + Autonomic Combined Progressive IRPF Scale (Spain)
# Each tuple represents (upper_bound_eur | None, marginal_rate_fraction)
SPANISH_IRPF_BRACKETS: tuple[tuple[Decimal | None, Decimal], ...] = (
    (Decimal("12450.00"), Decimal("0.19")),
    (Decimal("20200.00"), Decimal("0.24")),
    (Decimal("35200.00"), Decimal("0.30")),
    (Decimal("60000.00"), Decimal("0.37")),
    (Decimal("300000.00"), Decimal("0.45")),
    (None, Decimal("0.47")),
)

# Statutory LIRPF parameters (general taxpayer, single, < 65 years)
GENERAL_WORK_EXPENSES_DEDUCTION = Decimal("2000.00")  # Art. 19.2.f LIRPF
PERSONAL_MINIMUM_ALLOWANCE = Decimal("5550.00")  # Art. 57 LIRPF

# Art. 20 LIRPF low-income work reduction thresholds (2024/2025/2026)
ART20_LOWER_THRESHOLD = Decimal("14852.00")
ART20_UPPER_THRESHOLD = Decimal("19747.50")
ART20_MAX_REDUCTION = Decimal("7302.00")
ART20_PHASEOUT_SLOPE = Decimal("1.4915")

# Traffic-light thresholds for projected Renta delta (withheld - estimated liability)
UNDERWITHHOLDING_AMBER_LIMIT = Decimal("-250.00")
UNDERWITHHOLDING_RED_LIMIT = Decimal("-750.00")
OVERWITHHOLDING_AMBER_LIMIT = Decimal("600.00")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def compute_progressive_irpf_quota(base_amount: Decimal) -> Decimal:
    """Apply the Spanish progressive IRPF tax scale to a non-negative taxable base."""
    if base_amount <= Decimal("0.00"):
        return Decimal("0.00")

    quota = Decimal("0.00")
    lower_bound = Decimal("0.00")

    for upper_bound, marginal_rate in SPANISH_IRPF_BRACKETS:
        if upper_bound is None:
            taxable_slice = base_amount - lower_bound
            if taxable_slice > Decimal("0.00"):
                quota += taxable_slice * marginal_rate
            break

        if base_amount > lower_bound:
            slice_top = min(base_amount, upper_bound)
            taxable_slice = slice_top - lower_bound
            quota += taxable_slice * marginal_rate
            lower_bound = upper_bound
        else:
            break

    return _quantize(quota)


def compute_art20_work_reduction(net_work_income_after_expenses: Decimal) -> Decimal:
    """Calculate the Spanish Art. 20 LIRPF reduction for lower work incomes."""
    if net_work_income_after_expenses <= Decimal("0.00"):
        return Decimal("0.00")
    if net_work_income_after_expenses <= ART20_LOWER_THRESHOLD:
        return min(ART20_MAX_REDUCTION, net_work_income_after_expenses)
    if net_work_income_after_expenses < ART20_UPPER_THRESHOLD:
        excess = net_work_income_after_expenses - ART20_LOWER_THRESHOLD
        reduction = ART20_MAX_REDUCTION - (ART20_PHASEOUT_SLOPE * excess)
        return _quantize(max(Decimal("0.00"), reduction))
    return Decimal("0.00")


def estimate_annual_irpf_liability(
    annual_gross: Decimal,
    annual_ss: Decimal,
) -> Decimal:
    """Estimate total annual Spanish IRPF liability (cuota íntegra) for a salaried worker.

    Pipeline (LIRPF):
      1. Rendimiento neto previo = Bruto - Cotizaciones SS
      2. Gastos deducibles generales (Art. 19.2.f) = 2.000,00 €
      3. Reducción rendimientos del trabajo (Art. 20) si aplica
      4. Cuota íntegra = Escala(Base Liquidable) - Escala(Mínimo Personal 5.550 €)
    """
    if annual_gross <= Decimal("0.00"):
        return Decimal("0.00")

    rendimiento_previo = max(Decimal("0.00"), annual_gross - annual_ss)
    rendimiento_neto = max(Decimal("0.00"), rendimiento_previo - GENERAL_WORK_EXPENSES_DEDUCTION)
    art20_reduction = compute_art20_work_reduction(rendimiento_neto)
    base_liquidable = max(Decimal("0.00"), rendimiento_neto - art20_reduction)

    gross_quota = compute_progressive_irpf_quota(base_liquidable)
    minimum_quota = compute_progressive_irpf_quota(min(base_liquidable, PERSONAL_MINIMUM_ALLOWANCE))
    return _quantize(max(Decimal("0.00"), gross_quota - minimum_quota))


def evaluate_retention_traffic_light(
    projected_renta_delta: Decimal,
    projected_annual_gross: Decimal,
) -> tuple[RetentionStatus, str, str]:
    """Classify end-of-year IRPF alignment into GREEN, AMBER, or RED with actionable guidance.

    Args:
        projected_renta_delta: projected_withheld - estimated_annual_liability.
            Positive means over-withheld (a devolver), negative means under-withheld (a pagar).
    """
    if projected_annual_gross <= Decimal("0.00"):
        return (
            RetentionStatus.GREEN,
            "Sin datos suficientes",
            "Sube al menos una nómina del ejercicio para proyectar tu liquidación de IRPF.",
        )

    if projected_renta_delta < UNDERWITHHOLDING_RED_LIMIT:
        deficit = abs(projected_renta_delta)
        return (
            RetentionStatus.RED,
            "Infrarretención alta (Riesgo a pagar)",
            f"Proyección estimada de {deficit:,.2f} € a ingresar en la Renta. "
            "Se recomienda solicitar a RRHH un incremento voluntario del % de retención IRPF.",
        )

    if projected_renta_delta < UNDERWITHHOLDING_AMBER_LIMIT:
        deficit = abs(projected_renta_delta)
        return (
            RetentionStatus.AMBER,
            "Desvío moderado (Ligero pago previsto)",
            f"Proyección estimada de {deficit:,.2f} € a ingresar en la Renta. "
            "Revisa tu comunicación de datos al pagador (Modelo 145) o ajusta un +1-2% el IRPF.",
        )

    if projected_renta_delta > OVERWITHHOLDING_AMBER_LIMIT:
        return (
            RetentionStatus.AMBER,
            "Sobrerretención (A devolver elevado)",
            f"Proyección estimada de {projected_renta_delta:,.2f} € a devolver en la Renta. "
            "No tendrás sustos con Hacienda, aunque estás adelantando liquidez mensual de más.",
        )

    direction = (
        f"~{projected_renta_delta:,.2f} € a devolver"
        if projected_renta_delta >= Decimal("0.00")
        else f"~{abs(projected_renta_delta):,.2f} € a ingresar"
    )
    return (
        RetentionStatus.GREEN,
        "Retención alineada",
        f"Tu retención de IRPF está bien calibrada con tu proyección anual ({direction}).",
    )


def compute_fiscal_summary(
    payrolls: Sequence[PayrollRead],
    *,
    year: int,
    annual_payments: int = 12,
) -> FiscalSummary:
    """Compute YTD fiscal totals, effective IRPF rate, and end-of-year Renta projection."""
    year_payrolls = [p for p in payrolls if p.year == year]
    payrolls_count = len(year_payrolls)

    if payrolls_count == 0:
        return FiscalSummary(
            year=year,
            payrolls_count=0,
            months_covered=0,
            total_gross=Decimal("0.00"),
            total_ss=Decimal("0.00"),
            total_irpf=Decimal("0.00"),
            total_net=Decimal("0.00"),
            effective_irpf_rate=Decimal("0.00"),
            net_work_income_pre_reductions=Decimal("0.00"),
            projected_annual_gross=Decimal("0.00"),
            projected_annual_ss=Decimal("0.00"),
            projected_annual_irpf_withheld=Decimal("0.00"),
            estimated_annual_irpf_liability=Decimal("0.00"),
            projected_effective_rate_needed=Decimal("0.00"),
            projected_renta_delta=Decimal("0.00"),
            retention_status=RetentionStatus.GREEN,
            retention_label="Sin datos suficientes",
            retention_advice=(
                "Sube al menos una nómina del ejercicio para calcular tus KPIs y semáforo IRPF."
            ),
        )

    total_gross = _quantize(sum((p.gross_salary for p in year_payrolls), Decimal("0.00")))
    total_ss = _quantize(sum((p.ss_contribution for p in year_payrolls), Decimal("0.00")))
    total_irpf = _quantize(sum((p.irpf_amount for p in year_payrolls), Decimal("0.00")))
    total_net = _quantize(sum((p.net_salary for p in year_payrolls), Decimal("0.00")))

    effective_irpf_rate = (
        _quantize((total_irpf / total_gross) * _HUNDRED)
        if total_gross > Decimal("0.00")
        else Decimal("0.00")
    )
    net_work_income_pre_reductions = _quantize(total_gross - total_ss)

    regular_payrolls = [p for p in year_payrolls if not p.is_extra_pay]
    extra_payrolls = [p for p in year_payrolls if p.is_extra_pay]
    distinct_months = len({p.month for p in year_payrolls})

    # Annualize YTD figures cleanly depending on 12 vs 14 payment structure
    if distinct_months >= 12:
        projected_annual_gross = total_gross
        projected_annual_ss = total_ss
        projected_annual_irpf = total_irpf
    else:
        regular_months = len({p.month for p in regular_payrolls}) or distinct_months
        reg_gross = sum((p.gross_salary for p in regular_payrolls), Decimal("0.00"))
        reg_ss = sum((p.ss_contribution for p in regular_payrolls), Decimal("0.00"))
        reg_irpf = sum((p.irpf_amount for p in regular_payrolls), Decimal("0.00"))

        if regular_payrolls:
            scale_regular = Decimal("12") / Decimal(regular_months)
            proj_reg_gross = reg_gross * scale_regular
            proj_reg_ss = reg_ss * scale_regular
            proj_reg_irpf = reg_irpf * scale_regular
        else:
            scale_all = Decimal("12") / Decimal(distinct_months)
            proj_reg_gross = total_gross * scale_all
            proj_reg_ss = total_ss * scale_all
            proj_reg_irpf = total_irpf * scale_all

        if annual_payments == 14:
            target_extras = 2
            recorded_extras = len(extra_payrolls)
            if recorded_extras >= target_extras:
                proj_extra_gross = sum((p.gross_salary for p in extra_payrolls), Decimal("0.00"))
                proj_extra_ss = sum((p.ss_contribution for p in extra_payrolls), Decimal("0.00"))
                proj_extra_irpf = sum((p.irpf_amount for p in extra_payrolls), Decimal("0.00"))
            elif recorded_extras > 0:
                extra_factor = Decimal(target_extras) / Decimal(recorded_extras)
                proj_extra_gross = (
                    sum((p.gross_salary for p in extra_payrolls), Decimal("0.00")) * extra_factor
                )
                proj_extra_ss = (
                    sum((p.ss_contribution for p in extra_payrolls), Decimal("0.00")) * extra_factor
                )
                proj_extra_irpf = (
                    sum((p.irpf_amount for p in extra_payrolls), Decimal("0.00")) * extra_factor
                )
            else:
                # Estimate 2 extra pays from avg monthly gross/IRPF (SS prorated in Spain)
                avg_monthly_gross = proj_reg_gross / Decimal("12")
                avg_monthly_irpf = proj_reg_irpf / Decimal("12")
                proj_extra_gross = avg_monthly_gross * Decimal("2")
                proj_extra_ss = Decimal("0.00")
                proj_extra_irpf = avg_monthly_irpf * Decimal("2")

            projected_annual_gross = _quantize(proj_reg_gross + proj_extra_gross)
            projected_annual_ss = _quantize(proj_reg_ss + proj_extra_ss)
            projected_annual_irpf = _quantize(proj_reg_irpf + proj_extra_irpf)
        else:
            extra_gross = sum((p.gross_salary for p in extra_payrolls), Decimal("0.00"))
            extra_ss = sum((p.ss_contribution for p in extra_payrolls), Decimal("0.00"))
            extra_irpf = sum((p.irpf_amount for p in extra_payrolls), Decimal("0.00"))
            projected_annual_gross = _quantize(proj_reg_gross + extra_gross)
            projected_annual_ss = _quantize(proj_reg_ss + extra_ss)
            projected_annual_irpf = _quantize(proj_reg_irpf + extra_irpf)

    estimated_liability = estimate_annual_irpf_liability(
        annual_gross=projected_annual_gross,
        annual_ss=projected_annual_ss,
    )
    projected_rate_needed = (
        _quantize((estimated_liability / projected_annual_gross) * _HUNDRED)
        if projected_annual_gross > Decimal("0.00")
        else Decimal("0.00")
    )
    projected_renta_delta = _quantize(projected_annual_irpf - estimated_liability)

    status, label, advice = evaluate_retention_traffic_light(
        projected_renta_delta=projected_renta_delta,
        projected_annual_gross=projected_annual_gross,
    )

    return FiscalSummary(
        year=year,
        payrolls_count=payrolls_count,
        months_covered=distinct_months,
        total_gross=total_gross,
        total_ss=total_ss,
        total_irpf=total_irpf,
        total_net=total_net,
        effective_irpf_rate=effective_irpf_rate,
        net_work_income_pre_reductions=net_work_income_pre_reductions,
        projected_annual_gross=projected_annual_gross,
        projected_annual_ss=projected_annual_ss,
        projected_annual_irpf_withheld=projected_annual_irpf,
        estimated_annual_irpf_liability=estimated_liability,
        projected_effective_rate_needed=projected_rate_needed,
        projected_renta_delta=projected_renta_delta,
        retention_status=status,
        retention_label=label,
        retention_advice=advice,
    )
