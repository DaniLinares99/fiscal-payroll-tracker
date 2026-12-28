"""SQLAlchemy engine/session management and multi-tenant repositories with RLS context."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Engine, create_engine, delete, event, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from src.config import Settings, get_settings
from src.crypto import (
    FieldEncryptor,
    build_totp_provisioning_uri,
    build_totp_qr_svg,
    consume_recovery_code,
    generate_recovery_codes,
    generate_totp_secret,
    verify_totp_code,
)
from src.deductions import TaxDeductionsInput
from src.models import (
    ActiveSession,
    AdminPlatformMetrics,
    AdminUserSummary,
    AuditLog,
    AuditLogRead,
    Base,
    LoginAttempt,
    Payroll,
    PayrollCreate,
    PayrollRead,
    PayrollUpdate,
    RegistrationResult,
    UserProfile,
    UserProfileRead,
    UserRegisterSchema,
    UserTaxDeductions,
)
from src.security import (
    AdminAccessError,
    AuthenticationError,
    EmailNotVerifiedError,
    RateLimiterProtocol,
    RateLimitError,
    SecurityError,
    TenantAccessError,
    create_access_token,
    create_email_verification_token,
    create_password_reset_token,
    decode_email_verification_token,
    decode_password_reset_token,
    hash_password,
    mask_nif,
    password_hash_fingerprint,
    validate_spanish_nif,
    verify_document_nif_ownership,
    verify_password,
)


class DuplicateRecordError(Exception):
    """Raised when attempting to insert a duplicate user or payroll period."""


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


class DatabaseManager:
    """Manages SQLAlchemy engine lifecycle and tenant-scoped sessions."""

    def __init__(self, database_url: str | None = None, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self.database_url = database_url or self._settings.database_url
        self.is_postgres = self.database_url.startswith("postgresql")

        connect_args: dict[str, Any] = {}
        engine_kwargs: dict[str, Any] = {}
        if self.database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        elif self.is_postgres:
            if os.getenv("VERCEL"):
                # Serverless functions should not keep idle pools against Supabase Session Pooler
                engine_kwargs = {"poolclass": NullPool}
            else:
                # Cap pool below Supabase Session Pooler limit (15) even across overlapping deploys
                engine_kwargs = {
                    "pool_size": 4,
                    "max_overflow": 2,
                    "pool_timeout": 15,
                    "pool_recycle": 300,
                }
            if ":6543" in self.database_url:
                connect_args["prepare_threshold"] = None

        self.engine: Engine = create_engine(
            self.database_url,
            connect_args=connect_args,
            pool_pre_ping=True,
            future=True,
            **engine_kwargs,
        )

        if self.database_url.startswith("sqlite"):
            event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)

        self._session_factory: sessionmaker[Session] = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def init_db(self) -> None:
        """Create schema tables if they do not exist (ideal for SQLite/local dev/tests)."""
        Base.metadata.create_all(bind=self.engine)

    @contextmanager
    def session(self, tenant_user_id: UUID | None = None) -> Iterator[Session]:
        """Yield a transactional DB session, setting PostgreSQL RLS context when applicable."""
        db = self._session_factory()
        try:
            if self.is_postgres and tenant_user_id is not None:
                # Sets request.jwt.claim.sub locally for the active transaction so
                # PostgreSQL RLS policy `USING (auth.uid() = user_id)` enforces isolation.
                db.execute(
                    text("SELECT set_config('request.jwt.claim.sub', :uid, true)"),
                    {"uid": str(tenant_user_id)},
                )
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def dispose(self) -> None:
        """Release underlying connection pool resources."""
        self.engine.dispose()


class DatabaseLoginRateLimiter:
    """Persistent sliding-window brute-force limiter stored in PostgreSQL/SQLite.

    Stores only the SHA-256 digest of the normalized email address (zero PII)
    so lockouts survive Render cold starts, redeploys, and multi-worker instances.
    """

    def __init__(
        self,
        db_manager: DatabaseManager,
        *,
        max_attempts: int = 5,
        window_seconds: int = 900,
    ) -> None:
        self._db = db_manager
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds

    @staticmethod
    def _hash_identifier(identifier: str) -> str:
        normalized = identifier.lower().strip()
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    @staticmethod
    def _ensure_utc(dt: datetime) -> datetime:
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)

    def check_allowed(self, identifier: str, *, now: datetime | None = None) -> None:
        """Raise RateLimitError if failed attempts in the active window reached max_attempts."""
        email_hash = self._hash_identifier(identifier)
        ts = self._ensure_utc(now or datetime.now(UTC))
        cutoff = ts - timedelta(seconds=self._window_seconds)

        with self._db.session() as session:
            session.execute(
                delete(LoginAttempt).where(
                    LoginAttempt.email_hash == email_hash,
                    LoginAttempt.attempted_at < cutoff,
                )
            )
            timestamps = list(
                session.scalars(
                    select(LoginAttempt.attempted_at)
                    .where(
                        LoginAttempt.email_hash == email_hash,
                        LoginAttempt.attempted_at >= cutoff,
                    )
                    .order_by(LoginAttempt.attempted_at.asc())
                ).all()
            )

        if len(timestamps) >= self._max_attempts:
            oldest = self._ensure_utc(timestamps[0])
            retry_after = int(
                max(1.0, (oldest + timedelta(seconds=self._window_seconds) - ts).total_seconds())
            )
            raise RateLimitError(retry_after_seconds=retry_after)

    def record_failure(self, identifier: str, *, now: datetime | None = None) -> None:
        """Persist a failed login attempt timestamp for the hashed identifier."""
        email_hash = self._hash_identifier(identifier)
        ts = self._ensure_utc(now or datetime.now(UTC))
        with self._db.session() as session:
            session.add(LoginAttempt(email_hash=email_hash, attempted_at=ts))

    def record_success(self, identifier: str) -> None:
        """Clear failed login attempts after a successful authentication or password reset."""
        email_hash = self._hash_identifier(identifier)
        with self._db.session() as session:
            session.execute(delete(LoginAttempt).where(LoginAttempt.email_hash == email_hash))


class UserRepository:
    """Tenant profile persistence and local JWT authentication service."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        settings: Settings | None = None,
        rate_limiter: RateLimiterProtocol | None = None,
    ) -> None:
        self._db = db_manager
        self._settings = settings or get_settings()
        self._rate_limiter: RateLimiterProtocol = rate_limiter or DatabaseLoginRateLimiter(
            db_manager
        )
        self._crypto = FieldEncryptor(self._settings)

    def register_user(self, payload: UserRegisterSchema) -> RegistrationResult:
        """Register a new user with validated NIF/NIE and email verification workflow."""
        new_user_id = uuid4()
        normalized_email = str(payload.email).lower().strip()
        assigned_role = "admin" if normalized_email in self._settings.admin_email_set else "user"
        requires_verification = self._settings.require_email_verification
        pwd_hash = hash_password(payload.password)

        user = UserProfile(
            user_id=new_user_id,
            email=normalized_email,
            password_hash=pwd_hash,
            full_name=payload.full_name.strip(),
            nif=payload.nif,
            nif_ciphertext=self._crypto.encrypt(payload.nif),
            nif_blind_index=self._crypto.blind_index_nif(payload.nif),
            role=assigned_role,
            is_email_verified=not requires_verification,
            email_verified_at=None if requires_verification else datetime.now(UTC),
            annual_payments=payload.annual_payments,
            autonomous_region=payload.autonomous_region,
            is_beckham_regime=payload.is_beckham_regime,
            dependents_count=payload.dependents_count,
        )
        try:
            with self._db.session(tenant_user_id=new_user_id) as session:
                session.add(user)
                session.flush()
                profile = UserProfileRead.model_validate(user)
        except IntegrityError as exc:
            raise DuplicateRecordError(
                "Ya existe una cuenta registrada con ese correo electrónico o NIF/NIE."
            ) from exc

        if requires_verification:
            verification_token = create_email_verification_token(
                user_id=profile.user_id,
                email=str(profile.email),
                settings=self._settings,
            )
            return RegistrationResult(
                profile=profile,
                requires_verification=True,
                access_token=None,
                verification_token=verification_token,
            )

        access_token = create_access_token(
            user_id=profile.user_id,
            email=str(profile.email),
            nif=profile.nif,
            role=profile.role,
            settings=self._settings,
        )
        return RegistrationResult(
            profile=profile,
            requires_verification=False,
            access_token=access_token,
            verification_token=None,
        )

    def get_by_email(self, email: str) -> UserProfileRead | None:
        """Fetch a user profile by normalized email address."""
        normalized_email = email.lower().strip()
        with self._db.session() as session:
            user = session.scalar(select(UserProfile).where(UserProfile.email == normalized_email))
            if user is None:
                return None
            return UserProfileRead.model_validate(user)

    def get_or_create_google_user(
        self,
        *,
        email: str,
        full_name: str,
        google_sub: str,
    ) -> tuple[UserProfileRead, bool]:
        """Find or provision a verified user authenticated via Google OAuth2/OIDC."""
        normalized_email = email.lower().strip()
        is_admin = normalized_email in self._settings.admin_email_set
        with self._db.session() as session:
            user = session.scalar(select(UserProfile).where(UserProfile.google_sub == google_sub))
            if user is None:
                user = session.scalar(
                    select(UserProfile).where(UserProfile.email == normalized_email)
                )
            if user is not None:
                if not user.google_sub:
                    user.google_sub = google_sub
                if not user.is_email_verified:
                    user.is_email_verified = True
                    user.email_verified_at = datetime.now(UTC)
                if is_admin and user.role != "admin":
                    user.role = "admin"
                session.flush()
                return UserProfileRead.model_validate(user), False

            tmp_nif = f"TMP{uuid4().hex[:13].upper()}"
            now = datetime.now(UTC)
            user = UserProfile(
                email=normalized_email,
                password_hash=hash_password(uuid4().hex + uuid4().hex),
                full_name=(full_name.strip() or normalized_email.split("@")[0])[:150],
                nif=tmp_nif,
                role="admin" if is_admin else "user",
                oauth_provider="google",
                google_sub=google_sub,
                is_email_verified=True,
                email_verified_at=now,
                annual_payments=self._settings.default_annual_payments,
                autonomous_region="Estatal (Referencia)",
            )
            session.add(user)
            session.flush()
            session.add(
                AuditLog(
                    actor_user_id=user.user_id,
                    action="GOOGLE_USER_REGISTERED",
                    target_user_id=user.user_id,
                    details="User created via Google OAuth 2.0",
                )
            )
            session.flush()
            return UserProfileRead.model_validate(user), True

    def verify_email_token(self, token: str) -> UserProfileRead:
        """Validate a signed email confirmation link token and activate the user account."""
        claims = decode_email_verification_token(token, settings=self._settings)
        with self._db.session(tenant_user_id=claims.user_id) as session:
            user = session.scalar(
                select(UserProfile).where(
                    UserProfile.user_id == claims.user_id,
                    UserProfile.email == claims.email,
                )
            )
            if user is None:
                raise AuthenticationError("La cuenta asociada a este enlace ya no existe.")
            if not user.is_email_verified:
                user.is_email_verified = True
                user.email_verified_at = datetime.now(UTC)
                session.add(
                    AuditLog(
                        actor_user_id=user.user_id,
                        action="EMAIL_VERIFIED",
                        target_user_id=user.user_id,
                        details="Email address verified via signed link",
                    )
                )
            session.flush()
            return UserProfileRead.model_validate(user)

    def create_resend_verification_token(self, email: str) -> tuple[UserProfileRead, str]:
        """Mint a fresh verification token for an existing unverified account."""
        normalized_email = email.lower().strip()
        with self._db.session() as session:
            user = session.scalar(select(UserProfile).where(UserProfile.email == normalized_email))
            if user is None:
                raise AuthenticationError("No existe ninguna cuenta con ese correo electrónico.")
            if user.is_email_verified:
                raise SecurityError("Este correo electrónico ya está verificado. Inicia sesión.")
            profile = UserProfileRead.model_validate(user)

        token = create_email_verification_token(
            user_id=profile.user_id,
            email=str(profile.email),
            settings=self._settings,
        )
        return profile, token

    def authenticate_user(self, email: str, password: str) -> tuple[UserProfileRead, str]:
        """Verify credentials with brute-force rate limiting, check verification, and mint JWT."""
        normalized_email = email.lower().strip()
        self._rate_limiter.check_allowed(normalized_email)

        with self._db.session() as session:
            stmt = select(UserProfile).where(UserProfile.email == normalized_email)
            user = session.scalar(stmt)
            if user is None or not verify_password(password, user.password_hash):
                self._rate_limiter.record_failure(normalized_email)
                raise AuthenticationError("Correo electrónico o contraseña incorrectos.")

            if self._settings.require_email_verification and not user.is_email_verified:
                raise EmailNotVerifiedError(
                    "Debes confirmar tu correo electrónico desde el enlace enviado antes de entrar."
                )

            # Sync admin role from ADMIN_EMAILS env var (never allows self-escalation)
            should_be_admin = normalized_email in self._settings.admin_email_set
            if should_be_admin and user.role != "admin":
                user.role = "admin"
                session.flush()

            profile = UserProfileRead.model_validate(user)

        self._rate_limiter.record_success(normalized_email)
        token = create_access_token(
            user_id=profile.user_id,
            email=str(profile.email),
            nif=profile.nif,
            role=profile.role,
            settings=self._settings,
        )
        return profile, token

    def create_password_reset_request(self, email: str) -> tuple[UserProfileRead, str] | None:
        """Issue a single-use password reset token if email exists (None for anti-enumeration)."""
        normalized_email = email.lower().strip()
        with self._db.session() as session:
            user = session.scalar(select(UserProfile).where(UserProfile.email == normalized_email))
            if user is None:
                return None
            profile = UserProfileRead.model_validate(user)
            pwd_hash = user.password_hash

        token = create_password_reset_token(
            user_id=profile.user_id,
            email=str(profile.email),
            password_hash=pwd_hash,
            settings=self._settings,
        )
        return profile, token

    def reset_password_with_token(self, token: str, new_password: str) -> UserProfileRead:
        """Verify single-use reset token (checking pwd_fp) and rotate the user's password."""
        claims = decode_password_reset_token(token, settings=self._settings)
        new_hash = hash_password(new_password)

        with self._db.session(tenant_user_id=claims.user_id) as session:
            user = session.scalar(
                select(UserProfile).where(
                    UserProfile.user_id == claims.user_id,
                    UserProfile.email == claims.email,
                )
            )
            if user is None:
                raise AuthenticationError("La cuenta asociada a este enlace ya no existe.")
            if password_hash_fingerprint(user.password_hash) != claims.password_fingerprint:
                raise AuthenticationError(
                    "Este enlace de recuperación ya fue utilizado o invalidado. Solicita uno nuevo."
                )

            user.password_hash = new_hash
            self._rate_limiter.record_success(claims.email)
            session.add(
                AuditLog(
                    actor_user_id=user.user_id,
                    action="PASSWORD_RESET",
                    target_user_id=user.user_id,
                    details="Password rotated via stateless single-use reset token",
                )
            )
            session.flush()
            return UserProfileRead.model_validate(user)

    def check_rate_limit(self, scope_key: str) -> None:
        """Raise RateLimitError if scope_key exceeded the sliding-window attempt budget."""
        self._rate_limiter.check_allowed(scope_key)

    def record_rate_limit_failure(self, scope_key: str) -> None:
        """Record a failed attempt against scope_key."""
        self._rate_limiter.record_failure(scope_key)

    def reset_rate_limit(self, scope_key: str) -> None:
        """Clear failures for scope_key after successful verification."""
        self._rate_limiter.record_success(scope_key)

    def check_custom_rate_limit(
        self, scope_key: str, *, max_attempts: int = 20, window_seconds: int = 900
    ) -> None:
        """Enforce a custom sliding-window rate limit backed by persistent storage."""
        DatabaseLoginRateLimiter(
            self._db, max_attempts=max_attempts, window_seconds=window_seconds
        ).check_allowed(scope_key)

    def record_custom_rate_limit(
        self, scope_key: str, *, max_attempts: int = 20, window_seconds: int = 900
    ) -> None:
        """Record an event against a custom persistent rate-limit bucket."""
        DatabaseLoginRateLimiter(
            self._db, max_attempts=max_attempts, window_seconds=window_seconds
        ).record_failure(scope_key)

    def consume_single_use_token(self, token_key: str) -> bool:
        """Mark a one-time token as spent; return False if it was already consumed."""
        token_hash = hashlib.sha256(f"used:{token_key}".encode()).hexdigest()
        with self._db.session() as session:
            existing = session.scalar(
                select(LoginAttempt.id).where(LoginAttempt.email_hash == token_hash)
            )
            if existing is not None:
                return False
            session.add(LoginAttempt(email_hash=token_hash, attempted_at=datetime.now(UTC)))
            return True

    def change_password(self, user_id: UUID, current_password: str, new_password: str) -> None:
        """Verify current password, rotate to scrypt hash of new_password, and revoke sessions."""
        new_hash = hash_password(new_password)
        with self._db.session(tenant_user_id=user_id) as session:
            user = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
            if user is None:
                raise AuthenticationError("Usuario no encontrado.")
            if not verify_password(current_password, user.password_hash):
                raise AuthenticationError("La contraseña actual es incorrecta.")
            user.password_hash = new_hash
            session.add(
                AuditLog(
                    actor_user_id=user_id,
                    action="PASSWORD_CHANGED",
                    target_user_id=user_id,
                    details="User rotated password from security settings",
                )
            )
            session.flush()
        self.revoke_all_sessions(user_id)

    def delete_own_account(self, user_id: UUID) -> None:
        """Permanently erase a user's own account and cascaded payrolls (Art. 17 RGPD)."""
        with self._db.session(tenant_user_id=user_id) as session:
            user = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
            if user is None:
                raise TenantAccessError("Perfil de usuario no encontrado.")
            session.add(
                AuditLog(
                    actor_user_id=user_id,
                    action="USER_SELF_DELETE",
                    target_user_id=user_id,
                    details="Art. 17 RGPD self-service erasure (profile + cascaded payrolls)",
                )
            )
            session.delete(user)

    def issue_session(
        self,
        profile: UserProfileRead,
        *,
        user_agent_hash: str = "",
    ) -> tuple[str, UUID]:
        """Create a revocable ActiveSession row and return (jwt_token, jti)."""
        jti = uuid4()
        now = datetime.now(UTC)
        expires_at = now + timedelta(minutes=self._settings.jwt_access_token_expire_minutes)
        with self._db.session(tenant_user_id=profile.user_id) as session:
            session.add(
                ActiveSession(
                    jti=jti,
                    user_id=profile.user_id,
                    user_agent_hash=user_agent_hash[:64],
                    expires_at=expires_at,
                )
            )
        token = create_access_token(
            user_id=profile.user_id,
            email=str(profile.email),
            nif=profile.nif,
            role=profile.role,
            jti=jti,
            settings=self._settings,
        )
        return token, jti

    def is_session_active(self, user_id: UUID, jti: UUID) -> bool:
        """Return True if the session JTI exists, is not revoked, and is unexpired."""
        now = datetime.now(UTC)
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(ActiveSession).where(
                    ActiveSession.jti == jti,
                    ActiveSession.user_id == user_id,
                )
            )
            if row is None or row.revoked_at is not None:
                return False
            exp = row.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            return exp > now

    def revoke_session(self, user_id: UUID, jti: UUID) -> None:
        """Revoke a single active session by JTI."""
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(ActiveSession).where(
                    ActiveSession.jti == jti,
                    ActiveSession.user_id == user_id,
                )
            )
            if row is not None and row.revoked_at is None:
                row.revoked_at = datetime.now(UTC)

    def revoke_all_sessions(self, user_id: UUID) -> int:
        """Revoke every active session belonging to user_id."""
        now = datetime.now(UTC)
        with self._db.session(tenant_user_id=user_id) as session:
            rows = session.scalars(
                select(ActiveSession).where(
                    ActiveSession.user_id == user_id,
                    ActiveSession.revoked_at.is_(None),
                )
            ).all()
            for row in rows:
                row.revoked_at = now
            return len(rows)

    def begin_totp_setup(self, user_id: UUID) -> tuple[str, str, str]:
        """Generate and store an encrypted pending TOTP secret; return (secret, uri, qr_svg)."""
        secret = generate_totp_secret()
        with self._db.session(tenant_user_id=user_id) as session:
            user = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
            if user is None:
                raise TenantAccessError("Perfil de usuario no encontrado.")
            user.totp_secret_ciphertext = self._crypto.encrypt(secret)
            user.totp_enabled = False
            uri = build_totp_provisioning_uri(secret, email=user.email)
            qr_svg = build_totp_qr_svg(uri)
            return secret, uri, qr_svg

    def confirm_totp_setup(self, user_id: UUID, code: str) -> list[str]:
        """Verify first TOTP code, enable 2FA, and return 8 single-use recovery codes."""
        with self._db.session(tenant_user_id=user_id) as session:
            user = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
            if user is None or not user.totp_secret_ciphertext:
                raise SecurityError("Primero debes iniciar la configuración 2FA.")
            secret = self._crypto.decrypt(user.totp_secret_ciphertext)
            if not verify_totp_code(secret, code):
                raise AuthenticationError("Código 2FA de 6 dígitos incorrecto.")
            plain_codes, hashed_json = generate_recovery_codes()
            user.totp_enabled = True
            user.totp_recovery_hashes = hashed_json
            session.add(
                AuditLog(
                    actor_user_id=user_id,
                    action="TOTP_ENABLED",
                    target_user_id=user_id,
                    details="Two-factor authentication (TOTP) activated",
                )
            )
            return plain_codes

    def verify_totp_or_recovery(self, user_id: UUID, code: str) -> UserProfileRead:
        """Validate a 6-digit TOTP code or a single-use backup recovery code."""
        with self._db.session(tenant_user_id=user_id) as session:
            user = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
            if user is None or not user.totp_enabled or not user.totp_secret_ciphertext:
                raise AuthenticationError("2FA no está activo para esta cuenta.")
            secret = self._crypto.decrypt(user.totp_secret_ciphertext)
            if verify_totp_code(secret, code):
                return UserProfileRead.model_validate(user)
            matched, remaining_json = consume_recovery_code(code, user.totp_recovery_hashes)
            if matched:
                user.totp_recovery_hashes = remaining_json
                session.flush()
                return UserProfileRead.model_validate(user)
            raise AuthenticationError("Código 2FA o código de recuperación inválido.")

    def disable_totp(self, user_id: UUID, code: str) -> None:
        """Disable 2FA after verifying a current TOTP or recovery code."""
        self.verify_totp_or_recovery(user_id, code)
        with self._db.session(tenant_user_id=user_id) as session:
            user = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
            if user is not None:
                user.totp_enabled = False
                user.totp_secret_ciphertext = None
                user.totp_recovery_hashes = "[]"
                session.add(
                    AuditLog(
                        actor_user_id=user_id,
                        action="TOTP_DISABLED",
                        target_user_id=user_id,
                        details="Two-factor authentication (TOTP) disabled",
                    )
                )

    def get_by_id(self, user_id: UUID) -> UserProfileRead | None:
        """Fetch an authenticated user's profile scoped by user_id."""
        with self._db.session(tenant_user_id=user_id) as session:
            stmt = select(UserProfile).where(UserProfile.user_id == user_id)
            user = session.scalar(stmt)
            return UserProfileRead.model_validate(user) if user is not None else None

    def update_profile(
        self,
        user_id: UUID,
        *,
        full_name: str | None = None,
        nif: str | None = None,
        annual_payments: int | None = None,
        autonomous_region: str | None = None,
        is_beckham_regime: bool | None = None,
        dependents_count: int | None = None,
    ) -> UserProfileRead:
        """Update mutable user profile attributes while keeping user_id strictly immutable."""
        with self._db.session(tenant_user_id=user_id) as session:
            user = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
            if user is None:
                raise TenantAccessError("Perfil de usuario no encontrado.")

            if full_name is not None:
                cleaned_name = full_name.strip()
                if len(cleaned_name) < 2:
                    raise SecurityError("El nombre completo debe tener al menos 2 caracteres.")
                user.full_name = cleaned_name
            if nif is not None:
                validated_nif = validate_spanish_nif(nif)
                user.nif = validated_nif
                user.nif_ciphertext = self._crypto.encrypt(validated_nif)
                user.nif_blind_index = self._crypto.blind_index_nif(validated_nif)
            if annual_payments is not None:
                if annual_payments not in (12, 14):
                    raise SecurityError("Las pagas anuales deben ser 12 o 14.")
                user.annual_payments = annual_payments
            if autonomous_region is not None:
                user.autonomous_region = autonomous_region.strip()
            if is_beckham_regime is not None:
                user.is_beckham_regime = is_beckham_regime
            if dependents_count is not None:
                if not 0 <= dependents_count <= 10:
                    raise SecurityError("El número de descendientes debe estar entre 0 y 10.")
                user.dependents_count = dependents_count

            try:
                session.flush()
            except IntegrityError as exc:
                raise DuplicateRecordError(
                    "El NIF/NIE indicado ya está asociado a otra cuenta."
                ) from exc

            return UserProfileRead.model_validate(user)


