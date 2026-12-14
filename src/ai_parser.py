"""Level 2 hybrid payroll extraction using Google Gemini with strict PII anonymization."""

from __future__ import annotations

import base64
import json
import logging
import re
from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import httpx
from pydantic import ValidationError

from src.config import get_settings
from src.models import ParsedPayroll
from src.parser import PayrollParseError, extract_employee_nif

logger = logging.getLogger(__name__)

_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_MAX_CACHE_ENTRIES = 128
_MAX_PROMPT_CHARS = 12_000
_MAX_INLINE_PDF_BYTES = 4_500_000

_AI_CACHE: OrderedDict[str, ParsedPayroll] = OrderedDict()

_NIF_RE = re.compile(r"\b[0-9XYZ][\s\-]?\d{7}[\s\-]?[A-Z]\b", re.IGNORECASE)
_IBAN_RE = re.compile(
    r"\b[A-Z]{2}\d{2}(?:[\s\-]?\d{4}){2,5}(?:[\s\-]?\d{1,4})?\b",
    re.IGNORECASE,
)
_NAF_LINE_RE = re.compile(
    r"(?im)^(.*?\b(?:naf|nass|seg\.?\s*social|afiliaci[oó]n|n[úu]m\.?\s*ss)\b[^:\n]*[:\-]?\s*)(.+)$"
)
_NAF_NUM_RE = re.compile(r"\b\d{2}[\s/\-]?\d{7,8}[\s/\-]?\d{2}\b")
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_EMPLOYEE_NAME_LINE_RE = re.compile(
    r"(?im)^(.*?\b(?:trabajador(?:a)?|apellidos\s+y\s+nombre|nombre\s+y\s+apellidos|empleado(?:a)?|perceptor(?:a)?|beneficiario)\b[^:\n]*[:\-]?\s*)(.+)$"
)
_ADDRESS_LINE_RE = re.compile(
    r"(?im)^(.*?\b(?:domicilio|direcci[oó]n\s+trabajador|c\.?p\.?\s+\d{5})\b[^:\n]*[:\-]?\s*)(.+)$"
)

_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "company_name": {"type": "STRING"},
        "company_cif": {"type": "STRING"},
        "year": {"type": "INTEGER"},
        "month": {"type": "INTEGER"},
        "is_extra_pay": {"type": "BOOLEAN"},
        "gross_salary": {"type": "NUMBER"},
        "ss_contribution": {"type": "NUMBER"},
        "irpf_rate": {"type": "NUMBER"},
        "irpf_amount": {"type": "NUMBER"},
        "net_salary": {"type": "NUMBER"},
        "flexible_exempt_amount": {"type": "NUMBER"},
        "detected_format": {"type": "STRING"},
    },
    "required": [
        "company_name",
        "year",
        "month",
        "gross_salary",
        "ss_contribution",
        "irpf_rate",
        "irpf_amount",
        "net_salary",
    ],
}

_PROMPT_INSTRUCTIONS = """\
Extrae los datos fiscales de esta nómina española y devuelve exclusivamente un JSON válido.
Reglas estrictas:
1. company_name: nombre de la empresa pagadora (máx 200 caracteres), sin personas ni IBAN.
2. company_cif: CIF/NIF de la empresa si aparece; si no, cadena vacía "".
3. year y month: año (2000-2100) y mes (1-12) del período de liquidación (NO antigüedad).
4. is_extra_pay: true solo si corresponde exclusivamente a una paga extraordinaria.
5. gross_salary: Total Devengado / Total Devengo bruto del periodo (euros, >= 0).
6. ss_contribution: Total aportación a la S.S. a cargo DEL TRABAJADOR (NO la cuota empresarial).
7. irpf_rate: % retención IRPF (0 a 60). Calcúlalo con 2 decimales si solo hay base y retención.
8. irpf_amount: importe total retenido a cuenta de IRPF en euros (>= 0).
9. net_salary: Líquido total a percibir (euros, >= 0).
10. flexible_exempt_amount: importe exento Art. 42 (ticket comida/transporte/seguro) o 0.
11. detected_format: formato (ej. "SAP HR", "A3Nom", "Sage", "Meta4", "Workday", "Estándar ES").
"""


class AIParseError(PayrollParseError):
    """Raised when Level 2 AI payroll extraction fails or is unavailable."""


def clear_ai_parser_cache() -> None:
    """Clear the in-memory SHA-256 AI extraction cache (useful in tests)."""
    _AI_CACHE.clear()


