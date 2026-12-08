"""Generate static SEO landing pages (BOE 2027 Labor Calendar + Tax Pillar Pages) & sitemap.xml."""

from __future__ import annotations

import html
import json
import sys
import unicodedata
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.engine import compare_new_job_offer  # noqa: E402
from src.holidays import CANONICAL_REGIONS, build_calendar_summary  # noqa: E402
from src.pensions import PensionReadSchema, compute_pension_tax_summary  # noqa: E402

LANDING = ROOT / "landing"
TODAY_ISO = "2026-12-08"

REGION_SLUGS: list[tuple[str, str, str]] = [
    ("Andalucía", "andalucia", "Andalucía"),
    ("Aragón", "aragon", "Aragón"),
    ("Asturias", "asturias", "Principado de Asturias"),
    ("Islas Baleares", "islas-baleares", "Illes Balears"),
    ("Canarias", "canarias", "Canarias"),
    ("Cantabria", "cantabria", "Cantabria"),
    ("Castilla-La Mancha", "castilla-la-mancha", "Castilla-La Mancha"),
    ("Castilla y León", "castilla-y-leon", "Castilla y León"),
    ("Cataluña", "cataluna", "Cataluña"),
    ("Comunidad Valenciana", "comunidad-valenciana", "Comunitat Valenciana"),
    ("Extremadura", "extremadura", "Extremadura"),
    ("Galicia", "galicia", "Galicia"),
    ("Madrid", "madrid", "Comunidad de Madrid"),
    ("Región de Murcia", "region-de-murcia", "Región de Murcia"),
    ("Navarra (Régimen Foral — ref.)", "navarra", "Comunidad Foral de Navarra"),
    ("País Vasco (Régimen Foral — ref.)", "pais-vasco", "País Vasco (Euskadi)"),
    ("La Rioja", "la-rioja", "La Rioja"),
    ("Ceuta", "ceuta", "Ciudad Autónoma de Ceuta"),
    ("Melilla", "melilla", "Ciudad Autónoma de Melilla"),
]

BASE_CSS = """
  <style>
    :root {
      --bg: #0B1120; --surface: rgba(17, 24, 39, 0.85); --border: rgba(148, 163, 184, 0.16);
      --border-accent: rgba(16, 185, 129, 0.36); --text: #F8FAFC; --muted: #94A3B8;
      --emerald: #10B981; --emerald-bright: #34D399;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
      background:
        radial-gradient(900px circle at 12% 4%, rgba(16, 185, 129, 0.14), transparent 55%),
        radial-gradient(800px circle at 88% 28%, rgba(59, 130, 246, 0.11), transparent 55%),
        var(--bg);
      color: var(--text); line-height: 1.65; min-height: 100vh;
    }
    a { color: var(--emerald-bright); text-decoration: none; }
    a:hover { text-decoration: underline; }
    .wrap { max-width: 980px; margin: 0 auto; padding: 2rem 1.25rem 4rem; }
    .top { display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap; margin-bottom: 1.6rem; font-size: 0.9rem; }
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: 18px; padding: 1.65rem; margin-bottom: 1.25rem; }
    h1 { font-size: clamp(1.65rem, 3.2vw, 2.35rem); letter-spacing: -0.03em; margin-bottom: 0.55rem; line-height: 1.2; }
    h2 { font-size: 1.28rem; color: var(--emerald-bright); margin: 0 0 0.75rem; }
    p { color: #CBD5E1; margin-bottom: 0.8rem; font-size: 0.96rem; }
    .lead { color: var(--muted); font-size: 1.02rem; }
    .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 0.85rem; margin: 1.25rem 0; }
    .kpi { background: rgba(11, 17, 32, 0.72); border: 1px solid var(--border); border-radius: 14px; padding: 0.95rem 1.05rem; }
    .kpi span { display: block; font-size: 0.78rem; color: var(--muted); }
    .kpi strong { font-size: 1.35rem; color: var(--text); }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
    th, td { text-align: left; padding: 0.68rem 0.75rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; }
    .b-ok { background: rgba(16,185,129,0.16); color: #34D399; padding: 0.16rem 0.55rem; border-radius: 999px; font-size: 0.75rem; font-weight: 700; white-space: nowrap; }
    .b-info { background: rgba(59,130,246,0.18); color: #93C5FD; padding: 0.16rem 0.55rem; border-radius: 999px; font-size: 0.75rem; font-weight: 700; white-space: nowrap; }
    .b-warn { background: rgba(245,158,11,0.18); color: #FCD34D; padding: 0.16rem 0.55rem; border-radius: 999px; font-size: 0.75rem; font-weight: 700; white-space: nowrap; }
    .actions { display: flex; gap: 0.75rem; flex-wrap: wrap; margin-top: 1rem; }
    .btn { display: inline-flex; align-items: center; gap: 0.45rem; padding: 0.72rem 1.2rem; border-radius: 11px; font-weight: 700; font-size: 0.92rem; text-decoration: none !important; }
    .btn-primary { background: linear-gradient(135deg, #10B981, #059669); color: #052E16; }
    .btn-secondary { background: rgba(30, 41, 59, 0.9); color: #E2E8F0; border: 1px solid var(--border); }
    .grid-links { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 0.65rem; }
    .pill-link { display: block; padding: 0.72rem 0.9rem; border-radius: 12px; background: rgba(11,17,32,0.72); border: 1px solid var(--border); color: #E2E8F0; font-weight: 600; font-size: 0.9rem; }
    .pill-link:hover { border-color: var(--border-accent); color: var(--emerald-bright); text-decoration: none; }
    .note { background: rgba(16,185,129,0.09); border: 1px solid var(--border-accent); border-radius: 12px; padding: 0.95rem 1.1rem; font-size: 0.9rem; color: #D1FAE5; margin: 1rem 0; }
    details { background: rgba(11,17,32,0.65); border: 1px solid var(--border); border-radius: 12px; padding: 0.9rem 1.1rem; margin-bottom: 0.65rem; }
    summary { cursor: pointer; font-weight: 700; color: var(--text); }
    details p { margin-top: 0.55rem; margin-bottom: 0; }
    footer { margin-top: 2rem; padding-top: 1.25rem; border-top: 1px solid var(--border); display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.8rem; font-size: 0.86rem; color: var(--muted); }
  </style>
"""

