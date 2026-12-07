"""Interactive multi-tenant Streamlit SaaS frontend for Fiscal Payroll Tracker."""

from __future__ import annotations

import base64
import io
import json
import sys
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID, uuid4

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402
from fpdf import FPDF, XPos, YPos  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from src.config import get_settings  # noqa: E402
from src.database import (  # noqa: E402
    AdminRepository,
    DatabaseLoginRateLimiter,
    DatabaseManager,
    DuplicateRecordError,
    PayrollRepository,
    UserRepository,
)
from src.engine import compute_fiscal_summary, simulate_what_if_scenario  # noqa: E402
from src.i18n import Lang, t  # noqa: E402
from src.mailer import EmailDeliveryError, EmailService  # noqa: E402
from src.models import (  # noqa: E402
    FiscalSummary,
    ParsedPayroll,
    PayrollCreate,
    PayrollRead,
    PayrollUpdate,
    RetentionStatus,
    UserProfileRead,
    UserRegisterSchema,
)
from src.parser import PayrollParseError, parse_payroll_pdf  # noqa: E402
from src.report import generate_annual_fiscal_report_pdf  # noqa: E402
from src.security import (  # noqa: E402
    AdminAccessError,
    AuthenticationError,
    EmailNotVerifiedError,
    NIFMismatchError,
    NIFValidationError,
    RateLimitError,
    SecurityError,
    TenantAccessError,
    decode_access_token,
    mask_nif,
    verify_document_nif_ownership,
)

MONTH_LABELS: dict[int, str] = {
    1: "Ene",
    2: "Feb",
    3: "Mar",
    4: "Abr",
    5: "May",
    6: "Jun",
    7: "Jul",
    8: "Ago",
    9: "Sep",
    10: "Oct",
    11: "Nov",
    12: "Dic",
}

AUTONOMOUS_REGIONS: list[str] = [
    "Estatal (Referencia)",
    "Andalucía",
    "Aragón",
    "Asturias",
    "Baleares",
    "Canarias",
    "Cantabria",
    "Castilla-La Mancha",
    "Castilla y León",
    "Cataluña",
    "Comunidad Valenciana",
    "Extremadura",
    "Galicia",
    "Madrid",
    "Murcia",
    "Navarra",
    "País Vasco",
    "La Rioja",
]


@st.cache_resource
def _get_db_manager() -> DatabaseManager:
    settings = get_settings()
    manager = DatabaseManager(settings=settings)
    manager.init_db()
    return manager


@st.cache_resource
def _get_rate_limiter() -> DatabaseLoginRateLimiter:
    return DatabaseLoginRateLimiter(_get_db_manager(), max_attempts=5, window_seconds=900)


def _build_demo_batch_zip(user: UserProfileRead) -> bytes:
    """Create a 4-month demo ZIP (including a 2nd employer in April to showcase multi-payer)."""
    year = datetime.now().year
    samples = [
        (
            "01_enero.pdf",
            "Tech Iberia Cloud S.L.",
            "enero",
            "3.200,00",
            "206,40",
            "18,00",
            "576,00",
            "2.417,60",
        ),
        (
            "02_febrero.pdf",
            "Tech Iberia Cloud S.L.",
            "febrero",
            "3.200,00",
            "206,40",
            "18,00",
            "576,00",
            "2.417,60",
        ),
        (
            "03_marzo.pdf",
            "Tech Iberia Cloud S.L.",
            "marzo",
            "3.200,00",
            "206,40",
            "18,00",
            "576,00",
            "2.417,60",
        ),
        (
            "04_abril_nueva_empresa.pdf",
            "FinTech Madrid S.A.",
            "abril",
            "3.600,00",
            "232,20",
            "14,00",
            "504,00",
            "2.863,80",
        ),
    ]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, comp, mname, gross, ss, rate, irpf_amt, net in samples:
            pdf_bytes = _build_demo_payroll_pdf(
                company=comp,
                employee_name=user.full_name,
                employee_nif=user.nif,
                month_name=mname,
                year=year,
                gross=gross,
                ss=ss,
                irpf_rate=rate,
                irpf_amount=irpf_amt,
                net=net,
            )
            zf.writestr(fname, pdf_bytes)
    return buf.getvalue()


def _format_eur(amount: Decimal) -> str:
    formatted = f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{formatted} €"


