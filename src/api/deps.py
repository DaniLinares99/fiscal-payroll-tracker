"""FastAPI dependency injection: DB manager, repositories, and cookie/Bearer auth."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

from fastapi import Cookie, Depends, Header, HTTPException, status

from src.billing import FeatureGate
from src.config import Settings, get_settings
from src.database import (
    AdminRepository,
    DatabaseLoginRateLimiter,
    DatabaseManager,
    PayrollRepository,
    TaxDeductionsRepository,
    UserRepository,
)
from src.holidays import LocalHolidayRepository
from src.models import UserProfileRead
from src.oncall import OnCallRepository
from src.pensions import PensionRepository
from src.security import AuthenticationError, decode_access_token

SESSION_COOKIE_NAME = "ft_session"


@lru_cache(maxsize=1)
def get_db_manager() -> DatabaseManager:
    settings = get_settings()
    manager = DatabaseManager(settings=settings)
    manager.init_db()
    return manager


def get_user_repo() -> UserRepository:
    db = get_db_manager()
    return UserRepository(
        db,
        settings=get_settings(),
        rate_limiter=DatabaseLoginRateLimiter(db, max_attempts=5, window_seconds=900),
    )


def get_payroll_repo() -> PayrollRepository:
    return PayrollRepository(get_db_manager())


def get_admin_repo() -> AdminRepository:
    return AdminRepository(get_db_manager())


def get_oncall_repo() -> OnCallRepository:
    return OnCallRepository(get_db_manager())


def get_pension_repo() -> PensionRepository:
    return PensionRepository(get_db_manager())


def get_holiday_repo() -> LocalHolidayRepository:
    return LocalHolidayRepository(get_db_manager())


def get_deductions_repo() -> TaxDeductionsRepository:
    return TaxDeductionsRepository(get_db_manager())


def get_feature_gate() -> FeatureGate:
    return FeatureGate(get_db_manager(), settings=get_settings())


@dataclass(frozen=True, slots=True)
class AuthContext:
    user: UserProfileRead
    jti: UUID | None
    settings: Settings


def get_auth_context(
    ft_session: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
    user_repo: UserRepository = Depends(get_user_repo),
) -> AuthContext:
    """Authenticate request via explicit Bearer header if sent, else HttpOnly session cookie."""
    bearer_token: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer_token = authorization[7:].strip()
    token = bearer_token or ft_session

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado. Inicia sesión para continuar.",
        )

    settings = get_settings()
    try:
        claims = decode_access_token(token, settings=settings)
    except AuthenticationError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    if claims.jti is not None and not user_repo.is_session_active(claims.user_id, claims.jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="La sesión ha sido revocada o ha expirado.",
        )

    profile = user_repo.get_by_id(claims.user_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cuenta de usuario no encontrada.",
        )
    return AuthContext(user=profile, jti=claims.jti, settings=settings)


def get_admin_context(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if ctx.user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: se requiere rol de administrador autorizado.",
        )
    return ctx