class PayrollRepository:
    """Tenant-isolated repository enforcing NIF cross-validation and user_id scoping."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def create_for_user(
        self,
        user_id: UUID,
        authenticated_user_nif: str,
        payload: PayrollCreate,
    ) -> PayrollRead:
        """Validate NIF ownership and persist a payroll strictly linked to user_id."""
        verified_nif = verify_document_nif_ownership(
            authenticated_user_nif=authenticated_user_nif,
            extracted_document_nif=payload.employee_nif,
        )

        record = Payroll(
            user_id=user_id,
            company_name=payload.company_name.strip(),
            company_cif=payload.company_cif.strip().upper(),
            employee_nif=verified_nif,
            year=payload.year,
            month=payload.month,
            is_extra_pay=payload.is_extra_pay,
            gross_salary=payload.gross_salary,
            ss_contribution=payload.ss_contribution,
            irpf_rate=payload.irpf_rate,
            irpf_amount=payload.irpf_amount,
            net_salary=payload.net_salary,
            flexible_exempt_amount=payload.flexible_exempt_amount,
            variable_concepts_json=payload.variable_concepts_json,
            source_filename=payload.source_filename,
            document_sha256=payload.document_sha256,
        )

        try:
            with self._db.session(tenant_user_id=user_id) as session:
                session.add(record)
                session.flush()
                return PayrollRead.model_validate(record)
        except IntegrityError as exc:
            raise DuplicateRecordError(
                f"Ya existe una nómina registrada para {payload.month:02d}/{payload.year} "
                f"de la empresa '{payload.company_name}'."
            ) from exc

    def list_for_user(self, user_id: UUID, year: int | None = None) -> list[PayrollRead]:
        """Return only the payrolls belonging to user_id, ordered chronologically."""
        with self._db.session(tenant_user_id=user_id) as session:
            stmt = select(Payroll).where(Payroll.user_id == user_id)
            if year is not None:
                stmt = stmt.where(Payroll.year == year)
            stmt = stmt.order_by(
                Payroll.year.asc(), Payroll.month.asc(), Payroll.is_extra_pay.asc()
            )
            rows = session.scalars(stmt).all()
            return [PayrollRead.model_validate(row) for row in rows]

    def get_for_user(self, user_id: UUID, payroll_id: UUID) -> PayrollRead | None:
        """Fetch a single payroll ONLY if it belongs to the authenticated user_id."""
        with self._db.session(tenant_user_id=user_id) as session:
            stmt = select(Payroll).where(
                Payroll.id == payroll_id,
                Payroll.user_id == user_id,
            )
            row = session.scalar(stmt)
            return PayrollRead.model_validate(row) if row is not None else None

    def list_available_years(self, user_id: UUID) -> list[int]:
        """Return distinct fiscal years available for the authenticated user."""
        with self._db.session(tenant_user_id=user_id) as session:
            stmt = (
                select(Payroll.year)
                .where(Payroll.user_id == user_id)
                .distinct()
                .order_by(Payroll.year.desc())
            )
            return list(session.scalars(stmt).all())

    def update_for_user(
        self,
        *,
        user_id: UUID,
        payroll_id: UUID,
        payload: PayrollUpdate,
    ) -> PayrollRead:
        """Update an existing payroll ONLY if owned by user_id."""
        try:
            with self._db.session(tenant_user_id=user_id) as session:
                stmt = select(Payroll).where(
                    Payroll.id == payroll_id,
                    Payroll.user_id == user_id,
                )
                row = session.scalar(stmt)
                if row is None:
                    raise TenantAccessError(
                        "Nómina no encontrada o sin permisos de acceso para este usuario."
                    )
                if payload.company_name is not None:
                    row.company_name = payload.company_name.strip()
                if payload.company_cif is not None:
                    row.company_cif = payload.company_cif.strip().upper()
                if payload.year is not None:
                    row.year = payload.year
                if payload.month is not None:
                    row.month = payload.month
                if payload.is_extra_pay is not None:
                    row.is_extra_pay = payload.is_extra_pay
                if payload.gross_salary is not None:
                    row.gross_salary = payload.gross_salary
                if payload.ss_contribution is not None:
                    row.ss_contribution = payload.ss_contribution
                if payload.irpf_rate is not None:
                    row.irpf_rate = payload.irpf_rate
                if payload.irpf_amount is not None:
                    row.irpf_amount = payload.irpf_amount
                if payload.net_salary is not None:
                    row.net_salary = payload.net_salary
                if payload.flexible_exempt_amount is not None:
                    row.flexible_exempt_amount = payload.flexible_exempt_amount
                session.flush()
                return PayrollRead.model_validate(row)
        except IntegrityError as exc:
            err_month = payload.month if payload.month is not None else 0
            err_year = payload.year if payload.year is not None else 0
            err_comp = payload.company_name or ""
            raise DuplicateRecordError(
                f"Ya existe otra nómina registrada para {err_month:02d}/{err_year} "
                f"de la empresa '{err_comp}'."
            ) from exc

    def delete_for_user(self, user_id: UUID, payroll_id: UUID) -> None:
        """Delete a payroll only if owned by user_id; raise TenantAccessError otherwise."""
        with self._db.session(tenant_user_id=user_id) as session:
            stmt = select(Payroll).where(
                Payroll.id == payroll_id,
                Payroll.user_id == user_id,
            )
            row = session.scalar(stmt)
            if row is None:
                raise TenantAccessError(
                    "Nómina no encontrada o sin permisos de acceso para este usuario."
                )
            session.delete(row)


class AdminRepository:
    """RGPD-compliant administration repository (Art. 5.1.c Data Minimization & Art. 17 Erasure).

    By architectural design, this repository NEVER queries payroll salary figures, tax rates,
    PDF filenames, or exposes full NIF/NIE strings.
    """

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    @staticmethod
    def _assert_admin(session: Session, actor_user_id: UUID) -> UserProfile:
        actor = session.scalar(select(UserProfile).where(UserProfile.user_id == actor_user_id))
        if actor is None or actor.role != "admin":
            raise AdminAccessError("Acceso denegado: se requiere rol de administrador autorizado.")
        return actor

    def get_platform_metrics(self, actor_user_id: UUID) -> AdminPlatformMetrics:
        """Return aggregated non-personal operational counts across the platform."""
        with self._db.session(tenant_user_id=actor_user_id) as session:
            self._assert_admin(session, actor_user_id)
            total_users = int(session.scalar(select(func.count(UserProfile.user_id))) or 0)
            verified_users = int(
                session.scalar(
                    select(func.count(UserProfile.user_id)).where(
                        UserProfile.is_email_verified.is_(True)
                    )
                )
                or 0
            )
            total_payrolls = int(session.scalar(select(func.count(Payroll.id))) or 0)
            return AdminPlatformMetrics(
                total_users=total_users,
                verified_users=verified_users,
                unverified_users=max(0, total_users - verified_users),
                total_payrolls_stored=total_payrolls,
            )

    def list_users_minimized(self, actor_user_id: UUID) -> list[AdminUserSummary]:
        """Return RGPD-minimized user summaries (masked NIF + payroll count only)."""
        with self._db.session(tenant_user_id=actor_user_id) as session:
            self._assert_admin(session, actor_user_id)
            stmt = (
                select(
                    UserProfile.user_id,
                    UserProfile.email,
                    UserProfile.nif,
                    UserProfile.role,
                    UserProfile.is_email_verified,
                    UserProfile.created_at,
                    func.count(Payroll.id).label("payrolls_count"),
                )
                .outerjoin(Payroll, Payroll.user_id == UserProfile.user_id)
                .group_by(UserProfile.user_id)
                .order_by(UserProfile.created_at.desc())
            )
            rows = session.execute(stmt).all()
            return [
                AdminUserSummary(
                    user_id=row.user_id,
                    email=row.email,
                    masked_nif=mask_nif(row.nif),
                    role=cast(Literal["user", "admin"], row.role),
                    is_email_verified=bool(row.is_email_verified),
                    payrolls_count=int(row.payrolls_count),
                    created_at=row.created_at,
                )
                for row in rows
            ]

    def delete_user_account(
        self,
        actor_user_id: UUID,
        target_user_id: UUID,
        *,
        reason: str = "Supresión administrativa (Art. 17 RGPD / limpieza cuenta prueba)",
    ) -> None:
        """Permanently delete a target user and cascade all payrolls with audit logging."""
        if actor_user_id == target_user_id:
            raise SecurityError(
                "No puedes borrar tu propia cuenta de administrador desde el panel admin."
            )
        with self._db.session(tenant_user_id=actor_user_id) as session:
            self._assert_admin(session, actor_user_id)
            target = session.scalar(
                select(UserProfile).where(UserProfile.user_id == target_user_id)
            )
            if target is None:
                raise TenantAccessError("Cuenta de usuario no encontrada.")
            session.add(
                AuditLog(
                    actor_user_id=actor_user_id,
                    action="ADMIN_DELETE_USER",
                    target_user_id=target_user_id,
                    details=reason[:255],
                )
            )
            session.delete(target)

    def list_audit_logs(self, actor_user_id: UUID, *, limit: int = 50) -> list[AuditLogRead]:
        """Return recent privacy-safe audit events (UUIDs + action codes only)."""
        with self._db.session(tenant_user_id=actor_user_id) as session:
            self._assert_admin(session, actor_user_id)
            stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
            rows = session.scalars(stmt).all()
            return [AuditLogRead.model_validate(row) for row in rows]


class TaxDeductionsRepository:
    """Tenant-isolated CRUD for per-year Spanish IRPF tax reliefs & deductions."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def get_for_year(self, user_id: UUID, fiscal_year: int) -> TaxDeductionsInput:
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(UserTaxDeductions).where(
                    UserTaxDeductions.user_id == user_id,
                    UserTaxDeductions.fiscal_year == fiscal_year,
                )
            )
            if row is None:
                return TaxDeductionsInput()
            try:
                return TaxDeductionsInput.model_validate_json(row.deductions_json)
            except Exception:
                return TaxDeductionsInput()

    def upsert_for_year(
        self, user_id: UUID, fiscal_year: int, payload: TaxDeductionsInput
    ) -> TaxDeductionsInput:
        serialized = payload.model_dump_json()
        with self._db.session(tenant_user_id=user_id) as session:
            row = session.scalar(
                select(UserTaxDeductions).where(
                    UserTaxDeductions.user_id == user_id,
                    UserTaxDeductions.fiscal_year == fiscal_year,
                )
            )
            if row is None:
                row = UserTaxDeductions(
                    user_id=user_id,
                    fiscal_year=fiscal_year,
                    deductions_json=serialized,
                )
                session.add(row)
            else:
                row.deductions_json = serialized
            session.add(
                AuditLog(
                    actor_user_id=user_id,
                    action="UPSERT_TAX_DEDUCTIONS",
                    target_user_id=user_id,
                    details=f"year={fiscal_year}",
                )
            )
            return payload

    def list_all(self, user_id: UUID) -> list[dict[str, Any]]:
        with self._db.session(tenant_user_id=user_id) as session:
            rows = session.scalars(
                select(UserTaxDeductions)
                .where(UserTaxDeductions.user_id == user_id)
                .order_by(UserTaxDeductions.fiscal_year.asc())
            ).all()
            result: list[dict[str, Any]] = []
            for row in rows:
                try:
                    parsed = TaxDeductionsInput.model_validate_json(row.deductions_json)
                except Exception:
                    parsed = TaxDeductionsInput()
                result.append(
                    {
                        "fiscal_year": row.fiscal_year,
                        "deductions": parsed.model_dump(mode="json"),
                        "updated_at": row.updated_at.isoformat(),
                    }
                )
            return result