def _build_demo_payroll_pdf(
    *,
    company: str,
    employee_name: str,
    employee_nif: str,
    month_name: str,
    year: int,
    gross: str,
    ss: str,
    irpf_rate: str,
    irpf_amount: str,
    net: str,
) -> bytes:
    """Generate a realistic Spanish Sage-style sample payroll PDF in memory for testing."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(
        0,
        10,
        "RECIBO INDIVIDUAL JUSTIFICATIVO DEL PAGO DE SALARIOS (SAGE)",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 7, f"Empresa: {company}   CIF: B87654321", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(
        0,
        7,
        f"Trabajador: {employee_name}   NIF: {employee_nif}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.cell(
        0,
        7,
        f"Periodo de liquidacion: Del 1 al 30 de {month_name} de {year}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(5)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, "I. DEVENGOS", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 7, f"Salario Base + Complementos: {gross} EUR", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(0, 7, f"A. TOTAL DEVENGADO: {gross} EUR", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, "II. DEDUCCIONES", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 7, f"Total Aportaciones a la S.S.: {ss} EUR", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(
        0,
        7,
        f"Retencion IRPF ({irpf_rate}%): {irpf_amount} EUR",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(
        0, 9, f"LIQUIDO TOTAL A PERCIBIR (A - B): {net} EUR", new_x=XPos.LMARGIN, new_y=YPos.NEXT
    )
    raw_output = pdf.output()
    return bytes(raw_output)


@st.cache_data(show_spinner=False)
def _load_login_hero_data_uri() -> str:
    """Load the bespoke FinTech login hero artwork as an inline base64 data URI."""
    asset_path = Path(__file__).resolve().parent / "assets" / "login_hero.jpg"
    if not asset_path.is_file():
        return ""
    encoded = base64.b64encode(asset_path.read_bytes()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        #MainMenu, footer, [data-testid="stDecoration"] { visibility: hidden; }
        header[data-testid="stHeader"] {
            background: transparent !important;
            border-bottom: none !important;
            box-shadow: none !important;
        }
        [data-testid="stHeader"]::after { display: none !important; }

        [data-testid="stAppViewContainer"] {
            background:
                radial-gradient(
                    1100px circle at 14% 12%,
                    rgba(16, 185, 129, 0.14),
                    transparent 55%
                ),
                radial-gradient(
                    950px circle at 88% 84%,
                    rgba(59, 130, 246, 0.13),
                    transparent 55%
                ),
                #0B1120;
        }

        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0F172A 0%, #0B1120 100%);
            border-right: 1px solid rgba(148, 163, 184, 0.14);
        }

        .block-container {
            padding: 3.2rem 3.5rem 3.5rem 3.5rem !important;
            max-width: 1580px !important;
        }

        /* Brand & Hero Showcase */
        .brand-eyebrow {
            display: inline-flex;
            align-items: center;
            gap: 0.55rem;
            padding: 0.42rem 1rem;
            border-radius: 999px;
            font-size: 0.82rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: #34D399;
            background: rgba(16, 185, 129, 0.12);
            border: 1px solid rgba(16, 185, 129, 0.30);
            margin-bottom: 1.15rem;
        }
        .brand-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: #10B981;
            box-shadow: 0 0 12px #10B981;
            display: inline-block;
        }
        .brand-header-row {
            display: flex;
            align-items: center;
            gap: 0.95rem;
            margin-bottom: 0.75rem;
        }
        .brand-logo-mark {
            width: 54px;
            height: 54px;
            border-radius: 15px;
            background: linear-gradient(135deg, rgba(16, 185, 129, 0.24), rgba(6, 78, 59, 0.42));
            border: 1px solid rgba(16, 185, 129, 0.45);
            display: flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
            box-shadow: 0 10px 28px -6px rgba(16, 185, 129, 0.38);
        }
        .brand-title {
            font-size: 2.75rem;
            font-weight: 800;
            letter-spacing: -0.035em;
            line-height: 1.12;
            background: linear-gradient(135deg, #F8FAFC 25%, #A7F3D0 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin: 0;
        }
        .brand-subtitle {
            color: #94A3B8;
            font-size: 1.12rem;
            line-height: 1.6;
            margin: 0 0 1.65rem 0;
            max-width: 680px;
        }
        .hero-visual-frame {
            position: relative;
            border-radius: 22px;
            overflow: hidden;
            border: 1px solid rgba(16, 185, 129, 0.26);
            background: #0D1526;
            box-shadow:
                0 28px 60px -16px rgba(0, 0, 0, 0.72),
                0 0 0 1px rgba(255, 255, 255, 0.05) inset;
            margin-bottom: 1.25rem;
        }
        .hero-visual-frame img {
            width: 100%;
            height: auto;
            display: block;
            object-fit: cover;
        }
        .hero-strip {
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            gap: 0.75rem;
            padding: 0.9rem 1.35rem;
            background: rgba(11, 17, 32, 0.92);
            border-top: 1px solid rgba(148, 163, 184, 0.16);
            font-size: 0.9rem;
            color: #CBD5E1;
        }
        .hero-strip-item {
            display: inline-flex;
            align-items: center;
            gap: 0.45rem;
            font-weight: 600;
        }
        .hero-strip-accent { color: #34D399; }

        .feature-grid {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 0.95rem;
            margin-top: 0.35rem;
        }
        .feature-card {
            background: rgba(17, 24, 39, 0.76);
            border: 1px solid rgba(148, 163, 184, 0.16);
            border-radius: 15px;
            padding: 1.1rem 1.15rem;
            backdrop-filter: blur(8px);
        }
        .feature-card-title {
            font-size: 0.96rem;
            font-weight: 700;
            color: #F1F5F9;
            margin-bottom: 0.38rem;
        }
        .feature-card-desc {
            font-size: 0.86rem;
            line-height: 1.48;
            color: #94A3B8;
        }

        /* Auth Panel */
        .auth-panel-header {
            background: linear-gradient(
                135deg,
                rgba(17, 24, 39, 0.94),
                rgba(15, 23, 42, 0.82)
            );
            border: 1px solid rgba(148, 163, 184, 0.18);
            border-radius: 18px;
            padding: 1.45rem 1.65rem;
            margin-bottom: 1.15rem;
        }
        .auth-panel-title {
            font-size: 1.55rem;
            font-weight: 700;
            color: #F8FAFC;
            margin: 0 0 0.3rem 0;
        }
        .auth-panel-sub {
            font-size: 0.96rem;
            color: #94A3B8;
            margin: 0;
            line-height: 1.5;
        }
        .auth-highlights-grid {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 0.85rem;
            margin-top: 1.15rem;
        }
        .auth-highlight-card {
            background: rgba(15, 23, 42, 0.65);
            border: 1px solid rgba(148, 163, 184, 0.14);
            border-radius: 14px;
            padding: 0.95rem 1.05rem;
        }
        .auth-highlight-title {
            font-size: 0.88rem;
            font-weight: 700;
            color: #E2E8F0;
            margin-bottom: 0.25rem;
        }
        .auth-highlight-desc {
            font-size: 0.8rem;
            color: #94A3B8;
            line-height: 1.42;
        }
        .auth-trust-footer {
            margin-top: 1rem;
            padding: 0.9rem 1.1rem;
            border-radius: 13px;
            background: rgba(15, 23, 42, 0.55);
            border: 1px solid rgba(148, 163, 184, 0.12);
            font-size: 0.84rem;
            color: #94A3B8;
            text-align: center;
            line-height: 1.5;
        }

        /* Form, Inputs & Tab Polish */
        [data-testid="stForm"] {
            background: rgba(17, 24, 39, 0.82);
            border: 1px solid rgba(148, 163, 184, 0.18);
            border-radius: 18px;
            padding: 1.65rem 1.65rem 1.35rem 1.65rem;
            box-shadow: 0 22px 48px -18px rgba(0, 0, 0, 0.62);
        }
        [data-testid="stTextInput"] input {
            min-height: 46px;
            font-size: 0.98rem;
        }
        .stTabs [data-baseweb="tab-list"] {
            gap: 0.45rem;
            background: rgba(15, 23, 42, 0.78);
            padding: 0.38rem;
            border-radius: 14px;
            border: 1px solid rgba(148, 163, 184, 0.16);
            margin-bottom: 0.4rem;
        }
        .stTabs [data-baseweb="tab"] {
            flex: 1 1 0;
            justify-content: center;
            border-radius: 10px;
            padding: 0.62rem 1rem;
            font-weight: 600;
            font-size: 0.96rem;
        }
        .stTabs [aria-selected="true"] {
            background: rgba(16, 185, 129, 0.18) !important;
            color: #34D399 !important;
        }
        .stTabs [data-baseweb="tab-highlight"] {
            background-color: #10B981 !important;
        }
        button[kind="primary"],
        button[kind="primaryFormSubmit"],
        [data-testid="stFormSubmitButton"] button[kind="primary"],
        [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"] {
            background: linear-gradient(135deg, #10B981 0%, #059669 100%) !important;
            color: #022C22 !important;
            font-weight: 700 !important;
            font-size: 0.98rem !important;
            min-height: 48px !important;
            border: 1px solid rgba(52, 211, 153, 0.48) !important;
            border-radius: 11px !important;
            box-shadow: 0 10px 24px -8px rgba(16, 185, 129, 0.58);
            transition: transform 0.15s ease, box-shadow 0.15s ease;
        }
        button[kind="primary"]:hover,
        button[kind="primaryFormSubmit"]:hover,
        [data-testid="stFormSubmitButton"] button[kind="primary"]:hover,
        [data-testid="stFormSubmitButton"] button[kind="primaryFormSubmit"]:hover {
            transform: translateY(-1px);
            box-shadow: 0 14px 28px -8px rgba(16, 185, 129, 0.72);
        }

        /* Dashboard KPI Cards, Badges & Traffic Light */
        [data-testid="stMetric"] {
            background: rgba(17, 24, 39, 0.78);
            border: 1px solid rgba(148, 163, 184, 0.16);
            border-radius: 14px;
            padding: 1rem 1.15rem;
            box-shadow: 0 12px 26px -16px rgba(0, 0, 0, 0.55);
        }
        .security-pill {
            display: inline-block;
            padding: 0.28rem 0.75rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
            background: rgba(16, 185, 129, 0.14);
            color: #34D399;
            border: 1px solid rgba(16, 185, 129, 0.35);
            margin-bottom: 0.5rem;
        }
        .traffic-card {
            padding: 1.15rem 1.35rem;
            border-radius: 0.85rem;
            border-left: 6px solid;
            margin: 0.85rem 0 1.35rem 0;
        }
        .traffic-green { background: rgba(16, 185, 129, 0.11); border-color: #10b981; }
        .traffic-amber { background: rgba(245, 158, 11, 0.12); border-color: #f59e0b; }
        .traffic-red   { background: rgba(239, 68, 68, 0.12);  border-color: #ef4444; }

        @media (max-width: 1100px) {
            .block-container { padding: 2.2rem 1.4rem 2.5rem 1.4rem !important; }
            .brand-title { font-size: 2.1rem; }
            .feature-grid, .auth-highlights-grid { grid-template-columns: 1fr; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _get_authenticated_user(user_repo: UserRepository) -> UserProfileRead | None:
    token = st.session_state.get("access_token")
    if not isinstance(token, str) or not token:
        return None
    try:
        claims = decode_access_token(token, settings=get_settings())
    except AuthenticationError:
        st.session_state.pop("access_token", None)
        st.warning("Tu sesión JWT ha expirado. Inicia sesión nuevamente.")
        return None

    profile = user_repo.get_by_id(claims.user_id)
    if profile is None:
        st.session_state.pop("access_token", None)
        return None
    return profile


def _handle_email_verification_link(user_repo: UserRepository) -> None:
    raw_token = st.query_params.get("verify_token")
    if not raw_token:
        return
    token = raw_token if isinstance(raw_token, str) else str(raw_token)
    try:
        verified_user = user_repo.verify_email_token(token)
        st.success(
            f"✅ Correo **{verified_user.email}** verificado correctamente. "
            "Ya puedes iniciar sesión en tu cuenta segura."
        )
    except AuthenticationError as exc:
        st.error(f"⚠️ {exc}")
    finally:
        st.query_params.clear()


def _dispatch_verification_email(email: str, full_name: str, verification_token: str) -> None:
    mailer = EmailService(settings=get_settings())
    try:
        dispatch = mailer.send_verification_email(
            recipient_email=email,
            recipient_name=full_name,
            verification_token=verification_token,
        )
        if dispatch.sent:
            st.success(
                f"📧 Hemos enviado un enlace de verificación a **{email}**. "
                "Revisa tu bandeja de entrada (y carpeta de spam) y haz clic en el enlace "
                "para activar tu cuenta."
            )
        else:
            st.info(dispatch.detail)
            st.markdown(f"[✅ Verificar cuenta (modo local)]({dispatch.verification_url})")
    except EmailDeliveryError as exc:
        st.error(f"Cuenta creada, pero no se pudo enviar el correo de verificación: {exc}")


def _render_password_reset_screen(user_repo: UserRepository, reset_token: str) -> None:
    st.subheader("🔑 Restablecer contraseña")
    st.caption(
        "Introduce tu nueva contraseña (mínimo 8 caracteres). Este enlace es de un solo uso."
    )
    with st.form("complete_reset_form"):
        new_pwd = st.text_input("Nueva contraseña", type="password")
        confirm_pwd = st.text_input("Confirmar nueva contraseña", type="password")
        if st.form_submit_button("Guardar nueva contraseña", type="primary"):
            if new_pwd != confirm_pwd:
                st.error("Las contraseñas no coinciden.")
            else:
                try:
                    updated = user_repo.reset_password_with_token(reset_token, new_pwd)
                    st.query_params.clear()
                    st.success(
                        f"✅ Contraseña actualizada para **{updated.email}**. "
                        "Ya puedes iniciar sesión con tu nueva contraseña."
                    )
                except (AuthenticationError, SecurityError) as exc:
                    st.error(str(exc))


def _get_lang() -> Lang:
    """Resolve active UI language ('es' or 'en') from session state or ?lang= query param."""
    if "lang" not in st.session_state:
        qp = str(st.query_params.get("lang", "es")).lower().strip()
        st.session_state["lang"] = "en" if qp == "en" else "es"
    return "en" if st.session_state.get("lang") == "en" else "es"


def _render_lang_selector(key_suffix: str) -> Lang:
    """Render a compact ES / EN language toggle."""
    current = _get_lang()
    choice = st.radio(
        "Idioma / Language",
        options=["🇪🇸 ES", "🇬🇧 EN"],
        index=1 if current == "en" else 0,
        horizontal=True,
        label_visibility="collapsed",
        key=f"lang_toggle_{key_suffix}",
    )
    new_lang: Lang = "en" if "EN" in choice else "es"
    if new_lang != current:
        st.session_state["lang"] = new_lang
        st.rerun()
    return new_lang


def _init_guest_demo_session() -> None:
    """Populate a zero-DB in-memory demo session (6 months, 2 employers) for LinkedIn visitors."""
    guest_uid = UUID("00000000-0000-4000-8000-00000000de00")
    now = datetime.now(UTC)
    year = now.year
    guest_profile = UserProfileRead(
        user_id=guest_uid,
        email="demo@fiscaltracker.es",
        full_name="Alex Martín (Demo)",
        nif="12345678Z",
        role="user",
        is_email_verified=True,
        email_verified_at=now,
        annual_payments=12,
        autonomous_region="Madrid",
        is_beckham_regime=False,
        dependents_count=0,
        created_at=now,
    )
    sample_rows = [
        (1, "Iberia Cloud Systems S.L.", "3800.00", "245.10", "21.00", "798.00", "2756.90"),
        (2, "Iberia Cloud Systems S.L.", "3800.00", "245.10", "21.00", "798.00", "2756.90"),
        (3, "Iberia Cloud Systems S.L.", "3800.00", "245.10", "21.00", "798.00", "2756.90"),
        (4, "Iberia Cloud Systems S.L.", "4200.00", "270.90", "21.50", "903.00", "3026.10"),
        (5, "EuroFinTech Madrid S.A.", "4600.00", "296.70", "16.00", "736.00", "3567.30"),
        (6, "EuroFinTech Madrid S.A.", "4600.00", "296.70", "16.00", "736.00", "3567.30"),
    ]
    guest_payrolls = [
        PayrollRead(
            id=uuid4(),
            user_id=guest_uid,
            company_name=comp,
            employee_nif=guest_profile.nif,
            year=year,
            month=m,
            is_extra_pay=False,
            gross_salary=Decimal(g),
            ss_contribution=Decimal(ss),
            irpf_rate=Decimal(rate),
            irpf_amount=Decimal(irpf),
            net_salary=Decimal(net),
            source_filename=f"demo_{m:02d}_{year}.pdf",
            document_sha256="0" * 64,
            created_at=now,
        )
        for m, comp, g, ss, rate, irpf, net in sample_rows
    ]
    st.session_state["guest_demo"] = True
    st.session_state["guest_profile"] = guest_profile
    st.session_state["guest_payrolls"] = guest_payrolls


def _render_brand_showcase(lang: Lang) -> None:
    """Render the FinTech brand hero column with bespoke glassmorphism artwork."""
    hero_uri = _load_login_hero_data_uri()
    logo_svg = (
        '<svg width="28" height="28" viewBox="0 0 24 24" fill="none" '
        'xmlns="http://www.w3.org/2000/svg">'
        '<path d="M12 2L4 5.5V11.2C4 16.5 7.4 21.2 12 22.5C16.6 21.2 20 16.5 20 11.2V5.5L12 2Z" '
        'stroke="#34D399" stroke-width="1.9" stroke-linejoin="round"/>'
        '<path d="M8.5 13.8L11 11.3L13 13.1L16 9.5" '
        'stroke="#34D399" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        "</svg>"
    )
    hero_img_html = (
        f'<img src="{hero_uri}" alt="Fiscal Payroll Tracker FinTech Analytics" />'
        if hero_uri
        else ""
    )

    st.markdown(
        f"""
        <div class="brand-eyebrow">
            <span class="brand-dot"></span>
            {t("eyebrow", lang)}
        </div>
        <div class="brand-header-row">
            <div class="brand-logo-mark">{logo_svg}</div>
            <h1 class="brand-title">Fiscal Payroll Tracker</h1>
        </div>
        <p class="brand-subtitle">{t("brand_subtitle", lang)}</p>
        <div class="hero-visual-frame">
            {hero_img_html}
            <div class="hero-strip">
                <span class="hero-strip-item">
                    <span class="hero-strip-accent">●</span> {t("strip_rls", lang)}
                </span>
                <span class="hero-strip-item">
                    <span class="hero-strip-accent">●</span> {t("strip_ccaa", lang)}
                </span>
                <span class="hero-strip-item">
                    <span class="hero-strip-accent">●</span> {t("strip_nif", lang)}
                </span>
            </div>
        </div>
        <div class="feature-grid">
            <div class="feature-card">
                <div class="feature-card-title">{t("feat1_title", lang)}</div>
                <div class="feature-card-desc">{t("feat1_desc", lang)}</div>
            </div>
            <div class="feature-card">
                <div class="feature-card-title">{t("feat2_title", lang)}</div>
                <div class="feature-card-desc">{t("feat2_desc", lang)}</div>
            </div>
            <div class="feature-card">
                <div class="feature-card-title">{t("feat3_title", lang)}</div>
                <div class="feature-card-desc">{t("feat3_desc", lang)}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_auth_screen(user_repo: UserRepository, lang: Lang) -> None:
    _handle_email_verification_link(user_repo)
    settings = get_settings()

    if str(st.query_params.get("demo", "")).strip() == "1" and settings.enable_demo_tools:
        st.query_params.clear()
        _init_guest_demo_session()
        st.rerun()

    raw_reset = st.query_params.get("reset_token")
    if raw_reset:
        reset_token = raw_reset if isinstance(raw_reset, str) else str(raw_reset)
        col_brand, col_reset = st.columns([1.15, 0.95], gap="large")
        with col_brand:
            _render_brand_showcase(lang)
        with col_reset:
            _render_password_reset_screen(user_repo, reset_token)
            if st.button("← Volver a Iniciar Sesión", use_container_width=True):
                st.query_params.clear()
                st.rerun()
        return

    top_spacer, top_lang = st.columns([5, 1])
    with top_spacer:
        pass
    with top_lang:
        lang = _render_lang_selector("auth")

    col_brand, col_auth = st.columns([1.18, 0.95], gap="large")

    with col_brand:
        _render_brand_showcase(lang)

    with col_auth:
        st.markdown(
            f"""
            <div class="auth-panel-header">
                <div class="auth-panel-title">{t("auth_title", lang)}</div>
                <p class="auth-panel-sub">{t("auth_sub", lang)}</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if settings.enable_demo_tools and st.button(
            t("demo_cta", lang),
            use_container_width=True,
            key="launch_guest_demo_btn",
        ):
            _init_guest_demo_session()
            st.rerun()

        tab_login, tab_register, tab_reset = st.tabs(
            [t("tab_login", lang), t("tab_register", lang), t("tab_reset", lang)]
        )

        with tab_login:
            with st.form("login_form"):
                email = st.text_input(t("email_label", lang), placeholder="tu.nombre@empresa.es")
                password = st.text_input(
                    t("password_label", lang), type="password", placeholder="••••••••"
                )
                submitted = st.form_submit_button(
                    t("login_btn", lang), type="primary", use_container_width=True
                )
                if submitted:
                    try:
                        _, token = user_repo.authenticate_user(email=email, password=password)
                        st.session_state["access_token"] = token
                        st.session_state.pop("pending_verification_email", None)
                        st.rerun()
                    except RateLimitError as exc:
                        st.error(f"🛡️ {exc}")
                    except EmailNotVerifiedError as exc:
                        st.session_state["pending_verification_email"] = email.strip().lower()
                        st.warning(str(exc))
                    except AuthenticationError as exc:
                        st.error(str(exc))

            pending_email = st.session_state.get("pending_verification_email")
            if (
                isinstance(pending_email, str)
                and pending_email
                and st.button(
                    f"📧 Reenviar enlace de verificación a {pending_email}",
                    use_container_width=True,
                )
            ):
                try:
                    prof, new_vtoken = user_repo.create_resend_verification_token(pending_email)
                    _dispatch_verification_email(str(prof.email), prof.full_name, new_vtoken)
                except (AuthenticationError, SecurityError) as exc:
                    st.error(str(exc))

        with tab_register, st.form("register_form"):
            full_name = st.text_input(t("full_name_label", lang), placeholder="Ana García López")
            reg_email = st.text_input(t("email_label", lang), placeholder="ana@empresa.es")
            reg_nif = st.text_input(
                t("nif_label", lang),
                placeholder="12345678Z / X1234567L",
                help="Se usará para verificar que solo subes tus propias nóminas.",
            )
            reg_password = st.text_input(
                f"{t('password_label', lang)} (min. 8)", type="password", placeholder="••••••••"
            )
            c1, c2 = st.columns(2)
            with c1:
                annual_payments = st.selectbox(t("payments_label", lang), options=[12, 14], index=0)
            with c2:
                region = st.selectbox(t("region_label", lang), options=AUTONOMOUS_REGIONS, index=0)
            c3, c4 = st.columns([1.6, 1])
            with c3:
                reg_beckham = st.checkbox(t("beckham_label", lang), value=False)
            with c4:
                reg_dependents = st.number_input(
                    t("dependents_label", lang), min_value=0, max_value=10, value=0, step=1
                )

            reg_submit = st.form_submit_button(
                t("register_btn", lang), type="primary", use_container_width=True
            )
            if reg_submit:
                try:
                    payments_literal = cast(Literal[12, 14], int(annual_payments))
                    payload = UserRegisterSchema(
                        email=reg_email,
                        password=reg_password,
                        full_name=full_name,
                        nif=reg_nif,
                        annual_payments=payments_literal,
                        autonomous_region=region,
                        is_beckham_regime=reg_beckham,
                        dependents_count=int(reg_dependents),
                    )
                    result = user_repo.register_user(payload)
                    if result.requires_verification and result.verification_token is not None:
                        st.session_state["pending_verification_email"] = str(result.profile.email)
                        _dispatch_verification_email(
                            str(result.profile.email),
                            result.profile.full_name,
                            result.verification_token,
                        )
                    elif result.access_token is not None:
                        st.session_state["access_token"] = result.access_token
                        st.success("Cuenta creada correctamente. Accediendo a tu espacio...")
                        st.rerun()
                except (NIFValidationError, DuplicateRecordError, SecurityError) as exc:
                    st.error(str(exc))
                except ValidationError as exc:
                    first_err = exc.errors()[0]["msg"]
                    st.error(f"Datos inválidos: {first_err}")

        with tab_reset, st.form("request_reset_form"):
            reset_email = st.text_input(t("email_label", lang), placeholder="tu.nombre@empresa.es")
            if st.form_submit_button(
                t("reset_btn", lang), type="primary", use_container_width=True
            ):
                req = user_repo.create_password_reset_request(reset_email)
                # Always show anti-enumeration confirmation
                st.success(
                    "Si existe una cuenta asociada a ese correo, recibirás un enlace "
                    "de un solo uso válido durante 30 minutos."
                )
                if req is not None:
                    prof, rtoken = req
                    try:
                        dispatch = EmailService(settings=get_settings()).send_password_reset_email(
                            recipient_email=str(prof.email),
                            recipient_name=prof.full_name,
                            reset_token=rtoken,
                        )
                        if not dispatch.sent:
                            st.info(dispatch.detail)
                            st.markdown(
                                f"[🔑 Restablecer clave (modo local)]({dispatch.verification_url})"
                            )
                    except EmailDeliveryError as exc:
                        st.error(str(exc))

        st.markdown(
            f"""
            <div class="auth-highlights-grid">
                <div class="auth-highlight-card">
                    <div class="auth-highlight-title">{t("hl1_title", lang)}</div>
                    <div class="auth-highlight-desc">{t("hl1_desc", lang)}</div>
                </div>
                <div class="auth-highlight-card">
                    <div class="auth-highlight-title">{t("hl2_title", lang)}</div>
                    <div class="auth-highlight-desc">{t("hl2_desc", lang)}</div>
                </div>
                <div class="auth-highlight-card">
                    <div class="auth-highlight-title">{t("hl3_title", lang)}</div>
                    <div class="auth-highlight-desc">{t("hl3_desc", lang)}</div>
                </div>
                <div class="auth-highlight-card">
                    <div class="auth-highlight-title">{t("hl4_title", lang)}</div>
                    <div class="auth-highlight-desc">{t("hl4_desc", lang)}</div>
                </div>
            </div>
            <div class="auth-trust-footer">{t("trust_footer", lang)}</div>
            """,
            unsafe_allow_html=True,
        )


def _render_traffic_light(summary: FiscalSummary) -> None:
    style_map = {
        RetentionStatus.GREEN: ("traffic-green", "🟢"),
        RetentionStatus.AMBER: ("traffic-amber", "🟡"),
        RetentionStatus.RED: ("traffic-red", "🔴"),
    }
    css_class, icon = style_map[summary.retention_status]
    delta_prefix = (
        "A devolver" if summary.projected_renta_delta >= Decimal("0.00") else "A ingresar"
    )
    delta_abs = _format_eur(abs(summary.projected_renta_delta))

    proj_gross = _format_eur(summary.projected_annual_gross)
    proj_irpf = _format_eur(summary.projected_annual_irpf_withheld)
    est_liab = _format_eur(summary.estimated_annual_irpf_liability)
    eff_rate = f"{summary.effective_irpf_rate:.2f}%"
    rec_rate = f"{summary.projected_effective_rate_needed:.2f}%"

    st.markdown(
        f"""
        <div class="traffic-card {css_class}">
            <div style="font-size: 1.05rem; font-weight: 700; margin-bottom: 0.35rem;">
                {icon} Semáforo de Retención IRPF ({summary.year}): {summary.retention_label}
            </div>
            <div style="margin-bottom: 0.45rem;">{summary.retention_advice}</div>
            <div style="font-size: 0.88rem; opacity: 0.9;">
                <strong>Proyección anual:</strong> Bruto {proj_gross}
                &nbsp;|&nbsp; IRPF retenido proyectado {proj_irpf}
                &nbsp;|&nbsp; Cuota estimada LIRPF ({summary.autonomous_region}) {est_liab}
                &nbsp;|&nbsp; <strong>Resultado estimado: {delta_prefix} {delta_abs}</strong>
                (Tipo efectivo actual: {eff_rate} vs. recomendado: {rec_rate})
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_dashboard(
    user: UserProfileRead,
    payrolls: list[PayrollRead],
    selected_year: int,
    lang: Lang = "es",
    all_payrolls: list[PayrollRead] | None = None,
) -> None:
    head_left, head_right = st.columns([3, 1])
    regime_tag = " · Ley Beckham 24%" if user.is_beckham_regime else ""
    head_left.header(f"{t('dash_header', lang)} {selected_year}{regime_tag}")

    summary = compute_fiscal_summary(
        payrolls,
        year=selected_year,
        annual_payments=user.annual_payments,
        autonomous_region=user.autonomous_region,
        is_beckham_regime=user.is_beckham_regime,
        dependents_count=user.dependents_count,
    )

    if payrolls:
        report_pdf = generate_annual_fiscal_report_pdf(user, summary, payrolls)
        head_right.download_button(
            t("pdf_report_btn", lang),
            data=report_pdf,
            file_name=f"resumen_fiscal_{selected_year}_{mask_nif(user.nif)}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        t("kpi_gross", lang),
        _format_eur(summary.total_gross),
        f"{summary.payrolls_count} nóminas · {summary.distinct_payers} pagador(es)",
    )
    k2.metric(t("kpi_net", lang), _format_eur(summary.total_net))
    k3.metric(
        t("kpi_irpf", lang),
        _format_eur(summary.total_irpf),
        f"Tipo medio: {summary.effective_irpf_rate:.2f}%",
    )
    k4.metric(
        t("kpi_ss", lang),
        _format_eur(summary.total_ss),
        f"Rend. neto previo: {_format_eur(summary.net_work_income_pre_reductions)}",
    )

    if summary.months_covered > 0 and summary.total_gross > Decimal("0.00"):
        months_dec = Decimal(summary.months_covered)
        avg_gross = (summary.total_gross / months_dec).quantize(Decimal("0.01"))
        avg_net = (summary.total_net / months_dec).quantize(Decimal("0.01"))
        total_burden_pct = (
            (summary.total_irpf + summary.total_ss) / summary.total_gross * Decimal("100")
        ).quantize(Decimal("0.01"))
        rate_gap = (summary.effective_irpf_rate - summary.projected_effective_rate_needed).quantize(
            Decimal("0.01")
        )
        gap_sign = "+" if rate_gap >= Decimal("0.00") else ""

        a1, a2, a3, a4 = st.columns(4)
        a1.metric(t("kpi_avg_gross", lang), _format_eur(avg_gross))
        a2.metric(t("kpi_avg_net", lang), _format_eur(avg_net))
        a3.metric(t("kpi_burden", lang), f"{total_burden_pct:.2f}%")
        a4.metric(
            t("kpi_gap", lang),
            f"{summary.effective_irpf_rate:.2f}%",
            f"{gap_sign}{rate_gap:.2f} pp vs. {summary.projected_effective_rate_needed:.2f}%",
        )

    _render_traffic_light(summary)

    if summary.multi_payer_alert:
        st.warning(f"⚠️ **Alerta Multi-Pagador (Art. 96 LIRPF):** {summary.multi_payer_alert}")

    if summary.recommended_remaining_irpf_rate is not None and summary.months_covered > 0:
        filing_txt = (
            "Obligado a presentar Renta"
            if summary.renta_filing_required
            else "Por debajo del umbral obligatorio"
        )
        rec_rem = f"{summary.recommended_remaining_irpf_rate:.2f}%"
        st.info(
            f"🎯 **Ajuste Modelo 145 (meses restantes):** para cuadrar tu Renta cerca de "
            f"**0,00 €**, el tipo IRPF recomendado para los meses que quedan del año es "
            f"**{rec_rem}** · Situación estimada: **{filing_txt}**."
        )

    if not payrolls:
        st.info(
            "Todavía no tienes nóminas cargadas para este año. Dirígete a "
            "**📄 Subir Nómina (PDF)** para procesar tu primera nómina o generar "
            "una nómina de muestra con tu NIF."
        )
        return

    df = pd.DataFrame(
        [
            {
                "MesNum": p.month,
                "Periodo": f"{MONTH_LABELS[p.month]}{' (Extra)' if p.is_extra_pay else ''}",
                "Empresa": p.company_name,
                "Bruto": float(p.gross_salary),
                "Neto": float(p.net_salary),
                "IRPF": float(p.irpf_amount),
                "SS": float(p.ss_contribution),
                "Tipo IRPF (%)": float(p.irpf_rate),
            }
            for p in payrolls
        ]
    )

    chart_left, chart_right = st.columns([1.65, 1])

    with chart_left:
        st.subheader("Desglose Mensual: Neto, IRPF y Seguridad Social")
        fig_bar = go.Figure()
        fig_bar.add_trace(
            go.Bar(name="Neto a Percibir", x=df["Periodo"], y=df["Neto"], marker_color="#10b981")
        )
        fig_bar.add_trace(
            go.Bar(name="Retención IRPF", x=df["Periodo"], y=df["IRPF"], marker_color="#ef4444")
        )
        fig_bar.add_trace(
            go.Bar(name="Seguridad Social", x=df["Periodo"], y=df["SS"], marker_color="#3b82f6")
        )
        fig_bar.add_trace(
            go.Scatter(
                name="Total Bruto",
                x=df["Periodo"],
                y=df["Bruto"],
                mode="lines+markers",
                line={"color": "#f59e0b", "width": 2.5},
            )
        )
        fig_bar.update_layout(
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={"color": "#E2E8F0"},
            barmode="stack",
            xaxis={"title": "Periodo", "gridcolor": "rgba(148,163,184,0.12)"},
            yaxis={"title": "Importe (€)", "gridcolor": "rgba(148,163,184,0.12)"},
            legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
            margin={"l": 20, "r": 20, "t": 35, "b": 20},
            height=400,
        )
        st.plotly_chart(fig_bar, use_container_width=True)

    with chart_right:
        st.subheader("Distribución Acumulada YTD")
        dist_df = pd.DataFrame(
            {
                "Concepto": ["Salario Neto", "IRPF Retenido", "Seguridad Social"],
                "Importe": [
                    float(summary.total_net),
                    float(summary.total_irpf),
                    float(summary.total_ss),
                ],
            }
        )
        fig_donut = px.pie(
            dist_df,
            names="Concepto",
            values="Importe",
            hole=0.52,
            color="Concepto",
            color_discrete_map={
                "Salario Neto": "#10b981",
                "IRPF Retenido": "#ef4444",
                "Seguridad Social": "#3b82f6",
            },
        )
        fig_donut.update_layout(
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={"color": "#E2E8F0"},
            margin={"l": 10, "r": 10, "t": 20, "b": 20},
            height=400,
            legend={"orientation": "h", "yanchor": "bottom", "y": -0.15},
        )
        st.plotly_chart(fig_donut, use_container_width=True)

    with st.expander(
        "🧮 Simulador interactivo «Qué pasa si…» (Subida salarial, Bonus o Ajuste IRPF)"
    ):
        s1, s2, s3 = st.columns(3)
        raise_pct = s1.slider("Subida / ajuste salarial (%)", -10.0, 40.0, 0.0, 1.0)
        bonus_eur = s2.number_input(
            "Bonus / variable anual (€)", min_value=0.0, max_value=50000.0, value=0.0, step=500.0
        )
        default_irpf = float(summary.effective_irpf_rate)
        sim_irpf = s3.slider("Tipo IRPF aplicado (%)", 0.0, 47.0, min(47.0, default_irpf), 0.5)

        sim = simulate_what_if_scenario(
            summary,
            salary_change_pct=Decimal(f"{raise_pct:.2f}"),
            extra_bonus_eur=Decimal(f"{bonus_eur:.2f}"),
            custom_irpf_rate_pct=Decimal(f"{sim_irpf:.2f}"),
        )
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("Bruto Simulado", _format_eur(sim.simulated_annual_gross))
        r2.metric("Neto Anual Simulado", _format_eur(sim.simulated_annual_net))
        r3.metric("Cuota LIRPF Estimada", _format_eur(sim.simulated_irpf_liability))
        sim_prefix = "A devolver" if sim.simulated_renta_delta >= Decimal("0.00") else "A ingresar"
        r4.metric(
            "Resultado Renta Simulado",
            f"{sim_prefix} {_format_eur(abs(sim.simulated_renta_delta))}",
            sim.retention_label,
        )

    if all_payrolls:
        yearly_totals: dict[int, dict[str, Decimal]] = {}
        for rec in all_payrolls:
            bucket = yearly_totals.setdefault(
                rec.year,
                {
                    "gross": Decimal("0.00"),
                    "net": Decimal("0.00"),
                    "irpf": Decimal("0.00"),
                    "ss": Decimal("0.00"),
                },
            )
            bucket["gross"] += rec.gross_salary
            bucket["net"] += rec.net_salary
            bucket["irpf"] += rec.irpf_amount
            bucket["ss"] += rec.ss_contribution

        if len(yearly_totals) >= 2:
            st.divider()
            st.subheader("📈 Comparativa Interanual (Evolución Bruto · Neto · IRPF)")
            sorted_years = sorted(yearly_totals.keys())
            yoy_df = pd.DataFrame(
                [
                    {
                        "Ejercicio": str(yr),
                        "Bruto (€)": float(yearly_totals[yr]["gross"]),
                        "Neto (€)": float(yearly_totals[yr]["net"]),
                        "IRPF (€)": float(yearly_totals[yr]["irpf"]),
                    }
                    for yr in sorted_years
                ]
            )
            fig_yoy = go.Figure()
            fig_yoy.add_trace(
                go.Bar(
                    name="Bruto Anual",
                    x=yoy_df["Ejercicio"],
                    y=yoy_df["Bruto (€)"],
                    marker_color="#f59e0b",
                )
            )
            fig_yoy.add_trace(
                go.Bar(
                    name="Neto Anual",
                    x=yoy_df["Ejercicio"],
                    y=yoy_df["Neto (€)"],
                    marker_color="#10b981",
                )
            )
            fig_yoy.add_trace(
                go.Bar(
                    name="IRPF Retenido",
                    x=yoy_df["Ejercicio"],
                    y=yoy_df["IRPF (€)"],
                    marker_color="#ef4444",
                )
            )
            fig_yoy.update_layout(
                template="plotly_dark",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font={"color": "#E2E8F0"},
                barmode="group",
                xaxis={"title": "Ejercicio fiscal", "gridcolor": "rgba(148,163,184,0.12)"},
                yaxis={"title": "Importe acumulado (€)", "gridcolor": "rgba(148,163,184,0.12)"},
                legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
                margin={"l": 20, "r": 20, "t": 35, "b": 20},
                height=360,
            )
            st.plotly_chart(fig_yoy, use_container_width=True)


def _render_manual_payroll_form(user: UserProfileRead, payroll_repo: PayrollRepository) -> None:
    """Allow manual payroll registration (ideal for scanned PDFs or quick bonus entries)."""
    st.caption(
        f"Registra manualmente una nómina escaneada o paga extraordinaria vinculada a tu "
        f"NIF/NIE **{mask_nif(user.nif)}**."
    )
    with st.form("manual_payroll_form"):
        c1, c2, c3 = st.columns([2, 1, 1])
        m_company = c1.text_input("Empresa / Razón Social", placeholder="Empresa S.L.")
        m_month = c2.number_input("Mes", min_value=1, max_value=12, value=datetime.now().month)
        m_year = c3.number_input("Año", min_value=2000, max_value=2100, value=datetime.now().year)
        m_extra = st.checkbox("Es Paga Extraordinaria", value=False)

        n1, n2, n3, n4, n5 = st.columns(5)
        m_gross = n1.number_input(
            "Bruto (€)", min_value=0.0, value=2500.0, step=50.0, format="%.2f"
        )
        m_ss = n2.number_input(
            "Seg. Social (€)", min_value=0.0, value=160.0, step=5.0, format="%.2f"
        )
        m_irpf_rate = n3.number_input(
            "IRPF (%)", min_value=0.0, max_value=60.0, value=16.0, step=0.5, format="%.2f"
        )
        m_irpf_amt = n4.number_input(
            "IRPF (€)", min_value=0.0, value=400.0, step=10.0, format="%.2f"
        )
        m_net = n5.number_input("Neto (€)", min_value=0.0, value=1940.0, step=50.0, format="%.2f")

        if st.form_submit_button(
            "💾 Guardar Nómina Manual en mi Espacio Seguro",
            type="primary",
            use_container_width=True,
        ):
            try:
                payload = PayrollCreate(
                    company_name=m_company,
                    employee_nif=user.nif,
                    year=int(m_year),
                    month=int(m_month),
                    is_extra_pay=m_extra,
                    gross_salary=Decimal(f"{m_gross:.2f}"),
                    ss_contribution=Decimal(f"{m_ss:.2f}"),
                    irpf_rate=Decimal(f"{m_irpf_rate:.2f}"),
                    irpf_amount=Decimal(f"{m_irpf_amt:.2f}"),
                    net_salary=Decimal(f"{m_net:.2f}"),
                    source_filename="registro_manual",
                )
                payroll_repo.create_for_user(
                    user_id=user.user_id,
                    authenticated_user_nif=user.nif,
                    payload=payload,
                )
                st.success("Nómina registrada manualmente con éxito en tu cuenta aislada.")
            except (DuplicateRecordError, NIFMismatchError, SecurityError, ValidationError) as exc:
                st.error(str(exc))


def _render_upload_view(user: UserProfileRead, payroll_repo: PayrollRepository) -> None:
    settings = get_settings()
    st.header("📄 Procesamiento Seguro de Nóminas (PDF y Manual)")
    st.caption(
        f"Validación cruzada antierror activa para el NIF/NIE **{mask_nif(user.nif)}**. "
        "Cualquier documento cuyo titular no coincida será bloqueado automáticamente."
    )

    tab_pdf, tab_manual = st.tabs(["📤 Subir Nóminas (PDF)", "✍️ Registro Manual"])

    with tab_manual:
        _render_manual_payroll_form(user, payroll_repo)

    with tab_pdf:
        if settings.enable_demo_tools or user.role == "admin":
            with st.expander("🧪 Generar PDFs de demostración (individual o lote multi-mes)"):
                st.write(
                    "Descarga PDFs sintéticos en formato Sage español con tu propio NIF "
                    "(caso válido), con NIF ajeno (bloqueo antierror) o un lote ZIP de 4 meses "
                    "con 2 pagadores."
                )
                d1, d2, d3 = st.columns(3)
                valid_pdf = _build_demo_payroll_pdf(
                    company="Tech Iberia Cloud S.L.",
                    employee_name=user.full_name,
                    employee_nif=user.nif,
                    month_name="marzo",
                    year=datetime.now().year,
                    gross="3.200,00",
                    ss="206,40",
                    irpf_rate="18,00",
                    irpf_amount="576,00",
                    net="2.417,60",
                )
                foreign_nif = "00000000T" if user.nif != "00000000T" else "00000001R"
                invalid_pdf = _build_demo_payroll_pdf(
                    company="Empresa Ajena S.A.",
                    employee_name="Otro Trabajador",
                    employee_nif=foreign_nif,
                    month_name="marzo",
                    year=datetime.now().year,
                    gross="2.800,00",
                    ss="180,60",
                    irpf_rate="16,00",
                    irpf_amount="448,00",
                    net="2.171,40",
                )
                batch_zip = _build_demo_batch_zip(user)
                d1.download_button(
                    "⬇️ PDF válido (tu NIF)",
                    data=valid_pdf,
                    file_name="nomina_demo_valida.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
                d2.download_button(
                    "⬇️ PDF ajeno (test bloqueo)",
                    data=invalid_pdf,
                    file_name="nomina_demo_nif_ajeno.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
                d3.download_button(
                    "📦 ZIP 4 meses (2 pagadores)",
                    data=batch_zip,
                    file_name="lote_4_nominas_demo.zip",
                    mime="application/zip",
                    use_container_width=True,
                )

        uploaded_files = st.file_uploader(
            "Selecciona una o varias nóminas en PDF (Sage, A3Nom, Meta4, Workday o estándar ES)",
            type=["pdf"],
            accept_multiple_files=True,
        )
        if not uploaded_files:
            return
        _process_uploaded_pdfs(user, payroll_repo, uploaded_files)


def _process_uploaded_pdfs(
    user: UserProfileRead,
    payroll_repo: PayrollRepository,
    uploaded_files: list[Any],
) -> None:
    settings = get_settings()

    if len(uploaded_files) > 1:
        st.subheader(f"📦 Procesamiento por Lotes ({len(uploaded_files)} archivos)")
        valid_payloads: list[PayrollCreate] = []
        summary_rows: list[dict[str, str]] = []

        for file_obj in uploaded_files:
            raw_bytes = file_obj.getvalue()
            if len(raw_bytes) > settings.max_upload_size_bytes:
                summary_rows.append(
                    {
                        "Archivo": file_obj.name,
                        "Estado": "❌ Supera tamaño máximo",
                        "Periodo": "-",
                        "Empresa": "-",
                        "Neto": "-",
                    }
                )
                continue
            try:
                parsed_item = parse_payroll_pdf(raw_bytes, filename=file_obj.name)
                verified_item_nif = verify_document_nif_ownership(
                    authenticated_user_nif=user.nif,
                    extracted_document_nif=parsed_item.employee_nif,
                )
                valid_payloads.append(
                    PayrollCreate(
                        company_name=parsed_item.company_name,
                        employee_nif=verified_item_nif,
                        year=parsed_item.year,
                        month=parsed_item.month,
                        is_extra_pay=parsed_item.is_extra_pay,
                        gross_salary=parsed_item.gross_salary,
                        ss_contribution=parsed_item.ss_contribution,
                        irpf_rate=parsed_item.irpf_rate,
                        irpf_amount=parsed_item.irpf_amount,
                        net_salary=parsed_item.net_salary,
                        source_filename=parsed_item.source_filename,
                        document_sha256=parsed_item.document_sha256,
                    )
                )
                summary_rows.append(
                    {
                        "Archivo": file_obj.name,
                        "Estado": f"✅ Válida ({parsed_item.detected_format})",
                        "Periodo": f"{parsed_item.month:02d}/{parsed_item.year}",
                        "Empresa": parsed_item.company_name,
                        "Neto": _format_eur(parsed_item.net_salary),
                    }
                )
            except NIFMismatchError:
                summary_rows.append(
                    {
                        "Archivo": file_obj.name,
                        "Estado": "🚨 Bloqueada (NIF ajeno)",
                        "Periodo": "-",
                        "Empresa": "-",
                        "Neto": "-",
                    }
                )
            except PayrollParseError as exc:
                summary_rows.append(
                    {
                        "Archivo": file_obj.name,
                        "Estado": f"❌ Error: {exc}",
                        "Periodo": "-",
                        "Empresa": "-",
                        "Neto": "-",
                    }
                )

        st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)

        if valid_payloads and st.button(
            f"💾 Guardar las {len(valid_payloads)} nóminas válidas en mi espacio seguro",
            type="primary",
            use_container_width=True,
        ):
            saved_count = 0
            duplicate_count = 0
            for item_payload in valid_payloads:
                try:
                    payroll_repo.create_for_user(
                        user_id=user.user_id,
                        authenticated_user_nif=user.nif,
                        payload=item_payload,
                    )
                    saved_count += 1
                except DuplicateRecordError:
                    duplicate_count += 1
            st.success(
                f"Lote procesado: **{saved_count}** nóminas guardadas"
                + (f" ({duplicate_count} duplicadas omitidas)." if duplicate_count else ".")
            )
        return

    uploaded = uploaded_files[0]

    raw_bytes = uploaded.getvalue()
    if len(raw_bytes) > settings.max_upload_size_bytes:
        st.error(
            f"El archivo supera el límite máximo permitido de {settings.max_upload_size_mb} MB."
        )
        return

    try:
        parsed: ParsedPayroll = parse_payroll_pdf(raw_bytes, filename=uploaded.name)
    except PayrollParseError as exc:
        st.error(f"No se pudo procesar el PDF: {exc}")
        return

    # Mandatory Anti-Error Cross-Validation BEFORE allowing persistence
    try:
        verified_nif = verify_document_nif_ownership(
            authenticated_user_nif=user.nif,
            extracted_document_nif=parsed.employee_nif,
        )
    except NIFMismatchError as exc:
        st.error(f"🚨 BLOQUEO DE SEGURIDAD: {exc}")
        st.warning(
            "El archivo no ha sido almacenado en la base de datos. Verifica que estés subiendo "
            "una nómina correspondiente a tu NIF/NIE registrado en tu perfil."
        )
        return

    st.success(
        f"✅ Identidad verificada ({mask_nif(verified_nif)}) · "
        f"Formato detectado: **{parsed.detected_format}**"
    )
    for warning in parsed.warnings:
        st.warning(warning)

    st.subheader("Revisar y Confirmar Datos Extraídos")
    with st.form("confirm_payroll_form"):
        c1, c2, c3 = st.columns([2, 1, 1])
        company_name = c1.text_input("Empresa / Razón Social", value=parsed.company_name)
        month = c2.number_input("Mes", min_value=1, max_value=12, value=parsed.month)
        year = c3.number_input("Año", min_value=2000, max_value=2100, value=parsed.year)

        is_extra = st.checkbox("Es Paga Extraordinaria", value=parsed.is_extra_pay)

        m1, m2, m3, m4, m5 = st.columns(5)
        gross = m1.number_input(
            "Bruto (€)", min_value=0.0, value=float(parsed.gross_salary), step=10.0, format="%.2f"
        )
        ss = m2.number_input(
            "Seg. Social (€)",
            min_value=0.0,
            value=float(parsed.ss_contribution),
            step=5.0,
            format="%.2f",
        )
        irpf_rate = m3.number_input(
            "IRPF (%)",
            min_value=0.0,
            max_value=60.0,
            value=float(parsed.irpf_rate),
            step=0.5,
            format="%.2f",
        )
        irpf_amount = m4.number_input(
            "IRPF (€)", min_value=0.0, value=float(parsed.irpf_amount), step=5.0, format="%.2f"
        )
        net = m5.number_input(
            "Neto (€)", min_value=0.0, value=float(parsed.net_salary), step=10.0, format="%.2f"
        )

        save_btn = st.form_submit_button(
            "💾 Guardar Nómina en mi Espacio Seguro", type="primary", use_container_width=True
        )
        if save_btn:
            try:
                payload = PayrollCreate(
                    company_name=company_name,
                    employee_nif=verified_nif,
                    year=int(year),
                    month=int(month),
                    is_extra_pay=is_extra,
                    gross_salary=Decimal(f"{gross:.2f}"),
                    ss_contribution=Decimal(f"{ss:.2f}"),
                    irpf_rate=Decimal(f"{irpf_rate:.2f}"),
                    irpf_amount=Decimal(f"{irpf_amount:.2f}"),
                    net_salary=Decimal(f"{net:.2f}"),
                    source_filename=parsed.source_filename,
                    document_sha256=parsed.document_sha256,
                )
                payroll_repo.create_for_user(
                    user_id=user.user_id,
                    authenticated_user_nif=user.nif,
                    payload=payload,
                )
                st.success("Nómina registrada con éxito en tu cuenta aislada.")
            except (DuplicateRecordError, NIFMismatchError, SecurityError) as exc:
                st.error(str(exc))


def _render_history_and_profile(
    user: UserProfileRead,
    user_repo: UserRepository,
    payroll_repo: PayrollRepository,
    all_payrolls: list[PayrollRead],
) -> None:
    st.header("🗂️ Historial de Nóminas y Perfil Fiscal")
    is_guest = bool(st.session_state.get("guest_demo"))
    guest_msg = (
        "🧪 Modo demo: esta acción está desactivada (no se escribe nada en la base de datos)."
    )

    tab_hist, tab_prof = st.tabs(["📑 Mis Nóminas", "👤 Perfil y Seguridad"])

    with tab_hist:
        if not all_payrolls:
            st.info("No hay nóminas registradas todavía.")
        else:
            table_df = pd.DataFrame(
                [
                    {
                        "ID": str(p.id),
                        "Año": p.year,
                        "Mes": f"{p.month:02d} ({MONTH_LABELS[p.month]})",
                        "Extra": "Sí" if p.is_extra_pay else "No",
                        "Empresa": p.company_name,
                        "Bruto (€)": float(p.gross_salary),
                        "SS (€)": float(p.ss_contribution),
                        "IRPF (%)": float(p.irpf_rate),
                        "IRPF (€)": float(p.irpf_amount),
                        "Neto (€)": float(p.net_salary),
                    }
                    for p in all_payrolls
                ]
            )
            st.dataframe(
                table_df.drop(columns=["ID"]),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Año": st.column_config.NumberColumn("Año", format="%d"),
                    "Bruto (€)": st.column_config.NumberColumn("Bruto (€)", format="%.2f €"),
                    "SS (€)": st.column_config.NumberColumn("SS (€)", format="%.2f €"),
                    "IRPF (%)": st.column_config.NumberColumn("IRPF (%)", format="%.2f %%"),
                    "IRPF (€)": st.column_config.NumberColumn("IRPF (€)", format="%.2f €"),
                    "Neto (€)": st.column_config.NumberColumn("Neto (€)", format="%.2f €"),
                },
            )

            csv_buffer = io.StringIO()
            table_df.drop(columns=["ID"]).to_csv(csv_buffer, index=False)
            st.download_button(
                "⬇️ Exportar historial a CSV",
                data=csv_buffer.getvalue().encode("utf-8"),
                file_name=f"fiscal_payroll_tracker_{user.nif}.csv",
                mime="text/csv",
            )

            st.divider()
            options_by_label: dict[str, PayrollRead] = {
                f"{p.year}-{p.month:02d}{' (Extra)' if p.is_extra_pay else ''} · "
                f"{p.company_name} ({_format_eur(p.net_salary)})": p
                for p in all_payrolls
            }

            with st.expander("✏️ Editar una nómina registrada"):
                edit_label = st.selectbox(
                    "Selecciona nómina a editar",
                    list(options_by_label.keys()),
                    key="edit_payroll_select",
                )
                target_rec = options_by_label[edit_label]
                with st.form("edit_payroll_form"):
                    ec1, ec2, ec3 = st.columns([2, 1, 1])
                    e_company = ec1.text_input("Empresa", value=target_rec.company_name)
                    e_month = ec2.number_input(
                        "Mes", min_value=1, max_value=12, value=target_rec.month
                    )
                    e_year = ec3.number_input(
                        "Año", min_value=2000, max_value=2100, value=target_rec.year
                    )
                    e_extra = st.checkbox("Es Paga Extraordinaria", value=target_rec.is_extra_pay)

                    em1, em2, em3, em4, em5 = st.columns(5)
                    e_gross = em1.number_input(
                        "Bruto (€)",
                        min_value=0.0,
                        value=float(target_rec.gross_salary),
                        step=10.0,
                        format="%.2f",
                    )
                    e_ss = em2.number_input(
                        "Seg. Social (€)",
                        min_value=0.0,
                        value=float(target_rec.ss_contribution),
                        step=5.0,
                        format="%.2f",
                    )
                    e_irpf_rate = em3.number_input(
                        "IRPF (%)",
                        min_value=0.0,
                        max_value=60.0,
                        value=float(target_rec.irpf_rate),
                        step=0.5,
                        format="%.2f",
                    )
                    e_irpf_amt = em4.number_input(
                        "IRPF (€)",
                        min_value=0.0,
                        value=float(target_rec.irpf_amount),
                        step=5.0,
                        format="%.2f",
                    )
                    e_net = em5.number_input(
                        "Neto (€)",
                        min_value=0.0,
                        value=float(target_rec.net_salary),
                        step=10.0,
                        format="%.2f",
                    )
                    if st.form_submit_button(
                        "💾 Guardar cambios de la nómina", type="primary", use_container_width=True
                    ):
                        if is_guest:
                            st.info(guest_msg)
                        else:
                            try:
                                upd_payload = PayrollUpdate(
                                    company_name=e_company,
                                    year=int(e_year),
                                    month=int(e_month),
                                    is_extra_pay=e_extra,
                                    gross_salary=Decimal(f"{e_gross:.2f}"),
                                    ss_contribution=Decimal(f"{e_ss:.2f}"),
                                    irpf_rate=Decimal(f"{e_irpf_rate:.2f}"),
                                    irpf_amount=Decimal(f"{e_irpf_amt:.2f}"),
                                    net_salary=Decimal(f"{e_net:.2f}"),
                                )
                                payroll_repo.update_for_user(
                                    user_id=user.user_id,
                                    payroll_id=target_rec.id,
                                    payload=upd_payload,
                                )
                                st.success("Nómina actualizada correctamente.")
                                st.rerun()
                            except (
                                DuplicateRecordError,
                                TenantAccessError,
                                ValidationError,
                            ) as exc:
                                st.error(str(exc))

            st.subheader("Eliminar una nómina")
            selected_label = st.selectbox(
                "Selecciona nómina a eliminar",
                list(options_by_label.keys()),
                key="delete_payroll_select",
            )
            if st.button("🗑️ Eliminar nómina seleccionada", type="secondary"):
                if is_guest:
                    st.info(guest_msg)
                else:
                    target_id: UUID = options_by_label[selected_label].id
                    try:
                        payroll_repo.delete_for_user(user_id=user.user_id, payroll_id=target_id)
                        st.success("Nómina eliminada correctamente.")
                        st.rerun()
                    except TenantAccessError as exc:
                        st.error(str(exc))

    with tab_prof:
        st.text_input("Tenant User ID (Inmutable)", value=str(user.user_id), disabled=True)
        with st.form("profile_update_form"):
            new_name = st.text_input("Nombre completo", value=user.full_name)
            new_nif = st.text_input("NIF / NIE", value=user.nif)
            c1, c2 = st.columns(2)
            new_payments = c1.selectbox(
                "Pagas anuales",
                options=[12, 14],
                index=0 if user.annual_payments == 12 else 1,
            )
            region_idx = (
                AUTONOMOUS_REGIONS.index(user.autonomous_region)
                if user.autonomous_region in AUTONOMOUS_REGIONS
                else 0
            )
            new_region = c2.selectbox(
                "Comunidad Autónoma", options=AUTONOMOUS_REGIONS, index=region_idx
            )
            c3, c4 = st.columns([1.6, 1])
            new_beckham = c3.checkbox(
                "Régimen Ley Beckham (Art. 93 LIRPF · 24% fijo hasta 600.000 €)",
                value=user.is_beckham_regime,
            )
            new_dependents = c4.number_input(
                "Descendientes a cargo (mínimo familiar)",
                min_value=0,
                max_value=10,
                value=user.dependents_count,
                step=1,
            )
            if st.form_submit_button("Guardar cambios del perfil", type="primary"):
                if st.session_state.get("guest_demo"):
                    st.session_state["guest_profile"] = user.model_copy(
                        update={
                            "full_name": new_name.strip() or user.full_name,
                            "annual_payments": int(new_payments),
                            "autonomous_region": new_region,
                            "is_beckham_regime": new_beckham,
                            "dependents_count": int(new_dependents),
                        }
                    )
                    st.success("Perfil de demostración actualizado en memoria.")
                    st.rerun()
                else:
                    try:
                        user_repo.update_profile(
                            user.user_id,
                            full_name=new_name,
                            nif=new_nif,
                            annual_payments=int(new_payments),
                            autonomous_region=new_region,
                            is_beckham_regime=new_beckham,
                            dependents_count=int(new_dependents),
                        )
                        st.success("Perfil actualizado correctamente.")
                        st.rerun()
                    except (NIFValidationError, DuplicateRecordError, SecurityError) as exc:
                        st.error(str(exc))

        st.divider()
        st.subheader("📦 Portabilidad de Datos (Art. 20 RGPD)")
        st.caption(
            "Descarga una copia estructurada en formato JSON con tu perfil y todo tu "
            "historial de nóminas (sin contraseñas ni secretos internos)."
        )
        export_bundle = {
            "exported_at_utc": datetime.now(UTC).isoformat(),
            "profile": user.model_dump(mode="json"),
            "payrolls": [p.model_dump(mode="json") for p in all_payrolls],
        }
        st.download_button(
            "⬇️ Descargar mis datos completos (JSON · Art. 20 RGPD)",
            data=json.dumps(export_bundle, ensure_ascii=False, indent=2).encode("utf-8"),
            file_name=f"rgpd_export_{mask_nif(user.nif)}.json",
            mime="application/json",
            use_container_width=True,
        )

        st.divider()
        st.subheader("⚠️ Derecho al Olvido (Art. 17 RGPD)")
        st.caption(
            "Puedes eliminar permanentemente tu perfil y todas tus nóminas almacenadas. "
            "Esta acción es irreversible."
        )
        with st.form("self_delete_form"):
            confirm_phrase = st.text_input(
                "Escribe ELIMINAR para confirmar el borrado definitivo de tu cuenta"
            )
            if st.form_submit_button("🗑️ Eliminar mi cuenta permanentemente", type="secondary"):
                if is_guest:
                    st.info(guest_msg)
                elif confirm_phrase.strip() != "ELIMINAR":
                    st.warning("Debes escribir exactamente ELIMINAR para confirmar.")
                else:
                    try:
                        user_repo.delete_own_account(user.user_id)
                        st.session_state.clear()
                        st.success("Cuenta y nóminas eliminadas permanentemente.")
                        st.rerun()
                    except TenantAccessError as exc:
                        st.error(str(exc))


def _render_admin_panel(user: UserProfileRead, admin_repo: AdminRepository) -> None:
    st.header("🛡️ Administración (Cumplimiento RGPD)")
    st.info(
        "**Privacidad por Diseño (Art. 5.1.c y Art. 25 RGPD):** Este panel aplica minimización "
        "estricta de datos. Como administrador puedes supervisar métricas agregadas, gestionar "
        "cuentas inactivas/prueba y auditar acciones, pero **nunca** tienes acceso a nóminas, "
        "importes salariales, retenciones IRPF ni NIFs completos."
    )

    try:
        metrics = admin_repo.get_platform_metrics(user.user_id)
        users = admin_repo.list_users_minimized(user.user_id)
        logs = admin_repo.list_audit_logs(user.user_id, limit=30)
    except AdminAccessError as exc:
        st.error(str(exc))
        return

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Cuentas Totales", str(metrics.total_users))
    m2.metric("Emails Verificados", str(metrics.verified_users))
    m3.metric("Pendientes de Verificar", str(metrics.unverified_users))
    m4.metric("Nóminas Almacenadas", str(metrics.total_payrolls_stored))

    st.subheader("Directorio Minimizado de Cuentas")
    if users:
        f1, f2 = st.columns([2, 1])
        search_q = f1.text_input(
            "🔍 Buscar por correo electrónico",
            placeholder="ejemplo@empresa.es",
            key="admin_user_search",
        )
        status_filter = f2.selectbox(
            "Estado de verificación",
            options=["Todas", "Verificadas", "Pendientes"],
            key="admin_user_status",
        )
        filtered_users = [
            u
            for u in users
            if (not search_q.strip() or search_q.strip().lower() in str(u.email).lower())
            and (
                status_filter == "Todas"
                or (status_filter == "Verificadas" and u.is_email_verified)
                or (status_filter == "Pendientes" and not u.is_email_verified)
            )
        ]
        if not filtered_users:
            st.caption("No hay cuentas que coincidan con el filtro aplicado.")
        else:
            users_df = pd.DataFrame(
                [
                    {
                        "Email": str(u.email),
                        "NIF (Enmascarado)": u.masked_nif,
                        "Rol": u.role,
                        "Verificado": "✅ Sí" if u.is_email_verified else "⏳ Pendiente",
                        "N.º Nóminas": u.payrolls_count,
                        "Alta": u.created_at.strftime("%Y-%m-%d %H:%M"),
                    }
                    for u in filtered_users
                ]
            )
            st.dataframe(users_df, use_container_width=True, hide_index=True)

        deletable = {
            f"{u.email} ({u.masked_nif}) · {u.payrolls_count} nóminas": u.user_id
            for u in users
            if u.user_id != user.user_id
        }
        if deletable:
            st.divider()
            st.subheader("Supresión de Cuenta (Art. 17 RGPD / Limpieza)")
            with st.form("admin_delete_user_form"):
                selected_user = st.selectbox(
                    "Selecciona cuenta a eliminar (borra perfil + nóminas en cascada)",
                    list(deletable.keys()),
                )
                reason = st.text_input(
                    "Motivo (se guarda en registro de auditoría sin PII)",
                    value="Limpieza cuenta de prueba / solicitud Art. 17 RGPD",
                )
                if st.form_submit_button("🗑️ Eliminar cuenta seleccionada", type="secondary"):
                    try:
                        admin_repo.delete_user_account(
                            actor_user_id=user.user_id,
                            target_user_id=deletable[selected_user],
                            reason=reason,
                        )
                        st.success("Cuenta eliminada en cascada y registrada en auditoría.")
                        st.rerun()
                    except (AdminAccessError, TenantAccessError, SecurityError) as exc:
                        st.error(str(exc))

    st.divider()
    st.subheader("Registro de Auditoría (Sin PII)")
    if not logs:
        st.caption("Todavía no hay eventos de auditoría registrados.")
    else:
        action_types = ["Todas", *sorted({entry.action for entry in logs})]
        selected_action = st.selectbox(
            "Filtrar eventos por acción",
            options=action_types,
            key="admin_audit_filter",
        )
        filtered_logs = [
            entry for entry in logs if selected_action == "Todas" or entry.action == selected_action
        ]
        logs_df = pd.DataFrame(
            [
                {
                    "Fecha (UTC)": entry.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                    "Acción": entry.action,
                    "Actor UUID": str(entry.actor_user_id or "-"),
                    "Target UUID": str(entry.target_user_id or "-"),
                    "Detalle": entry.details,
                }
                for entry in filtered_logs
            ]
        )
        st.dataframe(logs_df, use_container_width=True, hide_index=True)


def main() -> None:
    """Entry point for the Streamlit multi-tenant application."""
    st.set_page_config(
        page_title="Fiscal Payroll Tracker — Control de Nóminas, IRPF y Renta España",
        page_icon="💼",
        layout="wide",
        initial_sidebar_state="expanded",
        menu_items={
            "About": (
                "Fiscal Payroll Tracker — Plataforma SaaS multi-tenant (RGPD + PostgreSQL RLS) "
                "para nóminas españolas, cálculo IRPF por CCAA y alerta Art. 96 LIRPF."
            ),
        },
    )
    _inject_custom_css()

    db_manager = _get_db_manager()
    user_repo = UserRepository(
        db_manager,
        settings=get_settings(),
        rate_limiter=_get_rate_limiter(),
    )
    payroll_repo = PayrollRepository(db_manager)
    admin_repo = AdminRepository(db_manager)
    lang = _get_lang()

    is_guest = bool(st.session_state.get("guest_demo"))
    if is_guest:
        user: UserProfileRead | None = cast(
            UserProfileRead | None, st.session_state.get("guest_profile")
        )
    else:
        user = _get_authenticated_user(user_repo)

    if user is None:
        _render_auth_screen(user_repo, lang)
        return

    if is_guest:
        guest_payrolls = cast(list[PayrollRead], st.session_state.get("guest_payrolls", []))
        available_years = sorted({p.year for p in guest_payrolls}, reverse=True)
    else:
        available_years = payroll_repo.list_available_years(user.user_id)

    current_year = datetime.now().year
    if current_year not in available_years:
        available_years = [current_year, *available_years]

    nav_dash = t("nav_dashboard", lang)
    nav_upload = t("nav_upload", lang)
    nav_hist = t("nav_history", lang)
    nav_admin = t("nav_admin", lang)
    nav_options = [nav_dash, nav_hist] if is_guest else [nav_dash, nav_upload, nav_hist]
    if not is_guest and user.role == "admin":
        nav_options.append(nav_admin)

    with st.sidebar:
        st.title("💼 Fiscal Tracker")
        lang = _render_lang_selector("sidebar")
        if is_guest:
            pill_text = "🧪 DEMO SANDBOX · EN MEMORIA"
        else:
            role_badge = " · ADMIN" if user.role == "admin" else ""
            pill_text = f"🔒 Tenant RLS · NIF {mask_nif(user.nif)}{role_badge}"
        st.markdown(
            f'<div class="security-pill">{pill_text}</div>',
            unsafe_allow_html=True,
        )
        st.write(f"**{user.full_name}**")
        regime_short = " · Beckham 24%" if user.is_beckham_regime else ""
        st.caption(f"{user.email} · {user.annual_payments} pagas{regime_short}")

        selected_year = st.selectbox(t("fiscal_year", lang), options=available_years, index=0)
        page = st.radio(
            "Navegación",
            options=nav_options,
            label_visibility="collapsed",
        )
        st.divider()
        exit_label = t("exit_demo_btn", lang) if is_guest else t("logout_btn", lang)
        if st.button(exit_label, use_container_width=True):
            saved_lang = st.session_state.get("lang", "es")
            st.session_state.clear()
            st.session_state["lang"] = saved_lang
            st.rerun()

    if is_guest:
        st.info(t("guest_banner", lang))

    if page == nav_dash:
        if is_guest:
            all_user_payrolls = cast(list[PayrollRead], st.session_state.get("guest_payrolls", []))
        else:
            all_user_payrolls = payroll_repo.list_for_user(user.user_id)
        year_payrolls = [p for p in all_user_payrolls if p.year == selected_year]
        _render_dashboard(
            user, year_payrolls, selected_year, lang=lang, all_payrolls=all_user_payrolls
        )
    elif page == nav_upload and not is_guest:
        _render_upload_view(user, payroll_repo)
    elif page == nav_admin and not is_guest:
        _render_admin_panel(user, admin_repo)
    else:
        all_payrolls = (
            cast(list[PayrollRead], st.session_state.get("guest_payrolls", []))
            if is_guest
            else payroll_repo.list_for_user(user.user_id)
        )
        _render_history_and_profile(user, user_repo, payroll_repo, all_payrolls)


if __name__ == "__main__":
    main()