def anonymize_payroll_text(text: str) -> str:
    """Redact personal PII (NIF/NIE, IBAN, NAF, names, emails, addresses) before LLM calls."""
    if not text:
        return ""
    cleaned = _EMAIL_RE.sub("[EMAIL_REDACTED]", text)
    cleaned = _IBAN_RE.sub("[IBAN_REDACTED]", cleaned)
    cleaned = _EMPLOYEE_NAME_LINE_RE.sub(r"\1[NAME_REDACTED]", cleaned)
    cleaned = _ADDRESS_LINE_RE.sub(r"\1[ADDRESS_REDACTED]", cleaned)
    cleaned = _NAF_LINE_RE.sub(r"\1[NAF_REDACTED]", cleaned)
    cleaned = _NAF_NUM_RE.sub("[NAF_REDACTED]", cleaned)
    cleaned = _NIF_RE.sub("[NIF_REDACTED]", cleaned)
    return cleaned[:_MAX_PROMPT_CHARS]


def _to_decimal(value: Any, *, default: str = "0.00") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    try:
        dec = Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError) as exc:
        raise AIParseError("La IA devolvió un importe numérico inválido.") from exc
    if not dec.is_finite() or dec < Decimal("0"):
        raise AIParseError("La IA devolvió un importe negativo o no finito.")
    return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _extract_candidate_json(payload: dict[str, Any]) -> dict[str, Any]:
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise AIParseError("Gemini no devolvió candidatos válidos para esta nómina.")
    content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list) or not parts:
        raise AIParseError("Gemini devolvió una respuesta vacía.")
    raw_text = str(parts[0].get("text", "")).strip()
    if raw_text.startswith("```"):
        raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.DOTALL).strip()
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise AIParseError("Gemini devolvió JSON malformado.") from exc
    if not isinstance(parsed, dict):
        raise AIParseError("La respuesta estructurada de Gemini no es un objeto JSON.")
    return parsed


def _build_validated_payroll(
    data: dict[str, Any],
    *,
    filename: str,
    document_sha256: str,
    employee_nif: str | None,
) -> ParsedPayroll:
    gross = _to_decimal(data.get("gross_salary"))
    ss_contrib = _to_decimal(data.get("ss_contribution"))
    irpf_amount = _to_decimal(data.get("irpf_amount"))
    irpf_rate = _to_decimal(data.get("irpf_rate"))
    net = _to_decimal(data.get("net_salary"))
    flexible = _to_decimal(data.get("flexible_exempt_amount"), default="0.00")

    if gross == Decimal("0.00") and net == Decimal("0.00"):
        raise AIParseError("La IA no detectó salario bruto ni neto en el documento.")
    if gross > Decimal("0.00") and net > gross * Decimal("1.15") + Decimal("50.00"):
        raise AIParseError("Los importes extraídos por IA son incoherentes (neto > bruto).")
    if irpf_rate > Decimal("60.00"):
        irpf_rate = Decimal("60.00")

    company_name = str(data.get("company_name") or "Empresa pendiente de revisar").strip()[:200]
    if not company_name or "[NAME_REDACTED]" in company_name:
        company_name = "Empresa pendiente de revisar"
    company_cif = re.sub(r"[^A-Z0-9]", "", str(data.get("company_cif") or "").upper())[:15]

    try:
        year = int(data.get("year", 0))
        month = int(data.get("month", 0))
    except (TypeError, ValueError) as exc:
        raise AIParseError("La IA no pudo identificar el año o mes de la nómina.") from exc

    detected_fmt = str(data.get("detected_format") or "IA (Gemini)").strip()[:60]
    if "IA" not in detected_fmt and "Gemini" not in detected_fmt:
        detected_fmt = f"{detected_fmt} · IA"

    try:
        return ParsedPayroll(
            company_name=company_name,
            company_cif=company_cif,
            employee_nif=employee_nif,
            year=year,
            month=month,
            is_extra_pay=bool(data.get("is_extra_pay", False)),
            gross_salary=gross,
            ss_contribution=ss_contrib,
            irpf_rate=irpf_rate,
            irpf_amount=irpf_amount,
            net_salary=net,
            flexible_exempt_amount=flexible,
            variable_concepts_json="[]",
            detected_format=detected_fmt,
            source_filename=filename,
            document_sha256=document_sha256,
            warnings=[
                "Extracción asistida por IA sobre texto anonimizado. "
                "Revisa y confirma las cifras antes de guardar."
            ],
        )
    except ValidationError as exc:
        raise AIParseError(
            "Los datos devueltos por IA no cumplen las validaciones fiscales."
        ) from exc


