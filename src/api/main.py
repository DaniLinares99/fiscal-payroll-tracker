"""FastAPI production API & PWA host for FiscalTracker."""

from __future__ import annotations

import contextlib
import hashlib
import json
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fpdf import FPDF
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from src.ai_advisor import (
    build_deterministic_fiscal_explanation,
    explain_fiscal_summary_with_ai,
)
from src.ai_parser import AIParseError, parse_payroll_with_gemini
from src.api.deps import (
    SESSION_COOKIE_NAME,
    AuthContext,
    get_admin_context,
    get_admin_repo,
    get_auth_context,
    get_db_manager,
    get_deductions_repo,
    get_feature_gate,
    get_holiday_repo,
    get_oncall_repo,
    get_payroll_repo,
    get_pension_repo,
    get_user_repo,
)
from src.billing import FeatureGate, verify_lemonsqueezy_signature
from src.config import get_settings
from src.database import (
    AdminRepository,
    DuplicateRecordError,
    PayrollRepository,
    TaxDeductionsRepository,
    UserRepository,
)
from src.deductions import (
    TaxDeductionsInput,
    calculate_irpf_with_deductions,
    compare_individual_vs_joint,
    get_deductions_catalog,
)
from src.engine import (
    compare_new_job_offer,
    compute_fiscal_summary,
    simulate_what_if_scenario,
)
from src.holidays import (
    LocalHolidayInput,
    LocalHolidayRepository,
    build_calendar_summary,
    export_holidays_ics,
    get_holidays_for_region,
)
from src.mailer import EmailDeliveryError, EmailService
from src.models import (
    FiscalSummary,
    PayrollCreate,
    PayrollRead,
    PayrollUpdate,
    UserProfileRead,
    UserRegisterSchema,
)
from src.ocr import extract_ocr_text_async
from src.oncall import (
    CalloutCreateSchema,
    CalloutReadSchema,
    OnCallRepository,
    RateConfigSchema,
    ShiftCreateSchema,
    ShiftReadSchema,
    compute_monthly_oncall_audit,
    parse_ics_shifts,
)
from src.parser import (
    EncryptedPDFError,
    PayrollParseError,
    evaluate_parse_confidence,
    extract_employee_nif,
    extract_raw_pdf_text,
    parse_payroll_pdf,
    parse_payroll_text,
)
from src.pensions import (
    PensionCreateSchema,
    PensionReadSchema,
    PensionRepository,
    compute_pension_tax_summary,
    parse_pensions_csv,
)
from src.report import generate_annual_fiscal_report_pdf, generate_annual_fiscal_report_xlsx
from src.security import (
    AdminAccessError,
    AuthenticationError,
    EmailNotVerifiedError,
    NIFMismatchError,
    NIFValidationError,
    RateLimitError,
    SecurityError,
    TenantAccessError,
    create_magic_link_token,
    create_mfa_challenge_token,
    create_oauth_state_token,
    decode_magic_link_token,
    decode_mfa_challenge_token,
    decode_oauth_state_token,
    mask_nif,
    sanitize_upload_filename,
    validate_ics_upload,
    validate_pdf_upload,
    verify_document_nif_ownership,
)


class TokenRequest(BaseModel):
    token: str = Field(min_length=10, max_length=2048)


class LocalHolidaysUpdateRequest(BaseModel):
    year: int = Field(ge=2020, le=2100)
    holidays: list[LocalHolidayInput] = Field(default_factory=list, max_length=2)


class EmailOnlyRequest(BaseModel):
    email: EmailStr
    website: str = Field(default="", max_length=128)  # Anti-bot honeypot field


class FiscalExplainRequest(BaseModel):
    year: int = Field(default=2026, ge=2000, le=2100)
    lang: Literal["es", "en"] = "es"


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=2048)
    new_password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TotpCodeRequest(BaseModel):
    code: str = Field(min_length=4, max_length=32)


class TotpLoginVerifyRequest(BaseModel):
    mfa_token: str
    code: str = Field(min_length=4, max_length=32)


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    nif: str | None = Field(default=None, min_length=9, max_length=16)
    annual_payments: Literal[12, 14] | None = None
    autonomous_region: str | None = Field(default=None, max_length=64)
    is_beckham_regime: bool | None = None
    dependents_count: int | None = Field(default=None, ge=0, le=10)


class SimulateRequest(BaseModel):
    year: int = Field(ge=2000, le=2100)
    salary_change_pct: Decimal = Field(
        default=Decimal("0.00"), ge=Decimal("-90"), le=Decimal("500")
    )
    extra_bonus_eur: Decimal = Field(
        default=Decimal("0.00"), ge=Decimal("0.00"), le=Decimal("5000000.00")
    )
    custom_irpf_rate_pct: Decimal | None = Field(
        default=None, ge=Decimal("0.00"), le=Decimal("55.00")
    )


class OfferCompareRequest(BaseModel):
    current_annual_gross: Decimal = Field(gt=Decimal("0"))
    offer_annual_gross: Decimal = Field(gt=Decimal("0"))


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class DemoDeductionsPreviewRequest(BaseModel):
    year: int = Field(default=2026, ge=2020, le=2100)
    region: str = Field(default="Madrid", max_length=64)
    deductions: TaxDeductionsInput = Field(default_factory=TaxDeductionsInput)


class JointCompareRequest(BaseModel):
    year: int = Field(default=2026, ge=2000, le=2100)
    spouse_annual_gross: Decimal = Field(default=Decimal("0.00"), ge=0, le=Decimal("2000000.00"))
    spouse_annual_ss: Decimal | None = Field(default=None, ge=0, le=Decimal("200000.00"))
    region: str | None = Field(default=None, max_length=64)


def _set_session_cookie(response: Response, token: str) -> None:
    cfg = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=cfg.cookie_secure and cfg.app_env == "production",
        samesite="lax",
        max_age=cfg.jwt_access_token_expire_minutes * 60,
        path="/",
    )


def _user_agent_hash(request: Request) -> str:
    ua = request.headers.get("user-agent", "")
    return hashlib.sha256(ua.encode("utf-8")).hexdigest()


