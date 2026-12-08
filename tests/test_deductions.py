"""Unit, fiscal-law, report & multi-tenant security tests for IRPF tax deductions."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.api import deps
from src.api.main import create_app
from src.config import get_settings
from src.deductions import (
    TaxDeductionsInput,
    calculate_irpf_with_deductions,
    compare_individual_vs_joint,
    get_deductions_catalog,
)
from src.engine import compute_fiscal_summary
from src.models import PayrollRead, UserProfileRead
from src.report import generate_annual_fiscal_report_pdf, generate_annual_fiscal_report_xlsx


def _setup_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db_name: str = "ded.db"
) -> TestClient:
    db_file = tmp_path / db_name
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-deductions-secret-key-at-least-32-bytes!!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "false")
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
    return TestClient(create_app())


def _cleanup_client() -> None:
    deps.get_db_manager().dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()


def test_work_expenses_and_base_reductions_caps() -> None:
    res = calculate_irpf_with_deductions(
        annual_gross=Decimal("42000.00"),
        annual_ss=Decimal("2709.00"),
        autonomous_region="Madrid",
        deductions=TaxDeductionsInput(
            union_dues_eur=Decimal("240.00"),
            professional_college_eur=Decimal("900.00"),  # capped at 500
            legal_defense_eur=Decimal("800.00"),  # capped at 300
            geographic_mobility=True,  # +2000
            spouse_pension_eur=Decimal("1800.00"),  # capped at 1000
            joint_filing_mode="biparental",  # +3400
        ),
    )
    # 2000 base + 240 + 500 + 300 + 2000 = 5040
    assert res.work_expenses_total == Decimal("5040.00")
    # 1000 spouse pension + 3400 joint = 4400
    assert res.base_reductions_total == Decimal("4400.00")
    assert res.final_irpf_liability < res.baseline_irpf_liability
    assert res.total_tax_savings_eur > Decimal("1500.00")


def test_donations_80_45_and_mortgage_and_ev_caps() -> None:
    res = calculate_irpf_with_deductions(
        annual_gross=Decimal("55000.00"),
        annual_ss=Decimal("3547.50"),
        autonomous_region="Madrid",
        deductions=TaxDeductionsInput(
            mortgage_pre_2013_eur=Decimal("12000.00"),  # capped at 9040 * 15% = 1356
            donations_ngo_eur=Decimal("650.00"),  # 250*0.80 (200) + 400*0.45 (180) = 380
            donations_ngo_recurrent=True,
            ev_purchase_eur=Decimal("30000.00"),  # capped 20k * 15% = 3000
            ev_charger_eur=Decimal("6000.00"),  # capped 4k * 15% = 600
        ),
    )
    applied_map = {item.label: item.deducted_base_or_quota for item in res.applied_items}
    assert applied_map["Hipoteca vivienda habitual (compra pre-2013)"] == Decimal("1356.00")
    assert applied_map["Donativos a ONGs / Ley de Mecenazgo"] == Decimal("380.00")
    assert applied_map["Compra de vehículo eléctrico enchufable"] == Decimal("3000.00")
    assert applied_map["Instalación punto de recarga vehículo eléctrico"] == Decimal("600.00")
    assert res.total_tax_savings_eur == Decimal("5336.00")


def test_rent_pre2015_phaseout_and_income_cutoff() -> None:
    low_income = calculate_irpf_with_deductions(
        annual_gross=Decimal("18000.00"),
        annual_ss=Decimal("1161.00"),
        autonomous_region="Madrid",
        deductions=TaxDeductionsInput(rent_pre_2015_eur=Decimal("6000.00")),
    )
    assert any(
        item.label.startswith("Alquiler vivienda habitual (contrato pre-2015)")
        for item in low_income.applied_items
    )

    high_income = calculate_irpf_with_deductions(
        annual_gross=Decimal("35000.00"),
        annual_ss=Decimal("2257.50"),
        autonomous_region="Madrid",
        deductions=TaxDeductionsInput(rent_pre_2015_eur=Decimal("6000.00")),
    )
    assert any("supera el límite estatal" in w for w in high_income.warnings)
    assert high_income.total_tax_savings_eur == Decimal("0.00")


def test_negative_deductions_and_advance_payment_toggle() -> None:
    without_advance = calculate_irpf_with_deductions(
        annual_gross=Decimal("24000.00"),
        annual_ss=Decimal("1548.00"),
        autonomous_region="Madrid",
        deductions=TaxDeductionsInput(
            maternity_children_count=1,
            maternity_daycare_eur=Decimal("1500.00"),  # capped at 1000
            maternity_already_received_advance=False,
            large_family_category="general",  # 1200
            large_family_extra_children=1,  # +600
        ),
    )
    # 1200 maternity + 1000 daycare + 1800 large family = 4000 negative credits
    assert without_advance.negative_deductions_total == Decimal("4000.00")
    assert without_advance.final_irpf_liability < Decimal("0.00")

    with_advance = calculate_irpf_with_deductions(
        annual_gross=Decimal("24000.00"),
        annual_ss=Decimal("1548.00"),
        autonomous_region="Madrid",
        deductions=TaxDeductionsInput(
            maternity_children_count=1,
            maternity_daycare_eur=Decimal("1500.00"),
            maternity_already_received_advance=True,  # 1200/yr already paid monthly; daycare stays!
            large_family_category="general",
            large_family_already_received_advance=True,
        ),
    )
    assert with_advance.negative_deductions_total == Decimal("1000.00")


def test_regional_catalog_eligibility_and_beckham_foral_warnings() -> None:
    cat_val = get_deductions_catalog("Comunidad Valenciana")
    assert any(r["id"] == "val_sport" for r in cat_val["rules"])

    eligible_val = calculate_irpf_with_deductions(
        annual_gross=Decimal("28000.00"),
        annual_ss=Decimal("1806.00"),
        autonomous_region="Comunidad Valenciana",
        deductions=TaxDeductionsInput(
            regional_items={"val_sport": Decimal("400.00")},  # 30% = 120 €
        ),
    )
    assert eligible_val.autonomic_quota_deductions == Decimal("120.00")

    over_limit_val = calculate_irpf_with_deductions(
        annual_gross=Decimal("60000.00"),
        annual_ss=Decimal("3800.00"),
        autonomous_region="Comunidad Valenciana",
        deductions=TaxDeductionsInput(
            regional_items={"val_sport": Decimal("400.00")},
        ),
    )
    assert over_limit_val.autonomic_quota_deductions == Decimal("0.00")
    assert any("no aplicable" in w for w in over_limit_val.warnings)

    beckham = calculate_irpf_with_deductions(
        annual_gross=Decimal("80000.00"),
        annual_ss=Decimal("3800.00"),
        autonomous_region="Madrid",
        is_beckham_regime=True,
        deductions=TaxDeductionsInput(donations_ngo_eur=Decimal("1000.00")),
    )
    assert beckham.final_irpf_liability == Decimal("19200.00")
    assert beckham.total_tax_savings_eur == Decimal("0.00")
    assert any("Ley Beckham" in w for w in beckham.warnings)

    foral = calculate_irpf_with_deductions(
        annual_gross=Decimal("36000.00"),
        annual_ss=Decimal("2300.00"),
        autonomous_region="País Vasco (Régimen Foral — ref.)",
    )
    assert foral.is_foral_region is True
    assert any("Régimen Foral" in w for w in foral.warnings)


def test_engine_summary_and_reports_include_deductions() -> None:
    uid = uuid4()
    now = datetime.now(UTC)
    payrolls = [
        PayrollRead(
            id=uuid4(),
            user_id=uid,
            company_name="Empresa Test S.L.",
            company_cif="B12345678",
            employee_nif="12345678Z",
            year=2026,
            month=m,
            is_extra_pay=False,
            gross_salary=Decimal("3000.00"),
            ss_contribution=Decimal("193.50"),
            irpf_rate=Decimal("18.00"),
            irpf_amount=Decimal("540.00"),
            net_salary=Decimal("2266.50"),
            source_filename=f"p{m}.pdf",
            document_sha256="a" * 64,
            created_at=now,
        )
        for m in range(1, 13)
    ]
    ded = TaxDeductionsInput(
        union_dues_eur=Decimal("180.00"),
        donations_ngo_eur=Decimal("250.00"),  # 200 €
    )
    summary = compute_fiscal_summary(
        payrolls,
        year=2026,
        autonomous_region="Madrid",
        tax_deductions=ded,
    )
    assert summary.deductions_savings_eur > Decimal("200.00")
    assert summary.deductions_breakdown is not None

    profile = UserProfileRead(
        user_id=uid,
        email="tester@fiscaltracker.es",
        full_name="Tester Renta",
        nif="12345678Z",
        annual_payments=12,
        autonomous_region="Madrid",
        created_at=now,
    )
    pdf_bytes = generate_annual_fiscal_report_pdf(profile, summary, payrolls)
    xlsx_bytes = generate_annual_fiscal_report_xlsx(profile, summary, payrolls)
    assert pdf_bytes.startswith(b"%PDF")
    assert b"PK" in xlsx_bytes[:4]


def test_api_deductions_multitenant_isolation_gdpr_and_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_client(tmp_path, monkeypatch, "ded_api.db")
    try:
        r_a = client.post(
            "/api/v1/auth/register",
            json={
                "email": "user_a@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Usuario A",
                "nif": "12345678Z",
                "autonomous_region": "Comunidad Valenciana",
            },
        )
        r_b = client.post(
            "/api/v1/auth/register",
            json={
                "email": "user_b@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Usuario B",
                "nif": "87654321X",
                "autonomous_region": "Madrid",
            },
        )
        assert r_a.status_code == 200 and r_b.status_code == 200
        hdr_a = {"Authorization": f"Bearer {r_a.json()['access_token']}"}
        hdr_b = {"Authorization": f"Bearer {r_b.json()['access_token']}"}

        assert client.post("/api/v1/payrolls/sample", headers=hdr_a).status_code == 200

        put_res = client.put(
            "/api/v1/deductions?year=2026",
            headers=hdr_a,
            json={
                "donations_ngo_eur": "250.00",
                "regional_items": {"val_sport": "300.00"},
            },
        )
        assert put_res.status_code == 200
        body_a = put_res.json()
        assert Decimal(body_a["breakdown"]["total_tax_savings_eur"]) > Decimal("0.00")

        # User B must NEVER see User A's saved deductions
        get_b = client.get("/api/v1/deductions?year=2026", headers=hdr_b)
        assert get_b.status_code == 200
        assert Decimal(get_b.json()["deductions"]["donations_ngo_eur"]) == Decimal("0.00")
        assert get_b.json()["deductions"]["regional_items"] == {}

        # Summary reflects saved deductions for User A + WOW brackets & tips
        sum_a = client.get("/api/v1/fiscal/summary?year=2026", headers=hdr_a).json()
        assert Decimal(sum_a["summary"]["deductions_savings_eur"]) > Decimal("0.00")
        assert len(sum_a["deductions_breakdown"]["brackets_breakdown"]) >= 5

        # Joint vs Individual API (authenticated + demo)
        jc_a = client.post(
            "/api/v1/deductions/compare-joint",
            headers=hdr_a,
            json={"year": 2026, "spouse_annual_gross": "0.00"},
        )
        assert jc_a.status_code == 200
        assert jc_a.json()["comparison"]["recommended_mode"] == "joint"

        jc_demo = client.post(
            "/api/v1/demo/deductions/compare-joint",
            json={"year": 2026, "spouse_annual_gross": "38000.00", "region": "Madrid"},
        )
        assert jc_demo.status_code == 200
        assert jc_demo.json()["comparison"]["recommended_mode"] == "individual"

        # GDPR Art. 20 export includes User A's tax_deductions
        exp_a = client.get("/api/v1/fiscal/export.json", headers=hdr_a).json()
        assert len(exp_a["tax_deductions"]) == 1
        assert exp_a["tax_deductions"][0]["fiscal_year"] == 2026

        # Demo preview works without auth and without DB mutation
        demo_prev = client.post(
            "/api/v1/demo/deductions/preview",
            json={
                "year": 2026,
                "region": "Madrid",
                "deductions": {"ev_purchase_eur": "20000.00"},
            },
        )
        assert demo_prev.status_code == 200
        assert Decimal(demo_prev.json()["breakdown"]["total_tax_savings_eur"]) == Decimal("3000.00")

        # GDPR Art. 17 account delete cascades cleanly
        assert client.delete("/api/v1/auth/me", headers=hdr_a).status_code == 200
        assert client.get("/api/v1/deductions", headers=hdr_a).status_code == 401

        # Unauthenticated GET /api/v1/deductions (no cookie, no Bearer) returns 401
        client.cookies.clear()
        assert client.get("/api/v1/deductions").status_code == 401
    finally:
        _cleanup_client()


def test_brackets_visualizer_optimization_tips_and_joint_comparator() -> None:
    bd = calculate_irpf_with_deductions(
        annual_gross=Decimal("45000.00"),
        annual_ss=Decimal("2902.50"),
        autonomous_region="Madrid",
        remaining_pension_margin=Decimal("1500.00"),
    )
    assert len(bd.brackets_breakdown) >= 6
    current_slices = [s for s in bd.brackets_breakdown if s.is_current_marginal]
    assert len(current_slices) == 1
    assert bd.marginal_rate_pct > bd.effective_rate_pct
    assert Decimal("500.00") < bd.next_1000_eur_net_gain < Decimal("900.00")
    tip_cats = {t.category for t in bd.optimization_tips}
    assert {"Previsión", "Mecenazgo", "Empresa"} <= tip_cats

    # Beckham regime has 24% flat marginal slice
    bk = calculate_irpf_with_deductions(
        annual_gross=Decimal("90000.00"),
        annual_ss=Decimal("3800.00"),
        is_beckham_regime=True,
    )
    assert bk.marginal_rate_pct == Decimal("24.00")
    assert bk.next_1000_eur_net_gain == Decimal("760.00")
    assert bk.optimization_tips == []

    # Joint wins when spouse has no income; Individual wins when both earn 40k
    j_wins = compare_individual_vs_joint(
        taxpayer_gross=Decimal("42000.00"),
        taxpayer_ss=Decimal("2709.00"),
        spouse_gross=Decimal("0.00"),
        autonomous_region="Madrid",
        dependents_count=1,
    )
    assert j_wins.recommended_mode == "joint"
    assert j_wins.savings_eur > Decimal("500.00")

    i_wins = compare_individual_vs_joint(
        taxpayer_gross=Decimal("40000.00"),
        taxpayer_ss=Decimal("2580.00"),
        spouse_gross=Decimal("40000.00"),
        autonomous_region="Madrid",
        dependents_count=1,
    )
    assert i_wins.recommended_mode == "individual"
    assert i_wins.savings_eur > Decimal("1000.00")