FAVICON_LINK = (
    '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,'
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='8' fill='%230B1120'/%3E"
    "%3Cpath d='M16 5L7 9v6.5C7 21.8 10.8 27 16 28.5 21.2 27 25 21.8 25 15.5V9l-9-4z' "
    "stroke='%2310B981' stroke-width='2.2' fill='none'/%3E"
    "%3Cpath d='M11.5 18l3-3 2.5 2.2 3.8-4.4' stroke='%2334D399' stroke-width='2.3' "
    "stroke-linecap='round' stroke-linejoin='round' fill='none'/%3E%3C/svg%3E\" />"
)


def _slugify(val: str) -> str:
    norm = unicodedata.normalize("NFKD", val).encode("ascii", "ignore").decode("ascii")
    return norm.lower().replace(" ", "-")


def _render_shell(
    *,
    lang: str,
    title: str,
    description: str,
    canonical: str,
    body: str,
    json_ld: dict[str, object],
    hreflang_pairs: list[tuple[str, str]] | None = None,
) -> str:
    alt_links = "\n  ".join(
        f'<link rel="alternate" hreflang="{hl}" href="{url}" />'
        for hl, url in (hreflang_pairs or [])
    )
    ld_json = json.dumps(json_ld, ensure_ascii=False, indent=2)
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description)}" />
  <meta name="robots" content="index, follow" />
  <link rel="canonical" href="{canonical}" />
  {alt_links}
  <meta property="og:type" content="article" />
  <meta property="og:site_name" content="FiscalTracker" />
  <meta property="og:title" content="{html.escape(title)}" />
  <meta property="og:description" content="{html.escape(description)}" />
  <meta property="og:url" content="{canonical}" />
  <meta property="og:image" content="https://fiscaltracker.es/og-preview.jpg" />
  <meta name="twitter:card" content="summary_large_image" />
  {FAVICON_LINK}
  <script type="application/ld+json">
{ld_json}
  </script>
{BASE_CSS}
</head>
<body>
  <main class="wrap">
{body}
    <footer>
      <span>© 2026 FiscalTracker · <a href="https://fiscaltracker.es/">Inicio</a> · <a href="https://fiscaltracker.es/privacidad.html">Privacidad RGPD</a> · <a href="mailto:soporte@fiscaltracker.es">soporte@fiscaltracker.es</a></span>
      <span><a href="https://app.fiscaltracker.es/?demo=1">Probar Demo 1-clic →</a></span>
    </footer>
  </main>
  <!-- Cloudflare Web Analytics --><script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{{"token": "f604dcf232914cbab7a7f3dc88722ba3"}}'></script><!-- End Cloudflare Web Analytics -->