def create_app() -> FastAPI:
    cfg = get_settings()
    is_prod = cfg.app_env == "production"
    app = FastAPI(
        title="FiscalTracker API",
        version="2.0.0",
        docs_url=None if is_prod else "/api/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/api/openapi.json",
    )

    cors_origins = [
        "https://fiscaltracker.es",
        "https://www.fiscaltracker.es",
        "https://app.fiscaltracker.es",
    ]
    if not is_prod:
        cors_origins.extend(
            ["http://localhost:8000", "http://127.0.0.1:8000", "http://localhost:5173"]
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Error interno del servidor."},
        )

    @app.middleware("http")
    async def add_security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Force HTTPS redirect in production if reverse proxy forwarded plain HTTP
        if (
            is_prod
            and request.url.path != "/health"
            and request.headers.get("x-forwarded-proto", "").lower() == "http"
        ):
            https_url = str(request.url.replace(scheme="https"))
            return RedirectResponse(url=https_url, status_code=status.HTTP_301_MOVED_PERMANENTLY)

        # Strict CSRF Origin/Referer validation on cookie-authenticated API mutations
        if (
            request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and request.url.path.startswith("/api/v1/")
            and not request.url.path.startswith("/api/v1/webhooks/")
            and SESSION_COOKIE_NAME in request.cookies
        ):
            raw_origin = request.headers.get("origin")
            raw_ref = request.headers.get("referer")
            src = raw_origin if raw_origin is not None else raw_ref
            if src is not None:
                allowed = {o.lower() for o in cors_origins}
                host_hdr = request.headers.get("host", "")
                if not is_prod and host_hdr:
                    allowed.add(f"{request.url.scheme}://{host_hdr}".lower())
                parts = urlsplit(src)
                src_origin = f"{parts.scheme}://{parts.netloc}".lower() if parts.netloc else ""
                if src == "null" or src_origin not in allowed:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={"detail": "Solicitud bloqueada por protección CSRF."},
                    )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Strict-Transport-Security"] = (
            "max-age=63072000; includeSubDomains; preload"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' "
            "https://apis.google.com https://accounts.google.com https://*.gstatic.com "
            "https://static.cloudflareinsights.com; "
            "style-src 'self' 'unsafe-inline' https://*.gstatic.com; "
            "img-src 'self' data: blob: https://*.googleusercontent.com https://*.gstatic.com; "
            "connect-src 'self' https://app.fiscaltracker.es https://api.fiscaltracker.es "
            "https://*.googleapis.com https://accounts.google.com https://apis.google.com "
            "https://cloudflareinsights.com; "
            "frame-src https://docs.google.com https://drive.google.com "
            "https://accounts.google.com https://content.googleapis.com; "
            "frame-ancestors 'none';"
        )
        if request.url.path.startswith("/api/v1/") and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
        return response

    @app.api_route("/health", methods=["GET", "HEAD"])
    @app.api_route("/_stcore/health", methods=["GET", "HEAD"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "fiscaltracker-api"}

    @app.api_route("/health/db", methods=["GET", "HEAD"])
    def health_db() -> dict[str, str]:
        try:
            with get_db_manager().session() as session:
                session.execute(text("SELECT 1"))
            return {"status": "ok", "db": "ok"}
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Base de datos temporalmente no disponible.",
            ) from exc

    # ==========================================================================
    # Authentication, Google OAuth 2.0, Magic Link, 2FA TOTP & Sessions
    # ==========================================================================
    @app.get("/api/v1/auth/providers")
    def auth_providers() -> dict[str, Any]:
        c = get_settings()
        return {
            "google_enabled": bool(c.google_client_id.strip() and c.google_client_secret.strip()),
            "google_client_id": c.google_client_id.strip(),
            "google_drive_enabled": bool(c.google_client_id.strip() and c.google_api_key.strip()),
            "google_api_key": c.google_api_key.strip(),
        }

    @app.get("/api/v1/auth/google/login")
    def google_login() -> RedirectResponse:
        c = get_settings()
        if not (c.google_client_id.strip() and c.google_client_secret.strip()):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Google OAuth no está configurado.",
            )
        nonce = secrets.token_urlsafe(24)
        signed_state = create_oauth_state_token(nonce, settings=c)
        redirect_uri = f"{c.app_base_url.rstrip('/')}/api/v1/auth/google/callback"
        params = urlencode(
            {
                "client_id": c.google_client_id.strip(),
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": signed_state,
                "prompt": "select_account",
            }
        )
        resp = RedirectResponse(
            url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}",
            status_code=status.HTTP_302_FOUND,
        )
        resp.set_cookie(
            key="ft_oauth_state",
            value=nonce,
            httponly=True,
            secure=c.cookie_secure and c.app_env == "production",
            samesite="lax",
            max_age=600,
            path="/",
        )
        return resp

    @app.get("/api/v1/auth/google/callback")
    def google_callback(
        request: Request,
        code: str = Query(default=""),
        state: str = Query(default=""),
        error: str = Query(default=""),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> RedirectResponse:
        c = get_settings()
        if error or not code or not state:
            return RedirectResponse(url="/?auth_error=google_cancelled", status_code=302)
        cookie_nonce = request.cookies.get("ft_oauth_state", "")
        try:
            token_nonce = decode_oauth_state_token(state, settings=c)
        except AuthenticationError:
            return RedirectResponse(url="/?auth_error=oauth_state", status_code=302)
        if not cookie_nonce or not secrets.compare_digest(cookie_nonce, token_nonce):
            return RedirectResponse(url="/?auth_error=oauth_state", status_code=302)

        redirect_uri = f"{c.app_base_url.rstrip('/')}/api/v1/auth/google/callback"
        try:
            tok_resp = httpx.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": c.google_client_id.strip(),
                    "client_secret": c.google_client_secret.strip(),
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
                timeout=15.0,
            )
            tok_resp.raise_for_status()
            access_tok = tok_resp.json().get("access_token", "")
            info_resp = httpx.get(
                "https://openidconnect.googleapis.com/v1/userinfo",
                headers={"Authorization": f"Bearer {access_tok}"},
                timeout=15.0,
            )
            info_resp.raise_for_status()
            info = info_resp.json()
        except httpx.HTTPError:
            return RedirectResponse(url="/?auth_error=google_exchange", status_code=302)

        email = str(info.get("email", "")).lower().strip()
        sub = str(info.get("sub", "")).strip()
        full_name = str(info.get("name", "")).strip()
        if not email or not sub or not info.get("email_verified", False):
            return RedirectResponse(url="/?auth_error=google_unverified", status_code=302)

        profile, _is_new = user_repo.get_or_create_google_user(
            email=email, full_name=full_name, google_sub=sub
        )
        if profile.totp_enabled:
            mfa_token = create_mfa_challenge_token(profile.user_id, str(profile.email), settings=c)
            resp = RedirectResponse(url=f"/#mfa_token={mfa_token}", status_code=302)
            resp.delete_cookie("ft_oauth_state", path="/")
            return resp

        jwt_tok, _ = user_repo.issue_session(profile, user_agent_hash=_user_agent_hash(request))
        resp = RedirectResponse(url="/", status_code=302)
        resp.delete_cookie("ft_oauth_state", path="/")
        _set_session_cookie(resp, jwt_tok)
        return resp

    @app.post("/api/v1/auth/magic-link")
    def request_magic_link(
        payload: EmailOnlyRequest,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        if payload.website.strip():
            return {"ok": True}
        email_norm = str(payload.email).lower().strip()
        scope = f"magic:{email_norm}"
        try:
            user_repo.check_rate_limit(scope)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        user_repo.record_rate_limit_failure(scope)
        profile = user_repo.get_by_email(email_norm)
        if profile is not None:
            tok = create_magic_link_token(
                profile.user_id, str(profile.email), settings=get_settings()
            )
            with contextlib.suppress(EmailDeliveryError):
                EmailService(settings=get_settings()).send_magic_link_email(
                    recipient_email=str(profile.email),
                    recipient_name=profile.full_name,
                    magic_token=tok,
                )
        return {"ok": True}

    @app.post("/api/v1/auth/magic-link/verify")
    def verify_magic_link(
        payload: TokenRequest,
        request: Request,
        response: Response,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        c = get_settings()
        client_ip = request.client.host if request.client else "unknown"
        ip_scope = f"magic_ver_ip:{client_ip}"
        try:
            user_repo.check_custom_rate_limit(ip_scope, max_attempts=10)
            user_id, email, jti = decode_magic_link_token(payload.token, settings=c)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        except AuthenticationError as exc:
            user_repo.record_custom_rate_limit(ip_scope, max_attempts=10)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if not user_repo.consume_single_use_token(f"magic:{jti}"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Este enlace mágico ya ha sido utilizado. Solicita uno nuevo.",
            )
        profile = user_repo.get_by_id(user_id)
        if profile is None or str(profile.email).lower() != email:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enlace inválido.")
        if profile.totp_enabled:
            mfa_token = create_mfa_challenge_token(profile.user_id, str(profile.email), settings=c)
            return {"mfa_required": True, "mfa_token": mfa_token}
        token, _ = user_repo.issue_session(profile, user_agent_hash=_user_agent_hash(request))
        _set_session_cookie(response, token)
        return {
            "mfa_required": False,
            "access_token": token,
            "user": profile.model_dump(mode="json"),
        }

    @app.post("/api/v1/auth/register")
    def register(
        payload: UserRegisterSchema,
        request: Request,
        response: Response,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        if payload.website.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Solicitud rechazada por verificación anti-bot.",
            )
        client_ip = request.client.host if request.client else "unknown"
        reg_scope = f"reg:{client_ip}"
        try:
            user_repo.check_rate_limit(reg_scope)
            result = user_repo.register_user(payload)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        except (NIFValidationError, DuplicateRecordError, SecurityError) as exc:
            user_repo.record_rate_limit_failure(reg_scope)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        user_repo.record_rate_limit_failure(reg_scope)

        if result.requires_verification and result.verification_token:
            with contextlib.suppress(EmailDeliveryError):
                EmailService(settings=get_settings()).send_verification_email(
                    recipient_email=str(result.profile.email),
                    recipient_name=result.profile.full_name,
                    verification_token=result.verification_token,
                )
            return {
                "requires_verification": True,
                "user": result.profile.model_dump(mode="json"),
            }

        token, _ = user_repo.issue_session(
            result.profile, user_agent_hash=_user_agent_hash(request)
        )
        _set_session_cookie(response, token)
        return {
            "requires_verification": False,
            "access_token": token,
            "user": result.profile.model_dump(mode="json"),
        }

    @app.post("/api/v1/auth/login")
    def login(
        payload: LoginRequest,
        request: Request,
        response: Response,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        client_ip = request.client.host if request.client else "unknown"
        ip_scope = f"login_ip:{client_ip}"
        try:
            user_repo.check_custom_rate_limit(ip_scope, max_attempts=20)
            profile, _ = user_repo.authenticate_user(
                email=str(payload.email), password=payload.password
            )
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        except EmailNotVerifiedError as exc:
            user_repo.record_custom_rate_limit(ip_scope, max_attempts=20)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except AuthenticationError as exc:
            user_repo.record_custom_rate_limit(ip_scope, max_attempts=20)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

        if profile.totp_enabled:
            mfa_token = create_mfa_challenge_token(
                profile.user_id, str(profile.email), settings=get_settings()
            )
            return {"mfa_required": True, "mfa_token": mfa_token}

        token, _ = user_repo.issue_session(profile, user_agent_hash=_user_agent_hash(request))
        _set_session_cookie(response, token)
        return {
            "mfa_required": False,
            "access_token": token,
            "user": profile.model_dump(mode="json"),
        }

    @app.post("/api/v1/auth/verify-email")
    def verify_email(
        payload: TokenRequest,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        try:
            user_repo.verify_email_token(payload.token)
        except SecurityError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        return {"verified": True}

    @app.post("/api/v1/auth/resend-verification")
    def resend_verification(
        payload: EmailOnlyRequest,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        if payload.website.strip():
            return {"ok": True}
        scope = f"resend:{str(payload.email).lower().strip()}"
        try:
            user_repo.check_rate_limit(scope)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        user_repo.record_rate_limit_failure(scope)
        # Anti-enumeration: always answer ok, whether or not the account exists.
        with contextlib.suppress(SecurityError, EmailDeliveryError):
            profile, token = user_repo.create_resend_verification_token(str(payload.email))
            EmailService(settings=get_settings()).send_verification_email(
                recipient_email=str(profile.email),
                recipient_name=profile.full_name,
                verification_token=token,
            )
        return {"ok": True}

    @app.post("/api/v1/auth/forgot-password")
    def forgot_password(
        payload: EmailOnlyRequest,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        if payload.website.strip():
            return {"ok": True}
        scope = f"forgot:{str(payload.email).lower().strip()}"
        try:
            user_repo.check_rate_limit(scope)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        user_repo.record_rate_limit_failure(scope)
        with contextlib.suppress(SecurityError, EmailDeliveryError):
            issued = user_repo.create_password_reset_request(str(payload.email))
            if issued is not None:
                profile, token = issued
                EmailService(settings=get_settings()).send_password_reset_email(
                    recipient_email=str(profile.email),
                    recipient_name=profile.full_name,
                    reset_token=token,
                )
        return {"ok": True}

    @app.post("/api/v1/auth/reset-password")
    def reset_password(
        payload: ResetPasswordRequest,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        try:
            profile = user_repo.reset_password_with_token(payload.token, payload.new_password)
        except SecurityError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        user_repo.revoke_all_sessions(profile.user_id)
        return {"reset": True}

    @app.post("/api/v1/auth/2fa/verify-login")
    def verify_2fa_login(
        payload: TotpLoginVerifyRequest,
        request: Request,
        response: Response,
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        try:
            user_id, _ = decode_mfa_challenge_token(payload.mfa_token, settings=get_settings())
        except AuthenticationError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

        mfa_scope = f"2fa:{user_id}"
        try:
            user_repo.check_rate_limit(mfa_scope)
            profile = user_repo.verify_totp_or_recovery(user_id, payload.code)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        except AuthenticationError as exc:
            user_repo.record_rate_limit_failure(mfa_scope)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

        user_repo.reset_rate_limit(mfa_scope)
        token, _ = user_repo.issue_session(profile, user_agent_hash=_user_agent_hash(request))
        _set_session_cookie(response, token)
        return {"access_token": token, "user": profile.model_dump(mode="json")}

    @app.post("/api/v1/auth/2fa/setup")
    def setup_2fa(
        ctx: AuthContext = Depends(get_auth_context),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, str]:
        secret, uri, qr_svg = user_repo.begin_totp_setup(ctx.user.user_id)
        return {"secret": secret, "otpauth_uri": uri, "qr_svg": qr_svg}

    @app.post("/api/v1/auth/2fa/confirm")
    def confirm_2fa(
        payload: TotpCodeRequest,
        ctx: AuthContext = Depends(get_auth_context),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        scope = f"2fa_mut:{ctx.user.user_id}"
        try:
            user_repo.check_rate_limit(scope)
            codes = user_repo.confirm_totp_setup(ctx.user.user_id, payload.code)
            user_repo.reset_rate_limit(scope)
            EmailService().send_security_alert_email(
                recipient_email=ctx.user.email,
                recipient_name=ctx.user.full_name,
                event_title="2FA (TOTP) activado",
                event_detail="Se ha activado la autenticación en 2 pasos (TOTP) en tu cuenta.",
            )
            return {"enabled": True, "recovery_codes": codes}
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        except (AuthenticationError, SecurityError) as exc:
            user_repo.record_rate_limit_failure(scope)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @app.post("/api/v1/auth/2fa/disable")
    def disable_2fa(
        payload: TotpCodeRequest,
        ctx: AuthContext = Depends(get_auth_context),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        scope = f"2fa_mut:{ctx.user.user_id}"
        try:
            user_repo.check_rate_limit(scope)
            user_repo.disable_totp(ctx.user.user_id, payload.code)
            user_repo.reset_rate_limit(scope)
            EmailService().send_security_alert_email(
                recipient_email=ctx.user.email,
                recipient_name=ctx.user.full_name,
                event_title="2FA (TOTP) desactivado",
                event_detail="Se ha desactivado la autenticación en 2 pasos (TOTP) en tu cuenta.",
            )
            return {"enabled": False}
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        except AuthenticationError as exc:
            user_repo.record_rate_limit_failure(scope)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @app.post("/api/v1/auth/logout")
    def logout(
        response: Response,
        ctx: AuthContext = Depends(get_auth_context),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        if ctx.jti is not None:
            user_repo.revoke_session(ctx.user.user_id, ctx.jti)
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
        return {"logged_out": True}

    @app.post("/api/v1/auth/logout-all")
    def logout_all(
        response: Response,
        ctx: AuthContext = Depends(get_auth_context),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, int]:
        count = user_repo.revoke_all_sessions(ctx.user.user_id)
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
        return {"revoked_sessions": count}

    @app.get("/api/v1/auth/me")
    def get_me(ctx: AuthContext = Depends(get_auth_context)) -> dict[str, Any]:
        return {"user": ctx.user.model_dump(mode="json")}

    @app.patch("/api/v1/auth/profile")
    def update_profile(
        payload: ProfileUpdateRequest,
        ctx: AuthContext = Depends(get_auth_context),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        try:
            updated = user_repo.update_profile(
                ctx.user.user_id,
                full_name=payload.full_name,
                nif=payload.nif,
                annual_payments=payload.annual_payments,
                autonomous_region=payload.autonomous_region,
                is_beckham_regime=payload.is_beckham_regime,
                dependents_count=payload.dependents_count,
            )
            return {"user": updated.model_dump(mode="json")}
        except (NIFValidationError, DuplicateRecordError, SecurityError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @app.post("/api/v1/auth/change-password")
    def change_password(
        payload: ChangePasswordRequest,
        request: Request,
        response: Response,
        ctx: AuthContext = Depends(get_auth_context),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        try:
            user_repo.change_password(
                ctx.user.user_id, payload.current_password, payload.new_password
            )
        except AuthenticationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        token, _ = user_repo.issue_session(ctx.user, user_agent_hash=_user_agent_hash(request))
        _set_session_cookie(response, token)
        EmailService().send_security_alert_email(
            recipient_email=ctx.user.email,
            recipient_name=ctx.user.full_name,
            event_title="Contraseña actualizada",
            event_detail="Tu contraseña ha sido cambiada y tus sesiones anteriores rotadas.",
        )
        return {"changed": True}

    @app.delete("/api/v1/auth/me")
    def delete_own_account(
        response: Response,
        ctx: AuthContext = Depends(get_auth_context),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, bool]:
        user_repo.delete_own_account(ctx.user.user_id)
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
        return {"deleted": True}

    # ==========================================================================
    # Demo 2.0 Sandbox (Read-Only, In-Memory, Zero DB Writes)
    # ==========================================================================
    @app.get("/api/v1/demo")
    def demo_sandbox(year: int = Query(default=2026, ge=2020, le=2100)) -> dict[str, Any]:
        demo_uid = UUID("00000000-0000-4000-8000-00000000de00")
        now = datetime.now(UTC)
        profile = UserProfileRead(
            user_id=demo_uid,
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
        rows = [
            (
                1,
                "Iberia Cloud Systems S.L.",
                "B87654321",
                "3800.00",
                "245.10",
                "21.00",
                "798.00",
                "2756.90",
                "102.67",
                "[]",
            ),
            (
                2,
                "Iberia Cloud Systems S.L.",
                "B87654321",
                "3800.00",
                "245.10",
                "21.00",
                "798.00",
                "2756.90",
                "102.67",
                "[]",
            ),
            (
                3,
                "Iberia Cloud Systems S.L.",
                "B87654321",
                "3800.00",
                "245.10",
                "21.00",
                "798.00",
                "2756.90",
                "102.67",
                "[]",
            ),
            (
                4,
                "Iberia Cloud Systems S.L.",
                "B87654321",
                "4200.00",
                "270.90",
                "21.50",
                "903.00",
                "3026.10",
                "102.67",
                "[]",
            ),
            (
                5,
                "EuroFinTech Madrid S.A.",
                "A99887766",
                "4600.00",
                "296.70",
                "16.00",
                "736.00",
                "3567.30",
                "140.00",
                "[]",
            ),
            (
                6,
                "EuroFinTech Madrid S.A.",
                "A99887766",
                "4600.00",
                "296.70",
                "16.00",
                "736.00",
                "3567.30",
                "140.00",
                "[]",
            ),
            (
                7,
                "EuroFinTech Madrid S.A.",
                "A99887766",
                "4600.00",
                "296.70",
                "16.00",
                "736.00",
                "3567.30",
                "140.00",
                "[]",
            ),
            (
                8,
                "EuroFinTech Madrid S.A.",
                "A99887766",
                "4840.00",
                "312.18",
                "16.00",
                "774.40",
                "3753.42",
                "140.00",
                json.dumps([{"label": "ON CALL WEEKEND", "amount": "240.00"}]),
            ),
        ]
        payrolls = [
            PayrollRead(
                id=uuid4(),
                user_id=demo_uid,
                company_name=comp,
                company_cif=cif,
                employee_nif=profile.nif,
                year=year,
                month=m,
                is_extra_pay=False,
                gross_salary=Decimal(g),
                ss_contribution=Decimal(ss),
                irpf_rate=Decimal(rate),
                irpf_amount=Decimal(irpf),
                net_salary=Decimal(net),
                flexible_exempt_amount=Decimal(flex),
                variable_concepts_json=var_json,
                source_filename=f"demo_{m:02d}_{year}.pdf",
                document_sha256="0" * 64,
                created_at=now,
            )
            for m, comp, cif, g, ss, rate, irpf, net, flex, var_json in rows
        ]
        demo_pensions = [
            PensionReadSchema(
                id=uuid4(),
                user_id=demo_uid,
                fiscal_year=year,
                contribution_date=date(year, 6, 15),
                plan_type="individual",
                amount=Decimal("900.00"),
                provider_name="Indexa Capital EPSV/PP",
                notes="Aportación periódica",
            )
        ]
        demo_shifts = [
            ShiftReadSchema(
                id=uuid4(),
                user_id=demo_uid,
                starts_at=datetime(year, 8, 7, 18, 0, tzinfo=UTC),
                ends_at=datetime(year, 8, 10, 8, 0, tzinfo=UTC),
                shift_type="standby",
                source="ics_import",
                external_uid="demo-shift-1",
                notes="Guardia Fin de Semana SRE",
            )
        ]
        demo_callouts = [
            CalloutReadSchema(
                id=uuid4(),
                user_id=demo_uid,
                shift_id=demo_shifts[0].id,
                starts_at=datetime(year, 8, 9, 2, 0, tzinfo=UTC),
                ends_at=datetime(year, 8, 9, 6, 0, tzinfo=UTC),
                is_billable_overtime=True,
                resolution_notes="Caída gateway pagos",
            )
        ]
        cfg = RateConfigSchema(base_annual_salary=Decimal("55200.00"))
        oncall_audit = compute_monthly_oncall_audit(
            year=year,
            month=8,
            config=cfg,
            shifts=demo_shifts,
            callouts=demo_callouts,
            payrolls=payrolls,
            autonomous_region=profile.autonomous_region,
        )
        base_summary = compute_fiscal_summary(
            payrolls,
            year=year,
            annual_payments=profile.annual_payments,
            autonomous_region=profile.autonomous_region,
        )
        pension_summary = compute_pension_tax_summary(
            fiscal_year=year,
            contributions=demo_pensions,
            projected_annual_gross=base_summary.projected_annual_gross,
            projected_annual_ss=base_summary.projected_annual_ss,
            autonomous_region=profile.autonomous_region,
        )
        summary = compute_fiscal_summary(
            payrolls,
            year=year,
            annual_payments=profile.annual_payments,
            autonomous_region=profile.autonomous_region,
            pension_deduction=pension_summary.deductible_amount,
        )
        demo_ded_input = TaxDeductionsInput()
        demo_ded_breakdown = calculate_irpf_with_deductions(
            annual_gross=summary.projected_annual_gross,
            annual_ss=summary.projected_annual_ss,
            autonomous_region=profile.autonomous_region,
            is_beckham_regime=profile.is_beckham_regime,
            dependents_count=profile.dependents_count,
            pension_deduction=pension_summary.deductible_amount,
            remaining_pension_margin=pension_summary.remaining_individual_margin,
            deductions=demo_ded_input,
        )
        return {
            "user": profile.model_dump(mode="json"),
            "payrolls": [p.model_dump(mode="json") for p in payrolls],
            "summary": summary.model_dump(mode="json"),
            "deductions": demo_ded_input.model_dump(mode="json"),
            "deductions_breakdown": demo_ded_breakdown.model_dump(mode="json"),
            "deductions_catalog": get_deductions_catalog(profile.autonomous_region),
            "pension_summary": {
                "fiscal_year": pension_summary.fiscal_year,
                "individual_contributed": str(pension_summary.individual_contributed),
                "employer_contributed": str(pension_summary.employer_contributed),
                "deductible_amount": str(pension_summary.deductible_amount),
                "remaining_individual_margin": str(pension_summary.remaining_individual_margin),
                "estimated_tax_savings_eur": str(pension_summary.estimated_tax_savings_eur),
            },
            "yearly_history": [
                {"year": year - 1, "gross": "41200.00", "net": "30150.00", "irpf": "8410.00"},
                {
                    "year": year,
                    "gross": str(summary.total_gross),
                    "net": str(summary.total_net),
                    "irpf": str(summary.total_irpf),
                },
            ],
            "oncall_config": RateConfigSchema().model_dump(mode="json"),
            "oncall_audit": {
                "year": oncall_audit.year,
                "month": oncall_audit.month,
                "standby_days": oncall_audit.standby_days,
                "standby_hours": str(oncall_audit.standby_hours),
                "overtime_hours": str(oncall_audit.overtime_hours),
                "theoretical_standby_eur": str(oncall_audit.theoretical_standby_eur),
                "theoretical_overtime_eur": str(oncall_audit.theoretical_overtime_eur),
                "theoretical_total_eur": str(oncall_audit.theoretical_total_eur),
                "payroll_paid_eur": str(oncall_audit.payroll_paid_eur),
                "discrepancy_eur": str(oncall_audit.discrepancy_eur),
                "status": oncall_audit.status,
                "hr_claim_draft": oncall_audit.hr_claim_draft,
                "daily_breakdown": oncall_audit.daily_breakdown,
            },
        }

    @app.post("/api/v1/demo/explain")
    def demo_explain_renta(payload: FiscalExplainRequest) -> dict[str, Any]:
        demo = demo_sandbox(year=payload.year)
        summary = FiscalSummary.model_validate(demo["summary"])
        region = str(demo["user"]["autonomous_region"])
        is_beckham = bool(demo["user"]["is_beckham_regime"])
        rem_margin = Decimal(str(demo["pension_summary"]["remaining_individual_margin"]))
        explanation = build_deterministic_fiscal_explanation(
            summary=summary,
            autonomous_region=region,
            is_beckham_regime=is_beckham,
            remaining_pension_margin=rem_margin,
            lang=payload.lang,
            engine="demo_preset",
        )
        return {"explanation": explanation.model_dump(mode="json")}

    @app.post("/api/v1/fiscal/explain")
    async def explain_user_renta(
        payload: FiscalExplainRequest,
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        summary, _, _, pen_summary, _ = _build_year_summary(
            ctx, payload.year, payroll_repo, pension_repo, deductions_repo
        )
        if summary.payrolls_count == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Registra al menos una nómina en este ejercicio para explicar tu Renta.",
            )

        adv_scope = f"ai_explain:{ctx.user.user_id}"
        adv_limit = max(1, ctx.settings.ai_advisor_daily_limit)
        quota_available = True
        try:
            user_repo.check_custom_rate_limit(
                adv_scope, max_attempts=adv_limit, window_seconds=86400
            )
        except RateLimitError:
            quota_available = False

        if not quota_available:
            explanation = build_deterministic_fiscal_explanation(
                summary=summary,
                autonomous_region=ctx.user.autonomous_region,
                is_beckham_regime=ctx.user.is_beckham_regime,
                remaining_pension_margin=pen_summary.remaining_individual_margin,
                lang=payload.lang,
                engine="local_deterministic",
            )
            return {"explanation": explanation.model_dump(mode="json")}

        explanation = await explain_fiscal_summary_with_ai(
            summary=summary,
            autonomous_region=ctx.user.autonomous_region,
            is_beckham_regime=ctx.user.is_beckham_regime,
            remaining_pension_margin=pen_summary.remaining_individual_margin,
            lang=payload.lang,
            api_key=ctx.settings.resolved_gemini_api_key,
            model=ctx.settings.gemini_model,
        )
        if explanation.engine == "gemini_ai" and not explanation.cached:
            user_repo.record_custom_rate_limit(
                adv_scope, max_attempts=adv_limit, window_seconds=86400
            )
        return {"explanation": explanation.model_dump(mode="json")}

    @app.post("/api/v1/demo/compare-offer")
    def demo_compare_offer(payload: OfferCompareRequest) -> dict[str, Any]:
        return {
            "comparison": compare_new_job_offer(
                current_annual_gross=payload.current_annual_gross,
                offer_annual_gross=payload.offer_annual_gross,
                annual_payments=12,
                autonomous_region="Madrid",
                is_beckham_regime=False,
                dependents_count=0,
            )
        }

    @app.post("/api/v1/demo/simulate")
    def demo_simulate(payload: SimulateRequest) -> dict[str, Any]:
        demo_data = demo_sandbox(year=payload.year)
        summary = FiscalSummary.model_validate(demo_data["summary"])
        res = simulate_what_if_scenario(
            summary,
            salary_change_pct=payload.salary_change_pct,
            extra_bonus_eur=payload.extra_bonus_eur,
            custom_irpf_rate_pct=payload.custom_irpf_rate_pct,
        )
        return {"simulation": res.model_dump(mode="json")}

    @app.post("/api/v1/demo/deductions/preview")
    def demo_deductions_preview(payload: DemoDeductionsPreviewRequest) -> dict[str, Any]:
        demo_data = demo_sandbox(year=payload.year)
        payrolls = [PayrollRead.model_validate(p) for p in demo_data["payrolls"]]
        pension_ded = Decimal(str(demo_data["pension_summary"]["deductible_amount"]))
        pension_margin = Decimal(str(demo_data["pension_summary"]["remaining_individual_margin"]))
        summary = compute_fiscal_summary(
            payrolls,
            year=payload.year,
            annual_payments=12,
            autonomous_region=payload.region,
            is_beckham_regime=False,
            dependents_count=0,
            pension_deduction=pension_ded,
            remaining_pension_margin=pension_margin,
            tax_deductions=payload.deductions,
        )
        breakdown = calculate_irpf_with_deductions(
            annual_gross=summary.projected_annual_gross,
            annual_ss=summary.projected_annual_ss,
            autonomous_region=payload.region,
            is_beckham_regime=False,
            dependents_count=0,
            pension_deduction=pension_ded,
            remaining_pension_margin=pension_margin,
            deductions=payload.deductions,
        )
        return {
            "deductions": payload.deductions.model_dump(mode="json"),
            "breakdown": breakdown.model_dump(mode="json"),
            "catalog": get_deductions_catalog(payload.region),
            "summary": summary.model_dump(mode="json"),
        }

    @app.post("/api/v1/demo/deductions/compare-joint")
    def demo_compare_joint(payload: JointCompareRequest) -> dict[str, Any]:
        demo_data = demo_sandbox(year=payload.year)
        summary = FiscalSummary.model_validate(demo_data["summary"])
        pension_ded = Decimal(str(demo_data["pension_summary"]["deductible_amount"]))
        region = payload.region or summary.autonomous_region
        result = compare_individual_vs_joint(
            taxpayer_gross=summary.projected_annual_gross,
            taxpayer_ss=summary.projected_annual_ss,
            spouse_gross=payload.spouse_annual_gross,
            spouse_ss=payload.spouse_annual_ss,
            autonomous_region=region,
            dependents_count=summary.dependents_count,
            pension_deduction=pension_ded,
        )
        return {"comparison": result.model_dump(mode="json")}

    @app.get("/api/v1/demo/holidays")
    def demo_holidays(
        year: int = Query(default=2026, ge=2020, le=2100),
        region: str = Query(default="Madrid", max_length=64),
    ) -> dict[str, Any]:
        return {
            "calendar": build_calendar_summary(year, autonomous_region=region),
            "local_holidays": [],
        }

    @app.get("/api/v1/demo/holidays.ics")
    def demo_holidays_ics(
        year: int = Query(default=2026, ge=2020, le=2100),
        region: str = Query(default="Madrid", max_length=64),
    ) -> Response:
        items = get_holidays_for_region(year, autonomous_region=region)
        ics_bytes = export_holidays_ics(year, region, items)
        return Response(
            content=ics_bytes,
            media_type="text/calendar; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="calendario_laboral_{year}.ics"'
            },
        )

    # ==========================================================================
    # Payrolls (CRUD + Bulk PDF Upload)
    # ==========================================================================
    @app.get("/api/v1/payrolls")
    def list_payrolls(
        year: int | None = None,
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
    ) -> dict[str, Any]:
        items = payroll_repo.list_for_user(ctx.user.user_id, year=year)
        return {"items": [p.model_dump(mode="json") for p in items]}

    @app.post("/api/v1/payrolls")
    def create_payroll(
        payload: PayrollCreate,
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
    ) -> dict[str, Any]:
        try:
            created = payroll_repo.create_for_user(
                user_id=ctx.user.user_id,
                authenticated_user_nif=ctx.user.nif,
                payload=payload,
            )
            return {"item": created.model_dump(mode="json")}
        except (DuplicateRecordError, NIFMismatchError, SecurityError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @app.patch("/api/v1/payrolls/{payroll_id}")
    def update_payroll(
        payroll_id: UUID,
        payload: PayrollUpdate,
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
    ) -> dict[str, Any]:
        try:
            updated = payroll_repo.update_for_user(
                user_id=ctx.user.user_id,
                payroll_id=payroll_id,
                payload=payload,
            )
            return {"item": updated.model_dump(mode="json")}
        except (DuplicateRecordError, TenantAccessError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @app.delete("/api/v1/payrolls/{payroll_id}")
    def delete_payroll(
        payroll_id: UUID,
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
    ) -> dict[str, bool]:
        try:
            payroll_repo.delete_for_user(ctx.user.user_id, payroll_id)
            return {"deleted": True}
        except TenantAccessError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @app.post("/api/v1/payrolls/upload")
    async def upload_payroll_pdfs(
        files: list[UploadFile] = File(...),
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        if len(files) > 24:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Máximo 24 archivos PDF por lote.",
            )
        up_scope = f"upload_pdf:{ctx.user.user_id}"
        try:
            user_repo.check_custom_rate_limit(up_scope, max_attempts=20)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        user_repo.record_custom_rate_limit(up_scope, max_attempts=20)

        results: list[dict[str, Any]] = []
        max_bytes = ctx.settings.max_upload_size_bytes
        ai_limit = max(1, ctx.settings.ai_parser_daily_limit)
        ai_scope = f"ai_parse:{ctx.user.user_id}"
        for upload in files:
            raw = await upload.read(max_bytes + 1)
            fname = sanitize_upload_filename(upload.filename, default="nomina.pdf")
            try:
                validate_pdf_upload(raw, max_bytes=max_bytes)
                document_sha256 = ""
                raw_text = ""
                parsed = None
                confident = False
                reasons: list[str] = []

                used_ocr = False
                try:
                    raw_text, document_sha256 = extract_raw_pdf_text(raw)
                    if len(raw_text.strip()) < 40:
                        ocr_text = await extract_ocr_text_async(raw)
                        if len(ocr_text.strip()) >= 40:
                            raw_text = ocr_text
                            used_ocr = True
                    if raw_text.strip():
                        parsed = parse_payroll_text(
                            raw_text,
                            source_filename=fname,
                            document_sha256=document_sha256,
                        )
                        confident, reasons = evaluate_parse_confidence(parsed)
                except EncryptedPDFError:
                    raise
                except PayrollParseError as local_exc:
                    reasons = [str(local_exc)]

                if parsed is not None and confident:
                    verified_nif = verify_document_nif_ownership(
                        authenticated_user_nif=ctx.user.nif,
                        extracted_document_nif=parsed.employee_nif,
                    )
                    saved = payroll_repo.create_for_user(
                        user_id=ctx.user.user_id,
                        authenticated_user_nif=ctx.user.nif,
                        payload=PayrollCreate(
                            company_name=parsed.company_name,
                            company_cif=parsed.company_cif,
                            employee_nif=verified_nif,
                            year=parsed.year,
                            month=parsed.month,
                            is_extra_pay=parsed.is_extra_pay,
                            gross_salary=parsed.gross_salary,
                            ss_contribution=parsed.ss_contribution,
                            irpf_rate=parsed.irpf_rate,
                            irpf_amount=parsed.irpf_amount,
                            net_salary=parsed.net_salary,
                            flexible_exempt_amount=parsed.flexible_exempt_amount,
                            variable_concepts_json=parsed.variable_concepts_json,
                            source_filename=parsed.source_filename,
                            document_sha256=parsed.document_sha256,
                        ),
                    )
                    results.append(
                        {
                            "file": fname,
                            "status": "saved",
                            "id": str(saved.id),
                            "engine": "local_ocr" if used_ocr else "local",
                        }
                    )
                    continue

                doc_nif = (
                    parsed.employee_nif if parsed is not None else extract_employee_nif(raw_text)
                )
                if doc_nif:
                    verify_document_nif_ownership(
                        authenticated_user_nif=ctx.user.nif,
                        extracted_document_nif=doc_nif,
                    )

                ai_candidate = None
                ai_error_detail: str | None = None
                has_selectable_text = len(raw_text.strip()) >= 40
                if not has_selectable_text and not reasons:
                    reasons.append(
                        "Este PDF parece una imagen o documento escaneado sin texto seleccionable. "
                        "Sube el PDF digital descargado de tu empresa o introduce los datos en "
                        "Registro Manual."
                    )
                if ctx.settings.resolved_gemini_api_key and has_selectable_text:
                    try:
                        user_repo.check_custom_rate_limit(
                            ai_scope, max_attempts=ai_limit, window_seconds=86400
                        )
                        user_repo.record_custom_rate_limit(
                            ai_scope, max_attempts=ai_limit, window_seconds=86400
                        )
                        ai_candidate = await parse_payroll_with_gemini(
                            text=raw_text,
                            filename=fname,
                            document_sha256=document_sha256,
                            api_key=ctx.settings.resolved_gemini_api_key,
                            model=ctx.settings.gemini_model,
                        )
                        if ai_candidate.employee_nif:
                            verify_document_nif_ownership(
                                authenticated_user_nif=ctx.user.nif,
                                extracted_document_nif=ai_candidate.employee_nif,
                            )
                    except (AIParseError, RateLimitError) as ai_exc:
                        ai_error_detail = str(ai_exc)

                candidate = ai_candidate or parsed
                if candidate is not None:
                    review_warnings = list(candidate.warnings)
                    if not ai_candidate and reasons:
                        review_warnings.extend(reasons)
                    if ai_error_detail:
                        review_warnings.append(ai_error_detail)
                    if not doc_nif:
                        review_warnings.append(
                            "No se detectó tu NIF en el documento: confirma los importes "
                            "antes de guardar."
                        )
                    results.append(
                        {
                            "file": fname,
                            "status": "needs_review",
                            "engine": "ai_assisted" if ai_candidate else "partial_local",
                            "detail": (
                                "Lectura asistida por IA lista para confirmar."
                                if ai_candidate
                                else "Extracción local parcial: revisa los importes."
                            ),
                            "draft": {
                                "company_name": candidate.company_name,
                                "company_cif": candidate.company_cif,
                                "year": candidate.year,
                                "month": candidate.month,
                                "is_extra_pay": candidate.is_extra_pay,
                                "gross_salary": float(candidate.gross_salary),
                                "ss_contribution": float(candidate.ss_contribution),
                                "irpf_rate": float(candidate.irpf_rate),
                                "irpf_amount": float(candidate.irpf_amount),
                                "net_salary": float(candidate.net_salary),
                                "flexible_exempt_amount": float(candidate.flexible_exempt_amount),
                                "variable_concepts_json": candidate.variable_concepts_json,
                                "source_filename": fname,
                                "document_sha256": document_sha256,
                                "warnings": review_warnings,
                            },
                        }
                    )
                    continue

                detail_msg = ai_error_detail or (
                    reasons[0]
                    if reasons
                    else "No se pudieron extraer los importes. Usa el formulario manual."
                )
                results.append({"file": fname, "status": "error", "detail": detail_msg})
            except (
                PayrollParseError,
                NIFMismatchError,
                DuplicateRecordError,
                SecurityError,
            ) as exc:
                results.append({"file": fname, "status": "error", "detail": str(exc)})
        return {"results": results}

    @app.post("/api/v1/payrolls/sample")
    def create_sample_payroll_pdf(
        year: int = Query(default=2026, ge=2020, le=2100),
        month: int = Query(default=1, ge=1, le=12),
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
    ) -> dict[str, Any]:
        if ctx.user.nif.startswith("TMP"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Completa primero tu NIF/NIE en tu perfil.",
            )
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", size=11)
        lines = [
            "RECIBO INDIVIDUAL JUSTIFICATIVO DEL PAGO DE SALARIOS",
            "EMPRESA: Mi Empresa Ejemplo S.L.   CIF: B12345678",
            f"TRABAJADOR: {ctx.user.full_name}   NIF: {ctx.user.nif}",
            f"PERIODO DE LIQUIDACION: 01/{month:02d}/{year} a 28/{month:02d}/{year}",
            "TOTAL DEVENGADO: 3.200,00 EUR",
            "TOTAL APORTACIONES SEGURIDAD SOCIAL: 206,40 EUR",
            "TRIBUTACION I.R.P.F.: 19,00%   608,00 EUR",
            "LIQUIDO TOTAL A PERCIBIR: 2.385,60 EUR",
        ]
        for line in lines:
            pdf.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
        raw_pdf = bytes(pdf.output())
        parsed = parse_payroll_pdf(raw_pdf, filename=f"nomina_ejemplo_{year}_{month:02d}.pdf")
        try:
            saved = payroll_repo.create_for_user(
                user_id=ctx.user.user_id,
                authenticated_user_nif=ctx.user.nif,
                payload=PayrollCreate(
                    company_name=parsed.company_name,
                    company_cif=parsed.company_cif,
                    employee_nif=ctx.user.nif,
                    year=year,
                    month=month,
                    is_extra_pay=False,
                    gross_salary=parsed.gross_salary,
                    ss_contribution=parsed.ss_contribution,
                    irpf_rate=parsed.irpf_rate,
                    irpf_amount=parsed.irpf_amount,
                    net_salary=parsed.net_salary,
                    source_filename=parsed.source_filename,
                    document_sha256=parsed.document_sha256,
                ),
            )
        except DuplicateRecordError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"item": saved.model_dump(mode="json")}

    # ==========================================================================
    # Fiscal Engine, Simulation, Offer Comparator & Reports (PDF / XLSX / JSON)
    # ==========================================================================
    def _build_year_summary(
        ctx: AuthContext,
        year: int,
        payroll_repo: PayrollRepository,
        pension_repo: PensionRepository,
        deductions_repo: TaxDeductionsRepository | None = None,
    ) -> tuple[Any, list[PayrollRead], list[PensionReadSchema], Any, TaxDeductionsInput]:
        payrolls = payroll_repo.list_for_user(ctx.user.user_id, year=year)
        pensions = pension_repo.list_for_user(ctx.user.user_id, fiscal_year=year)
        tax_deductions = (
            deductions_repo.get_for_year(ctx.user.user_id, year)
            if deductions_repo is not None
            else TaxDeductionsInput()
        )
        pre_summary = compute_fiscal_summary(
            payrolls,
            year=year,
            annual_payments=ctx.user.annual_payments,
            autonomous_region=ctx.user.autonomous_region,
            is_beckham_regime=ctx.user.is_beckham_regime,
            dependents_count=ctx.user.dependents_count,
        )
        pen_summary = compute_pension_tax_summary(
            fiscal_year=year,
            contributions=pensions,
            projected_annual_gross=pre_summary.projected_annual_gross,
            projected_annual_ss=pre_summary.projected_annual_ss,
            autonomous_region=ctx.user.autonomous_region,
            is_beckham_regime=ctx.user.is_beckham_regime,
            dependents_count=ctx.user.dependents_count,
        )
        summary = compute_fiscal_summary(
            payrolls,
            year=year,
            annual_payments=ctx.user.annual_payments,
            autonomous_region=ctx.user.autonomous_region,
            is_beckham_regime=ctx.user.is_beckham_regime,
            dependents_count=ctx.user.dependents_count,
            pension_deduction=pen_summary.deductible_amount,
            remaining_pension_margin=pen_summary.remaining_individual_margin,
            tax_deductions=tax_deductions,
        )
        return summary, payrolls, pensions, pen_summary, tax_deductions

    @app.get("/api/v1/fiscal/summary")
    def fiscal_summary(
        year: int = Query(default=2026, ge=2000, le=2100),
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
    ) -> dict[str, Any]:
        summary, year_payrolls, _, pen_summary, tax_ded = _build_year_summary(
            ctx, year, payroll_repo, pension_repo, deductions_repo
        )
        all_payrolls = payroll_repo.list_for_user(ctx.user.user_id)
        yearly: dict[int, dict[str, Decimal]] = {}
        for p in all_payrolls:
            b = yearly.setdefault(
                p.year, {"gross": Decimal("0"), "net": Decimal("0"), "irpf": Decimal("0")}
            )
            b["gross"] += p.gross_salary
            b["net"] += p.net_salary
            b["irpf"] += p.irpf_amount

        ded_breakdown = summary.deductions_breakdown
        if ded_breakdown is None:
            total_flex = sum((p.flexible_exempt_amount for p in year_payrolls), Decimal("0.00"))
            distinct_m = len({p.month for p in year_payrolls})
            proj_flex = (
                (total_flex / Decimal(distinct_m)) * Decimal("12")
                if 0 < distinct_m < 12
                else total_flex
            )
            ded_breakdown = calculate_irpf_with_deductions(
                annual_gross=summary.projected_annual_gross,
                annual_ss=summary.projected_annual_ss,
                autonomous_region=ctx.user.autonomous_region,
                is_beckham_regime=ctx.user.is_beckham_regime,
                dependents_count=ctx.user.dependents_count,
                flexible_exempt_total=proj_flex,
                pension_deduction=pen_summary.deductible_amount,
                remaining_pension_margin=pen_summary.remaining_individual_margin,
                deductions=tax_ded,
            ).model_dump(mode="json")

        return {
            "summary": summary.model_dump(mode="json"),
            "deductions": tax_ded.model_dump(mode="json"),
            "deductions_breakdown": ded_breakdown,
            "deductions_catalog": get_deductions_catalog(ctx.user.autonomous_region),
            "pension_summary": {
                "total_contributed": str(pen_summary.total_contributed),
                "deductible_amount": str(pen_summary.deductible_amount),
                "remaining_individual_margin": str(pen_summary.remaining_individual_margin),
                "estimated_tax_savings_eur": str(pen_summary.estimated_tax_savings_eur),
                "beckham_warning": pen_summary.beckham_warning,
            },
            "yearly_history": [
                {
                    "year": yr,
                    "gross": f"{vals['gross']:.2f}",
                    "net": f"{vals['net']:.2f}",
                    "irpf": f"{vals['irpf']:.2f}",
                }
                for yr, vals in sorted(yearly.items())
            ],
        }

    @app.post("/api/v1/fiscal/simulate")
    def fiscal_simulate(
        payload: SimulateRequest,
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
    ) -> dict[str, Any]:
        summary, _, _, _, _ = _build_year_summary(
            ctx, payload.year, payroll_repo, pension_repo, deductions_repo
        )
        res = simulate_what_if_scenario(
            summary,
            salary_change_pct=payload.salary_change_pct,
            extra_bonus_eur=payload.extra_bonus_eur,
            custom_irpf_rate_pct=payload.custom_irpf_rate_pct,
        )
        return {"simulation": res.model_dump(mode="json")}

    @app.post("/api/v1/fiscal/compare-offer")
    def compare_offer(
        payload: OfferCompareRequest,
        ctx: AuthContext = Depends(get_auth_context),
    ) -> dict[str, Any]:
        return {
            "comparison": compare_new_job_offer(
                current_annual_gross=payload.current_annual_gross,
                offer_annual_gross=payload.offer_annual_gross,
                annual_payments=ctx.user.annual_payments,
                autonomous_region=ctx.user.autonomous_region,
                is_beckham_regime=ctx.user.is_beckham_regime,
                dependents_count=ctx.user.dependents_count,
            )
        }

    @app.get("/api/v1/fiscal/report.pdf")
    def download_pdf_report(
        year: int = Query(default=2026, ge=2000, le=2100),
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
    ) -> Response:
        summary, payrolls, _, _, _ = _build_year_summary(
            ctx, year, payroll_repo, pension_repo, deductions_repo
        )
        pdf_bytes = generate_annual_fiscal_report_pdf(ctx.user, summary, payrolls)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="renta_{year}_{mask_nif(ctx.user.nif)}.pdf"'
                )
            },
        )

    @app.get("/api/v1/fiscal/report.xlsx")
    def download_xlsx_report(
        year: int = Query(default=2026, ge=2000, le=2100),
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
    ) -> Response:
        summary, payrolls, pensions, _, _ = _build_year_summary(
            ctx, year, payroll_repo, pension_repo, deductions_repo
        )
        xlsx_bytes = generate_annual_fiscal_report_xlsx(ctx.user, summary, payrolls, pensions)
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="renta_{year}_{mask_nif(ctx.user.nif)}.xlsx"'
                )
            },
        )

    @app.get("/api/v1/fiscal/export.json")
    def export_gdpr_json(
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
        holiday_repo: LocalHolidayRepository = Depends(get_holiday_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
    ) -> Response:
        payrolls = payroll_repo.list_for_user(ctx.user.user_id)
        pensions = pension_repo.list_for_user(ctx.user.user_id)
        oncall_cfg = oncall_repo.get_or_default_config(ctx.user.user_id)
        shifts = oncall_repo.list_shifts(ctx.user.user_id)
        callouts = oncall_repo.list_callouts(ctx.user.user_id)
        local_holidays = holiday_repo.list_all(ctx.user.user_id)
        tax_deductions_rows = deductions_repo.list_all(ctx.user.user_id)
        bundle = {
            "exported_at_utc": datetime.now(UTC).isoformat(),
            "profile": ctx.user.model_dump(mode="json"),
            "payrolls": [p.model_dump(mode="json") for p in payrolls],
            "pensions": [c.model_dump(mode="json") for c in pensions],
            "tax_deductions": tax_deductions_rows,
            "local_holidays": [h.model_dump(mode="json") for h in local_holidays],
            "oncall": {
                "config": oncall_cfg.model_dump(mode="json"),
                "shifts": [s.model_dump(mode="json") for s in shifts],
                "callouts": [c.model_dump(mode="json") for c in callouts],
            },
        }
        return Response(
            content=json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="rgpd_art20_{mask_nif(ctx.user.nif)}.json"'
                )
            },
        )

    # ==========================================================================
    # On-Call & Overtime Auditor + .ics Sync + Monthly Reconciliation
    # ==========================================================================
    @app.get("/api/v1/oncall/config")
    def get_oncall_config(
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
    ) -> dict[str, Any]:
        return {
            "config": oncall_repo.get_or_default_config(ctx.user.user_id).model_dump(mode="json")
        }

    @app.put("/api/v1/oncall/config")
    def save_oncall_config(
        payload: RateConfigSchema,
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
    ) -> dict[str, Any]:
        saved = oncall_repo.save_config(ctx.user.user_id, payload)
        return {"config": saved.model_dump(mode="json")}

    @app.get("/api/v1/oncall/shifts")
    def list_oncall_shifts(
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
    ) -> dict[str, Any]:
        return {
            "shifts": [
                s.model_dump(mode="json") for s in oncall_repo.list_shifts(ctx.user.user_id)
            ],
            "callouts": [
                c.model_dump(mode="json") for c in oncall_repo.list_callouts(ctx.user.user_id)
            ],
        }

    @app.post("/api/v1/oncall/shifts")
    def create_oncall_shift(
        payload: ShiftCreateSchema,
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
    ) -> dict[str, Any]:
        created = oncall_repo.create_shift(ctx.user.user_id, payload)
        return {"shift": created.model_dump(mode="json")}

    @app.delete("/api/v1/oncall/shifts/{shift_id}")
    def delete_oncall_shift(
        shift_id: UUID,
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
    ) -> dict[str, bool]:
        try:
            oncall_repo.delete_shift(ctx.user.user_id, shift_id)
            return {"deleted": True}
        except TenantAccessError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/oncall/import-ics")
    async def import_oncall_ics(
        file: UploadFile = File(...),
        keyword_filter: str = Form(default=""),
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        up_scope = f"upload_file:{ctx.user.user_id}"
        try:
            user_repo.check_custom_rate_limit(up_scope, max_attempts=20)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        user_repo.record_custom_rate_limit(up_scope, max_attempts=20)
        max_ics = 5 * 1024 * 1024
        raw = await file.read(max_ics + 1)
        try:
            validate_ics_upload(raw, max_bytes=max_ics)
        except SecurityError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        parsed_shifts = parse_ics_shifts(raw, keyword_filter=keyword_filter)
        created = [oncall_repo.create_shift(ctx.user.user_id, s) for s in parsed_shifts]
        return {
            "imported_count": len(created),
            "shifts": [s.model_dump(mode="json") for s in created],
        }

    @app.post("/api/v1/oncall/callouts")
    def create_oncall_callout(
        payload: CalloutCreateSchema,
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
    ) -> dict[str, Any]:
        created = oncall_repo.create_callout(ctx.user.user_id, payload)
        return {"callout": created.model_dump(mode="json")}

    @app.delete("/api/v1/oncall/callouts/{callout_id}")
    def delete_oncall_callout(
        callout_id: UUID,
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
    ) -> dict[str, bool]:
        try:
            oncall_repo.delete_callout(ctx.user.user_id, callout_id)
            return {"deleted": True}
        except TenantAccessError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/oncall/audit")
    def audit_oncall_month(
        year: int = Query(default=2026, ge=2000, le=2100),
        month: int = Query(default=11, ge=1, le=12),
        ctx: AuthContext = Depends(get_auth_context),
        oncall_repo: OnCallRepository = Depends(get_oncall_repo),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        holiday_repo: LocalHolidayRepository = Depends(get_holiday_repo),
    ) -> dict[str, Any]:
        cfg = oncall_repo.get_or_default_config(ctx.user.user_id)
        shifts = oncall_repo.list_shifts(ctx.user.user_id)
        callouts = oncall_repo.list_callouts(ctx.user.user_id)
        payrolls = payroll_repo.list_for_user(ctx.user.user_id)
        local_items = holiday_repo.list_for_year(ctx.user.user_id, year)
        audit = compute_monthly_oncall_audit(
            year=year,
            month=month,
            config=cfg,
            shifts=shifts,
            callouts=callouts,
            payrolls=payrolls,
            autonomous_region=ctx.user.autonomous_region,
            local_holidays=[(item.holiday_date, item.name) for item in local_items],
        )
        return {
            "audit": {
                "year": audit.year,
                "month": audit.month,
                "standby_days": audit.standby_days,
                "standby_hours": str(audit.standby_hours),
                "overtime_hours": str(audit.overtime_hours),
                "theoretical_standby_eur": str(audit.theoretical_standby_eur),
                "theoretical_overtime_eur": str(audit.theoretical_overtime_eur),
                "theoretical_total_eur": str(audit.theoretical_total_eur),
                "payroll_paid_eur": str(audit.payroll_paid_eur),
                "discrepancy_eur": str(audit.discrepancy_eur),
                "status": audit.status,
                "hr_claim_draft": audit.hr_claim_draft,
                "daily_breakdown": audit.daily_breakdown,
            }
        }

    # ==========================================================================
    # Labor Calendar (BOE 2026-2027 across 19 CCAA + 2 Optional Local Holidays)
    # ==========================================================================
    @app.get("/api/v1/calendar/holidays")
    def get_calendar_holidays(
        year: int = Query(default=2026, ge=2020, le=2100),
        ctx: AuthContext = Depends(get_auth_context),
        holiday_repo: LocalHolidayRepository = Depends(get_holiday_repo),
    ) -> dict[str, Any]:
        local_items = holiday_repo.list_for_year(ctx.user.user_id, year)
        summary = build_calendar_summary(
            year,
            autonomous_region=ctx.user.autonomous_region,
            local_holidays=[(item.holiday_date, item.name) for item in local_items],
        )
        return {
            "calendar": summary,
            "local_holidays": [item.model_dump(mode="json") for item in local_items],
        }

    @app.put("/api/v1/calendar/local-holidays")
    def save_local_holidays(
        payload: LocalHolidaysUpdateRequest,
        ctx: AuthContext = Depends(get_auth_context),
        holiday_repo: LocalHolidayRepository = Depends(get_holiday_repo),
    ) -> dict[str, Any]:
        try:
            saved = holiday_repo.replace_for_year(ctx.user.user_id, payload.year, payload.holidays)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        summary = build_calendar_summary(
            payload.year,
            autonomous_region=ctx.user.autonomous_region,
            local_holidays=[(item.holiday_date, item.name) for item in saved],
        )
        return {
            "calendar": summary,
            "local_holidays": [item.model_dump(mode="json") for item in saved],
        }

    @app.get("/api/v1/calendar/holidays.ics")
    def download_calendar_ics(
        year: int = Query(default=2026, ge=2020, le=2100),
        ctx: AuthContext = Depends(get_auth_context),
        holiday_repo: LocalHolidayRepository = Depends(get_holiday_repo),
    ) -> Response:
        local_items = holiday_repo.list_for_year(ctx.user.user_id, year)
        items = get_holidays_for_region(
            year,
            autonomous_region=ctx.user.autonomous_region,
            local_holidays=[(item.holiday_date, item.name) for item in local_items],
        )
        ics_bytes = export_holidays_ics(year, ctx.user.autonomous_region, items)
        return Response(
            content=ics_bytes,
            media_type="text/calendar; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="calendario_laboral_{year}.ics"'
            },
        )

    # ==========================================================================
    # IRPF Tax Reliefs & Regional Deductions ("Ayudas para la Renta")
    # ==========================================================================
    @app.get("/api/v1/deductions/catalog")
    def deductions_catalog(region: str = Query(default="Madrid", max_length=64)) -> dict[str, Any]:
        return get_deductions_catalog(region)

    @app.get("/api/v1/deductions")
    def get_tax_deductions(
        year: int = Query(default=2026, ge=2000, le=2100),
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
    ) -> dict[str, Any]:
        summary, payrolls, _, pen_summary, tax_ded = _build_year_summary(
            ctx, year, payroll_repo, pension_repo, deductions_repo
        )
        total_flex = sum((p.flexible_exempt_amount for p in payrolls), Decimal("0.00"))
        distinct_m = len({p.month for p in payrolls})
        proj_flex = (
            (total_flex / Decimal(distinct_m)) * Decimal("12")
            if 0 < distinct_m < 12
            else total_flex
        )
        breakdown = calculate_irpf_with_deductions(
            annual_gross=summary.projected_annual_gross,
            annual_ss=summary.projected_annual_ss,
            autonomous_region=ctx.user.autonomous_region,
            is_beckham_regime=ctx.user.is_beckham_regime,
            dependents_count=ctx.user.dependents_count,
            flexible_exempt_total=proj_flex,
            pension_deduction=pen_summary.deductible_amount,
            remaining_pension_margin=pen_summary.remaining_individual_margin,
            deductions=tax_ded,
        )
        return {
            "year": year,
            "deductions": tax_ded.model_dump(mode="json"),
            "breakdown": breakdown.model_dump(mode="json"),
            "catalog": get_deductions_catalog(ctx.user.autonomous_region),
            "summary": summary.model_dump(mode="json"),
        }

    @app.put("/api/v1/deductions")
    def save_tax_deductions(
        payload: TaxDeductionsInput,
        year: int = Query(default=2026, ge=2000, le=2100),
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
    ) -> dict[str, Any]:
        deductions_repo.upsert_for_year(ctx.user.user_id, year, payload)
        summary, payrolls, _, pen_summary, tax_ded = _build_year_summary(
            ctx, year, payroll_repo, pension_repo, deductions_repo
        )
        total_flex = sum((p.flexible_exempt_amount for p in payrolls), Decimal("0.00"))
        distinct_m = len({p.month for p in payrolls})
        proj_flex = (
            (total_flex / Decimal(distinct_m)) * Decimal("12")
            if 0 < distinct_m < 12
            else total_flex
        )
        breakdown = calculate_irpf_with_deductions(
            annual_gross=summary.projected_annual_gross,
            annual_ss=summary.projected_annual_ss,
            autonomous_region=ctx.user.autonomous_region,
            is_beckham_regime=ctx.user.is_beckham_regime,
            dependents_count=ctx.user.dependents_count,
            flexible_exempt_total=proj_flex,
            pension_deduction=pen_summary.deductible_amount,
            remaining_pension_margin=pen_summary.remaining_individual_margin,
            deductions=tax_ded,
        )
        return {
            "year": year,
            "deductions": tax_ded.model_dump(mode="json"),
            "breakdown": breakdown.model_dump(mode="json"),
            "catalog": get_deductions_catalog(ctx.user.autonomous_region),
            "summary": summary.model_dump(mode="json"),
        }

    @app.post("/api/v1/deductions/compare-joint")
    def compare_joint_endpoint(
        payload: JointCompareRequest,
        ctx: AuthContext = Depends(get_auth_context),
        payroll_repo: PayrollRepository = Depends(get_payroll_repo),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        deductions_repo: TaxDeductionsRepository = Depends(get_deductions_repo),
    ) -> dict[str, Any]:
        summary, payrolls, _, pen_summary, tax_ded = _build_year_summary(
            ctx, payload.year, payroll_repo, pension_repo, deductions_repo
        )
        total_flex = sum((p.flexible_exempt_amount for p in payrolls), Decimal("0.00"))
        distinct_m = len({p.month for p in payrolls})
        proj_flex = (
            (total_flex / Decimal(distinct_m)) * Decimal("12")
            if 0 < distinct_m < 12
            else total_flex
        )
        res = compare_individual_vs_joint(
            taxpayer_gross=summary.projected_annual_gross,
            taxpayer_ss=summary.projected_annual_ss,
            spouse_gross=payload.spouse_annual_gross,
            spouse_ss=payload.spouse_annual_ss,
            autonomous_region=ctx.user.autonomous_region,
            dependents_count=ctx.user.dependents_count,
            flexible_exempt_total=proj_flex,
            pension_deduction=pen_summary.deductible_amount,
            deductions=tax_ded,
        )
        return {"comparison": res.model_dump(mode="json")}

    # ==========================================================================
    # Pension Contributions
    # ==========================================================================
    @app.get("/api/v1/pensions")
    def list_pensions(
        year: int | None = None,
        ctx: AuthContext = Depends(get_auth_context),
        pension_repo: PensionRepository = Depends(get_pension_repo),
    ) -> dict[str, Any]:
        rows = pension_repo.list_for_user(ctx.user.user_id, fiscal_year=year)
        return {"items": [r.model_dump(mode="json") for r in rows]}

    @app.post("/api/v1/pensions")
    def create_pension(
        payload: PensionCreateSchema,
        ctx: AuthContext = Depends(get_auth_context),
        pension_repo: PensionRepository = Depends(get_pension_repo),
    ) -> dict[str, Any]:
        created = pension_repo.create(ctx.user.user_id, payload)
        return {"item": created.model_dump(mode="json")}

    @app.post("/api/v1/pensions/import-csv")
    async def import_pensions_csv(
        file: UploadFile = File(...),
        year: int = Form(default=2026),
        ctx: AuthContext = Depends(get_auth_context),
        pension_repo: PensionRepository = Depends(get_pension_repo),
        user_repo: UserRepository = Depends(get_user_repo),
    ) -> dict[str, Any]:
        up_scope = f"upload_file:{ctx.user.user_id}"
        try:
            user_repo.check_custom_rate_limit(up_scope, max_attempts=20)
        except RateLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
        user_repo.record_custom_rate_limit(up_scope, max_attempts=20)
        max_csv = 2 * 1024 * 1024
        raw = await file.read(max_csv + 1)
        if not raw or len(raw) > max_csv:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Archivo CSV vacío o demasiado grande (máx. 2 MB).",
            )
        parsed = parse_pensions_csv(raw, default_year=year)
        if not parsed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se encontraron filas válidas (usa columnas fecha,importe,entidad).",
            )
        created = [pension_repo.create(ctx.user.user_id, item) for item in parsed]
        return {
            "imported_count": len(created),
            "items": [c.model_dump(mode="json") for c in created],
        }

    @app.put("/api/v1/pensions/{contribution_id}")
    def update_pension(
        contribution_id: UUID,
        payload: PensionCreateSchema,
        ctx: AuthContext = Depends(get_auth_context),
        pension_repo: PensionRepository = Depends(get_pension_repo),
    ) -> dict[str, Any]:
        try:
            updated = pension_repo.update(ctx.user.user_id, contribution_id, payload)
        except TenantAccessError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"item": updated.model_dump(mode="json")}

    @app.delete("/api/v1/pensions/{contribution_id}")
    def delete_pension(
        contribution_id: UUID,
        ctx: AuthContext = Depends(get_auth_context),
        pension_repo: PensionRepository = Depends(get_pension_repo),
    ) -> dict[str, bool]:
        try:
            pension_repo.delete(ctx.user.user_id, contribution_id)
            return {"deleted": True}
        except TenantAccessError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ==========================================================================
    # RGPD-Minimized Admin Panel
    # ==========================================================================
    @app.get("/api/v1/admin/overview")
    def admin_overview(
        ctx: AuthContext = Depends(get_admin_context),
        admin_repo: AdminRepository = Depends(get_admin_repo),
    ) -> dict[str, Any]:
        try:
            metrics = admin_repo.get_platform_metrics(ctx.user.user_id)
            users = admin_repo.list_users_minimized(ctx.user.user_id)
            logs = admin_repo.list_audit_logs(ctx.user.user_id, limit=50)
            return {
                "metrics": metrics.model_dump(mode="json"),
                "users": [u.model_dump(mode="json") for u in users],
                "audit_logs": [entry.model_dump(mode="json") for entry in logs],
            }
        except AdminAccessError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.delete("/api/v1/admin/users/{target_user_id}")
    def admin_delete_user(
        target_user_id: UUID,
        ctx: AuthContext = Depends(get_admin_context),
        admin_repo: AdminRepository = Depends(get_admin_repo),
    ) -> dict[str, bool]:
        try:
            admin_repo.delete_user_account(ctx.user.user_id, target_user_id)
            return {"deleted": True}
        except (AdminAccessError, TenantAccessError, SecurityError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ==========================================================================
    # Billing / Monetization Prep (Inactive while BILLING_ENABLED=false)
    # ==========================================================================
    @app.get("/api/v1/billing/status")
    def billing_status(
        ctx: AuthContext = Depends(get_auth_context),
        gate: FeatureGate = Depends(get_feature_gate),
    ) -> dict[str, Any]:
        sub = gate.get_subscription(ctx.user.user_id)
        return {
            "billing_enabled": ctx.settings.billing_enabled,
            "subscription": sub.model_dump(mode="json"),
        }

    @app.post("/api/v1/webhooks/lemonsqueezy")
    async def lemonsqueezy_webhook(
        request: Request,
        x_signature: str = Header(default=""),
        gate: FeatureGate = Depends(get_feature_gate),
    ) -> dict[str, str]:
        cfg = get_settings()
        raw_body = await request.body()
        if not verify_lemonsqueezy_signature(
            raw_body, x_signature, cfg.lemonsqueezy_webhook_secret
        ):
            raise HTTPException(status_code=401, detail="Firma de webhook inválida.")
        body = json.loads(raw_body.decode("utf-8"))
        meta = body.get("meta", {})
        custom_data = meta.get("custom_data", {})
        raw_uid = custom_data.get("user_id")
        if raw_uid:
            attrs = body.get("data", {}).get("attributes", {})
            event_name = str(meta.get("event_name", ""))
            tier: Literal["free", "pro"] = (
                "free" if "cancelled" in event_name or "expired" in event_name else "pro"
            )
            gate.upsert_from_webhook(
                user_id=UUID(str(raw_uid)),
                plan_tier=tier,
                external_customer_id=str(attrs.get("customer_id", "")),
                external_subscription_id=str(body.get("data", {}).get("id", "")),
                status=str(attrs.get("status", "active")),
            )
        return {"status": "received"}

    # Mount zero-build PWA frontend with SPA fallback for refreshes
    pwa_dir = Path(__file__).resolve().parent.parent.parent / "pwa"
    if pwa_dir.is_dir():

        @app.api_route("/", methods=["GET", "HEAD"])
        def serve_pwa_root() -> FileResponse:
            return FileResponse(pwa_dir / "index.html", headers={"Cache-Control": "no-store"})

        app.mount("/css", StaticFiles(directory=str(pwa_dir / "css")), name="pwa-css")
        app.mount("/js", StaticFiles(directory=str(pwa_dir / "js")), name="pwa-js")

        @app.get("/manifest.webmanifest")
        def serve_manifest() -> FileResponse:
            return FileResponse(
                pwa_dir / "manifest.webmanifest", media_type="application/manifest+json"
            )

        @app.get("/sw.js")
        def serve_sw() -> FileResponse:
            return FileResponse(
                pwa_dir / "sw.js",
                media_type="application/javascript",
                headers={"Cache-Control": "no-store"},
            )

        @app.get("/icon.svg")
        def serve_icon() -> FileResponse:
            return FileResponse(pwa_dir / "icon.svg", media_type="image/svg+xml")

        @app.get("/icon-192.png")
        def serve_icon_192() -> FileResponse:
            return FileResponse(pwa_dir / "icon-192.png", media_type="image/png")

        @app.get("/icon-512.png")
        def serve_icon_512() -> FileResponse:
            return FileResponse(pwa_dir / "icon-512.png", media_type="image/png")

        @app.api_route("/blog", methods=["GET", "HEAD"])
        @app.api_route("/blog/{rest:path}", methods=["GET", "HEAD"])
        def redirect_blog_to_landing(rest: str = "") -> RedirectResponse:
            return RedirectResponse(url="https://fiscaltracker.es/", status_code=302)

        @app.api_route("/{full_path:path}", methods=["GET", "HEAD"])
        def serve_spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
            return FileResponse(pwa_dir / "index.html", headers={"Cache-Control": "no-store"})

    return app


app = create_app()
