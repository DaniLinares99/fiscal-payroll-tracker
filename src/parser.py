"""Spanish payroll PDF extractor supporting Sage, A3Nom, Meta4, Workday, and standard formats."""

from __future__ import annotations

import hashlib
import io
import json
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import BinaryIO

import pdfplumber

from src.models import ParsedPayroll
from src.security import is_valid_spanish_nif, normalize_nif

_TWO_PLACES = Decimal("0.01")

_SPANISH_MONTHS: dict[str, int] = {
    "enero": 1,
    "ene": 1,
    "febrero": 2,
    "feb": 2,
    "marzo": 3,
    "mar": 3,
    "abril": 4,
    "abr": 4,
    "mayo": 5,
    "may": 5,
    "junio": 6,
    "jun": 6,
    "julio": 7,
    "jul": 7,
    "agosto": 8,
    "ago": 8,
    "septiembre": 9,
    "setiembre": 9,
    "sep": 9,
    "sept": 9,
    "octubre": 10,
    "oct": 10,
    "noviembre": 11,
    "nov": 11,
    "diciembre": 12,
    "dic": 12,
}

# Reusable monetary token: matches 2.450,50 | 1.234.567,89 | 850,50 | 2450.50 | -150,25
_MONEY_TOKEN = (
    r"[-+]?\d{1,3}(?:\.\d{3})*,\d{1,2}|[-+]?\d+,\d{1,2}|[-+]?\d+\.\d{2}|[-+]?\d{1,3}(?:\.\d{3})+"
)
_AMOUNT_CLEAN_RE = re.compile(r"[^\d,.\-+]")
_THOUSANDS_ONLY_DOT_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
_NIF_CANDIDATE_RE = re.compile(
    r"\b((?:[0-9]{2}[\s.\-]?[0-9]{3}[\s.\-]?[0-9]{3}|[XYZ][\s.\-]?[0-9]{7})[\s.\-]?[A-Z])\b",
    re.IGNORECASE,
)
_LABELED_NIF_RE = re.compile(
    r"(?:N\.?I\.?F\.?|D\.?N\.?I\.?|N\.?I\.?E\.?|TRABAJADOR|EMPLEADO|PERCEPTOR)"
    r"[^\n]{0,40}?\b((?:[0-9]{2}[\s.\-]?[0-9]{3}[\s.\-]?[0-9]{3}|[XYZ][\s.\-]?[0-9]{7})[\s.\-]?[A-Z])\b",
    re.IGNORECASE,
)


class PayrollParseError(Exception):
    """Raised when a payroll PDF or text payload cannot be reliably parsed."""


class EncryptedPDFError(PayrollParseError):
    """Raised when an uploaded PDF is encrypted/password-protected."""


def parse_spanish_amount(raw: str) -> Decimal:
    """Parse Spanish (and fallback international) monetary strings into exact Decimal(0.01).

    Examples:
        "2.450,50"      -> Decimal("2450.50")
        "2.450,50 €"    -> Decimal("2450.50")
        "1.200.350,75"  -> Decimal("1200350.75")
        "850,5"         -> Decimal("850.50")
        "-145,20"       -> Decimal("-145.20")
        "145,20-"       -> Decimal("-145.20")
        "2.450"         -> Decimal("2450.00")
    """
    text = raw.strip()
    if not text:
        raise PayrollParseError("Importe vacío.")

    trailing_minus = text.endswith("-")
    if trailing_minus:
        text = text[:-1].strip()

    cleaned = _AMOUNT_CLEAN_RE.sub("", text)
    if not cleaned or cleaned in {"-", "+", ".", ","}:
        raise PayrollParseError(f"No se pudo interpretar el importe '{raw}'.")

    negative = trailing_minus or cleaned.startswith("-")
    unsigned = cleaned.lstrip("+-")

    if "," in unsigned and "." in unsigned:
        if unsigned.rfind(",") > unsigned.rfind("."):
            # Spanish format: 2.450,50 -> 2450.50
            normalized = unsigned.replace(".", "").replace(",", ".")
        else:
            # English format: 2,450.50 -> 2450.50
            normalized = unsigned.replace(",", "")
    elif "," in unsigned:
        if unsigned.count(",") > 1:
            raise PayrollParseError(f"Formato numérico ambiguo en '{raw}'.")
        normalized = unsigned.replace(",", ".")
    elif "." in unsigned:
        if _THOUSANDS_ONLY_DOT_RE.match(unsigned):
            normalized = unsigned.replace(".", "")
        elif unsigned.count(".") == 1:
            normalized = unsigned
        else:
            raise PayrollParseError(f"Formato numérico ambiguo en '{raw}'.")
    else:
        normalized = unsigned

    if negative:
        normalized = f"-{normalized}"

    try:
        value = Decimal(normalized).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise PayrollParseError(f"Importe inválido '{raw}'.") from exc
    return value


