"""Automated tests for 3-level hybrid payroll parser, Zero-PII Gemini fallback,
savings tax brackets (Base del Ahorro), and UptimeRobot route stability.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from fpdf import FPDF

from src.ai_parser import anonymize_payroll_text, clear_ai_parser_cache
from src.api import deps
from src.api.main import create_app
from src.config import get_settings
from src.deductions import TaxDeductionsInput, calculate_irpf_with_deductions
from src.parser import evaluate_parse_confidence, parse_payroll_text


def _setup_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    db_name: str = "ai_parser.db",
    gemini_key: str = "test-gemini-ai-studio-key",
    daily_limit: str = "15",
) -> TestClient:
    db_file = tmp_path / db_name
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-ai-parser-secret-key-at-least-32b!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("GEMINI_API_KEY_AI_STUDIO", gemini_key)
    monkeypatch.setenv("AI_PARSER_DAILY_LIMIT", daily_limit)
    clear_ai_parser_cache()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
    return TestClient(create_app())


def _cleanup_client() -> None:
    clear_ai_parser_cache()
    deps.get_db_manager().dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()


def _make_pdf_bytes(lines: list[str]) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for line in lines:
        safe = line.encode("latin-1", "replace").decode("latin-1")
        pdf.cell(0, 7, text=safe, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _register_and_auth_header(
    client: TestClient, *, email: str = "dani@empresa.es", nif: str = "12345678Z"
) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "Usuario Prueba",
            "nif": nif,
            "autonomous_region": "Madrid",
        },
    )
    assert r.status_code == 200
    tok = r.json()["access_token"]
    return {"Authorization": f"Bearer {tok}"}


def test_sap_sorigue_level1_parses_locally_without_ai() -> None:
    sap_text = """
