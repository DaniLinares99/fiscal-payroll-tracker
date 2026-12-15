"""BOE Open Data Radar: scan recent Spanish Official State Gazette summaries for tax/labor updates.

Runs weekly via GitHub Actions (0 EUR, zero AI calls) to detect new annual labor holiday
resolutions, IRPF reforms, MEI/Social Security contribution base updates, or SMI changes.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

BOE_SUMMARY_API = "https://www.boe.es/datosabiertos/api/boe/sumario/{yyyymmdd}"

_TOPIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Calendario Laboral (Fiestas Laborales)",
        re.compile(r"relaci[oó]n\s+de\s+fiestas\s+laborales|calendario\s+laboral", re.IGNORECASE),
    ),
    (
        "IRPF / Campaña Renta",
        re.compile(
            r"impuesto\s+sobre\s+la\s+renta\s+de\s+las\s+personas\s+f[ií]sicas|"
            r"modelos?\s+de\s+declaraci[oó]n\s+del\s+irpf|retenciones.*irpf",
            re.IGNORECASE,
        ),
    ),
    (
        "Seguridad Social / MEI / Cotización",
        re.compile(
            r"bases\s+y\s+tipos\s+de\s+cotizaci[oó]n|equidad\s+intergeneracional|"
            r"normas\s+legales\s+de\s+cotizaci[oó]n\s+a\s+la\s+seguridad\s+social",
            re.IGNORECASE,
        ),
    ),
    (
        "Salario Mínimo Interprofesional (SMI)",
        re.compile(r"salario\s+m[ií]nimo\s+interprofesional", re.IGNORECASE),
    ),
)


@dataclass(frozen=True, slots=True)
class BoeMatch:
    """Single relevant BOE publication detected by the radar."""

    pub_date: str
    boe_id: str
    topic: str
    title: str
    url: str


def _iter_items(node: Any) -> list[dict[str, Any]]:
    """Recursively collect BOE summary `item` dicts from nested JSON structure."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if "identificador" in node and "titulo" in node:
            found.append(node)
        for val in node.values():
            found.extend(_iter_items(val))
    elif isinstance(node, list):
        for entry in node:
            found.extend(_iter_items(entry))
    return found


def extract_relevant_boe_matches(payload: dict[str, Any], pub_date: str) -> list[BoeMatch]:
    """Filter a BOE daily JSON summary payload for tax, SS, SMI, or holiday resolutions."""
    matches: list[BoeMatch] = []
    seen_ids: set[str] = set()
    for item in _iter_items(payload):
        boe_id = str(item.get("identificador") or "").strip()
        title = str(item.get("titulo") or "").strip()
        if not boe_id or not title or boe_id in seen_ids:
            continue
        for topic, pattern in _TOPIC_PATTERNS:
            if pattern.search(title):
                url_html = ""
                raw_url = item.get("url_html")
                if isinstance(raw_url, str):
                    url_html = raw_url
                elif isinstance(raw_url, dict):
                    url_html = str(raw_url.get("texto") or "")
                if not url_html:
                    url_html = f"https://www.boe.es/diario_boe/txt.php?id={boe_id}"
                matches.append(
                    BoeMatch(
                        pub_date=pub_date,
                        boe_id=boe_id,
                        topic=topic,
                        title=title,
                        url=url_html,
                    )
                )
                seen_ids.add(boe_id)
                break
    return matches


def scan_boe_days(days: int = 7, *, reference_date: date | None = None) -> list[BoeMatch]:
    """Query BOE Open Data API for the last `days` calendar days and return relevant matches."""
    end_day = reference_date or datetime.now(UTC).date()
    all_matches: list[BoeMatch] = []
    with httpx.Client(
        timeout=15.0,
        headers={"Accept": "application/json", "User-Agent": "FiscalTracker-BOE-Radar/1.0"},
    ) as client:
        for offset in range(max(1, days)):
            target = end_day - timedelta(days=offset)
            url = BOE_SUMMARY_API.format(yyyymmdd=target.strftime("%Y%m%d"))
            try:
                resp = client.get(url)
            except httpx.HTTPError:
                continue
            if resp.status_code != 200:
                continue
            try:
                data = resp.json()
            except ValueError:
                continue
            if isinstance(data, dict):
                all_matches.extend(extract_relevant_boe_matches(data, target.isoformat()))
    return all_matches


def render_markdown_report(matches: list[BoeMatch]) -> str:
    """Format detected BOE publications as a concise Markdown checklist for GitHub Issues."""
    lines = [
        "## Radar Automático BOE — Novedades Fiscales / Laborales Detectadas",
        "",
        "Se han detectado publicaciones relevantes en el BOE para revisar en "
        "`data/tax_rules/` o `src/holidays.py`:",
        "",
    ]
    for m in matches:
        lines.append(f"- **[{m.pub_date}] {m.topic}** (`{m.boe_id}`): [{m.title}]({m.url})")
    lines.extend([
        "",
        "### Checklist de verificación humana",
        "- [ ] Confirmar si afecta a `data/tax_rules/<año>.json` (MEI, bases SS, SMI, IRPF).",
        "- [ ] Si es calendario laboral del año siguiente, actualizar `src/holidays.py` y "
        "ejecutar `python scripts/generate_seo_pages.py`.",
        "- [ ] Ejecutar `pytest -v` y cerrar este issue tras hacer merge.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan BOE Open Data API for tax/labor changes.")
    parser.add_argument("--days", type=int, default=7, help="Number of past days to scan.")
    parser.add_argument("--output", type=Path, default=None, help="Optional Markdown report path.")
    args = parser.parse_args()

    matches = scan_boe_days(days=args.days)
    if not matches:
        print(f"BOE Radar: 0 relevant tax/labor publications in last {args.days} day(s).")
        return 0

    report = render_markdown_report(matches)
    if args.output is not None:
        args.output.write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