def detect_payroll_format(text: str) -> str:
    """Identify the likely Spanish payroll ERP/software format from document signatures."""
    upper = text.upper()
    if "WORKDAY" in upper:
        return "Workday"
    if "META4" in upper or "PEOPLENET" in upper:
        return "Meta4"
    if "A3NOM" in upper or "WOLTERS KLUWER" in upper or "A3EQUIPO" in upper:
        return "A3Nom"
    if "SAGE" in upper or "NOMINAPLUS" in upper:
        return "Sage"
    if "FACTORIAL" in upper:
        return "Factorial"
    if "PERSONIO" in upper:
        return "Personio"
    if "/350" in upper or "/401" in upper or "TRAB.CONT.COMUNES" in upper:
        return "SAP HR"
    return "Estándar ES"


def extract_employee_nif(text: str) -> str | None:
    """Extract and checksum-validate the employee's Spanish NIF/NIE (excluding company CIFs)."""
    # 1. Prioritize explicitly labeled worker NIF/NIE lines.
    for match in _LABELED_NIF_RE.finditer(text):
        candidate = normalize_nif(match.group(1))
        if is_valid_spanish_nif(candidate):
            return candidate

    # 2. Fallback: scan entire text for any valid NIF/NIE checksum.
    for match in _NIF_CANDIDATE_RE.finditer(text):
        candidate = normalize_nif(match.group(1))
        if is_valid_spanish_nif(candidate):
            return candidate

    return None