SORIGUÉ, S.A.U.                              N.I.F. EMPRESA: A25007832
C/ Alcalá 100                                 C.C.C.: 25/0012345/67
Trabajador: PRUEBA ANONIMIZADO               N.I.F.: 12345678Z
Período de liquidación
01.04.2026 - 30.04.2026
Antigüedad: 12.01.2026
CONCEPTOS SALARIALES          UNIDADES     PRECIO     DEVENGOS     DEDUCCIONES
Salario Base                  30,00                   2.850,00
Plus Convenio                                           456,39
/350 Cotización Cont.Comunes   4,70%      2.935,26                   137,96
/370 Cotiz.Desemp.,F.P.,F.G.S  1,65%      2.935,26                    48,43
/380 Cotización M.E.I.         0,15%      2.935,26                     4,40
/385 Cotización Solidaridad                                           36,91
19,72%                         2.935,26   /401 Retención a cta. IRPF 578,83
TOTAL DEVENGO                             TOTAL DEDUCCIONES          LÍQUIDO A PERCIBIR
3.306,39                                  806,53                     2.436,73
Aportación Empresarial Seg. Social                                   998,42
"""
    parsed = parse_payroll_text(sap_text, source_filename="nomina_abril.pdf")
    confident, reasons = evaluate_parse_confidence(parsed)

    assert confident is True, f"Expected confident Level 1 parse, got reasons={reasons}"
    assert parsed.company_name == "SORIGUÉ, S.A.U."
    assert parsed.company_cif == "A25007832"
    assert parsed.employee_nif == "12345678Z"
    assert parsed.year == 2026
    assert parsed.month == 4
    assert parsed.gross_salary == Decimal("3306.39")
    assert parsed.ss_contribution == Decimal("227.70")
    assert parsed.irpf_amount == Decimal("578.83")
    assert parsed.irpf_rate == Decimal("19.72")
    assert parsed.net_salary == Decimal("2436.73")


def test_anonymize_payroll_text_strips_all_personal_pii() -> None:
    raw = (
        "Trabajador: JUAN PEREZ GARCIA\n"
        "NIF: 12345678Z\n"
        "Domicilio: Calle Mayor 42 28001 Madrid\n"
        "Email: juan.perez@correo.es\n"
        "NAF: 28/12345678/90\n"
        "IBAN: ES91 2100 0418 4502 0005 1332\n"
        "Empresa: ACME TECH S.L. CIF B99887766\n"
        "Total Devengado 3.200,00 EUR\n"
    )
    sanitized = anonymize_payroll_text(raw)

    assert "JUAN PEREZ GARCIA" not in sanitized
    assert "12345678Z" not in sanitized
    assert "Calle Mayor 42" not in sanitized
    assert "juan.perez@correo.es" not in sanitized
    assert "12345678" not in sanitized  # NAF digits stripped
    assert "ES91" not in sanitized
    assert "ACME TECH S.L." in sanitized
    assert "[NIF_REDACTED]" in sanitized
    assert "[IBAN_REDACTED]" in sanitized
    assert "[NAME_REDACTED]" in sanitized


def test_upload_unknown_layout_uses_zero_pii_gemini_and_returns_needs_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_client(tmp_path, monkeypatch, db_name="gemini_review.db")
    captured_requests: list[dict[str, Any]] = []

    async def fake_post(
        self: httpx.AsyncClient,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        captured_requests.append({"url": url, "headers": headers or {}, "body": json or {}})
        payload_out = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": (
                                    '{"company_name":"ACME ESPAÑA S.L.","company_cif":"B87654321",'
                                    '"year":2026,"month":5,"is_extra_pay":false,'
                                    '"gross_salary":3100.00,"ss_contribution":198.50,'
                                    '"irpf_rate":18.50,"irpf_amount":573.50,'
                                    '"net_salary":2328.00,"flexible_exempt_amount":0.00,'
                                    '"detected_format":"Custom ERP"}'
                                )
                            }
                        ]
                    }
                }
            ]
        }
        return httpx.Response(200, json=payload_out)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    try:
        hdr = _register_and_auth_header(client)
        weird_pdf = _make_pdf_bytes([
            "ACME ESPAÑA S.L. B87654321",
            "Trabajador: CARLOS RUIZ",
            "NIF: 12345678Z",
            "IBAN: ES79 2100 0813 6101 2345 6789",
            "Ejercicio Fiscal Mayo 2026",
            "Resumen atipico sin etiquetas estandar ni columnas de nomina habituales",
        ])

        r1 = client.post(
            "/api/v1/payrolls/upload",
            headers=hdr,
            files={"files": ("atipica.pdf", weird_pdf, "application/pdf")},
        )
        assert r1.status_code == 200
        res1 = r1.json()["results"][0]
        assert res1["status"] == "needs_review"
        assert res1["engine"] == "ai_assisted"
        assert res1["draft"]["company_name"] == "ACME ESPAÑA S.L."
        assert res1["draft"]["gross_salary"] == 3100.00
        assert res1["draft"]["net_salary"] == 2328.00

        # Verify zero-PII prompt sent to Gemini & API key passed only via header
        assert len(captured_requests) == 1
        sent_body_str = json.dumps(captured_requests[0]["body"])
        assert "12345678Z" not in sent_body_str
        assert "CARLOS RUIZ" not in sent_body_str
        assert "ES79" not in sent_body_str
        assert "[NIF_REDACTED]" in sent_body_str
        assert "test-gemini-ai-studio-key" not in captured_requests[0]["url"]
        assert captured_requests[0]["headers"].get("x-goog-api-key") == "test-gemini-ai-studio-key"

        # Uploading identical PDF hits SHA-256 cache without calling Gemini again
        r2 = client.post(
            "/api/v1/payrolls/upload",
            headers=hdr,
            files={"files": ("atipica.pdf", weird_pdf, "application/pdf")},
        )
        assert r2.status_code == 200
        assert r2.json()["results"][0]["status"] == "needs_review"
        assert len(captured_requests) == 1
    finally:
        _cleanup_client()


def test_scanned_pdf_rejected_without_ai_and_blocks_wrong_nif(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_client(tmp_path, monkeypatch, db_name="digital_only.db")
    calls = 0

    async def fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    try:
        hdr = _register_and_auth_header(client)
        blank_pdf = _make_pdf_bytes([])  # Simulates scanned image-only PDF (<40 chars text)

        # Scanned/image PDF is rejected cleanly with 0 Gemini calls (digital PDFs only)
        r_scan = client.post(
            "/api/v1/payrolls/upload",
            headers=hdr,
            files={"files": ("escaneada.pdf", blank_pdf, "application/pdf")},
        )
        assert r_scan.status_code == 200
        assert r_scan.json()["results"][0]["status"] == "error"
        assert "pdf digital" in r_scan.json()["results"][0]["detail"].lower()
        assert calls == 0

        # Wrong-person NIF PDF is strictly blocked even if layout is unknown
        other_nif_pdf = _make_pdf_bytes([
            "OTRA EMPRESA S.L.",
            "NIF trabajador: 00000000T",
            "Formato desconocido junio 2026",
            "Texto adicional para superar cuarenta caracteres",
        ])
        r_wrong = client.post(
            "/api/v1/payrolls/upload",
            headers=hdr,
            files={"files": ("ajena.pdf", other_nif_pdf, "application/pdf")},
        )
        assert r_wrong.status_code == 200
        assert r_wrong.json()["results"][0]["status"] == "error"
        assert "NIF/NIE" in r_wrong.json()["results"][0]["detail"]
        assert calls == 0
    finally:
        _cleanup_client()


def test_gemini_timeout_and_daily_quota_degrade_gracefully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_client(tmp_path, monkeypatch, db_name="quota_timeout.db", daily_limit="1")
    mode = {"timeout": True}

    async def fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        if mode["timeout"]:
            raise httpx.ReadTimeout("simulated timeout")
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"company_name":"QUOTA TEST S.L.","company_cif":"",'
                                        '"year":2026,"month":3,"is_extra_pay":false,'
                                        '"gross_salary":2200.0,"ss_contribution":140.0,'
                                        '"irpf_rate":12.0,"irpf_amount":264.0,'
                                        '"net_salary":1796.0}'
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
        hdr = _register_and_auth_header(client)
        pdf1 = _make_pdf_bytes([
            "NIF: 12345678Z",
            "Documento uno desconocido marzo 2026 sin etiquetas numericas claras",
        ])
        pdf2 = _make_pdf_bytes([
            "NIF: 12345678Z",
            "Documento dos desconocido abril 2026 sin etiquetas numericas claras",
        ])

        # Attempt 1 hits timeout -> clean error (not HTTP 500) and consumes daily quota (limit=1)
        r1 = client.post(
            "/api/v1/payrolls/upload",
            headers=hdr,
            files={"files": ("doc1.pdf", pdf1, "application/pdf")},
        )
        assert r1.status_code == 200
        assert r1.json()["results"][0]["status"] == "error"
        assert "tiempo de espera" in r1.json()["results"][0]["detail"].lower()

        # Attempt 2 on different PDF is blocked by daily AI quota even if Gemini recovers
        mode["timeout"] = False
        r2 = client.post(
            "/api/v1/payrolls/upload",
            headers=hdr,
            files={"files": ("doc2.pdf", pdf2, "application/pdf")},
        )
        assert r2.status_code == 200
        assert r2.json()["results"][0]["status"] == "error"
        assert "intentos" in r2.json()["results"][0]["detail"].lower()
    finally:
        _cleanup_client()


def test_savings_income_base_brackets_and_loss_offset() -> None:
    base_bd = calculate_irpf_with_deductions(
        annual_gross=Decimal("40000.00"),
        annual_ss=Decimal("2540.00"),
        autonomous_region="Madrid",
    )
    # Test progressive savings brackets on 60,000 EUR:
    # 6,000 * 19% = 1,140 + 44,000 * 21% = 9,240 + 10,000 * 23% = 2,300 => 12,680.00 EUR
    bd_high = calculate_irpf_with_deductions(
        annual_gross=Decimal("40000.00"),
        annual_ss=Decimal("2540.00"),
        autonomous_region="Madrid",
        deductions=TaxDeductionsInput(
            savings_interest_dividends_eur=Decimal("10000.00"),
            savings_capital_gains_eur=Decimal("55000.00"),
            savings_capital_losses_eur=Decimal("5000.00"),
            savings_withholdings_eur=Decimal("1900.00"),
        ),
    )
    assert bd_high.savings_taxable_base == Decimal("60000.00")
    assert bd_high.savings_base_tax == Decimal("12680.00")
    assert bd_high.savings_withholdings_applied == Decimal("1900.00")
    assert bd_high.final_irpf_liability == base_bd.final_irpf_liability + Decimal("10780.00")

    # Test Art. 49 LIRPF 25% yield loss-offset rule:
    # 1,000 EUR interest - min(1,000, 25% of 1,000 = 250) -> 750 base * 19% = 142.50 EUR
    bd_loss = calculate_irpf_with_deductions(
        annual_gross=Decimal("40000.00"),
        annual_ss=Decimal("2540.00"),
        autonomous_region="Madrid",
        deductions=TaxDeductionsInput(
            savings_interest_dividends_eur=Decimal("1000.00"),
            savings_capital_gains_eur=Decimal("0.00"),
            savings_capital_losses_eur=Decimal("1000.00"),
        ),
    )
    assert bd_loss.savings_taxable_base == Decimal("750.00")
    assert bd_loss.savings_base_tax == Decimal("142.50")

    # Verify annual PDF & XLSX reports include Level 7 Savings Base summary lines
    import io
    from datetime import UTC, datetime
    from uuid import uuid4

    from openpyxl import load_workbook

    from src.engine import compute_fiscal_summary
    from src.models import PayrollRead, UserProfileRead
    from src.report import generate_annual_fiscal_report_pdf, generate_annual_fiscal_report_xlsx

    uid = uuid4()
    now = datetime.now(UTC)
    payrolls = [
        PayrollRead(
            id=uuid4(),
            user_id=uid,
            company_name="ACME S.L.",
            company_cif="B12345678",
            employee_nif="12345678Z",
            year=2026,
            month=m,
            is_extra_pay=False,
            gross_salary=Decimal("3333.33"),
            ss_contribution=Decimal("211.67"),
            irpf_rate=Decimal("18.00"),
            irpf_amount=Decimal("600.00"),
            net_salary=Decimal("2521.66"),
            source_filename=f"p{m}.pdf",
            document_sha256="b" * 64,
            created_at=now,
        )
        for m in range(1, 13)
    ]
    sav_ded = TaxDeductionsInput(
        savings_interest_dividends_eur=Decimal("10000.00"),
        savings_withholdings_eur=Decimal("1900.00"),
    )
    summary = compute_fiscal_summary(
        payrolls,
        year=2026,
        autonomous_region="Madrid",
        tax_deductions=sav_ded,
    )
    profile = UserProfileRead(
        user_id=uid,
        email="tester@fiscaltracker.es",
        full_name="Tester Ahorro",
        nif="12345678Z",
        annual_payments=12,
        autonomous_region="Madrid",
        created_at=now,
    )
    pdf_bytes = generate_annual_fiscal_report_pdf(profile, summary, payrolls)
    xlsx_bytes = generate_annual_fiscal_report_xlsx(profile, summary, payrolls)
    assert pdf_bytes.startswith(b"%PDF")
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    ws_ded = wb["Deducciones_Renta"]
    concepts = [row[1] for row in ws_ded.iter_rows(values_only=True)]
    assert "Cuota Base del Ahorro (19%-30%)" in concepts
    assert "Retenciones Base del Ahorro aplicadas" in concepts


def test_uptimerobot_health_register_head_and_blog_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_client(tmp_path, monkeypatch, db_name="uptime_routes.db")
    try:
        r_health_get = client.get("/health")
        assert r_health_get.status_code == 200
        assert r_health_get.json()["status"] == "ok"

        r_health_head = client.head("/health")
        assert r_health_head.status_code == 200

        r_health_db = client.get("/health/db")
        assert r_health_db.status_code == 200
        assert r_health_db.json() == {"status": "ok", "db": "ok"}

        r_reg_head = client.head("/register")
        assert r_reg_head.status_code == 200

        r_root_head = client.head("/")
        assert r_root_head.status_code == 200

        r_blog = client.get("/blog", follow_redirects=False)
        assert r_blog.status_code == 302
        assert r_blog.headers.get("location") == "https://fiscaltracker.es/"

        r_blog_sub = client.head("/blog/guia-irpf", follow_redirects=False)
        assert r_blog_sub.status_code == 302
        assert r_blog_sub.headers.get("location") == "https://fiscaltracker.es/"
    finally:
        _cleanup_client()


def test_encrypted_pdf_returns_friendly_password_notice_without_ai(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pdfplumber

    client = _setup_client(tmp_path, monkeypatch, db_name="encrypted_pdf.db")
    ai_calls = 0

    async def fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        nonlocal ai_calls
        ai_calls += 1
        return httpx.Response(200, json={})

    def fake_open(*args: Any, **kwargs: Any) -> Any:
        raise Exception("PDFPasswordIncorrect: File is encrypted with a password")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(pdfplumber, "open", fake_open)
    try:
        hdr = _register_and_auth_header(client)
        dummy_pdf = _make_pdf_bytes(["dummy"])
        r = client.post(
            "/api/v1/payrolls/upload",
            headers=hdr,
            files={"files": ("cifrada.pdf", dummy_pdf, "application/pdf")},
        )
        assert r.status_code == 200
        entry = r.json()["results"][0]
        assert entry["status"] == "error"
        assert "contraseña" in entry["detail"].lower()
        assert ai_calls == 0
    finally:
        _cleanup_client()


def test_local_ocr_fallback_reads_print_to_pdf_without_ai(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import src.api.main as api_main

    client = _setup_client(tmp_path, monkeypatch, db_name="local_ocr.db")
    ai_calls = 0

    async def fake_post(self: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        nonlocal ai_calls
        ai_calls += 1
        return httpx.Response(200, json={})

    async def fake_ocr(raw_bytes: bytes, **kwargs: Any) -> str:
        return (
            "SORIGUÉ, S.A.U.\nA25007832\nNIF 12345678Z\n"
            "Período de liquidación 01.07.2026 - 31.07.2026\n"
            "4,85% 3.503,23 /350 Trab.cont.comunes 169,90\n"
            "1,55% 3.503,23 /370 Trab.desempleo 54,30\n"
            "0,10% 3.503,23 /380 Trab.formac.profesional 3,50\n"
            "20,25% 2.935,26 /401 Retención a cta. IRPF 594,39\n"
            "Base IRPF Total Devengo Total Deducido\n"
            "2.935,26 3.298,39 885,22\n"
            "Líquido a percibir 2.413,17 €\n"
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(api_main, "extract_ocr_text_async", fake_ocr)
    try:
        hdr = _register_and_auth_header(client)
        # Blank text-less PDF simulating Microsoft Print to PDF
        blank_pdf = _make_pdf_bytes([])
        r = client.post(
            "/api/v1/payrolls/upload",
            headers=hdr,
            files={"files": ("2607_NOMINA_JULIO_2026.pdf", blank_pdf, "application/pdf")},
        )
        assert r.status_code == 200
        entry = r.json()["results"][0]
        assert entry["status"] == "saved"
        assert entry["engine"] == "local_ocr"
        assert ai_calls == 0

        payrolls = client.get("/api/v1/payrolls?year=2026", headers=hdr).json()["items"]
        assert len(payrolls) == 1
        assert payrolls[0]["month"] == 7
        assert payrolls[0]["gross_salary"] == "3298.39"
        assert payrolls[0]["net_salary"] == "2413.17"
    finally:
        _cleanup_client()