async def parse_payroll_with_gemini(
    *,
    text: str,
    pdf_bytes: bytes | None = None,
    filename: str = "nomina.pdf",
    document_sha256: str = "",
    allow_scanned_ocr: bool = False,
    api_key: str | None = None,
    model: str | None = None,
    timeout_seconds: float = 12.0,
) -> ParsedPayroll:
    """Run Level 2 Gemini extraction on anonymized payroll text (or OCR if consented)."""
    employee_nif = extract_employee_nif(text) if text else None

    if document_sha256 and document_sha256 in _AI_CACHE:
        _AI_CACHE.move_to_end(document_sha256)
        cached = _AI_CACHE[document_sha256]
        return cached.model_copy(
            update={
                "source_filename": filename,
                "employee_nif": employee_nif,
            }
        )

    settings = get_settings()
    resolved_key = (
        api_key if api_key is not None else settings.resolved_gemini_api_key or ""
    ).strip()
    resolved_model = (
        model if model is not None else settings.gemini_model or "gemini-2.5-flash-lite"
    ).strip()

    if not resolved_key:
        raise AIParseError("La lectura asistida por IA no está configurada en este entorno.")

    stripped_text = (text or "").strip()
    parts: list[dict[str, Any]]
    if len(stripped_text) >= 40:
        anonymized = anonymize_payroll_text(stripped_text)
        prompt_text = f"{_PROMPT_INSTRUCTIONS}\n\nTEXTO ANONIMIZADO DE LA NÓMINA:\n{anonymized}"
        parts = [{"text": prompt_text}]
    else:
        if not allow_scanned_ocr or pdf_bytes is None:
            raise AIParseError(
                "El PDF parece escaneado (sin texto seleccionable). Marca el consentimiento "
                "OCR con IA o introduce los datos manualmente."
            )
        if len(pdf_bytes) > _MAX_INLINE_PDF_BYTES:
            raise AIParseError(
                "El PDF escaneado supera el límite de 4,5 MB para OCR asistido. "
                "Rellena los datos manualmente."
            )
        encoded_pdf = base64.b64encode(pdf_bytes).decode("ascii")
        ocr_prompt = (
            f"{_PROMPT_INSTRUCTIONS}\n\nExtrae los valores numéricos fiscales del PDF "
            "adjunto ignorando datos personales."
        )
        parts = [
            {"text": ocr_prompt},
            {"inline_data": {"mime_type": "application/pdf", "data": encoded_pdf}},
        ]

    endpoint = f"{_GEMINI_API_BASE}/{resolved_model}:generateContent"
    request_body: dict[str, Any] = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
            "responseSchema": _RESPONSE_SCHEMA,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.post(
                endpoint,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": resolved_key,
                },
                json=request_body,
            )
    except httpx.TimeoutException as exc:
        logger.warning("Gemini AI parser timeout model=%s", resolved_model)
        raise AIParseError(
            "El servicio de lectura asistida por IA superó el tiempo de espera."
        ) from exc
    except httpx.HTTPError as exc:
        logger.warning(
            "Gemini AI parser transport error model=%s type=%s",
            resolved_model,
            type(exc).__name__,
        )
        raise AIParseError(
            "No se pudo conectar con el servicio de lectura asistida por IA."
        ) from exc

    if response.status_code != 200:
        logger.warning("Gemini AI parser HTTP %s model=%s", response.status_code, resolved_model)
        raise AIParseError(
            f"El servicio de lectura asistida por IA devolvió error ({response.status_code})."
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise AIParseError("Respuesta inválida del servicio de lectura asistida por IA.") from exc

    raw_data = _extract_candidate_json(payload)
    parsed = _build_validated_payroll(
        raw_data,
        filename=filename,
        document_sha256=document_sha256,
        employee_nif=employee_nif,
    )

    if document_sha256:
        # Never store personal employee_nif in shared in-memory cache.
        _AI_CACHE[document_sha256] = parsed.model_copy(update={"employee_nif": None})
        _AI_CACHE.move_to_end(document_sha256)
        while len(_AI_CACHE) > _MAX_CACHE_ENTRIES:
            _AI_CACHE.popitem(last=False)

    return parsed
