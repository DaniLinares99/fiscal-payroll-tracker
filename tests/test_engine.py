"""Unit tests for the Spanish IRPF/SS fiscal aggregation and Renta projection engine."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from src.engine import (
    compute_art20_work_reduction,
    compute_fiscal_summary,
    compute_personal_and_family_minimum,
    compute_progressive_irpf_quota,
    estimate_annual_irpf_liability,
    evaluate_retention_traffic_light,
    simulate_what_if_scenario,
)
from src.models import PayrollRead, RetentionStatus, UserProfileRead
from src.report import generate_annual_fiscal_report_pdf


def _make_payroll(
    *,
    month: int,
    year: int = 2025,
    gross: str = "3000.00",
    ss: str = "193.50",
    irpf_rate: str = "18.00",
    irpf_amount: str = "540.00",
    net: str = "2266.50",
    is_extra_pay: bool = False,
) -> PayrollRead:
    return PayrollRead(
        id=uuid4(),
        user_id=uuid4(),
        company_name="Tech Iberia S.L.",
        employee_nif="12345678Z",
        year=year,
        month=month,
        is_extra_pay=is_extra_pay,
        gross_salary=Decimal(gross),
        ss_contribution=Decimal(ss),
        irpf_rate=Decimal(irpf_rate),
        irpf_amount=Decimal(irpf_amount),
        net_salary=Decimal(net),
        source_filename=f"nomina_{month}.pdf",
        document_sha256="a" * 64,
        created_at=datetime.now(UTC),
    )


def test_empty_payrolls_returns_zeroed_summary() -> None:
    summary = compute_fiscal_summary([], year=2025)
    assert summary.payrolls_count == 0
    assert summary.total_gross == Decimal("0.00")
    assert summary.effective_irpf_rate == Decimal("0.00")
    assert summary.net_work_income_pre_reductions == Decimal("0.00")
    assert summary.retention_status == RetentionStatus.GREEN


def test_ytd_aggregation_and_effective_irpf_rate() -> None:
    payrolls = [
        _make_payroll(month=1, gross="3000.00", ss="193.50", irpf_amount="540.00", net="2266.50"),
        _make_payroll(month=2, gross="3500.00", ss="225.75", irpf_amount="700.00", net="2574.25"),
        _make_payroll(
            month=3, year=2024, gross="9999.00", ss="500.00", irpf_amount="2000.00", net="7499.00"
        ),
    ]

    summary = compute_fiscal_summary(payrolls, year=2025, annual_payments=12)

    assert summary.payrolls_count == 2
    assert summary.months_covered == 2
    assert summary.total_gross == Decimal("6500.00")
    assert summary.total_ss == Decimal("419.25")
    assert summary.total_irpf == Decimal("1240.00")
    assert summary.total_net == Decimal("4840.75")
    # (1240 / 6500) * 100 = 19.0769... -> 19.08
    assert summary.effective_irpf_rate == Decimal("19.08")
    # Bruto - SS = 6500.00 - 419.25 = 6080.75
    assert summary.net_work_income_pre_reductions == Decimal("6080.75")
    # 2 months annualized to 12 months (x6)
    assert summary.projected_annual_gross == Decimal("39000.00")
    assert summary.projected_annual_ss == Decimal("2515.50")
    assert summary.projected_annual_irpf_withheld == Decimal("7440.00")


def test_progressive_brackets_and_art20_reduction() -> None:
    # First bracket only: 10,000 * 0.19 = 1,900.00
    assert compute_progressive_irpf_quota(Decimal("10000.00")) == Decimal("1900.00")
    # First + second bracket: 12,450 * 0.19 + (20,200 - 12,450) * 0.24 = 2365.50 + 1860.00 = 4225.50
    assert compute_progressive_irpf_quota(Decimal("20200.00")) == Decimal("4225.50")

    # Art. 20 low-income work reduction
    assert compute_art20_work_reduction(Decimal("12000.00")) == Decimal("7302.00")
    assert compute_art20_work_reduction(Decimal("25000.00")) == Decimal("0.00")

    # Low salary (SMI ~ 15,876 €) should have very small IRPF liability after Art. 20 + personal min
    low_liability = estimate_annual_irpf_liability(Decimal("15876.00"), Decimal("1024.00"))
    assert Decimal("0.00") <= low_liability < Decimal("500.00")

    # Mid salary (40,000 € gross, 2,580 € SS) -> realistic Spanish IRPF ~ 7,500-8,500 €
    mid_liability = estimate_annual_irpf_liability(Decimal("40000.00"), Decimal("2580.00"))
    assert Decimal("7000.00") < mid_liability < Decimal("8800.00")


def test_retention_traffic_light_states() -> None:
    # RED: high under-withholding (e.g., 45,000 € projected gross with only 2% IRPF withheld)
    under_payrolls = [
        _make_payroll(
            month=m,
            gross="3750.00",
            ss="241.88",
            irpf_rate="2.00",
            irpf_amount="75.00",
            net="3433.12",
        )
        for m in range(1, 5)
    ]
    red_summary = compute_fiscal_summary(under_payrolls, year=2025, annual_payments=12)
    assert red_summary.retention_status == RetentionStatus.RED
    assert red_summary.projected_renta_delta < Decimal("-750.00")

    # GREEN: well-calibrated withholding matching liability closely
    est = estimate_annual_irpf_liability(Decimal("36000.00"), Decimal("2322.00"))
    monthly_irpf = (est / Decimal("12")).quantize(Decimal("0.01"))
    aligned_payrolls = [
        _make_payroll(
            month=m,
            gross="3000.00",
            ss="193.50",
            irpf_rate="17.50",
            irpf_amount=str(monthly_irpf),
            net=str(Decimal("3000.00") - Decimal("193.50") - monthly_irpf),
        )
        for m in range(1, 7)
    ]
    green_summary = compute_fiscal_summary(aligned_payrolls, year=2025, annual_payments=12)
    assert green_summary.retention_status == RetentionStatus.GREEN
    assert abs(green_summary.projected_renta_delta) <= Decimal("250.00")

    # AMBER: moderate under-withholding (-450 €) and high over-withholding (+900 €)
    status_mod, _, _ = evaluate_retention_traffic_light(Decimal("-450.00"), Decimal("36000.00"))
    assert status_mod == RetentionStatus.AMBER

    status_over, _, _ = evaluate_retention_traffic_light(Decimal("900.00"), Decimal("36000.00"))
    assert status_over == RetentionStatus.AMBER


def test_fourteen_payments_projection_includes_extra_pays() -> None:
    payrolls = [
        _make_payroll(month=1, gross="2500.00", ss="180.00", irpf_amount="400.00", net="1920.00"),
        _make_payroll(month=2, gross="2500.00", ss="180.00", irpf_amount="400.00", net="1920.00"),
    ]
    summary_12 = compute_fiscal_summary(payrolls, year=2025, annual_payments=12)
    summary_14 = compute_fiscal_summary(payrolls, year=2025, annual_payments=14)

    assert summary_12.projected_annual_gross == Decimal("30000.00")
    assert summary_14.projected_annual_gross == Decimal("35000.00")
    assert summary_14.estimated_annual_irpf_liability > summary_12.estimated_annual_irpf_liability


def test_autonomous_region_brackets_affect_irpf_liability() -> None:
    gross = Decimal("45000.00")
    ss = Decimal("2902.50")

    madrid = estimate_annual_irpf_liability(gross, ss, autonomous_region="Madrid")
    estatal = estimate_annual_irpf_liability(gross, ss, autonomous_region="Estatal (Referencia)")
    cataluna = estimate_annual_irpf_liability(gross, ss, autonomous_region="Cataluña")

    assert madrid < estatal < cataluna

    payrolls = [
        _make_payroll(month=1, gross="3750.00", ss="241.88", irpf_amount="750.00", net="2758.12")
    ]
    summary_madrid = compute_fiscal_summary(payrolls, year=2025, autonomous_region="Madrid")
    summary_cat = compute_fiscal_summary(payrolls, year=2025, autonomous_region="Cataluña")

    assert summary_madrid.autonomous_region == "Madrid"
    assert summary_cat.autonomous_region == "Cataluña"
    assert (
        summary_madrid.estimated_annual_irpf_liability < summary_cat.estimated_annual_irpf_liability
    )


def test_multipayer_art96_alert_what_if_and_pdf_report() -> None:
    p1 = _make_payroll(
        month=1,
        gross="1600.00",
        ss="103.20",
        irpf_rate="8.00",
        irpf_amount="128.00",
        net="1368.80",
    )
    p2 = p1.model_copy(
        update={
            "id": uuid4(),
            "month": 2,
            "company_name": "Segundo Pagador S.A.",
            "gross_salary": Decimal("1600.00"),
        }
    )
    summary = compute_fiscal_summary([p1, p2], year=2025, autonomous_region="Madrid")

    # Projected gross = 19,200 € (< 22k €) BUT 2nd payer = 1,600 € (> 1,500 €) -> Renta required!
    assert summary.distinct_payers == 2
    assert summary.secondary_payers_gross == Decimal("1600.00")
    assert summary.renta_filing_required is True
    assert summary.multi_payer_alert is not None
    assert summary.recommended_remaining_irpf_rate is not None

    sim = simulate_what_if_scenario(
        summary,
        salary_change_pct=Decimal("10.00"),
        extra_bonus_eur=Decimal("3000.00"),
        custom_irpf_rate_pct=Decimal("15.00"),
    )
    assert sim.simulated_annual_gross > summary.projected_annual_gross
    assert sim.simulated_effective_rate == Decimal("15.00")

    user = UserProfileRead(
        user_id=uuid4(),
        email="demo@empresa.es",
        full_name="Daniel Linares",
        nif="12345678Z",
        role="user",
        is_email_verified=True,
        annual_payments=12,
        autonomous_region="Madrid",
        created_at=datetime.now(UTC),
    )
    pdf_bytes = generate_annual_fiscal_report_pdf(user, summary, [p1, p2])
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1500


def test_beckham_law_flat_24_percent_and_600k_threshold() -> None:
    assert estimate_annual_irpf_liability(
        Decimal("100000.00"),
        Decimal("5000.00"),
        is_beckham_regime=True,
    ) == Decimal("24000.00")
    # 600,000 EUR at 24% (144,000) + 100,000 EUR excess at 47% (47,000) = 191,000 EUR
    assert estimate_annual_irpf_liability(
        Decimal("700000.00"),
        Decimal("0.00"),
        is_beckham_regime=True,
    ) == Decimal("191000.00")


def test_dependents_reduce_estimated_liability() -> None:
    base = estimate_annual_irpf_liability(Decimal("40000.00"), Decimal("2580.00"))
    with_kids = estimate_annual_irpf_liability(
        Decimal("40000.00"),
        Decimal("2580.00"),
        dependents_count=2,
    )
    assert with_kids < base
    assert compute_personal_and_family_minimum(0) == Decimal("5550.00")
    assert compute_personal_and_family_minimum(2) == Decimal("10650.00")


def test_combined_extra_pay_does_not_inflate_projection() -> None:
    regular_jan_to_may = [
        _make_payroll(month=m, year=2026, gross="3000.00", ss="190.00", irpf_amount="600.00")
        for m in range(1, 6)
    ]
    june_combined = _make_payroll(
        month=6,
        year=2026,
        gross="6000.00",
        ss="190.00",
        irpf_amount="1200.00",
        is_extra_pay=True,
    )
    summary = compute_fiscal_summary(
        [*regular_jan_to_may, june_combined], year=2026, annual_payments=14
    )
    assert summary.projected_annual_gross == Decimal("42000.00")
    assert summary.projected_annual_irpf_withheld == Decimal("8400.00")


def test_all_spanish_autonomous_regions_supported() -> None:
    from src.engine import AUTONOMIC_IRPF_BRACKETS

    assert len(AUTONOMIC_IRPF_BRACKETS) == 20
    for region in AUTONOMIC_IRPF_BRACKETS:
        quota = estimate_annual_irpf_liability(
            Decimal("40000.00"), Decimal("2580.00"), autonomous_region=region
        )
        assert quota > Decimal("0.00")
