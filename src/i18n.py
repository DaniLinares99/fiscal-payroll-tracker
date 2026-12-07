"""Lightweight bilingual (ES / EN) localization strings for Fiscal Payroll Tracker."""

from __future__ import annotations

from typing import Literal

Lang = Literal["es", "en"]

_TRANSLATIONS: dict[str, dict[Lang, str]] = {
    "eyebrow": {
        "es": "RGPD · MULTI-TENANT RLS · LIRPF ESPAÑA",
        "en": "GDPR · MULTI-TENANT RLS · SPAIN LIRPF & BECKHAM LAW",
    },
    "brand_subtitle": {
        "es": (
            "Control inteligente de nóminas españolas, proyección real de Renta por Comunidad "
            "Autónoma (y Ley Beckham 24%) con aislamiento bancario por titular."
        ),
        "en": (
            "Smart Spanish payroll analytics, real IRPF & Beckham Law (24%) tax projections across "
            "all 18 Spanish regions with bank-grade per-tenant isolation."
        ),
    },
    "strip_rls": {"es": "PostgreSQL RLS Activo", "en": "PostgreSQL RLS Active"},
    "strip_ccaa": {"es": "18 CCAA + Ley Beckham", "en": "18 Regions + Beckham Law"},
    "strip_nif": {"es": "Bloqueo NIF/NIE Ajeno", "en": "NIF/NIE Ownership Guard"},
    "feat1_title": {"es": "🔒 Aislamiento Total", "en": "🔒 Bank-Grade Isolation"},
    "feat1_desc": {
        "es": "Cada nómina queda ligada a tu UUID inmutable con Row Level Security.",
        "en": "Every payslip is bound to your immutable UUID with Row Level Security.",
    },
    "feat2_title": {"es": "🛡️ Antierror NIF/NIE", "en": "🛡️ Anti-Error NIF/NIE"},
    "feat2_desc": {
        "es": "Validación módulo 23 que rechaza PDFs de terceros antes de guardar.",
        "en": "Mod-23 checksum check rejects third-party payslips before saving.",
    },
    "feat3_title": {"es": "📊 Semáforo IRPF", "en": "📊 IRPF Traffic Light"},
    "feat3_desc": {
        "es": "Ajuste Modelo 145, alerta Art. 96 multi-pagador e informe PDF anual.",
        "en": "Modelo 145 tuning, Art. 96 two-payer alert, and annual PDF report.",
    },
    "auth_title": {"es": "Acceso a tu espacio fiscal", "en": "Access your tax workspace"},
    "auth_sub": {
        "es": "Inicia sesión, crea tu cuenta aislada o explora la demo interactiva en 1 clic.",
        "en": "Sign in, create your isolated account, or explore the 1-click interactive demo.",
    },
    "demo_cta": {
        "es": "👀 Explorar Demo Interactiva (sin registro)",
        "en": "👀 Try Interactive Demo (no sign-up)",
    },
    "tab_login": {"es": "Iniciar Sesión", "en": "Sign In"},
    "tab_register": {"es": "Crear Cuenta", "en": "Sign Up"},
    "tab_reset": {"es": "Recuperar Clave", "en": "Reset Password"},
    "email_label": {"es": "Correo electrónico", "en": "Email address"},
    "password_label": {"es": "Contraseña", "en": "Password"},
    "login_btn": {"es": "Entrar en mi espacio seguro", "en": "Sign in to secure workspace"},
    "register_btn": {"es": "Crear cuenta segura", "en": "Create secure account"},
    "reset_btn": {"es": "Enviar enlace de recuperación", "en": "Send recovery link"},
    "full_name_label": {"es": "Nombre y apellidos", "en": "Full name"},
    "nif_label": {
        "es": "NIF / NIE (validado con módulo 23)",
        "en": "Spanish NIF / NIE (mod-23 validated)",
    },
    "payments_label": {"es": "Pagas anuales", "en": "Annual payments"},
    "region_label": {"es": "Comunidad Autónoma", "en": "Autonomous Region"},
    "beckham_label": {
        "es": "Régimen Ley Beckham (Art. 93 LIRPF · 24% fijo hasta 600.000 €)",
        "en": "Beckham Law Regime (Art. 93 LIRPF · flat 24% up to €600k)",
    },
    "dependents_label": {
        "es": "Descendientes a cargo (mínimo familiar)",
        "en": "Dependent children (family tax allowance)",
    },
    "nav_dashboard": {"es": "📊 Dashboard Fiscal", "en": "📊 Tax Dashboard"},
    "nav_upload": {"es": "📄 Subir Nómina (PDF)", "en": "📄 Upload Payslip (PDF)"},
    "nav_history": {"es": "🗂️ Historial y Perfil", "en": "🗂️ History & Profile"},
    "nav_admin": {"es": "🛡️ Administración (RGPD)", "en": "🛡️ Administration (GDPR)"},
    "fiscal_year": {"es": "Ejercicio fiscal", "en": "Fiscal year"},
    "logout_btn": {"es": "🚪 Cerrar sesión", "en": "🚪 Sign out"},
    "exit_demo_btn": {
        "es": "✨ Salir de Demo / Crear cuenta real",
        "en": "✨ Exit Demo / Create real account",
    },
    "guest_banner": {
        "es": (
            "🧪 **Modo Demo Interactiva (en memoria):** estás viendo 6 nóminas ficticias de "
            "ejemplo con 2 pagadores (sin guardar nada en base de datos). Prueba el simulador, "
            "el informe PDF o activa la Ley Beckham en *Historial y Perfil*."
        ),
        "en": (
            "🧪 **Interactive Demo Mode (in-memory):** viewing 6 synthetic Spanish payslips "
            "across 2 employers (zero database writes). Try the What-If simulator, annual PDF "
            "report, or toggle Beckham Law under *History & Profile*."
        ),
    },
    "dash_header": {"es": "📊 Dashboard Fiscal — Ejercicio", "en": "📊 Tax Dashboard — Year"},
    "pdf_report_btn": {"es": "📑 Informe Fiscal PDF", "en": "📑 Annual Tax PDF Report"},
    "kpi_gross": {"es": "Bruto Acumulado (YTD)", "en": "Gross Income (YTD)"},
    "kpi_net": {"es": "Neto Percibido (YTD)", "en": "Net Take-Home (YTD)"},
    "kpi_irpf": {"es": "IRPF Retenido (YTD)", "en": "IRPF Withheld (YTD)"},
    "kpi_ss": {"es": "Cotizaciones SS (YTD)", "en": "Social Security (YTD)"},
    "kpi_avg_gross": {"es": "Bruto Medio / Mes", "en": "Avg Gross / Month"},
    "kpi_avg_net": {"es": "Neto Medio / Mes", "en": "Avg Net / Month"},
    "kpi_burden": {"es": "Carga Total (IRPF + SS)", "en": "Total Tax + SS Burden"},
    "kpi_gap": {"es": "IRPF Actual vs. Objetivo", "en": "Actual vs. Target IRPF"},
    "hl1_title": {"es": "🔐 PostgreSQL RLS Real", "en": "🔐 Real PostgreSQL RLS"},
    "hl1_desc": {
        "es": "Aislamiento criptográfico por titular a nivel de fila en base de datos.",
        "en": "Row-level database isolation enforced per authenticated user.",
    },
    "hl2_title": {"es": "🇪🇸 LIRPF 18 CCAA + Beckham", "en": "🇪🇸 18 Regions + Beckham Law"},
    "hl2_desc": {
        "es": "Proyección anual de Renta, mínimo familiar, Art. 96 y régimen impatriados 24%.",
        "en": "Annual Renta projection, family allowances, Art. 96 & 24% expat flat tax.",
    },
    "hl3_title": {"es": "🛡️ Protección Fuerza Bruta", "en": "🛡️ Brute-Force Protection"},
    "hl3_desc": {
        "es": "Sesiones JWT firmadas, enlaces de un solo uso y rate limiting persistente.",
        "en": "Signed JWT sessions, single-use reset links & persistent DB rate limiting.",
    },
    "hl4_title": {"es": "⚖️ RGPD por Diseño", "en": "⚖️ GDPR by Design"},
    "hl4_desc": {
        "es": "Exportación portable (Art. 20) y borrado irreversible en cascada (Art. 17).",
        "en": "Portable JSON export (Art. 20) and irreversible cascade erasure (Art. 17).",
    },
    "trust_footer": {
        "es": (
            "🔐 Cifrado en tránsito TLS · Sin almacenamiento de PDFs originales · "
            "Validación estricta de NIF/NIE español"
        ),
        "en": (
            "🔐 TLS encryption in transit · Zero PDF files stored on disk · "
            "Strict Spanish NIF/NIE ownership validation"
        ),
    },
}


def t(key: str, lang: Lang = "es") -> str:
    """Return the localized UI string for key in the requested language."""
    entry = _TRANSLATIONS.get(key)
    if entry is None:
        return key
    return entry.get(lang, entry["es"])
