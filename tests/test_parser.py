"""Unit and integration tests for Spanish payroll extraction and number sanitization."""

from __future__ import annotations

from decimal import Decimal

import pytest
from fpdf import FPDF, XPos, YPos

from src.parser import (
    PayrollParseError,
    detect_payroll_format,
    parse_payroll_pdf,
    parse_payroll_text,
    parse_spanish_amount,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2.450,50", Decimal("2450.50")),
        ("2.450,50 €", Decimal("2450.50")),
        ("€ 1.234.567,89", Decimal("1234567.89")),
        ("850,5", Decimal("850.50")),
        ("18,50%", Decimal("18.50")),
        ("-150,25", Decimal("-150.25")),
        ("150,25-", Decimal("-150.25")),
        ("2.450", Decimal("2450.00")),
        ("2450.50", Decimal("2450.50")),
        ("2,450.50", Decimal("2450.50")),
        ("0,00", Decimal("0.00")),
    ],
)
def test_parse_spanish_amount_valid(raw: str, expected: Decimal) -> None:
    assert parse_spanish_amount(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "EUR", "12,34,56", "1.2.34"])
def test_parse_spanish_amount_invalid(raw: str) -> None:
    with pytest.raises(PayrollParseError):
        parse_spanish_amount(raw)


def test_parse_sage_payroll_text_ignores_company_cif() -> None:
    sage_text = """
    SAGE NOMINAPLUS - RECIBO DE SALARIOS
    Empresa: Iberia Cloud Solutions S.L.    CIF: B87654321
    Trabajador: Carlos Ruiz    NIF: 12345678Z
    Periodo de liquidación: Del 1 al 31 de marzo de 2025

    A. TOTAL DEVENGADO: 3.250,00 €
    Total Aportaciones a la S.S.: 209,63 €
    Retención IRPF (19,00%): 617,50 €
    LÍQUIDO TOTAL A PERCIBIR (A - B): 2.422,87 €
    """
    parsed = parse_payroll_text(sage_text, source_filename="marzo_sage.pdf")

    assert parsed.detected_format == "Sage"
    assert parsed.company_name == "Iberia Cloud Solutions S.L."
    assert parsed.employee_nif == "12345678Z"
    assert parsed.month == 3
    assert parsed.year == 2025
    assert parsed.is_extra_pay is False
    assert parsed.gross_salary == Decimal("3250.00")
    assert parsed.ss_contribution == Decimal("209.63")
    assert parsed.irpf_rate == Decimal("19.00")
    assert parsed.irpf_amount == Decimal("617.50")
    assert parsed.net_salary == Decimal("2422.87")
    assert parsed.warnings == []


def test_parse_a3nom_sums_individual_ss_components() -> None:
    a3_text = """
    Wolters Kluwer - A3NOM
    Razón Social: FinTech Madrid S.A.   C.I.F.: A12345678
    Empleado: Laura Martín   D.N.I.: 00000000T
    Periodo: 01/04/2025 al 30/04/2025

    TOTAL DEVENGOS: 2.800,00 EUR
    Contingencias Comunes 4,70%: 131,60 EUR
    Desempleo 1,55%: 43,40 EUR
    Formación Profesional 0,10%: 2,80 EUR
    Mecanismo Equidad Intergeneracional 0,13%: 3,64 EUR
    I.R.P.F. 16,50% 462,00 EUR
    LÍQUIDO A PERCIBIR: 2.156,56 EUR
    """
    parsed = parse_payroll_text(a3_text)

    assert parsed.detected_format == "A3Nom"
    assert parsed.company_name == "FinTech Madrid S.A."
    assert parsed.employee_nif == "00000000T"
    assert parsed.month == 4
    assert parsed.year == 2025
    assert parsed.gross_salary == Decimal("2800.00")
    assert parsed.ss_contribution == Decimal("181.44")
    assert parsed.irpf_rate == Decimal("16.50")
    assert parsed.irpf_amount == Decimal("462.00")
    assert parsed.net_salary == Decimal("2156.56")
    assert parsed.warnings == []


def test_parse_meta4_extra_pay_with_nie() -> None:
    meta4_text = """
    Meta4 PeopleNet - PAGA EXTRAORDINARIA VERANO
    Empresa: Consulting Norte S.L.
    Perceptor: Alex Novak   NIE: X-1234567-L
    Liquidación: junio 2025

    Salario Bruto: 2.500,00
    Seguridad Social Trabajador: 0,00
    Tipo IRPF: 18,00%
    Cuota IRPF: 450,00
    Salario Neto: 2.050,00
    """
    parsed = parse_payroll_text(meta4_text)

    assert parsed.detected_format == "Meta4"
    assert parsed.employee_nif == "X1234567L"
    assert parsed.month == 6
    assert parsed.year == 2025
    assert parsed.is_extra_pay is True
    assert parsed.gross_salary == Decimal("2500.00")
    assert parsed.ss_contribution == Decimal("0.00")
    assert parsed.irpf_rate == Decimal("18.00")
    assert parsed.irpf_amount == Decimal("450.00")
    assert parsed.net_salary == Decimal("2050.00")


