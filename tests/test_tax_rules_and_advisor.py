"""Tests for versioned annual tax rules, BOE Open Data Radar, and Zero-PII AI Renta Explainer."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from scripts.boe_radar import extract_relevant_boe_matches, render_markdown_report

from src.ai_advisor import clear_ai_advisor_cache
from src.api import deps
from src.api.main import create_app
from src.config import get_settings
from src.tax_rules import get_tax_rules_for_year, list_available_tax_years


def _setup_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    db_name: str = "advisor.db",
    gemini_key: str = "test-advisor-gemini-key",
    advisor_limit: str = "5",
) -> TestClient:
    db_file = tmp_path / db_name
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-advisor-secret-key-at-least-32-b!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("GEMINI_API_KEY_AI_STUDIO", gemini_key)
    monkeypatch.setenv("AI_ADVISOR_DAILY_LIMIT", advisor_limit)
    clear_ai_advisor_cache()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
    return TestClient(create_app())


def _cleanup_client() -> None:
    clear_ai_advisor_cache()
    deps.get_db_manager().dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()


def test_versioned_annual_tax_rules_and_fallback() -> None:
    years = list_available_tax_years()
    assert 2025 in years
    assert 2026 in years
    assert 2027 in years

    r25 = get_tax_rules_for_year(2025)
    r26 = get_tax_rules_for_year(2026)
    r27 = get_tax_rules_for_year(2027)
    assert r25.mei_worker_rate_pct == Decimal("0.13")
    assert r26.mei_worker_rate_pct == Decimal("0.15")
    assert r27.mei_worker_rate_pct == Decimal("0.17")
    assert r26.single_payer_filing_threshold == Decimal("22000.00")
    assert r26.multi_payer_filing_threshold == Decimal("15876.00")

    # Future year falls back gracefully to nearest defined year (2027) preserving requested year
    r30 = get_tax_rules_for_year(2030)
    assert r30.year == 2030
    assert r30.mei_worker_rate_pct == Decimal("0.17")


def test_boe_radar_filters_tax_and_holiday_items_cleanly() -> None:
    sample_boe = {
        "data": {
            "sumario": {
                "diario": [
                    {
                        "seccion": [
                            {
                                "item": [
                                    {
                                        "identificador": "BOE-A-2026-21001",
                                        "titulo": (
                                            "Resolución por la que se publica la relación de "
                                            "fiestas laborales para el año 2028."
                                        ),
                                        "url_html": "https://www.boe.es/diario_boe/txt.php?id=BOE-A-2026-21001",
                                    },
                                    {
                                        "identificador": "BOE-A-2026-21002",
                                        "titulo": (
                                            "Orden por la que se desarrollan las normas legales "
                                            "de cotización a la Seguridad Social para 2027."
                                        ),
                                    },
                                    {
                                        "identificador": "BOE-A-2026-21999",
                                        "titulo": "Resolución sobre concesión de becas de música.",
                                    },
                                ]
                            }
                        ]
                    }
                ]
            }
        }
    }
    matches = extract_relevant_boe_matches(sample_boe, "2026-12-15")
    assert len(matches) == 2
    assert matches[0].boe_id == "BOE-A-2026-21001"
    assert "Calendario Laboral" in matches[0].topic
    assert matches[1].boe_id == "BOE-A-2026-21002"
    assert "Seguridad Social" in matches[1].topic

    md = render_markdown_report(matches)
    assert "BOE-A-2026-21001" in md
    assert "BOE-A-2026-21999" not in md


def test_demo_explain_uses_zero_ai_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _setup_client(tmp_path, monkeypatch, db_name="demo_explain.db")
    ai_calls = 0

    async def fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        nonlocal ai_calls
        ai_calls += 1
        return httpx.Response(200, json={})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    try:
        r = client.post("/api/v1/demo/explain", json={"year": 2026, "lang": "es"})
        assert r.status_code == 200
        exp = r.json()["explanation"]
        assert exp["engine"] == "demo_preset"
        assert len(exp["key_drivers"]) >= 1
        assert len(exp["recommended_actions"]) >= 1
        assert ai_calls == 0
    finally:
        _cleanup_client()


def test_fiscal_explain_zero_pii_cache_and_graceful_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_client(tmp_path, monkeypatch, db_name="ai_explain.db", advisor_limit="1")
    sent_payloads: list[dict[str, Any]] = []
    mode = {"status": 200}

    async def fake_post(
        self: httpx.AsyncClient,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        sent_payloads.append({"url": url, "headers": headers or {}, "body": json or {}})
        if mode["status"] != 200:
            return httpx.Response(mode["status"], json={"error": "rate_limited"})
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"headline":"Retención equilibrada en Madrid",'
                                        '"summary":"Tu empresa retiene cerca del tipo efectivo.",'
                                        '"key_drivers":["1 pagador activo en 2026"],'
                                        '"recommended_actions":["Revisa deducciones autonómicas"]}'
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    try:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "privado@secreto.es",
                "password": "StrongPassword123!",
                "full_name": "Nombre Super Secreto",
                "nif": "12345678Z",
                "autonomous_region": "Madrid",
            },
        )
        assert reg.status_code == 200
        hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # Create 1 sample payroll so summary is non-empty
        r_sample = client.post("/api/v1/payrolls/sample?year=2026&month=5", headers=hdr)
        assert r_sample.status_code == 200

        # 1st call -> Gemini AI Zero-PII
        r1 = client.post("/api/v1/fiscal/explain", headers=hdr, json={"year": 2026, "lang": "es"})
        assert r1.status_code == 200
        exp1 = r1.json()["explanation"]
        assert exp1["engine"] == "gemini_ai"
        assert exp1["cached"] is False
        assert len(sent_payloads) == 1

        # Verify strictly ZERO PII sent to Gemini
        raw_sent = json.dumps(sent_payloads[0]["body"])
        assert "privado@secreto.es" not in raw_sent
        assert "Nombre Super Secreto" not in raw_sent
        assert "12345678Z" not in raw_sent
        assert "test-advisor-gemini-key" not in sent_payloads[0]["url"]

        # 2nd call with same data hits daily quota (limit=1) -> degrades cleanly to deterministic
        r2 = client.post("/api/v1/fiscal/explain", headers=hdr, json={"year": 2026, "lang": "es"})
        assert r2.status_code == 200
        exp2 = r2.json()["explanation"]
        assert exp2["engine"] == "local_deterministic"
        assert len(sent_payloads) == 1

        # Test HTTP 429 fallback directly on fresh client/user
        clear_ai_advisor_cache()
        mode["status"] = 429
        reg2 = client.post(
            "/api/v1/auth/register",
            json={
                "email": "segundo@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Segundo Usuario",
                "nif": "00000000T",
                "autonomous_region": "Cataluña",
            },
        )
        hdr2 = {"Authorization": f"Bearer {reg2.json()['access_token']}"}
        client.post("/api/v1/payrolls/sample?year=2026&month=5", headers=hdr2)
        r3 = client.post("/api/v1/fiscal/explain", headers=hdr2, json={"year": 2026, "lang": "es"})
        assert r3.status_code == 200
        assert r3.json()["explanation"]["engine"] == "local_deterministic"
    finally:
        _cleanup_client()


def test_payroll_auditor_security_email_and_landing_headers() -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    from src.engine import compute_fiscal_summary
    from src.mailer import EmailService
    from src.models import PayrollRead

    uid = uuid4()
    now = datetime.now(UTC)
    payrolls = [
        PayrollRead(
            id=uuid4(),
            user_id=uid,
            company_name="Acme Spain S.L.",
            company_cif="B12345678",
            employee_nif="12345678Z",
            year=2026,
            month=1,
            is_extra_pay=False,
            gross_salary=Decimal("3000.00"),
            ss_contribution=Decimal("90.00"),  # 3.00% anomalous SS (< 4.50%)
            irpf_rate=Decimal("15.00"),
            irpf_amount=Decimal("450.00"),
            net_salary=Decimal("2460.00"),
            source_filename="jan.pdf",
            document_sha256="a" * 64,
            created_at=now,
        ),
        PayrollRead(
            id=uuid4(),
            user_id=uid,
            company_name="Acme Spain S.L.",
            company_cif="B12345678",
            employee_nif="12345678Z",
            year=2026,
            month=2,
            is_extra_pay=False,
            gross_salary=Decimal("5500.00"),  # Exceeds 2026 SS max base (5101.20)
            ss_contribution=Decimal("331.58"),
            irpf_rate=Decimal("22.00"),  # +7.00 pp jump (>= 5.00 pp)
            irpf_amount=Decimal("1210.00"),
            net_salary=Decimal("3958.42"),
            source_filename="feb.pdf",
            document_sha256="b" * 64,
            created_at=now,
        ),
    ]
    summary = compute_fiscal_summary(payrolls, year=2026, autonomous_region="Madrid")
    alerts_joined = " | ".join(summary.payroll_audit_alerts)
    assert "Base máxima SS" in alerts_joined
    assert "Seguridad Social atípica" in alerts_joined
    assert "Salto de IRPF" in alerts_joined

    res = EmailService().send_security_alert_email(
        recipient_email="user@example.com",
        recipient_name="Test User",
        event_title="2FA activado",
        event_detail="Detalle de prueba",
    )
    assert res.provider in {"dev-preview", "resend", "smtp"}

    headers_path = Path(__file__).resolve().parent.parent / "landing" / "_headers"
    headers_text = headers_path.read_text(encoding="utf-8")
    assert "Strict-Transport-Security" in headers_text
    assert "X-Frame-Options: DENY" in headers_text
    assert "Content-Security-Policy" in headers_text