def extract_company_name(text: str) -> str:
    """Extract employer Razón Social / Empresa from payroll header text."""
    patterns = [
        r"(?<!NIF\s)(?<!CIF\s)(?<!\.F\.\s)\b(?:RAZ[ÓO]N\s+SOCIAL|EMPRESA|EMPLEADOR|COMPA[ÑN][ÍI]A)\s*[:\-]\s*([^\n]+)",
        r"^[ \t]*(?:RAZ[ÓO]N\s+SOCIAL|EMPRESA)\s+([^\n]+)",
        r"^[ \t]*(?:EMPRESA|RAZ[ÓO]N\s+SOCIAL)\s*\n\s*([^\n]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            raw_company = match.group(1).strip()
            # Trim trailing inline metadata columns (CIF, NIF, CCC, Domicilio, Trabajador)
            cleaned = re.split(
                r"\s{2,}|\b(?:C\.?I\.?F\.?|N\.?I\.?F\.?|C\.?C\.?C\.?|DOMICILIO|TRABAJADOR)\b",
                raw_company,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0].strip(" :|-")
            if (
                len(cleaned) >= 2
                and cleaned.lower() not in {"total", "totales", "trabajador", "empresa", "importe"}
                and not re.match(r"^[ABCDEFGHJKLMNPQRSUVW]\d{7}[0-9A-J]$", cleaned)
            ):
                return cleaned[:200]
    # Fallback for corporate headers (e.g. SAP) listing company legal suffix without label
    suffix_match = re.search(
        r"^[ \t]*([A-ZÁÉÍÓÚÑ0-9][^\n]{2,100}?\b(?:S\.A\.U\.|S\.L\.U\.|S\.A\.|S\.L\.|S\.COOP\.))",
        text,
        flags=re.MULTILINE,
    )
    if suffix_match:
        cand = re.sub(r"\s{2,}.*$", "", suffix_match.group(1)).strip(" :|-")
        if len(cand) >= 3:
            return cand[:200]
    return "Empresa no especificada"


def extract_company_cif(text: str) -> str:
    """Extract Spanish employer CIF (e.g. B72739535 or standalone A25007832) if present."""
    match = re.search(
        r"\b(?:C\.?I\.?F\.?|N\.?I\.?F\.?\s+(?:DE\s+LA\s+)?EMPRESA)\s*[:\-]?\s*"
        r"([ABCDEFGHJKLMNPQRSUVW][0-9]{7}[0-9A-J])\b",
        text,
        flags=re.IGNORECASE,
    )
    if match:
        return match.group(1).upper()
    # Header standalone CIF fallback (ignores NIEs starting with X/Y/Z or IBAN digits)
    standalone = re.search(
        r"(?m)^[ \t]*([ABCDEFGHJKLMNPQRSUVW][0-9]{7}[0-9A-J])\b",
        text[:900],
    )
    return standalone.group(1).upper() if standalone else ""


def extract_flexible_and_variable_concepts(text: str) -> tuple[Decimal, list[dict[str, str]]]:
    """Extract Art. 42 LIRPF exempt flexible benefits and on-call/overtime variable lines."""
    exempt_total = Decimal("0.00")
    variable_items: list[dict[str, str]] = []

    exempt_re = re.compile(
        r"(?:TARJETA\s+DE\s+COMIDA|TICKET\s+RESTAURANTE|VALE\s+COMIDA|"
        r"CHEQUE\s+GUARDER[ÍI]A|SEGURO\s+M[ÉE]DICO(?!\s+REPERCUTIDO)|TRANSPORTE\s+P[ÚU]BLICO)",
        flags=re.IGNORECASE,
    )
    variable_re = re.compile(
        r"(?:ON[\s\-]?CALL|OVERTIME|GUARDIA|HORAS?\s+EXTRA|LOCALIZACI[ÓO]N|DISPONIBILIDAD)",
        flags=re.IGNORECASE,
    )

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        tokens = re.findall(_MONEY_TOKEN, line)
        if not tokens:
            continue
        amount = abs(parse_spanish_amount(tokens[-1]))
        if exempt_re.search(line):
            exempt_total += amount
        elif variable_re.search(line):
            label = re.split(r"\s{2,}", line, maxsplit=1)[0].strip()
            variable_items.append(
                {
                    "label": label[:80],
                    "amount": f"{amount:.2f}",
                }
            )

    return exempt_total.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP), variable_items


