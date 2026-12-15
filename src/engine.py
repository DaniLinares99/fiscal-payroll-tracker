"""Spanish IRPF & Social Security fiscal aggregation and Renta projection engine."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise
from typing import Any

from src.deductions import TaxDeductionsInput, calculate_irpf_with_deductions
from src.models import FiscalSummary, PayrollRead, RetentionStatus, WhatIfSimulationResult
from src.tax_rules import get_tax_rules_for_year

_TWO_PLACES = Decimal("0.01")
_HUNDRED = Decimal("100")

TaxBrackets = tuple[tuple[Decimal | None, Decimal], ...]

# AEAT Combined Reference Scale (Estatal + Autonómica de Referencia, 50/50)
SPANISH_IRPF_BRACKETS: TaxBrackets = (
    (Decimal("12450.00"), Decimal("0.19")),
    (Decimal("20200.00"), Decimal("0.24")),
    (Decimal("35200.00"), Decimal("0.30")),
    (Decimal("60000.00"), Decimal("0.37")),
    (Decimal("300000.00"), Decimal("0.45")),
    (None, Decimal("0.47")),
)

# Escala General Estatal (Art. 63 LIRPF — común para régimen general)
STATE_IRPF_BRACKETS: TaxBrackets = (
    (Decimal("12450.00"), Decimal("0.095")),
    (Decimal("20200.00"), Decimal("0.120")),
    (Decimal("35200.00"), Decimal("0.150")),
    (Decimal("60000.00"), Decimal("0.185")),
    (Decimal("300000.00"), Decimal("0.225")),
    (None, Decimal("0.245")),
)

# Escalas Autonómicas de referencia (España — tramos autonómicos vigentes)
AUTONOMIC_IRPF_BRACKETS: dict[str, TaxBrackets] = {
    "Estatal (Referencia)": (
        (Decimal("12450.00"), Decimal("0.095")),
        (Decimal("20200.00"), Decimal("0.120")),
        (Decimal("35200.00"), Decimal("0.150")),
        (Decimal("60000.00"), Decimal("0.185")),
        (Decimal("300000.00"), Decimal("0.225")),
        (None, Decimal("0.225")),
    ),
    "Madrid": (
        (Decimal("13362.22"), Decimal("0.085")),
        (Decimal("19004.63"), Decimal("0.107")),
        (Decimal("35425.68"), Decimal("0.128")),
        (Decimal("57320.40"), Decimal("0.174")),
        (None, Decimal("0.205")),
    ),
    "Cataluña": (
        (Decimal("12450.00"), Decimal("0.105")),
        (Decimal("17707.20"), Decimal("0.120")),
        (Decimal("21000.00"), Decimal("0.140")),
        (Decimal("33007.20"), Decimal("0.150")),
        (Decimal("53407.20"), Decimal("0.188")),
        (Decimal("90000.00"), Decimal("0.215")),
        (Decimal("120000.00"), Decimal("0.235")),
        (Decimal("175000.00"), Decimal("0.245")),
        (None, Decimal("0.255")),
    ),
    "Andalucía": (
        (Decimal("13000.00"), Decimal("0.095")),
        (Decimal("21100.00"), Decimal("0.120")),
        (Decimal("35200.00"), Decimal("0.150")),
        (Decimal("60000.00"), Decimal("0.185")),
        (None, Decimal("0.225")),
    ),
    "Comunidad Valenciana": (
        (Decimal("12000.00"), Decimal("0.090")),
        (Decimal("22000.00"), Decimal("0.120")),
        (Decimal("32000.00"), Decimal("0.150")),
        (Decimal("42000.00"), Decimal("0.175")),
        (Decimal("52000.00"), Decimal("0.200")),
        (Decimal("65000.00"), Decimal("0.225")),
        (Decimal("80000.00"), Decimal("0.250")),
        (Decimal("120000.00"), Decimal("0.265")),
        (Decimal("140000.00"), Decimal("0.275")),
        (Decimal("175000.00"), Decimal("0.285")),
        (None, Decimal("0.295")),
    ),
    "Galicia": (
        (Decimal("12985.35"), Decimal("0.090")),
        (Decimal("21068.60"), Decimal("0.1165")),
        (Decimal("35200.00"), Decimal("0.149")),
        (Decimal("47600.00"), Decimal("0.184")),
        (Decimal("60000.00"), Decimal("0.214")),
        (None, Decimal("0.225")),
    ),
    "Aragón": (
        (Decimal("12450.00"), Decimal("0.100")),
        (Decimal("20200.00"), Decimal("0.125")),
        (Decimal("35200.00"), Decimal("0.155")),
        (Decimal("50000.00"), Decimal("0.190")),
        (Decimal("60000.00"), Decimal("0.210")),
        (Decimal("70000.00"), Decimal("0.220")),
        (Decimal("90000.00"), Decimal("0.235")),
        (Decimal("150000.00"), Decimal("0.245")),
        (None, Decimal("0.255")),
    ),
    "Asturias": (
        (Decimal("12450.00"), Decimal("0.100")),
        (Decimal("17707.20"), Decimal("0.120")),
        (Decimal("33007.20"), Decimal("0.140")),
        (Decimal("53407.20"), Decimal("0.185")),
        (Decimal("70000.00"), Decimal("0.215")),
        (Decimal("90000.00"), Decimal("0.225")),
        (Decimal("175000.00"), Decimal("0.250")),
        (None, Decimal("0.255")),
    ),
    "Islas Baleares": (
        (Decimal("10000.00"), Decimal("0.090")),
        (Decimal("18000.00"), Decimal("0.1125")),
        (Decimal("30000.00"), Decimal("0.1425")),
        (Decimal("48000.00"), Decimal("0.1725")),
        (Decimal("70000.00"), Decimal("0.1925")),
        (Decimal("90000.00"), Decimal("0.220")),
        (Decimal("120000.00"), Decimal("0.230")),
        (Decimal("175000.00"), Decimal("0.240")),
        (None, Decimal("0.2475")),
    ),
    "Canarias": (
        (Decimal("12450.00"), Decimal("0.090")),
        (Decimal("17707.20"), Decimal("0.115")),
        (Decimal("33007.20"), Decimal("0.140")),
        (Decimal("53407.20"), Decimal("0.185")),
        (Decimal("90000.00"), Decimal("0.235")),
        (Decimal("120000.00"), Decimal("0.250")),
        (None, Decimal("0.260")),
    ),
    "Cantabria": (
        (Decimal("13000.00"), Decimal("0.085")),
        (Decimal("21000.00"), Decimal("0.110")),
        (Decimal("35200.00"), Decimal("0.145")),
        (Decimal("48000.00"), Decimal("0.170")),
        (Decimal("65000.00"), Decimal("0.195")),
        (Decimal("90000.00"), Decimal("0.235")),
        (None, Decimal("0.245")),
    ),
    "Castilla-La Mancha": (
        (Decimal("12450.00"), Decimal("0.095")),
        (Decimal("20200.00"), Decimal("0.120")),
        (Decimal("35200.00"), Decimal("0.150")),
        (Decimal("60000.00"), Decimal("0.185")),
        (None, Decimal("0.225")),
    ),
    "Castilla y León": (
        (Decimal("12450.00"), Decimal("0.090")),
        (Decimal("20200.00"), Decimal("0.120")),
        (Decimal("35200.00"), Decimal("0.140")),
        (Decimal("53407.20"), Decimal("0.185")),
        (None, Decimal("0.215")),
    ),
    "Extremadura": (
        (Decimal("12450.00"), Decimal("0.080")),
        (Decimal("20200.00"), Decimal("0.125")),
        (Decimal("24200.00"), Decimal("0.155")),
        (Decimal("35200.00"), Decimal("0.165")),
        (Decimal("60000.00"), Decimal("0.205")),
        (Decimal("80200.00"), Decimal("0.235")),
        (Decimal("99200.00"), Decimal("0.240")),
        (Decimal("120200.00"), Decimal("0.245")),
        (None, Decimal("0.250")),
    ),
    "La Rioja": (
        (Decimal("12450.00"), Decimal("0.090")),
        (Decimal("20200.00"), Decimal("0.116")),
        (Decimal("35200.00"), Decimal("0.146")),
        (Decimal("40000.00"), Decimal("0.178")),
        (Decimal("50000.00"), Decimal("0.188")),
        (Decimal("60000.00"), Decimal("0.193")),
        (Decimal("120000.00"), Decimal("0.250")),
        (None, Decimal("0.270")),
    ),
    "Región de Murcia": (
        (Decimal("12450.00"), Decimal("0.095")),
        (Decimal("20200.00"), Decimal("0.112")),
        (Decimal("34000.00"), Decimal("0.133")),
        (Decimal("60000.00"), Decimal("0.179")),
        (None, Decimal("0.225")),
    ),
    "Navarra (Régimen Foral — ref.)": (
        (Decimal("12450.00"), Decimal("0.095")),
        (Decimal("20200.00"), Decimal("0.120")),
        (Decimal("35200.00"), Decimal("0.150")),
        (Decimal("60000.00"), Decimal("0.185")),
        (None, Decimal("0.225")),
    ),
    "País Vasco (Régimen Foral — ref.)": (
        (Decimal("12450.00"), Decimal("0.095")),
        (Decimal("20200.00"), Decimal("0.120")),
        (Decimal("35200.00"), Decimal("0.150")),
        (Decimal("60000.00"), Decimal("0.185")),
        (None, Decimal("0.225")),
    ),
    "Ceuta": (
        (Decimal("12450.00"), Decimal("0.095")),
        (Decimal("20200.00"), Decimal("0.120")),
        (Decimal("35200.00"), Decimal("0.150")),
        (Decimal("60000.00"), Decimal("0.185")),
        (None, Decimal("0.225")),
    ),
    "Melilla": (
        (Decimal("12450.00"), Decimal("0.095")),
        (Decimal("20200.00"), Decimal("0.120")),
        (Decimal("35200.00"), Decimal("0.150")),
        (Decimal("60000.00"), Decimal("0.185")),
        (None, Decimal("0.225")),
    ),
}

# Statutory LIRPF parameters (general taxpayer, single, < 65 years)
GENERAL_WORK_EXPENSES_DEDUCTION = Decimal("2000.00")  # Art. 19.2.f LIRPF
PERSONAL_MINIMUM_ALLOWANCE = Decimal("5550.00")  # Art. 57 LIRPF
DEPENDENTS_ALLOWANCES: tuple[Decimal, ...] = (
    Decimal("2400.00"),  # 1st child (Art. 58 LIRPF)
    Decimal("2700.00"),  # 2nd child
    Decimal("4000.00"),  # 3rd child
    Decimal("4500.00"),  # 4th and subsequent children
)

# Art. 93 LIRPF Special Expat Regime ("Ley Beckham")
BECKHAM_THRESHOLD = Decimal("600000.00")
BECKHAM_LOWER_RATE = Decimal("0.24")
BECKHAM_UPPER_RATE = Decimal("0.47")

# Art. 20 LIRPF low-income work reduction thresholds (2024/2025/2026)
ART20_LOWER_THRESHOLD = Decimal("14852.00")
ART20_UPPER_THRESHOLD = Decimal("19747.50")
ART20_MAX_REDUCTION = Decimal("7302.00")
ART20_PHASEOUT_SLOPE = Decimal("1.4915")

# Traffic-light thresholds for projected Renta delta (withheld - estimated liability)
UNDERWITHHOLDING_AMBER_LIMIT = Decimal("-250.00")
UNDERWITHHOLDING_RED_LIMIT = Decimal("-750.00")
OVERWITHHOLDING_AMBER_LIMIT = Decimal("600.00")

# Art. 96 LIRPF filing thresholds (Spain)
SINGLE_PAYER_FILING_THRESHOLD = Decimal("22000.00")
MULTI_PAYER_FILING_THRESHOLD = Decimal("15876.00")
SECOND_PAYER_TRIGGER_AMOUNT = Decimal("1500.00")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def compute_progressive_irpf_quota(
    base_amount: Decimal,
    brackets: TaxBrackets = SPANISH_IRPF_BRACKETS,
) -> Decimal:
    """Apply a progressive IRPF bracket table to a non-negative taxable base."""
    if base_amount <= Decimal("0.00"):
        return Decimal("0.00")

    quota = Decimal("0.00")
    lower_bound = Decimal("0.00")

    for upper_bound, marginal_rate in brackets:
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


def compute_personal_and_family_minimum(dependents_count: int = 0) -> Decimal:
    """Compute statutory AEAT personal + dependents allowance (Arts. 57 & 58 LIRPF)."""
    total = PERSONAL_MINIMUM_ALLOWANCE
    for idx in range(max(0, dependents_count)):
        allowance = DEPENDENTS_ALLOWANCES[min(idx, len(DEPENDENTS_ALLOWANCES) - 1)]
        total += allowance
    return _quantize(total)


def estimate_annual_irpf_liability(
    annual_gross: Decimal,
    annual_ss: Decimal,
    *,
    autonomous_region: str = "Estatal (Referencia)",
    is_beckham_regime: bool = False,
    dependents_count: int = 0,
    flexible_exempt_total: Decimal = Decimal("0.00"),
    pension_deduction: Decimal = Decimal("0.00"),
    tax_deductions: TaxDeductionsInput | None = None,
) -> Decimal:
    """Estimate total annual Spanish IRPF liability (General LIRPF or Art. 93 Beckham Law).

    General Pipeline (LIRPF):
      1. Bruto sujeto a IRPF = Bruto - Retribución Flexible Exenta (Art. 42)
      2. Rendimiento neto previo = Bruto sujeto - Cotizaciones SS
      3. Gastos deducibles generales (Art. 19.2.f) = 2.000,00 €
      4. Reducción rendimientos del trabajo (Art. 20) si aplica
      5. Base liquidable = max(0, rendimiento_neto - art20 - aportación plan de pensiones)
      6. Cuota íntegra = Cuota Estatal + Cuota Autonómica (descontando Mínimo Personal + Familiar)

    Beckham Law (Art. 93 LIRPF):
      - Flat 24% on gross salary up to 600.000,00 € and 47% on any excess above 600.000,00 €.
    """
    if annual_gross <= Decimal("0.00"):
        return Decimal("0.00")

    if tax_deductions is not None and tax_deductions.has_any_active_input():
        return calculate_irpf_with_deductions(
            annual_gross=annual_gross,
            annual_ss=annual_ss,
            autonomous_region=autonomous_region,
            is_beckham_regime=is_beckham_regime,
            dependents_count=dependents_count,
            flexible_exempt_total=flexible_exempt_total,
            pension_deduction=pension_deduction,
            deductions=tax_deductions,
        ).final_irpf_liability

    if is_beckham_regime:
        lower_slice = min(annual_gross, BECKHAM_THRESHOLD)
        upper_slice = max(Decimal("0.00"), annual_gross - BECKHAM_THRESHOLD)
        return _quantize((lower_slice * BECKHAM_LOWER_RATE) + (upper_slice * BECKHAM_UPPER_RATE))

    taxable_gross = max(Decimal("0.00"), annual_gross - flexible_exempt_total)
    rendimiento_previo = max(Decimal("0.00"), taxable_gross - annual_ss)
    rendimiento_neto = max(Decimal("0.00"), rendimiento_previo - GENERAL_WORK_EXPENSES_DEDUCTION)
    art20_reduction = compute_art20_work_reduction(rendimiento_neto)
    base_liquidable = max(
        Decimal("0.00"),
        rendimiento_neto - art20_reduction - max(Decimal("0.00"), pension_deduction),
    )

    autonomic_brackets = AUTONOMIC_IRPF_BRACKETS.get(
        autonomous_region, AUTONOMIC_IRPF_BRACKETS["Estatal (Referencia)"]
    )
    personal_family_min = compute_personal_and_family_minimum(dependents_count)
    min_base = min(base_liquidable, personal_family_min)

    state_quota = max(
        Decimal("0.00"),
        compute_progressive_irpf_quota(base_liquidable, STATE_IRPF_BRACKETS)
        - compute_progressive_irpf_quota(min_base, STATE_IRPF_BRACKETS),
    )
    autonomic_quota = max(
        Decimal("0.00"),
        compute_progressive_irpf_quota(base_liquidable, autonomic_brackets)
        - compute_progressive_irpf_quota(min_base, autonomic_brackets),
    )
    return _quantize(state_quota + autonomic_quota)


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
    autonomous_region: str = "Estatal (Referencia)",
    is_beckham_regime: bool = False,
    dependents_count: int = 0,
    pension_deduction: Decimal = Decimal("0.00"),
    remaining_pension_margin: Decimal = Decimal("0.00"),
    tax_deductions: TaxDeductionsInput | None = None,
) -> FiscalSummary:
    """Compute YTD fiscal totals, effective IRPF rate, and end-of-year Renta projection."""
    year_payrolls = [p for p in payrolls if p.year == year]
    payrolls_count = len(year_payrolls)

    if payrolls_count == 0:
        return FiscalSummary(
            year=year,
            autonomous_region=autonomous_region,
            is_beckham_regime=is_beckham_regime,
            dependents_count=dependents_count,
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
    regular_months_set = {p.month for p in regular_payrolls}
    standalone_extras = [
        p for p in year_payrolls if p.is_extra_pay and p.month in regular_months_set
    ]
    combined_extras = [
        p for p in year_payrolls if p.is_extra_pay and p.month not in regular_months_set
    ]
    distinct_months = len({p.month for p in year_payrolls})

    # Annualize YTD figures cleanly depending on 12 vs 14 payment structure
    if distinct_months >= 12:
        projected_annual_gross = total_gross
        projected_annual_ss = total_ss
        projected_annual_irpf = total_irpf
    else:
        if regular_payrolls:
            reg_months = Decimal(len(regular_months_set))
            avg_reg_gross = (
                sum((p.gross_salary for p in regular_payrolls), Decimal("0.00")) / reg_months
            )
            avg_reg_ss = (
                sum((p.ss_contribution for p in regular_payrolls), Decimal("0.00")) / reg_months
            )
            avg_reg_irpf = (
                sum((p.irpf_amount for p in regular_payrolls), Decimal("0.00")) / reg_months
            )
        else:
            # Combined monthly+extra payslips only: split 50/50 gross/IRPF to avoid doubling
            comb_n = Decimal(len(combined_extras) or 1)
            avg_reg_gross = (
                sum((p.gross_salary for p in combined_extras), Decimal("0.00")) / comb_n
            ) / Decimal("2")
            avg_reg_ss = sum((p.ss_contribution for p in combined_extras), Decimal("0.00")) / comb_n
            avg_reg_irpf = (
                sum((p.irpf_amount for p in combined_extras), Decimal("0.00")) / comb_n
            ) / Decimal("2")

        proj_reg_gross = avg_reg_gross * Decimal("12")
        proj_reg_ss = avg_reg_ss * Decimal("12")
        proj_reg_irpf = avg_reg_irpf * Decimal("12")

        actual_extra_gross = sum((p.gross_salary for p in standalone_extras), Decimal("0.00"))
        actual_extra_ss = sum((p.ss_contribution for p in standalone_extras), Decimal("0.00"))
        actual_extra_irpf = sum((p.irpf_amount for p in standalone_extras), Decimal("0.00"))
        for p in combined_extras:
            actual_extra_gross += max(Decimal("0.00"), p.gross_salary - avg_reg_gross)
            actual_extra_ss += max(Decimal("0.00"), p.ss_contribution - avg_reg_ss)
            actual_extra_irpf += max(Decimal("0.00"), p.irpf_amount - avg_reg_irpf)

        recorded_extras = len(standalone_extras) + len(combined_extras)

        if annual_payments == 14:
            target_extras = 2
            if recorded_extras >= target_extras:
                proj_extra_gross = actual_extra_gross
                proj_extra_ss = actual_extra_ss
                proj_extra_irpf = actual_extra_irpf
            elif recorded_extras > 0:
                extra_factor = Decimal(target_extras) / Decimal(recorded_extras)
                proj_extra_gross = actual_extra_gross * extra_factor
                proj_extra_ss = actual_extra_ss * extra_factor
                proj_extra_irpf = actual_extra_irpf * extra_factor
            else:
                # Estimate 2 extra pays from avg monthly gross/IRPF (SS prorated in Spain)
                proj_extra_gross = avg_reg_gross * Decimal("2")
                proj_extra_ss = Decimal("0.00")
                proj_extra_irpf = avg_reg_irpf * Decimal("2")

            projected_annual_gross = _quantize(proj_reg_gross + proj_extra_gross)
            projected_annual_ss = _quantize(proj_reg_ss + proj_extra_ss)
            projected_annual_irpf = _quantize(proj_reg_irpf + proj_extra_irpf)
        else:
            projected_annual_gross = _quantize(proj_reg_gross + actual_extra_gross)
            projected_annual_ss = _quantize(proj_reg_ss + actual_extra_ss)
            projected_annual_irpf = _quantize(proj_reg_irpf + actual_extra_irpf)

    total_flexible_exempt = _quantize(
        sum((p.flexible_exempt_amount for p in year_payrolls), Decimal("0.00"))
    )
    projected_flexible_exempt = (
        _quantize((total_flexible_exempt / Decimal(distinct_months)) * Decimal("12"))
        if distinct_months < 12 and distinct_months > 0
        else total_flexible_exempt
    )

    deductions_savings_eur = Decimal("0.00")
    deductions_breakdown_dict: dict[str, Any] | None = None
    if tax_deductions is not None and tax_deductions.has_any_active_input():
        breakdown = calculate_irpf_with_deductions(
            annual_gross=projected_annual_gross,
            annual_ss=projected_annual_ss,
            autonomous_region=autonomous_region,
            is_beckham_regime=is_beckham_regime,
            dependents_count=dependents_count,
            flexible_exempt_total=projected_flexible_exempt,
            pension_deduction=pension_deduction,
            remaining_pension_margin=remaining_pension_margin,
            deductions=tax_deductions,
        )
        estimated_liability = breakdown.final_irpf_liability
        deductions_savings_eur = breakdown.total_tax_savings_eur
        deductions_breakdown_dict = breakdown.model_dump(mode="json")
    else:
        estimated_liability = estimate_annual_irpf_liability(
            annual_gross=projected_annual_gross,
            annual_ss=projected_annual_ss,
            autonomous_region=autonomous_region,
            is_beckham_regime=is_beckham_regime,
            dependents_count=dependents_count,
            flexible_exempt_total=projected_flexible_exempt,
            pension_deduction=pension_deduction,
        )
    projected_rate_needed = (
        max(Decimal("0.00"), _quantize((estimated_liability / projected_annual_gross) * _HUNDRED))
        if projected_annual_gross > Decimal("0.00")
        else Decimal("0.00")
    )
    projected_renta_delta = _quantize(projected_annual_irpf - estimated_liability)

    status, label, advice = evaluate_retention_traffic_light(
        projected_renta_delta=projected_renta_delta,
        projected_annual_gross=projected_annual_gross,
    )

    # Multi-payer analysis (Art. 96 LIRPF: 2+ employers in same year, grouped by CIF if present)
    gross_by_company: dict[str, Decimal] = {}
    for p in year_payrolls:
        cif_key = p.company_cif.strip().upper()
        key = cif_key if cif_key else p.company_name.strip().upper()
        gross_by_company[key] = gross_by_company.get(key, Decimal("0.00")) + p.gross_salary

    distinct_payers = len(gross_by_company)
    sorted_totals = sorted(gross_by_company.values(), reverse=True)
    secondary_payers_gross = _quantize(sum(sorted_totals[1:], Decimal("0.00")))

    annual_rules = get_tax_rules_for_year(year)
    renta_filing_required = projected_annual_gross > annual_rules.single_payer_filing_threshold or (
        distinct_payers >= 2
        and secondary_payers_gross > annual_rules.second_payer_trigger_amount
        and projected_annual_gross > annual_rules.multi_payer_filing_threshold
    )

    multi_payer_alert: str | None = None
    if distinct_payers >= 2:
        if secondary_payers_gross > annual_rules.second_payer_trigger_amount:
            multi_payer_alert = (
                f"Detectados {distinct_payers} pagadores en {year} "
                f"(2.º y siguientes: {secondary_payers_gross:,.2f} € > "
                f"{annual_rules.second_payer_trigger_amount:,.0f} €). "
                "Según el Art. 96 LIRPF, el límite de obligación de declarar baja de "
                f"{annual_rules.single_payer_filing_threshold:,.0f} € a "
                f"{annual_rules.multi_payer_filing_threshold:,.0f} € anuales y suele generar "
                "retención insuficiente."
            )
        else:
            multi_payer_alert = (
                f"Detectados {distinct_payers} pagadores en {year} "
                f"(2.º y siguientes: {secondary_payers_gross:,.2f} € ≤ "
                f"{annual_rules.second_payer_trigger_amount:,.0f} €). "
                f"Mientras no superes {annual_rules.second_payer_trigger_amount:,.0f} € del "
                f"2.º pagador se mantiene el umbral de "
                f"{annual_rules.single_payer_filing_threshold:,.0f} €."
            )

    # Exact IRPF % needed on remaining projected gross to land near 0 € in Renta
    recommended_remaining_rate: Decimal | None = None
    remaining_gross = projected_annual_gross - total_gross
    if distinct_months < 12 and remaining_gross > Decimal("0.00"):
        remaining_tax_needed = max(Decimal("0.00"), estimated_liability - total_irpf)
        raw_rate = (remaining_tax_needed / remaining_gross) * _HUNDRED
        recommended_remaining_rate = _quantize(
            min(Decimal("47.00"), max(Decimal("0.00"), raw_rate))
        )

    # Deterministic Spanish Payroll Auditor (SS ceiling, SS rate anomaly, IRPF jump)
    payroll_audit_alerts: list[str] = []
    regular_sorted = sorted(
        [p for p in year_payrolls if not p.is_extra_pay and p.gross_salary > Decimal("0.00")],
        key=lambda p: (p.month, p.company_name),
    )
    ss_ceiling_hits = [
        p for p in regular_sorted if p.gross_salary > annual_rules.ss_max_monthly_base
    ]
    if ss_ceiling_hits:
        payroll_audit_alerts.append(
            f"Base máxima SS ({annual_rules.ss_max_monthly_base:,.2f} €/mes en {year}) "
            f"alcanzada en {len(ss_ceiling_hits)} nómina(s): tu cotización obrera está topada."
        )
    expected_ss_pct = Decimal("6.35") + annual_rules.mei_worker_rate_pct
    for p in regular_sorted:
        if (
            Decimal("500.00") < p.gross_salary <= annual_rules.ss_max_monthly_base
            and p.ss_contribution > Decimal("0.00")
        ):
            ss_pct = _quantize((p.ss_contribution / p.gross_salary) * _HUNDRED)
            if ss_pct < Decimal("4.50") or ss_pct > Decimal("8.50"):
                payroll_audit_alerts.append(
                    f"Nómina {year}-{p.month:02d}: Seguridad Social atípica "
                    f"({ss_pct:.2f}% frente al ~{expected_ss_pct:.2f}% habitual con MEI "
                    f"{annual_rules.mei_worker_rate_pct:.2f}%)."
                )
                break
    for prev, curr in pairwise(regular_sorted):
        if prev.company_name.strip().upper() == curr.company_name.strip().upper():
            irpf_diff = curr.irpf_rate - prev.irpf_rate
            if abs(irpf_diff) >= Decimal("5.00"):
                direction = "subió" if irpf_diff > 0 else "bajó"
                payroll_audit_alerts.append(
                    f"Salto de IRPF en {year}-{curr.month:02d}: tu retención {direction} "
                    f"{abs(irpf_diff):.2f} pp ({prev.irpf_rate:.2f}% → {curr.irpf_rate:.2f}%). "
                    "Verifica si corresponde a una regularización de RRHH."
                )
                break

    return FiscalSummary(
        year=year,
        autonomous_region=autonomous_region,
        is_beckham_regime=is_beckham_regime,
        dependents_count=dependents_count,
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
        distinct_payers=distinct_payers,
        secondary_payers_gross=secondary_payers_gross,
        renta_filing_required=renta_filing_required,
        multi_payer_alert=multi_payer_alert,
        recommended_remaining_irpf_rate=recommended_remaining_rate,
        deductions_savings_eur=deductions_savings_eur,
        deductions_breakdown=deductions_breakdown_dict,
        payroll_audit_alerts=payroll_audit_alerts,
    )


def simulate_what_if_scenario(
    summary: FiscalSummary,
    *,
    salary_change_pct: Decimal = Decimal("0.00"),
    extra_bonus_eur: Decimal = Decimal("0.00"),
    custom_irpf_rate_pct: Decimal | None = None,
) -> WhatIfSimulationResult:
    """Simulate annual IRPF & net impact of a raise, bonus, or voluntary IRPF % change."""
    base_gross = summary.projected_annual_gross
    base_ss = summary.projected_annual_ss
    ss_ratio = (base_ss / base_gross) if base_gross > Decimal("0.00") else Decimal("0.0645")

    multiplier = Decimal("1.00") + (salary_change_pct / _HUNDRED)
    sim_gross = _quantize(max(Decimal("0.00"), (base_gross * multiplier) + extra_bonus_eur))

    # Spanish Social Security maximum contribution base cap (~58,914 €/year in 2025/2026)
    ss_max_base = Decimal("58914.00")
    sim_ss = _quantize(min(sim_gross, ss_max_base) * ss_ratio)

    effective_rate = (
        custom_irpf_rate_pct if custom_irpf_rate_pct is not None else summary.effective_irpf_rate
    )
    sim_withheld = _quantize((sim_gross * effective_rate) / _HUNDRED)
    sim_liability = estimate_annual_irpf_liability(
        annual_gross=sim_gross,
        annual_ss=sim_ss,
        autonomous_region=summary.autonomous_region,
        is_beckham_regime=summary.is_beckham_regime,
        dependents_count=summary.dependents_count,
    )
    sim_delta = _quantize(sim_withheld - sim_liability)
    sim_net = _quantize(max(Decimal("0.00"), sim_gross - sim_ss - sim_withheld))
    status, label, _ = evaluate_retention_traffic_light(sim_delta, sim_gross)

    return WhatIfSimulationResult(
        simulated_annual_gross=sim_gross,
        simulated_annual_ss=sim_ss,
        simulated_annual_irpf_withheld=sim_withheld,
        simulated_irpf_liability=sim_liability,
        simulated_annual_net=sim_net,
        simulated_renta_delta=sim_delta,
        simulated_effective_rate=_quantize(effective_rate),
        retention_status=status,
        retention_label=label,
    )


def compare_new_job_offer(
    *,
    current_annual_gross: Decimal,
    offer_annual_gross: Decimal,
    annual_payments: int = 12,
    autonomous_region: str = "Madrid",
    is_beckham_regime: bool = False,
    dependents_count: int = 0,
) -> dict[str, str]:
    """Compare current compensation vs. a new job offer (net pay and effective IRPF)."""
    ss_max_base = Decimal("58914.00")
    ss_rate = Decimal("0.0645")
    payments = Decimal(max(12, annual_payments))

    def _calc(gross: Decimal) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
        ss = _quantize(min(gross, ss_max_base) * ss_rate)
        irpf = estimate_annual_irpf_liability(
            gross,
            ss,
            autonomous_region=autonomous_region,
            is_beckham_regime=is_beckham_regime,
            dependents_count=dependents_count,
        )
        net = _quantize(max(Decimal("0.00"), gross - ss - irpf))
        monthly_net = _quantize(net / payments)
        eff_rate = (
            _quantize((irpf / gross) * _HUNDRED) if gross > Decimal("0.00") else Decimal("0.00")
        )
        return ss, irpf, net, monthly_net, eff_rate

    _, cur_irpf, cur_net, cur_m_net, cur_eff = _calc(current_annual_gross)
    _, new_irpf, new_net, new_m_net, new_eff = _calc(offer_annual_gross)
    return {
        "current_annual_net": f"{cur_net:.2f}",
        "current_monthly_net": f"{cur_m_net:.2f}",
        "current_irpf": f"{cur_irpf:.2f}",
        "current_effective_rate": f"{cur_eff:.2f}",
        "offer_annual_net": f"{new_net:.2f}",
        "offer_monthly_net": f"{new_m_net:.2f}",
        "offer_irpf": f"{new_irpf:.2f}",
        "offer_effective_rate": f"{new_eff:.2f}",
        "monthly_net_delta": f"{_quantize(new_m_net - cur_m_net):.2f}",
        "annual_net_delta": f"{_quantize(new_net - cur_net):.2f}",
    }