</body>
</html>
"""


def _scope_badge_es(scope: str) -> str:
    if scope == "national":
        return '<span class="b-ok">Nacional</span>'
    return '<span class="b-info">Autonómico</span>'


def _bridge_badge_es(bt: str) -> str:
    if bt == "long_weekend":
        return '<span class="b-ok">Fin de sem. largo</span>'
    if bt == "bridge":
        return '<span class="b-warn">Posible puente</span>'
    return "—"


def generate_calendar_pages() -> list[str]:
    urls: list[str] = []
    cal_dir = LANDING / "calendario-laboral-2027"
    cal_dir.mkdir(parents=True, exist_ok=True)

    # 1. Hub page
    est = build_calendar_summary(2027, autonomous_region="Estatal (Referencia)")
    nat_rows = "".join(
        f"<tr><td><strong>{h['date']}</strong></td><td>{h['weekday_label_es']}</td>"
        f"<td>{html.escape(h['name'])}</td><td>{_bridge_badge_es(h['bridge_type'])}</td></tr>"
        for h in est["holidays"]
        if h["scope"] == "national"
    )
    ccaa_links = "".join(
        f'<a class="pill-link" href="./{slug}/">📅 {html.escape(display)} 2027 →</a>'
        for _, slug, display in REGION_SLUGS
    )
    hub_canonical = "https://fiscaltracker.es/calendario-laboral-2027/"
    hub_body = f"""
    <div class="top">
      <a href="../">← Volver a FiscalTracker</a>
      <a href="https://app.fiscaltracker.es/?demo=1">🚀 Abrir App Interactiva</a>
    </div>
    <div class="card">
      <h1>Calendario Laboral 2027 en España (BOE Oficial)</h1>
      <p class="lead">Consulta los <strong>festivos oficiales de 2027</strong> publicados en el BOE (<strong>BOE-A-2026-21254</strong>, Resolución de 8 de octubre de 2026) para las <strong>19 Comunidades y Ciudades Autónomas</strong>, descubre todos los puentes y descarga tu calendario en formato <code>.ics</code>.</p>
      <div class="kpis">
        <div class="kpi"><span>Festivos nacionales comunes</span><strong>9 días</strong></div>
        <div class="kpi"><span>Festivos por CCAA (BOE)</span><strong>12 días</strong></div>
        <div class="kpi"><span>Festivos locales (Art. 37.2 ET)</span><strong>+2 días</strong></div>
        <div class="kpi"><span>Total anual España</span><strong>14 días</strong></div>
      </div>
      <div class="actions">
        <a class="btn btn-primary" href="https://app.fiscaltracker.es/?demo=1">📅 Abrir Calendario y Guardias en la App →</a>
        <a class="btn btn-secondary" href="../dos-pagadores-irpf/">⚠️ Guía Dos Pagadores IRPF</a>
      </div>
    </div>

    <div class="card">
      <h2>Selecciona tu Comunidad o Ciudad Autónoma (2027)</h2>
      <div class="grid-links">{ccaa_links}</div>
    </div>

    <div class="card">
      <h2>Los 9 Festivos Nacionales Comunes en toda España (2027)</h2>
      <div class="table-wrap"><table><thead><tr><th>Fecha</th><th>Día</th><th>Festivo</th><th>Descanso</th></tr></thead><tbody>{nat_rows}</tbody></table></div>
      <div class="note"><strong>¿Por qué faltan 2 días para llegar a 14?</strong> Según el <strong>Estatuto de los Trabajadores (Art. 37.2)</strong>, cada trabajador tiene derecho a 14 festivos anuales: 12 fijados por el BOE (nacionales + autonómicos) y <strong>2 festivos locales</strong> elegidos por cada Ayuntamiento. Dentro de FiscalTracker puedes añadir tus 2 festivos locales para que cuenten automáticamente en tus guardias y horas extra.</div>
    </div>
    """
    hub_ld: dict[str, object] = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": "¿Cuántos festivos hay en el calendario laboral 2027 en España?",
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": "En 2027 hay 14 días festivos retribuidos: 9 nacionales comunes, 3 autonómicos según cada CCAA (Resolución BOE-A-2026-21254) y 2 festivos locales fijados por cada ayuntamiento.",
                },
            },
            {
                "@type": "Question",
                "name": "¿Qué ocurre con el 15 de agosto de 2027 al caer en domingo?",
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": "Al caer en domingo, comunidades como Madrid, Andalucía, Aragón, Asturias, Canarias y Castilla y León trasladan el descanso al lunes 16 de agosto de 2027, mientras Extremadura lo traslada al lunes 11 de octubre.",
                },
            },
        ],
    }
    (cal_dir / "index.html").write_text(
        _render_shell(
            lang="es",
            title="Calendario Laboral 2027 España (BOE Oficial) — Festivos y Puentes por CCAA",
            description="Consulta el Calendario Laboral 2027 oficial del BOE (BOE-A-2026-21254) para las 19 Comunidades Autónomas: festivos nacionales, autonómicos, puentes y descarga .ics gratuita.",
            canonical=hub_canonical,
            body=hub_body,
            json_ld=hub_ld,
        ),
        encoding="utf-8",
    )
    urls.append(hub_canonical)

    # 2. 19 CCAA pages
    for canonical_region, slug, display in REGION_SLUGS:
        r_dir = cal_dir / slug
        r_dir.mkdir(parents=True, exist_ok=True)
        cal = build_calendar_summary(2027, autonomous_region=canonical_region)
        rows_html = "".join(
            f"<tr><td><strong>{h['date']}</strong></td><td>{h['weekday_label_es']}</td>"
            f"<td>{html.escape(h['name'])}</td><td>{_scope_badge_es(h['scope'])}</td>"
            f"<td>{_bridge_badge_es(h['bridge_type'])}</td></tr>"
            for h in cal["holidays"]
        )
        ics_href = f"https://app.fiscaltracker.es/api/v1/demo/holidays.ics?year=2027&region={quote(canonical_region)}"
        other_links = "".join(
            f'<a class="pill-link" href="../{s}/">{html.escape(d)} 2027</a>'
            for _, s, d in REGION_SLUGS
            if s != slug
        )
        canarias_extra = (
            '<div class="note">🏝️ <strong>Particularidad de Canarias:</strong> el 12.º festivo oficial corresponde a la festividad propia de cada isla (Tenerife, Gran Canaria, Lanzarote, Fuerteventura, La Palma, La Gomera o El Hierro). Puedes añadirlo en FiscalTracker como festivo local.</div>'
            if canonical_region == "Canarias"
            else ""
        )
        r_canonical = f"https://fiscaltracker.es/calendario-laboral-2027/{slug}/"
        r_body = f"""
        <div class="top">
          <a href="../">← Todas las Comunidades (2027)</a>
          <a href="../../">Inicio FiscalTracker</a>
        </div>
        <div class="card">
          <h1>Calendario Laboral {html.escape(display)} 2027 (BOE Oficial)</h1>
          <p class="lead">Lista oficial y verificada de todos los <strong>festivos en {html.escape(display)} en 2027</strong> según la Resolución <strong>{cal['boe_reference']}</strong> del BOE, con días laborables reales, puentes y descarga gratuita en formato <code>.ics</code>.</p>
          <div class="kpis">
            <div class="kpi"><span>Festivos BOE 2027</span><strong>{cal['total_holidays']} días</strong></div>
            <div class="kpi"><span>Festivos locales (Ayuntamiento)</span><strong>+2 días</strong></div>
            <div class="kpi"><span>Días laborables en 2027</span><strong>{cal['working_days_year']} días</strong></div>
            <div class="kpi"><span>Puentes y fines largos</span><strong>{cal['bridges_count']}</strong></div>
          </div>
          {canarias_extra}
          <div class="actions">
            <a class="btn btn-primary" href="{ics_href}">⬇️ Descargar Calendario {html.escape(display)} 2027 (.ics)</a>
            <a class="btn btn-secondary" href="https://app.fiscaltracker.es/?demo=1">⏱️ Sincronizar con Guardias e IRPF →</a>
          </div>
        </div>

        <div class="card">
          <h2>Festivos oficiales en {html.escape(display)} (2027)</h2>
          <div class="table-wrap"><table><thead><tr><th>Fecha</th><th>Día</th><th>Festivo</th><th>Ámbito</th><th>Descanso</th></tr></thead><tbody>{rows_html}</tbody></table></div>
          <div class="note">💡 <strong>Añade tus 2 festivos locales:</strong> En España (Art. 37.2 del Estatuto de los Trabajadores), cada ayuntamiento fija 2 festivos municipales adicionales. En <a href="https://app.fiscaltracker.es/">FiscalTracker</a> puedes guardar tus 2 festivos locales para que también apliquen tarifa de festivo en el Auditor de Guardias y Horas Extra.</div>
        </div>

        <div class="card">
          <h2>Calendario Laboral 2027 en otras Comunidades Autónomas</h2>
          <div class="grid-links">{other_links}</div>
        </div>
        """
        r_ld: dict[str, object] = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {
                            "@type": "ListItem",
                            "position": 1,
                            "name": "FiscalTracker",
                            "item": "https://fiscaltracker.es/",
                        },
                        {
                            "@type": "ListItem",
                            "position": 2,
                            "name": "Calendario Laboral 2027",
                            "item": hub_canonical,
                        },
                        {
                            "@type": "ListItem",
                            "position": 3,
                            "name": f"{display} 2027",
                            "item": r_canonical,
                        },
                    ],
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {
                            "@type": "Question",
                            "name": f"¿Cuántos días festivos tiene {display} en 2027?",
                            "acceptedAnswer": {
                                "@type": "Answer",
                                "text": f"{display} cuenta con {cal['total_holidays']} festivos oficiales publicados en el BOE ({cal['boe_reference']}) más 2 festivos locales fijados por cada municipio, y {cal['working_days_year']} días laborables en 2027.",
                            },
                        }
                    ],
                },
            ],
        }
        (r_dir / "index.html").write_text(
            _render_shell(
                lang="es",
                title=f"Calendario Laboral {display} 2027 (BOE) — Festivos, Puentes y .ics",
                description=f"Todos los festivos oficiales de {display} en 2027 según el BOE ({cal['boe_reference']}): {cal['total_holidays']} festivos nacionales y autonómicos, {cal['bridges_count']} puentes y descarga gratis en .ics.",
                canonical=r_canonical,
                body=r_body,
                json_ld=r_ld,
            ),
            encoding="utf-8",
        )
        urls.append(r_canonical)
    return urls


def generate_pillar_pages() -> list[tuple[str, list[tuple[str, str]]]]:
    out: list[tuple[str, list[tuple[str, str]]]] = []

    # 1. Dos Pagadores IRPF (Art. 96 LIRPF)
    p1 = LANDING / "dos-pagadores-irpf"
    p1.mkdir(parents=True, exist_ok=True)
    u1 = "https://fiscaltracker.es/dos-pagadores-irpf/"
    b1 = """
    <div class="top"><a href="../">← Volver a FiscalTracker</a><a href="https://app.fiscaltracker.es/?demo=1">🚀 Ver Demo con 2 Pagadores</a></div>
    <div class="card">
      <h1>Dos Pagadores en la Renta (Art. 96 LIRPF): Límites y Cómo Evitar Pagar de Más</h1>
      <p class="lead">¿Has cambiado de empresa durante el año o has cobrado del SEPE? Tener dos pagadores no significa que pagues más impuestos en total, pero <strong>suele provocar retenciones bajas</strong> y un susto en la Declaración de la Renta.</p>
      <div class="kpis">
        <div class="kpi"><span>Límite 1 pagador</span><strong>22.000 €</strong></div>
        <div class="kpi"><span>Límite 2+ pagadores</span><strong>15.876 €</strong></div>
        <div class="kpi"><span>Umbral 2.º pagador</span><strong>&gt; 1.500 €</strong></div>
        <div class="kpi"><span>Solución preventiva</span><strong>Modelo 145</strong></div>
      </div>
      <div class="actions">
        <a class="btn btn-primary" href="https://app.fiscaltracker.es/?demo=1">🚦 Probar Alerta 2 Pagadores en 1 clic →</a>
        <a class="btn btn-secondary" href="../ley-beckham/">🌍 Guía Ley Beckham (24%)</a>
      </div>
    </div>
    <div class="card">
      <h2>¿Por qué suele salir «a pagar» con dos pagadores?</h2>
      <p>Cuando empiezas en una segunda empresa a mitad de año, su departamento de nóminas calcula tu retención de IRPF <strong>como si solo fueras a cobrar ese tramo del año</strong> (un tipo mucho más bajo que tu tipo real anual).</p>
      <p>En la Declaración de la Renta, Hacienda suma los ingresos brutos de <strong>todas las empresas</strong> y aplica los tramos progresivos (estatal + autonómico) sobre el total. La diferencia entre lo que te retuvieron y la cuota real es lo que toca ingresar en junio.</p>
      <div class="note">✅ <strong>Cómo te ayuda FiscalTracker:</strong> sube tus nóminas PDF de ambas empresas (procesadas en RAM, nunca almacenadas). Detectamos automáticamente los CIF distintos y te decimos el <strong>% exacto de IRPF recomendado</strong> para pedir en RRHH los meses restantes.</div>
    </div>
    <div class="card">
      <h2>Preguntas frecuentes sobre dos pagadores</h2>
      <details open><summary>¿Si cobro menos de 1.500 € del segundo pagador estoy obligado a declarar?</summary><p>No por la regla de dos pagadores: si la suma del segundo y restantes pagadores no supera 1.500 € brutos anuales, el límite de obligación se mantiene en 22.000 €.</p></details>
      <details><summary>¿Puedo pedir voluntariamente que me suban el IRPF en nómina?</summary><p>Sí. Cualquier trabajador puede solicitar por escrito a RRHH (o vía Modelo 145) un tipo de retención voluntario superior al mínimo legal para llegar a la Renta cerca de 0 €.</p></details>
    </div>
    """
    ld1: dict[str, object] = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": "¿Cuál es el límite para hacer la Renta con dos pagadores en España?",
                "acceptedAnswer": {
                    "@type": "Answer",
                    "text": "Con dos o más pagadores estás obligado a presentar la Declaración de la Renta si superas 15.876 € brutos anuales y has percibido más de 1.500 € del segundo y restantes pagadores (Art. 96 LIRPF).",
                },
            }
        ],
    }
    (p1 / "index.html").write_text(
        _render_shell(
            lang="es",
            title="Dos Pagadores Renta (Art. 96 LIRPF) — Límite 15.876 € y Ajuste Modelo 145",
            description="Descubre cómo funciona la regla de dos pagadores en la Renta en España (15.876 € y 1.500 €), por qué sale a pagar y calcula gratis tu % de retención IRPF ideal con FiscalTracker.",
            canonical=u1,
            body=b1,
            json_ld=ld1,
        ),
        encoding="utf-8",
    )
    out.append((u1, []))

    # 2. Ley Beckham ES & EN (computed with real engine!)
    beckham_rows_es = ""
    beckham_rows_en = ""
    for g in (60000, 80000, 100000, 150000):
        mad = compare_new_job_offer(
            current_annual_gross=Decimal(str(g)),
            offer_annual_gross=Decimal(str(g)),
            autonomous_region="Madrid",
            is_beckham_regime=False,
        )
        cat = compare_new_job_offer(
            current_annual_gross=Decimal(str(g)),
            offer_annual_gross=Decimal(str(g)),
            autonomous_region="Cataluña",
            is_beckham_regime=False,
        )
        bck = compare_new_job_offer(
            current_annual_gross=Decimal(str(g)),
            offer_annual_gross=Decimal(str(g)),
            autonomous_region="Madrid",
            is_beckham_regime=True,
        )
        sav_mad = Decimal(mad["offer_irpf"]) - Decimal(bck["offer_irpf"])
        sav_cat = Decimal(cat["offer_irpf"]) - Decimal(bck["offer_irpf"])
        beckham_rows_es += (
            f"<tr><td><strong>{g:,} €</strong></td>"
            f"<td>{mad['offer_irpf']} € ({mad['offer_effective_rate']}%)</td>"
            f"<td>{cat['offer_irpf']} € ({cat['offer_effective_rate']}%)</td>"
            f"<td><strong>{bck['offer_irpf']} € (24,00%)</strong></td>"
            f"<td><span class='b-ok'>{sav_mad:+.0f} € MAD / {sav_cat:+.0f} € CAT</span></td></tr>"
        ).replace(",", ".")
        beckham_rows_en += (
            f"<tr><td><strong>€{g:,}</strong></td>"
            f"<td>€{mad['offer_irpf']} ({mad['offer_effective_rate']}%)</td>"
            f"<td>€{cat['offer_irpf']} ({cat['offer_effective_rate']}%)</td>"
            f"<td><strong>€{bck['offer_irpf']} (24.00%)</strong></td>"
            f"<td><span class='b-ok'>{sav_mad:+.0f}€ MAD / {sav_cat:+.0f}€ CAT</span></td></tr>"
        )

    u_b_es = "https://fiscaltracker.es/ley-beckham/"
    u_b_en = "https://fiscaltracker.es/en/beckham-law-spain/"
    hrefs = [("es", u_b_es), ("en", u_b_en)]

    p2 = LANDING / "ley-beckham"
    p2.mkdir(parents=True, exist_ok=True)
    b2 = f"""
    <div class="top"><a href="../">← Volver a FiscalTracker</a><a href="../en/beckham-law-spain/" lang="en">🇬🇧 English Version</a></div>
    <div class="card">
      <h1>Calculadora Ley Beckham España (Art. 93 LIRPF — Tipo Fijo 24%)</h1>
      <p class="lead">El Régimen Especial de Impatriados permite a trabajadores desplazados a España tributar a un <strong>tipo fijo del 24 % hasta 600.000 €</strong> (47 % a partir de 600.000 €) durante 6 ejercicios fiscales.</p>
      <div class="actions">
        <a class="btn btn-primary" href="https://app.fiscaltracker.es/?demo=1">🧮 Simular Ley Beckham en FiscalTracker →</a>
      </div>
    </div>
    <div class="card">
      <h2>Comparativa Real: IRPF General vs. Ley Beckham (24%)</h2>
      <div class="table-wrap"><table><thead><tr><th>Salario Bruto</th><th>IRPF Madrid</th><th>IRPF Cataluña</th><th>Ley Beckham (24%)</th><th>Ahorro anual estimado</th></tr></thead><tbody>{beckham_rows_es}</tbody></table></div>
      <div class="note">📌 A partir de ~60.000 €–65.000 € anuales (especialmente en Cataluña o Comunidad Valenciana), la Ley Beckham empieza a generar ahorros fiscales significativos. Recuerda que bajo Ley Beckham las aportaciones a planes de pensiones individuales no reducen la base.</div>
    </div>
    """
    (p2 / "index.html").write_text(
        _render_shell(
            lang="es",
            title="Calculadora Ley Beckham España (24%) — Comparativa IRPF Madrid y Cataluña",
            description="Compara gratis el IRPF general en Madrid o Cataluña frente a la Ley Beckham (Art. 93 LIRPF, tipo fijo 24% hasta 600.000 €) y controla tus nóminas con FiscalTracker.",
            canonical=u_b_es,
            body=b2,
            json_ld={
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "¿A partir de qué salario compensa la Ley Beckham en España?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Generalmente a partir de 60.000 € a 65.000 € brutos anuales, cuando el tipo efectivo del IRPF progresivo autonómico supera el tipo fijo del 24 %.",
                        },
                    }
                ],
            },
            hreflang_pairs=hrefs,
        ),
        encoding="utf-8",
    )
    out.append((u_b_es, hrefs))

    p3 = LANDING / "en" / "beckham-law-spain"
    p3.mkdir(parents=True, exist_ok=True)
    b3 = f"""
    <div class="top"><a href="../">← Back to FiscalTracker</a><a href="../../ley-beckham/" lang="es">🇪🇸 Versión en Español</a></div>
    <div class="card">
      <h1>Spain Beckham Law Calculator (Art. 93 LIRPF — Flat 24% Tax)</h1>
      <p class="lead">Moving to Spain for work? Under the Spanish Special Expat Tax Regime (<strong>Ley Beckham</strong>), eligible employees pay a <strong>flat 24% tax rate up to €600,000</strong> (47% above) for up to 6 tax years instead of progressive regional IRPF brackets.</p>
      <div class="actions">
        <a class="btn btn-primary" href="https://app.fiscaltracker.es/?lang=en&amp;demo=1">🧮 Try Interactive Beckham Law Demo →</a>
      </div>
    </div>
    <div class="card">
      <h2>Real Tax Comparison: Standard Spanish IRPF vs. Beckham Law (24%)</h2>
      <div class="table-wrap"><table><thead><tr><th>Gross Salary</th><th>Madrid IRPF</th><th>Catalonia IRPF</th><th>Beckham Law (24%)</th><th>Est. Annual Savings</th></tr></thead><tbody>{beckham_rows_en}</tbody></table></div>
      <div class="note">📌 Note: Under the Beckham Law regime, individual Spanish pension plan contributions do not reduce your taxable base. FiscalTracker automatically enforces this rule when Beckham mode is enabled.</div>
    </div>
    """
    (p3 / "index.html").write_text(
        _render_shell(
            lang="en",
            title="Spain Beckham Law Calculator (24% Flat Tax) — Madrid & Catalonia Comparison",
            description="Compare standard Spanish progressive IRPF in Madrid and Catalonia against the Beckham Law 24% flat tax (Art. 93 LIRPF) and audit your Spanish payslips in FiscalTracker.",
            canonical=u_b_en,
            body=b3,
            json_ld={
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "At what salary is the Spain Beckham Law worth it?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "The 24% flat rate typically saves money once gross annual income exceeds roughly €60,000–€65,000, especially in higher-tax regions like Catalonia or Valencia.",
                        },
                    }
                ],
            },
            hreflang_pairs=hrefs,
        ),
        encoding="utf-8",
    )
    out.append((u_b_en, hrefs))

    # 3. Plan de Pensiones Desgravación IRPF (December peak!)
    from datetime import date as _date
    from uuid import uuid4 as _uuid4

    pen_rows = ""
    for gross in (25000, 35000, 50000, 75000):
        g_dec = Decimal(str(gross))
        ss_dec = min(g_dec, Decimal("58914.00")) * Decimal("0.0645")
        contrib = [
            PensionReadSchema(
                id=_uuid4(),
                user_id=_uuid4(),
                fiscal_year=2026,
                contribution_date=_date(2026, 12, 1),
                plan_type="individual",
                amount=Decimal("1500.00"),
                provider_name="Ref",
                notes="",
            )
        ]
        s_mad = compute_pension_tax_summary(
            fiscal_year=2026,
            contributions=contrib,
            projected_annual_gross=g_dec,
            projected_annual_ss=ss_dec,
            autonomous_region="Madrid",
        )
        s_cat = compute_pension_tax_summary(
            fiscal_year=2026,
            contributions=contrib,
            projected_annual_gross=g_dec,
            projected_annual_ss=ss_dec,
            autonomous_region="Cataluña",
        )
        pen_rows += (
            f"<tr><td><strong>{gross:,} €</strong></td><td>1.500,00 €</td>"
            f"<td><span class='b-ok'>{s_mad.estimated_tax_savings_eur} €</span></td>"
            f"<td><span class='b-ok'>{s_cat.estimated_tax_savings_eur} €</span></td></tr>"
        ).replace(",", ".")

    p4 = LANDING / "plan-pensiones-desgravacion"
    p4.mkdir(parents=True, exist_ok=True)
    u4 = "https://fiscaltracker.es/plan-pensiones-desgravacion/"
    b4 = f"""
    <div class="top"><a href="../">← Volver a FiscalTracker</a><a href="https://app.fiscaltracker.es/?demo=1">🏦 Simular Plan de Pensiones</a></div>
    <div class="card">
      <h1>Desgravación Plan de Pensiones en el IRPF (Límites 1.500 € y 10.000 €)</h1>
      <p class="lead">Antes del <strong>31 de diciembre</strong>, aportar a tu plan de pensiones individual o de empleo reduce directamente tu base imponible del IRPF (Arts. 51–52 LIRPF). Calcula cuánto te ahorras en la próxima Renta según tu salario y Comunidad Autónoma.</p>
      <div class="kpis">
        <div class="kpi"><span>Tope Plan Individual</span><strong>1.500 €/año</strong></div>
        <div class="kpi"><span>Tope Plan de Empleo</span><strong>+8.500 €/año</strong></div>
        <div class="kpi"><span>Límite conjunto máximo</span><strong>10.000 €/año</strong></div>
        <div class="kpi"><span>Tope porcentual</span><strong>30% rend. netos</strong></div>
      </div>
      <div class="actions">
        <a class="btn btn-primary" href="https://app.fiscaltracker.es/?demo=1">🏦 Calcular mi ahorro IRPF en 1 clic →</a>
        <a class="btn btn-secondary" href="../dos-pagadores-irpf/">⚠️ Guía Dos Pagadores IRPF</a>
      </div>
    </div>
    <div class="card">
      <h2>Ahorro Fiscal Real al Aportar 1.500 € (Tope Individual)</h2>
      <div class="table-wrap"><table><thead><tr><th>Salario Bruto Anual</th><th>Aportación Individual</th><th>Ahorro IRPF Madrid</th><th>Ahorro IRPF Cataluña</th></tr></thead><tbody>{pen_rows}</tbody></table></div>
      <div class="note">📌 <strong>Importante:</strong> con <strong>Ley Beckham (Art. 93)</strong> las aportaciones a planes de pensiones NO desgravan. Además, en FiscalTracker puedes subir tu extracto bancario en <strong>CSV drag &amp; drop</strong> y ver al instante cuánto margen te queda antes de fin de año.</div>
    </div>
    <div class="card">
      <h2>Preguntas frecuentes sobre planes de pensiones e IRPF</h2>
      <details open><summary>¿Cuál es el último día para aportar y desgravar en la Renta del año?</summary><p>El 31 de diciembre del ejercicio fiscal en curso (conviene ordenar la transferencia antes del 28–29 de diciembre para que quede valorada dentro del año).</p></details>
      <details><summary>¿Si mi empresa aporta a un plan de empleo puedo aportar más de 1.500 €?</summary><p>Sí: además del límite general de 1.500 € en planes individuales, las contribuciones empresariales (y aportaciones del trabajador al mismo plan de empleo según coeficiente legal) permiten incrementar la reducción hasta 8.500 € adicionales (10.000 € totales).</p></details>
    </div>
    """
    (p4 / "index.html").write_text(
        _render_shell(
            lang="es",
            title="Desgravación Plan de Pensiones IRPF 2026 — Ahorro Fiscal con 1.500 € y 10.000 €",
            description="Calcula cuánto te ahorras en la Declaración de la Renta al aportar 1.500 € a tu plan de pensiones individual o hasta 10.000 € con plan de empleo según tu tramo IRPF autonómico.",
            canonical=u4,
            body=b4,
            json_ld={
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "¿Cuánto desgrava un plan de pensiones individual en España?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "El límite general de aportación deducible a planes de pensiones individuales es de 1.500 € anuales (o el 30 % de los rendimientos netos del trabajo y actividades económicas), con un ahorro en IRPF equivalente a tu tipo marginal estatal + autonómico.",
                        },
                    }
                ],
            },
        ),
        encoding="utf-8",
    )
    out.append((u4, []))

    # 4. Auditor de Guardias y Horas Extra IT
    p5 = LANDING / "auditor-guardias-horas-extra"
    p5.mkdir(parents=True, exist_ok=True)
    u5 = "https://fiscaltracker.es/auditor-guardias-horas-extra/"
    b5 = """
    <div class="top"><a href="../">← Volver a FiscalTracker</a><a href="https://app.fiscaltracker.es/?demo=1">⏱️ Probar Auditor de Guardias</a></div>
    <div class="card">
      <h1>Auditor de Guardias IT y Horas Extra: Controla tus Pluses frente a la Nómina</h1>
      <p class="lead">¿Haces guardias localizadas 24×7 o intervenciones de madrugada y nunca cuadra lo que aparece en tu nómina? Audita tus turnos día a día teniendo en cuenta los <strong>festivos oficiales BOE de tu CCAA</strong> y genera un borrador de reclamación a RRHH en 1 clic.</p>
      <div class="kpis">
        <div class="kpi"><span>Partición nocturna</span><strong>Medianoche exacta</strong></div>
        <div class="kpi"><span>Tarifa flexible</span><strong>€/hora o €/día</strong></div>
        <div class="kpi"><span>Festivos automáticos</span><strong>19 CCAA + 2 locales</strong></div>
        <div class="kpi"><span>Importación rápida</span><strong>Calendario .ics</strong></div>
      </div>
      <div class="actions">
        <a class="btn btn-primary" href="https://app.fiscaltracker.es/?demo=1">⏱️ Ver ejemplo real de discrepancia en Demo →</a>
        <a class="btn btn-secondary" href="../calendario-laboral-2027/">📅 Consultar Festivos 2027 por CCAA</a>
      </div>
    </div>
    <div class="card">
      <h2>¿Por qué suelen aparecer descuadres al cobrar guardias en nómina?</h2>
      <p>Muchos equipos de nóminas prorratean mal los cambios de día a las 00:00 (por ejemplo, una guardia que empieza el viernes a las 18:00 y termina el lunes a las 08:00), olvidan aplicar tarifa de <strong>festivo autonómico o local</strong>, o abonan las intervenciones de madrugada al multiplicador ordinario en lugar del festivo.</p>
      <div class="note">✅ <strong>Cómo lo resuelve FiscalTracker:</strong> importa tu calendario <code>.ics</code> (PagerDuty, Opsgenie, Google Calendar o Outlook) o añade una semana completa de 7 días en 1 clic. El motor parte cada tramo a medianoche, aplica automáticamente los festivos de tu CCAA y tus 2 festivos locales, y concilia el devengo teórico frente a lo pagado en nómina.</div>
    </div>
    <div class="card">
      <h2>Preguntas frecuentes sobre guardias y horas extra</h2>
      <details open><summary>¿Soporta tanto pago por hora de disponibilidad como tarifa fija diaria?</summary><p>Sí. Puedes configurar tu convenio tanto en modo horario (€/h diferenciando L-V, sábado, domingo/festivo y 25-Dic/1-Ene) como en importe fijo por día, además de multiplicadores distintos para horas extra en L-V, sábado y festivo.</p></details>
      <details><summary>¿Tiene en cuenta si mi empresa paga las guardias a mes vencido (M+1)?</summary><p>Sí. Puedes activar el desfase de pago en nómina (mismo mes o mes siguiente M+1) para que la conciliación cruce los turnos del mes con la nómina correcta.</p></details>
    </div>
    """
    (p5 / "index.html").write_text(
        _render_shell(
            lang="es",
            title="Auditor de Guardias IT y Horas Extra España — Conciliación Nómina y .ics",
            description="Calcula exactamente tus guardias localizadas 24x7 y horas extra con partición a medianoche, festivos BOE de tu CCAA, importación .ics y borrador automático de reclamación a RRHH.",
            canonical=u5,
            body=b5,
            json_ld={
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "¿Cómo controlar si me están pagando bien las guardias en nómina?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Registrando tus turnos o importando tu calendario .ics en FiscalTracker, configurando las tarifas de tu convenio y conciliando automáticamente el importe teórico (con festivos autonómicos y locales) frente al concepto abonado en tu nómina PDF.",
                        },
                    }
                ],
            },
        ),
        encoding="utf-8",
    )
    out.append((u5, []))
    return out


def write_sitemap(cal_urls: list[str], pillar_entries: list[tuple[str, list[tuple[str, str]]]]) -> None:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"',
        '        xmlns:xhtml="http://www.w3.org/1999/xhtml">',
        f"""  <url>
    <loc>https://fiscaltracker.es/</loc>
    <xhtml:link rel="alternate" hreflang="es" href="https://fiscaltracker.es/" />
    <xhtml:link rel="alternate" hreflang="en" href="https://fiscaltracker.es/en/" />
    <lastmod>{TODAY_ISO}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
  <url>
    <loc>https://fiscaltracker.es/en/</loc>
    <xhtml:link rel="alternate" hreflang="en" href="https://fiscaltracker.es/en/" />
    <xhtml:link rel="alternate" hreflang="es" href="https://fiscaltracker.es/" />
    <lastmod>{TODAY_ISO}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.9</priority>
  </url>""",
    ]
    for url, hrefs in pillar_entries:
        alt = "\n".join(f'    <xhtml:link rel="alternate" hreflang="{h}" href="{u}" />' for h, u in hrefs)
        alt_block = f"\n{alt}" if alt else ""
        lines.append(
            f"""  <url>
    <loc>{url}</loc>{alt_block}
    <lastmod>{TODAY_ISO}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.85</priority>
  </url>"""
        )
    for idx, url in enumerate(cal_urls):
        prio = "0.9" if idx == 0 else "0.8"
        lines.append(
            f"""  <url>
    <loc>{url}</loc>
    <lastmod>{TODAY_ISO}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>{prio}</priority>
  </url>"""
        )
    lines.append(
        f"""  <url>
    <loc>https://fiscaltracker.es/privacidad.html</loc>
    <lastmod>{TODAY_ISO}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.4</priority>
  </url>
  <url>
    <loc>https://fiscaltracker.es/en/privacy.html</loc>
    <lastmod>{TODAY_ISO}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.4</priority>
  </url>
</urlset>"""
    )
    (LANDING / "sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    assert len(REGION_SLUGS) == len([r for r in CANONICAL_REGIONS if r != "Estatal (Referencia)"])
    cal_urls = generate_calendar_pages()
    pillar_entries = generate_pillar_pages()
    write_sitemap(cal_urls, pillar_entries)
    print(f"Generated {len(cal_urls)} calendar pages + {len(pillar_entries)} pillar pages + sitemap.xml (total {4 + len(cal_urls) + len(pillar_entries)} URLs).")