def extract_period(text: str) -> tuple[int, int, bool]:
    """Extract (month, year, is_extra_pay) from Spanish payroll date expressions."""
    has_extra_keyword = bool(
        re.search(
            r"\b(?:PAGA\s+EXTRA(?:ORDINARIA)?|GRATIFICACI[ÓO]N\s+EXTRAORDINARIA|"
            r"EXTRA\s+(?:VERANO|NAVIDAD|JUNIO|DICIEMBRE))\b",
            text,
            flags=re.IGNORECASE,
        )
    )
    has_regular_base_salary = bool(
        re.search(r"^\s*SALARIO\s+BASE\b", text, flags=re.IGNORECASE | re.MULTILINE)
    )
    is_extra_pay = has_extra_keyword and not has_regular_base_salary

    month_names = "|".join(sorted(_SPANISH_MONTHS.keys(), key=len, reverse=True))

    # Pattern 1: "Del 1 al 31 de marzo de 2025" or "Periodo de liquidación: marzo 2025"
    text_month_patterns = [
        rf"(?:PER[ÍI]ODO(?:\s+DE\s+LIQUIDACI[ÓO]N)?|LIQUIDACI[ÓO]N|DEVENGO|MES|FECHA)"
        rf"[^\n]{{0,45}}?\b({month_names})\b[\s,/\-de]+(20\d{{2}})\b",
        rf"\bDEL?\s+\d{{1,2}}\s+(?:AL?\s+\d{{1,2}}\s+)?DE\s+({month_names})\s+(?:DE\s+)?(20\d{{2}})\b",
        rf"\b({month_names})\s+(?:DE\s+)?(20\d{{2}})\b",
    ]
    for pattern in text_month_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            month_key = match.group(1).lower()
            month = _SPANISH_MONTHS[month_key]
            year = int(match.group(2))
            return month, year, is_extra_pay

    # Pattern 2: Explicit period range across same or next line (SAP/Meta4/ERP headers)
    numeric_patterns = [
        r"(?:PER[ÍI]ODO(?:\s+DE\s+LIQUIDACI[ÓO]N)?|LIQUIDACI[ÓO]N)\b"
        r"[\s\S]{0,160}?\b\d{1,2}[/\-.](\d{1,2})[/\-.](20\d{2})\s*[-\u2013aAl]+\s*"
        r"\d{1,2}[/\-.]\d{1,2}[/\-.]20\d{2}\b",
        r"(?:PER[ÍI]ODO(?:\s+DE\s+LIQUIDACI[ÓO]N)?|LIQUIDACI[ÓO]N|FECHA|MES)"
        r"[^\n]{0,30}?\b\d{1,2}[/\-.](\d{1,2})[/\-.](20\d{2})\b",
        r"(?:PER[ÍI]ODO(?:\s+DE\s+LIQUIDACI[ÓO]N)?|LIQUIDACI[ÓO]N|MES)"
        r"[^\n]{0,30}?\b(\d{1,2})[/\-.](20\d{2})\b",
        r"\b\d{1,2}[/\-.](\d{1,2})[/\-.](20\d{2})\b",
    ]
    for pattern in numeric_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            month = int(match.group(1))
            year = int(match.group(2))
            if 1 <= month <= 12:
                return month, year, is_extra_pay

    raise PayrollParseError(
        "No se pudo determinar el periodo (mes y año) de liquidación en la nómina."
    )


def _match_first_amount(text: str, patterns: list[str]) -> Decimal | None:
    """Return the first positive monetary value matched by an ordered list of regex patterns."""
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            raw_val = match.group(1)
            amount = parse_spanish_amount(raw_val)
            return abs(amount)
    return None


def _extract_tabular_gross(text: str) -> Decimal | None:
    """Extract Total Devengado when labels sit on a header line above the monetary values row.

    Common in Spanish corporate ERP templates (e.g. Meta4 / ADP / Oracle Spain):
        Base Dineraria IRPF  Base Ingreso a Cuenta  Total Devengado  Total Deducciones
                                                        9.111,56         3.252,93
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for idx, line in enumerate(lines[:-1]):
        upper = line.upper()
        if (
            "TOTAL DEVENGADO" in upper
            or "TOTAL DEVENGOS" in upper
            or "TOTAL DEVENGO" in upper
        ):
            next_line = lines[idx + 1]
            tokens = re.findall(_MONEY_TOKEN, next_line)
            if not tokens:
                continue
            has_deduc = (
                "TOTAL DEDUCCIONES" in upper or "TOTAL DEDUCIDO" in upper or "A DEDUCIR" in upper
            )
            has_liq = "LÍQUIDO" in upper or "LIQUIDO" in upper
            if has_liq and has_deduc and len(tokens) >= 3:
                return abs(parse_spanish_amount(tokens[-3]))
            if has_deduc and len(tokens) >= 2:
                return abs(parse_spanish_amount(tokens[-2]))
            return abs(parse_spanish_amount(tokens[0]))
    return None


def _extract_tabular_net(text: str) -> Decimal | None:
    """Extract Líquido a percibir from a multi-column totals row (rightmost column)."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for idx, line in enumerate(lines[:-1]):
        upper = line.upper()
        if ("LÍQUIDO" in upper or "LIQUIDO" in upper) and (
            "DEVENG" in upper or "DEDUC" in upper
        ):
            tokens = re.findall(_MONEY_TOKEN, lines[idx + 1])
            if tokens:
                return abs(parse_spanish_amount(tokens[-1]))
    return None


