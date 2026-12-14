"""Executive Annual Fiscal Summary PDF generator (for tax advisors & personal Renta archive)."""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

from fpdf import FPDF, XPos, YPos
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from src.models import FiscalSummary, PayrollRead, UserProfileRead
from src.pensions import PensionReadSchema
from src.security import mask_nif

_MONTH_NAMES: dict[int, str] = {
    1: "Enero",
    2: "Febrero",
    3: "Marzo",
    4: "Abril",
    5: "Mayo",
    6: "Junio",
    7: "Julio",
    8: "Agosto",
    9: "Septiembre",
    10: "Octubre",
    11: "Noviembre",
    12: "Diciembre",
}


def _safe_latin1(text: str) -> str:
    """Convert text safely for built-in Helvetica PDF fonts (replacing € and unsupported chars)."""
    replaced = (
        text.replace("€", "EUR").replace("\u2014", "-").replace("\u2013", "-").replace("≤", "<=")
    )
    return replaced.encode("latin-1", errors="replace").decode("latin-1")


def _fmt_eur(amount: Decimal) -> str:
    formatted = f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{formatted} EUR"


def generate_annual_fiscal_report_pdf(
    user: UserProfileRead,
    summary: FiscalSummary,
    payrolls: Sequence[PayrollRead],
) -> bytes:
    """Render an executive Spanish annual IRPF & SS fiscal report PDF in memory."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Header banner
    pdf.set_fill_color(15, 23, 42)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(
        0,
        12,
        _safe_latin1(f"  FISCAL PAYROLL TRACKER - RESUMEN FISCAL {summary.year}"),
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)

    # Taxpayer metadata (masked NIF for privacy-by-design)
    pdf.set_text_color(30, 41, 59)
    pdf.set_font("Helvetica", "", 10)
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    pdf.cell(
        0,
        6,
        _safe_latin1(
            f"Titular: {user.full_name}  |  NIF/NIE (enmascarado): {mask_nif(user.nif)}  |  "
            f"Comunidad Autonoma: {summary.autonomous_region}"
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.cell(
        0,
        6,
        _safe_latin1(
            f"Pagas anuales: {user.annual_payments}  |  "
            f"Pagadores detectados: {summary.distinct_payers}  |  Generado: {generated_at}"
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)

    # Section 1: YTD KPIs
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_fill_color(241, 245, 249)
    pdf.cell(
        0,
        8,
        "  1. Acumulados Year-To-Date (YTD)",
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 10)
    kpi_rows = [
        ("Total Devengado (Salario Bruto YTD)", _fmt_eur(summary.total_gross)),
        ("Aportaciones Seguridad Social Trabajador", _fmt_eur(summary.total_ss)),
        (
            "Rendimiento Neto del Trabajo Previo (Bruto - SS)",
            _fmt_eur(summary.net_work_income_pre_reductions),
        ),
        ("IRPF Retenido Acumulado", _fmt_eur(summary.total_irpf)),
        ("Tipo Medio Efectivo de Retencion IRPF", f"{summary.effective_irpf_rate:.2f}%"),
        ("Liquido Total Percibido (Salario Neto YTD)", _fmt_eur(summary.total_net)),
    ]
    for label, value in kpi_rows:
        pdf.cell(125, 7, _safe_latin1(label), border="B")
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(
            0, 7, _safe_latin1(value), border="B", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )
        pdf.set_font("Helvetica", "", 10)

    pdf.ln(5)

    # Section 2: Renta Projection & Traffic Light
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(
        0,
        8,
        _safe_latin1(f"  2. Proyeccion Anual LIRPF ({summary.autonomous_region})"),
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 10)
    delta_label = "A devolver" if summary.projected_renta_delta >= Decimal("0.00") else "A ingresar"
    proj_rows = [
        ("Bruto Anual Proyectado", _fmt_eur(summary.projected_annual_gross)),
        ("Cotizaciones SS Anuales Proyectadas", _fmt_eur(summary.projected_annual_ss)),
        ("IRPF Retenido Anual Proyectado", _fmt_eur(summary.projected_annual_irpf_withheld)),
        ("Cuota Integra Estimada LIRPF", _fmt_eur(summary.estimated_annual_irpf_liability)),
        (
            "Resultado Estimado Declaracion de la Renta",
            f"{delta_label}: {_fmt_eur(abs(summary.projected_renta_delta))}",
        ),
        (
            "Estado del Semaforo de Retencion",
            f"[{summary.retention_status.value}] {summary.retention_label}",
        ),
        (
            "Obligacion Estimada de Presentar Renta (Art. 96)",
            "Si (supera umbral aplicable)"
            if summary.renta_filing_required
            else "No obligatoria segun proyeccion",
        ),
    ]
    if summary.recommended_remaining_irpf_rate is not None:
        proj_rows.append(
            (
                "Tipo IRPF Recomendado para Meses Restantes",
                f"{summary.recommended_remaining_irpf_rate:.2f}%",
            )
        )
    for label, value in proj_rows:
        pdf.cell(125, 7, _safe_latin1(label), border="B")
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(
            0, 7, _safe_latin1(value), border="B", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT
        )
        pdf.set_font("Helvetica", "", 10)

    if summary.multi_payer_alert:
        pdf.ln(2)
        pdf.set_font("Helvetica", "I", 9)
        pdf.multi_cell(0, 5, _safe_latin1(f"Aviso Multi-Pagador: {summary.multi_payer_alert}"))

    pdf.ln(5)

    # Section 3: Casillas Orientativas Modelo 100 (AEAT)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(
        0,
        8,
        "  3. Casillas Orientativas Modelo 100 (Renta AEAT)",
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 9.5)
    aeat_rows = [
        ("[0003] Retribuciones dinerarias / brutas (YTD)", _fmt_eur(summary.total_gross)),
        ("[0013] Cotizaciones a la Seguridad Social", _fmt_eur(summary.total_ss)),
        ("[0019] Otros gastos deducibles (Art. 19.2.f LIRPF)", "2.000,00 EUR"),
        ("[0596] Retenciones por rendimientos del trabajo", _fmt_eur(summary.total_irpf)),
    ]
    for box_label, box_val in aeat_rows:
        pdf.cell(125, 6.5, _safe_latin1(box_label), border="B")
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(
            0,
            6.5,
            _safe_latin1(box_val),
            border="B",
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_font("Helvetica", "", 9.5)

    pdf.ln(5)

    if summary.deductions_breakdown and summary.deductions_breakdown.get("applied_items"):
        bd = summary.deductions_breakdown
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(
            0,
            8,
            "  3B. Ayudas y Deducciones Renta Aplicadas",
            fill=True,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 9.5)
        pdf.cell(125, 6.5, "Cuota IRPF estimada sin ayudas", border="B")
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(
            0,
            6.5,
            _safe_latin1(_fmt_eur(Decimal(str(bd.get("baseline_irpf_liability", "0.00"))))),
            border="B",
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_font("Helvetica", "", 9.5)
        pdf.cell(125, 6.5, "Ahorro fiscal total por ayudas y deducciones", border="B")
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(
            0,
            6.5,
            _safe_latin1(_fmt_eur(summary.deductions_savings_eur)),
            border="B",
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        sav_base = Decimal(str(bd.get("savings_taxable_base", "0.00")))
        sav_tax = Decimal(str(bd.get("savings_base_tax", "0.00")))
        sav_wh = Decimal(str(bd.get("savings_withholdings_applied", "0.00")))
        if sav_base > Decimal("0.00") or sav_wh > Decimal("0.00"):
            pdf.set_font("Helvetica", "", 9.5)
            pdf.cell(125, 6.5, "Cuota Base del Ahorro (19%-30%)", border="B")
            pdf.set_font("Helvetica", "B", 9.5)
            pdf.cell(
                0,
                6.5,
                _safe_latin1(_fmt_eur(sav_tax)),
                border="B",
                align="R",
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
            pdf.set_font("Helvetica", "", 9.5)
            pdf.cell(125, 6.5, "Retenciones Base del Ahorro aplicadas", border="B")
            pdf.set_font("Helvetica", "B", 9.5)
            pdf.cell(
                0,
                6.5,
                _safe_latin1(f"-{_fmt_eur(sav_wh)}"),
                border="B",
                align="R",
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
        pdf.set_font("Helvetica", "", 9)
        for item in bd.get("applied_items", [])[:15]:
            lbl = f"[{item.get('level', '')}] {item.get('label', '')}"[:65]
            amt_str = _fmt_eur(Decimal(str(item.get("deducted_base_or_quota", "0.00"))))
            pdf.cell(125, 6, _safe_latin1(lbl), border="B")
            pdf.cell(
                0,
                6,
                _safe_latin1(amt_str),
                border="B",
                align="R",
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
        pdf.ln(4)

    # Section 4: Monthly Payroll Detail Table
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(
        0,
        8,
        "  4. Detalle Mensual de Nominas Registradas",
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2)

    col_widths = [30, 52, 27, 25, 28, 28]
    headers = ["Periodo", "Empresa", "Bruto", "SS", "IRPF", "Neto"]
    pdf.set_font("Helvetica", "B", 9)
    for width, header in zip(col_widths, headers, strict=True):
        pdf.cell(width, 7, header, border=1, align="C")
    pdf.ln()

    pdf.set_font("Helvetica", "", 8.5)
    for p in payrolls:
        period_str = f"{_MONTH_NAMES.get(p.month, str(p.month))[:3]} {p.year}"
        if p.is_extra_pay:
            period_str += " (Ext)"
        company_trunc = p.company_name[:26] + ("..." if len(p.company_name) > 26 else "")
        values = [
            period_str,
            company_trunc,
            _fmt_eur(p.gross_salary),
            _fmt_eur(p.ss_contribution),
            f"{_fmt_eur(p.irpf_amount)} ({p.irpf_rate:.1f}%)",
            _fmt_eur(p.net_salary),
        ]
        aligns = ["L", "L", "R", "R", "R", "R"]
        for width, val, align in zip(col_widths, values, aligns, strict=True):
            pdf.cell(width, 6.5, _safe_latin1(val), border=1, align=align)
        pdf.ln()

    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(
        0,
        4.5,
        _safe_latin1(
            "Aviso legal: Documento orientativo generado por Fiscal Payroll Tracker basado en la "
            "escala estatal + autonomica de referencia de la LIRPF (Art. 19, 20, 57 y 96). No "
            "sustituye al borrador oficial de Renta Web (AEAT) ni al asesoramiento profesional."
        ),
    )

    return bytes(pdf.output())


def generate_annual_fiscal_report_xlsx(
    user: UserProfileRead,
    summary: FiscalSummary,
    payrolls: Sequence[PayrollRead],
    pensions: Sequence[PensionReadSchema] = (),
) -> bytes:
    """Generate a multi-sheet Excel (.xlsx) workbook ready for Renta Web / tax advisors."""
    wb = Workbook()
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="0F172A")

    ws_aeat = wb.active
    assert ws_aeat is not None
    ws_aeat.title = "Resumen AEAT"
    ws_aeat.append(["Concepto / Casilla Modelo 100", "Importe / Valor"])
    for cell in ws_aeat[1]:
        cell.font = header_font
        cell.fill = header_fill

    rows = [
        ("Titular", user.full_name),
        ("NIF/NIE (Enmascarado)", mask_nif(user.nif)),
        ("Ejercicio Fiscal", summary.year),
        ("Comunidad Autónoma", summary.autonomous_region),
        ("Régimen Ley Beckham (24%)", "Sí" if summary.is_beckham_regime else "No"),
        ("[0003] Bruto Acumulado (YTD €)", float(summary.total_gross)),
        ("[0013] Seguridad Social (YTD €)", float(summary.total_ss)),
        ("[0019] Gastos Deducibles Art. 19 (€)", 2000.00),
        ("[0596] Retenciones IRPF (YTD €)", float(summary.total_irpf)),
        ("Neto Percibido (YTD €)", float(summary.total_net)),
        ("Cuota LIRPF Anual Estimada (€)", float(summary.estimated_annual_irpf_liability)),
        ("Resultado Renta Estimado (€)", float(summary.projected_renta_delta)),
    ]
    for r in rows:
        ws_aeat.append(list(r))
    ws_aeat.column_dimensions["A"].width = 42
    ws_aeat.column_dimensions["B"].width = 24

    ws_pay = wb.create_sheet("Nóminas Mensuales")
    ws_pay.append(
        [
            "Año",
            "Mes",
            "Extra",
            "Empresa",
            "CIF",
            "Bruto (€)",
            "SS (€)",
            "IRPF (%)",
            "IRPF (€)",
            "Exento Flex (€)",
            "Neto (€)",
        ]
    )
    for cell in ws_pay[1]:
        cell.font = header_font
        cell.fill = header_fill
    for p in payrolls:
        ws_pay.append(
            [
                p.year,
                p.month,
                "Sí" if p.is_extra_pay else "No",
                p.company_name,
                p.company_cif,
                float(p.gross_salary),
                float(p.ss_contribution),
                float(p.irpf_rate),
                float(p.irpf_amount),
                float(p.flexible_exempt_amount),
                float(p.net_salary),
            ]
        )

    ws_pen = wb.create_sheet("Plan de Pensiones")
    ws_pen.append(["Año", "Fecha", "Tipo", "Entidad", "Importe (€)", "Notas"])
    for cell in ws_pen[1]:
        cell.font = header_font
        cell.fill = header_fill
    for c in pensions:
        ws_pen.append(
            [
                c.fiscal_year,
                c.contribution_date.isoformat(),
                c.plan_type,
                c.provider_name,
                float(c.amount),
                c.notes,
            ]
        )

    if summary.deductions_breakdown and summary.deductions_breakdown.get("applied_items"):
        ws_ded = wb.create_sheet("Deducciones_Renta")
        ws_ded.append(
            ["Nivel LIRPF", "Concepto / Ayuda", "Referencia Legal", "Base o Cuota Deducida (€)"]
        )
        for cell in ws_ded[1]:
            cell.font = header_font
            cell.fill = header_fill
        for item in summary.deductions_breakdown.get("applied_items", []):
            ws_ded.append(
                [
                    str(item.get("level", "")),
                    str(item.get("label", "")),
                    str(item.get("legal_ref", "")),
                    float(Decimal(str(item.get("deducted_base_or_quota", "0.00")))),
                ]
            )
        bd_xl = summary.deductions_breakdown
        sav_base_xl = Decimal(str(bd_xl.get("savings_taxable_base", "0.00")))
        sav_tax_xl = Decimal(str(bd_xl.get("savings_base_tax", "0.00")))
        sav_wh_xl = Decimal(str(bd_xl.get("savings_withholdings_applied", "0.00")))
        if sav_base_xl > Decimal("0.00") or sav_wh_xl > Decimal("0.00"):
            ws_ded.append(
                [
                    "7. Base del Ahorro",
                    "Cuota Base del Ahorro (19%-30%)",
                    "Arts. 49 y 66 LIRPF",
                    float(sav_tax_xl),
                ]
            )
            ws_ded.append(
                [
                    "7. Base del Ahorro",
                    "Retenciones Base del Ahorro aplicadas",
                    "Retenciones capital mobiliario",
                    float(-sav_wh_xl),
                ]
            )
        ws_ded.column_dimensions["A"].width = 24
        ws_ded.column_dimensions["B"].width = 48
        ws_ded.column_dimensions["C"].width = 26
        ws_ded.column_dimensions["D"].width = 24

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