def test_parse_workday_infers_irpf_rate_and_flags_arithmetic_mismatch() -> None:
    workday_text = """
    Workday Payslip Spain
    Company / Compañía: Global Tech Spain S.L.
    Trabajador: María Pérez   NIF: 12345678Z
    Fecha: 31/05/2025

    GROSS PAY: 4.000,00
    TOTAL COTIZACIONES S.S.: 258,00
    Retención IRPF: 880,00
    NET PAY: 2.750,00
    """
    parsed = parse_payroll_text(workday_text)

    assert parsed.detected_format == "Workday"
    assert parsed.irpf_rate == Decimal("22.00")
    assert any("inferido" in w.lower() for w in parsed.warnings)
    assert any("descuadre aritmético" in w.lower() for w in parsed.warnings)


def test_parse_payroll_pdf_end_to_end() -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    lines = [
        "RECIBO DE SALARIOS - SAGE",
        "Empresa: Acme Fiscal Tech S.L.  CIF: B12345678",
        "Trabajador: Daniel Gomez  NIF: 12345678Z",
        "Periodo de liquidacion: Del 1 al 31 de enero de 2025",
        "A. TOTAL DEVENGADO: 3.000,00 EUR",
        "Total Aportaciones a la S.S.: 193,50 EUR",
        "Retencion IRPF (17,50%): 525,00 EUR",
        "LIQUIDO TOTAL A PERCIBIR: 2.281,50 EUR",
    ]
    for line in lines:
        pdf.cell(0, 8, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    raw_pdf = bytes(pdf.output())
    parsed = parse_payroll_pdf(raw_pdf, filename="enero_2025.pdf")

    assert parsed.company_name == "Acme Fiscal Tech S.L."
    assert parsed.employee_nif == "12345678Z"
    assert parsed.month == 1
    assert parsed.year == 2025
    assert parsed.gross_salary == Decimal("3000.00")
    assert parsed.ss_contribution == Decimal("193.50")
    assert parsed.irpf_rate == Decimal("17.50")
    assert parsed.irpf_amount == Decimal("525.00")
    assert parsed.net_salary == Decimal("2281.50")
    assert len(parsed.document_sha256) == 64
    assert parsed.source_filename == "enero_2025.pdf"


def test_parse_errors_on_empty_or_incomplete_payloads() -> None:
    with pytest.raises(PayrollParseError):
        parse_payroll_text("")

    with pytest.raises(PayrollParseError):
        parse_payroll_text("Empresa: Demo S.L.\nSin fecha ni importes")

    with pytest.raises(PayrollParseError):
        parse_payroll_pdf(b"")

    assert detect_payroll_format("Recibo genérico sin ERP") == "Estándar ES"


def test_parse_multipage_tabular_corporate_spanish_payroll() -> None:
    """Verify tabular layout with next-line Total Devengado, Descuento IRPF, and SS totals."""
    tabular_text = """
     Empresa   CLOUD IBERIA CORP SL Trabajador GARCIA LOPEZ, ANA
     C.I.F.    B12345678                Código     010001 / 001 N.I.F. 12345678Z
     Periodo de liquidación Del 01 al 30 de Noviembre de 2026 Total días cotizados 30
     Concepto                     Unidades    Valor Base Devengado      A Deducir
     SALARIO BASE                    30,00       80,00     2.400,00
     PAGA EXTRA NAVIDAD              30,00       80,00     2.400,00
     SEGURO MÉDICO*                   1,00       50,00        50,00
     Rdto Especie valoración                                              50,00
     Ing. a cuenta trabajadores                                           12,50
     Descuento IRPF                 25,00%     4.800,00                  1.200,00
       Base Dineraria IRPF Base Ingreso a Cuenta       Total Devengado Total Deducciones
            4.800,00      50,00                            4.850,00      1.572,50
                                                         Total Líquido   3.277,50
                                              Aportación del trabajador Aportación de la empresa
                                              Base  %  Aportación Base % Aportación
     Grupo Cotización    01 Contingencias Comunes 4.500,00 4,70 211,50 4.500,00 23,60 1.062,00
                                    Totales              310,00          1.450,00
    """
    parsed = parse_payroll_text(tabular_text, source_filename="noviembre_2026.pdf")

    assert parsed.company_name == "CLOUD IBERIA CORP SL"
    assert parsed.employee_nif == "12345678Z"
    assert parsed.month == 11
    assert parsed.year == 2026
    assert parsed.is_extra_pay is False
    assert parsed.gross_salary == Decimal("4850.00")
    assert parsed.ss_contribution == Decimal("310.00")
    assert parsed.irpf_rate == Decimal("25.00")
    assert parsed.irpf_amount == Decimal("1212.50")  # 1200.00 + 12.50 ingreso a cuenta
    assert parsed.net_salary == Decimal("3277.50")
    assert any("50.00" in w for w in parsed.warnings)