def _extract_ss_contribution(text: str) -> Decimal:
    """Extract total worker Social Security contributions, falling back to summing components."""
    total_patterns = [
        rf"(?:TOTAL\s+APORTACIONES(?:\s+(?:DEL\s+TRABAJADOR\s+)?A\s+LA\s+S\.?S\.?)?)\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"(?:APORTACIONES\s+(?:DEL\s+TRABAJADOR\s+)?(?:A\s+LAS?\s+)?(?:COTIZACIONES\s+A\s+LA\s+)?SEGURIDAD\s+SOCIAL)\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"(?:TOTAL\s+COTIZACIONES\s+S\.?S\.?|TOTAL\s+SEGURIDAD\s+SOCIAL|SEGURIDAD\s+SOCIAL\s+TRABAJADOR|DEDUCCI[ÓO]N\s+S\.?S\.?)\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"(?:S\.?S\.?\s+TRABAJADOR|CUOTA\s+OBRERA\s+S\.?S\.?)\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"APORTACI[ÓO]N\s+DEL\s+TRABAJADOR[\s\S]{{0,1200}}?\bTOTALES\b\s+({_MONEY_TOKEN})",
    ]
    direct = _match_first_amount(text, total_patterns)
    if direct is not None:
        return direct

    # SAP worker SS wage types (/350, /370, /380, /385) before employer SS summary table
    sap_ss_patterns = [
        rf"(?:/350\b|TRAB\.?\s*CONT\.?\s*COMUNES)[^\n]*?({_MONEY_TOKEN})\s*$",
        rf"(?:/370\b|TRAB\.?\s*DESEMPLEO)[^\n]*?({_MONEY_TOKEN})\s*$",
        rf"(?:/380\b|TRAB\.?\s*FORMAC\.?\s*PROFESIONAL)[^\n]*?({_MONEY_TOKEN})\s*$",
        rf"(?:/385\b|TRAB\.?\s*M\.?E\.?I\.?)[^\n]*?({_MONEY_TOKEN})\s*$",
    ]
    sap_total = Decimal("0.00")
    found_sap = False
    for pattern in sap_ss_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            sap_total += abs(parse_spanish_amount(match.group(1)))
            found_sap = True
    if found_sap:
        return sap_total.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)

    # Fallback: sum individual worker SS line items (strip bottom employer SS breakdown if present)
    worker_section = re.split(
        r"APORTACIONES\s+A\s+LA\s+SEGURIDAD\s+SOCIAL|APORTACI[ÓO]N\s+EMPRESA",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    component_patterns = [
        rf"CONTINGENCIAS\s+COMUNES[^\n]{{0,40}}?({_MONEY_TOKEN})\s*(?:€|EUR)?\s*$",
        rf"DESEMPLEO[^\n]{{0,40}}?({_MONEY_TOKEN})\s*(?:€|EUR)?\s*$",
        rf"FORMACI[ÓO]N\s+PROFESIONAL[^\n]{{0,40}}?({_MONEY_TOKEN})\s*(?:€|EUR)?\s*$",
        rf"(?:M\.?E\.?I\.?|MECANISMO\s+EQUIDAD\s+INTERGENERACIONAL)[^\n]{{0,40}}?({_MONEY_TOKEN})\s*(?:€|EUR)?\s*$",
    ]
    total = Decimal("0.00")
    found_any = False
    for pattern in component_patterns:
        match = re.search(pattern, worker_section, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            total += abs(parse_spanish_amount(match.group(1)))
            found_any = True

    return total.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP) if found_any else Decimal("0.00")


def _extract_irpf(text: str, gross_salary: Decimal) -> tuple[Decimal, Decimal, list[str]]:
    """Extract (irpf_rate_percent, irpf_amount_eur, warnings)."""
    warnings: list[str] = []

    # Optional in-kind IRPF on-account withholding ("Ing. a cuenta trabajadores  14,62")
    in_kind_irpf = _match_first_amount(
        text,
        [
            rf"(?:ING\.?\s+A\s+CUENTA\s+TRABAJADORES?|INGRESO\s+A\s+CUENTA\s+TRABAJADORES?)"
            rf"\s*[:\-]?\s*({_MONEY_TOKEN})",
        ],
    ) or Decimal("0.00")

    # SAP prefix-percentage line: "19,72% 2.935,26 /401 Retención a cta. IRPF 578,83"
    prefix_pct_re = re.compile(
        rf"(\d{{1,2}}(?:[.,]\d{{1,2}})?)\s*%[^\n]{{0,45}}?(?:/401\s+)?"
        rf"(?:RETENCI[ÓO]N(?:\s+A\s+CTA\.?)?\s+I\.?R\.?P\.?F\.?|I\.?R\.?P\.?F\.?)"
        rf"[^\n]*?({_MONEY_TOKEN})\s*$",
        flags=re.IGNORECASE | re.MULTILINE,
    )
    pref_match = prefix_pct_re.search(text)
    if pref_match:
        matched_rate = abs(parse_spanish_amount(pref_match.group(1)))
        matched_amount = abs(parse_spanish_amount(pref_match.group(2)))
        if matched_rate <= Decimal("60.00"):
            total_irpf = (matched_amount + in_kind_irpf).quantize(
                _TWO_PLACES, rounding=ROUND_HALF_UP
            )
            return matched_rate, total_irpf, warnings

    # Combined line with rate + base + cuota OR rate + cuota:
    # e.g. "Descuento IRPF  29,25%  8.879,32  2.597,20" -> rate=29.25, amount=2597.20
    # e.g. "Retención IRPF (18,50%): 555,00 EUR"      -> rate=18.50, amount=555.00
    combined_line_re = re.compile(
        r"(?:DESCUENTO\s+I\.?R\.?P\.?F\.?|RETENCI[ÓO]N\s+I\.?R\.?P\.?F\.?|"
        r"IMPUESTO\s+SOBRE\s+LA\s+RENTA(?:\s*\(I\.?R\.?P\.?F\.?\))?|I\.?R\.?P\.?F\.?)"
        r"[^\n]{0,50}?\(?(\d{1,2}(?:[.,]\d{1,2})?)\s*%\)?([^\n]*)",
        flags=re.IGNORECASE,
    )
    for match in combined_line_re.finditer(text):
        matched_rate = abs(parse_spanish_amount(match.group(1)))
        trailing_tokens = re.findall(_MONEY_TOKEN, match.group(2))
        if trailing_tokens and matched_rate <= Decimal("60.00"):
            # When both base and cuota appear after the %, the cuota is the last number on the line.
            matched_amount = abs(parse_spanish_amount(trailing_tokens[-1]))
            total_irpf = (matched_amount + in_kind_irpf).quantize(
                _TWO_PLACES, rounding=ROUND_HALF_UP
            )
            return matched_rate, total_irpf, warnings

    # Separate extraction fallback
    rate_patterns = [
        r"(?:TIPO\s+(?:DE\s+)?(?:RETENCI[ÓO]N\s+)?I\.?R\.?P\.?F\.?|%\s*I\.?R\.?P\.?F\.?|I\.?R\.?P\.?F\.?\s*\(?%\)?)\s*[:\-]?\s*(\d{1,2}(?:[.,]\d{1,2})?)\s*%?",
    ]
    amount_patterns = [
        rf"(?:DESCUENTO\s+I\.?R\.?P\.?F\.?|RETENCI[ÓO]N\s+I\.?R\.?P\.?F\.?|CUOTA\s+I\.?R\.?P\.?F\.?|IMPORTE\s+I\.?R\.?P\.?F\.?|DEDUCCI[ÓO]N\s+I\.?R\.?P\.?F\.?)\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"(?:IMPUESTO\s+SOBRE\s+LA\s+RENTA(?:\s+DE\s+LAS\s+PERSONAS\s+F[ÍI]SICAS)?)\s*[:\-]?\s*({_MONEY_TOKEN})",
    ]
    rate = _match_first_amount(text, rate_patterns)
    amount = _match_first_amount(text, amount_patterns)
    if amount is not None and in_kind_irpf > Decimal("0.00"):
        amount = (amount + in_kind_irpf).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)

    if amount is not None and rate is None:
        if gross_salary > Decimal("0.00"):
            rate = ((amount / gross_salary) * Decimal("100")).quantize(
                _TWO_PLACES, rounding=ROUND_HALF_UP
            )
            warnings.append("Porcentaje de IRPF inferido a partir de cuota y bruto.")
        else:
            rate = Decimal("0.00")
    elif rate is not None and amount is None:
        amount = ((gross_salary * rate) / Decimal("100")).quantize(
            _TWO_PLACES, rounding=ROUND_HALF_UP
        )
        warnings.append("Cuota de IRPF estimada a partir del porcentaje y salario bruto.")
    elif rate is None and amount is None:
        rate = Decimal("0.00")
        amount = Decimal("0.00")
        warnings.append("No se detectó retención de IRPF explícita; se estableció en 0,00 €.")

    assert rate is not None and amount is not None
    return rate, amount, warnings


def parse_payroll_text(
    text: str,
    *,
    source_filename: str = "",
    document_sha256: str = "",
) -> ParsedPayroll:
    """Parse extracted text from a Spanish payroll PDF into a validated ParsedPayroll object."""
    if not text or not text.strip():
        raise PayrollParseError(
            "El documento no contiene texto extraíble (¿PDF escaneado sin OCR?)."
        )

    detected_format = detect_payroll_format(text)
    company_name = extract_company_name(text)
    company_cif = extract_company_cif(text)
    employee_nif = extract_employee_nif(text)
    month, year, is_extra_pay = extract_period(text)
    flexible_exempt_amount, variable_items = extract_flexible_and_variable_concepts(text)

    gross_patterns = [
        rf"(?:A\.?\s*)?TOTAL\s+DEVENGADO\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"TOTAL\s+DEVENGOS?\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"(?:SALARIO\s+BRUTO|TOTAL\s+BRUTO|IMPORTE\s+BRUTO|GROSS\s+PAY)\s*[:\-]?\s*({_MONEY_TOKEN})",
    ]
    gross_salary = _match_first_amount(text, gross_patterns)
    if gross_salary is None:
        gross_salary = _extract_tabular_gross(text)
    if gross_salary is None:
        raise PayrollParseError("No se encontró el campo 'Total Devengado' (Salario Bruto).")

    ss_contribution = _extract_ss_contribution(text)
    irpf_rate, irpf_amount, warnings = _extract_irpf(text, gross_salary)

    net_patterns = [
        rf"L[ÍI]QUIDO\s+TOTAL\s+A\s+PERCIBIR(?:\s*\(A\s*-\s*B\))?\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"TOTAL\s+L[ÍI]QUIDO\s+A\s+PERCIBIR\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"L[ÍI]QUIDO\s+A\s+PERCIBIR\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"TOTAL\s+L[ÍI]QUIDO\s*[:\-]?\s*({_MONEY_TOKEN})",
        rf"(?:SALARIO\s+NETO|TOTAL\s+NETO|IMPORTE\s+NETO|NET\s+PAY)\s*[:\-]?\s*({_MONEY_TOKEN})",
    ]
    net_salary = _extract_tabular_net(text)
    if net_salary is None:
        net_salary = _match_first_amount(text, net_patterns)
    if net_salary is None:
        net_salary = max(Decimal("0.00"), gross_salary - ss_contribution - irpf_amount).quantize(
            _TWO_PLACES, rounding=ROUND_HALF_UP
        )
        warnings.append("Líquido a percibir calculado automáticamente (Bruto - SS - IRPF).")

    # Arithmetic sanity check (allowing up to 1.50 € tolerance for rounding / minor deductions)
    expected_net = (gross_salary - ss_contribution - irpf_amount).quantize(
        _TWO_PLACES, rounding=ROUND_HALF_UP
    )
    diff = abs(expected_net - net_salary)
    if diff > Decimal("1.50"):
        warnings.append(
            f"Descuadre aritmético de {diff:.2f} € entre "
            f"(Bruto - SS - IRPF = {expected_net:.2f} €) y Líquido ({net_salary:.2f} €). "
            "Puede deberse a anticipos o retribución en especie."
        )

    return ParsedPayroll(
        company_name=company_name,
        company_cif=company_cif,
        employee_nif=employee_nif,
        year=year,
        month=month,
        is_extra_pay=is_extra_pay,
        gross_salary=gross_salary,
        ss_contribution=ss_contribution,
        irpf_rate=irpf_rate,
        irpf_amount=irpf_amount,
        net_salary=net_salary,
        flexible_exempt_amount=flexible_exempt_amount,
        variable_concepts_json=json.dumps(variable_items, ensure_ascii=False),
        detected_format=detected_format,
        source_filename=source_filename,
        document_sha256=document_sha256,
        warnings=warnings,
    )


def extract_raw_pdf_text(raw_bytes: bytes) -> tuple[str, str]:
    """Extract raw layout-preserving text + SHA-256 digest from validated PDF bytes."""
    if not raw_bytes:
        raise PayrollParseError("El archivo PDF está vacío.")
    doc_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    try:
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            pages_text: list[str] = []
            for page in pdf.pages:
                extracted = page.extract_text(layout=True) or page.extract_text() or ""
                if extracted.strip():
                    pages_text.append(extracted)
            full_text = "\n".join(pages_text)
    except Exception as exc:
        err_msg = f"{type(exc).__name__} {exc}".lower()
        if "password" in err_msg or "encrypt" in err_msg or "pdfpasswordincorrect" in err_msg:
            raise EncryptedPDFError(
                "Este PDF está protegido con contraseña. "
                "Quita la contraseña antes de subirlo o introduce los datos manualmente."
            ) from exc
        raise PayrollParseError(f"Error al leer el archivo PDF: {exc}") from exc
    return full_text, doc_sha256


def evaluate_parse_confidence(parsed: ParsedPayroll) -> tuple[bool, list[str]]:
    """Return (is_high_confidence, reasons) to decide whether AI rescue is needed."""
    reasons: list[str] = []
    if parsed.gross_salary <= Decimal("0.00"):
        reasons.append("Salario bruto no positivo.")
    if parsed.net_salary <= Decimal("0.00") or parsed.net_salary > parsed.gross_salary:
        reasons.append("Líquido neto incoherente.")
    if parsed.company_name == "Empresa no especificada":
        reasons.append("No se identificó el nombre de la empresa.")
    if not parsed.is_extra_pay and parsed.ss_contribution == Decimal("0.00"):
        reasons.append("Seguridad Social en 0,00 € en una nómina ordinaria.")
    for w in parsed.warnings:
        lw = w.lower()
        if "calculado automáticamente" in lw or "estableció en 0,00" in lw:
            reasons.append(w)
    return (len(reasons) == 0), reasons


def parse_payroll_pdf(
    pdf_source: bytes | Path | BinaryIO,
    *,
    filename: str = "",
) -> ParsedPayroll:
    """Read a Spanish payroll PDF via pdfplumber and parse all fiscal fields."""
    if isinstance(pdf_source, Path):
        raw_bytes = pdf_source.read_bytes()
        resolved_name = filename or pdf_source.name
    elif isinstance(pdf_source, bytes):
        raw_bytes = pdf_source
        resolved_name = filename
    else:
        raw_bytes = pdf_source.read()
        resolved_name = filename

    full_text, doc_sha256 = extract_raw_pdf_text(raw_bytes)

    if not full_text.strip():
        raise PayrollParseError(
            "No se detectó texto seleccionable en este PDF (posible nómina escaneada como "
            "imagen). Puedes registrarla igualmente desde la pestaña «✍️ Registro Manual»."
        )

    return parse_payroll_text(
        full_text,
        source_filename=resolved_name,
        document_sha256=doc_sha256,
    )
