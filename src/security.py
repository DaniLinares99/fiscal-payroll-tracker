"""Security primitives: Spanish NIF/NIE validation, cross-check, password KDF, and JWT."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
import jwt

from src.config import Settings, get_settings

_NIF_CONTROL_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
_NIE_PREFIX_MAP = {"X": "0", "Y": "1", "Z": "2"}
_NIF_PATTERN = re.compile(r"^(?:[0-9]{8}|[XYZ][0-9]{7})[A-Z]$")


class SecurityError(Exception):
    """Base exception for authentication, authorization, and identity errors."""


class NIFValidationError(SecurityError):
    """Raised when a Spanish NIF/NIE fails structural or checksum validation."""


class NIFMismatchError(SecurityError):
    """Raised when a payroll document's NIF does not match the authenticated user's NIF."""

    def __init__(
        self,
        expected_nif: str,
        found_nif: str | None,
        message: str | None = None,
    ) -> None:
        self.expected_nif = expected_nif
        self.found_nif = found_nif
        default_msg = (
            f"Validación de seguridad fallida: el NIF/NIE del documento "
            f"({found_nif or 'no encontrado'}) no coincide con tu NIF/NIE registrado "
            f"({expected_nif}). Subida bloqueada para proteger tus datos fiscales."
        )
        super().__init__(message or default_msg)


class AuthenticationError(SecurityError):
    """Raised when credentials or JWT tokens are invalid or expired."""


class EmailNotVerifiedError(AuthenticationError):
    """Raised when a user tries to log in before confirming their email address."""


class AdminAccessError(SecurityError):
    """Raised when a non-admin user attempts to access RGPD administration endpoints."""


class RateLimitError(AuthenticationError):
    """Raised when too many failed authentication attempts occur in a short window."""

    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        minutes = max(1, (retry_after_seconds + 59) // 60)
        super().__init__(
            f"Demasiados intentos fallidos de inicio de sesión. "
            f"Por seguridad, inténtalo de nuevo en ~{minutes} min."
        )


class TenantAccessError(SecurityError):
    """Raised when a tenant attempts to access or mutate another tenant's resource."""


@dataclass(frozen=True, slots=True)
class TokenPayload:
    """Validated JWT claims for an authenticated tenant session."""

    user_id: UUID
    email: str
    nif: str
    role: str
    issued_at: datetime
    expires_at: datetime
    jti: UUID | None = None


@dataclass(frozen=True, slots=True)
class EmailVerificationPayload:
    """Validated JWT claims for a single-purpose email confirmation link."""

    user_id: UUID
    email: str
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class PasswordResetPayload:
    """Validated JWT claims for a stateless single-use password reset link."""

    user_id: UUID
    email: str
    password_fingerprint: str
    issued_at: datetime
    expires_at: datetime


class RateLimiterProtocol(Protocol):
    """Contract shared by in-memory and database-backed login rate limiters."""

    def check_allowed(self, identifier: str, *, now: datetime | None = None) -> None: ...
    def record_failure(self, identifier: str, *, now: datetime | None = None) -> None: ...
    def record_success(self, identifier: str) -> None: ...


class LoginRateLimiter:
    """Thread-safe sliding-window brute-force protection for authentication attempts."""

    def __init__(self, *, max_attempts: int = 5, window_seconds: int = 900) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._attempts: dict[str, deque[datetime]] = {}
        self._lock = Lock()

    def _prune(self, key: str, now: datetime) -> deque[datetime]:
        bucket = self._attempts.setdefault(key, deque())
        cutoff = now - timedelta(seconds=self._window_seconds)
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        return bucket

    def check_allowed(self, identifier: str, *, now: datetime | None = None) -> None:
        """Raise RateLimitError if the identifier has exhausted failed attempts."""
        key = identifier.lower().strip()
        ts = now or datetime.now(UTC)
        with self._lock:
            bucket = self._prune(key, ts)
            if len(bucket) >= self._max_attempts:
                oldest = bucket[0]
                retry_after = int(
                    max(
                        1.0, (oldest + timedelta(seconds=self._window_seconds) - ts).total_seconds()
                    )
                )
                raise RateLimitError(retry_after_seconds=retry_after)

    def record_failure(self, identifier: str, *, now: datetime | None = None) -> None:
        """Record a failed login attempt for the identifier."""
        key = identifier.lower().strip()
        ts = now or datetime.now(UTC)
        with self._lock:
            bucket = self._prune(key, ts)
            bucket.append(ts)

    def record_success(self, identifier: str) -> None:
        """Clear failed login history after successful authentication."""
        key = identifier.lower().strip()
        with self._lock:
            self._attempts.pop(key, None)


def password_hash_fingerprint(password_hash: str) -> str:
    """Return a short non-reversible fingerprint used to invalidate reset links after change."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16]


def normalize_nif(raw_nif: str) -> str:
    """Strip formatting characters and uppercase a Spanish NIF/NIE."""
    cleaned = re.sub(r"[\s.\-_/]+", "", raw_nif).upper()
    return cleaned


def is_valid_spanish_nif(raw_nif: str) -> bool:
    """Validate a Spanish DNI/NIF or NIE including the official Modulo-23 control letter."""
    normalized = normalize_nif(raw_nif)
    if not _NIF_PATTERN.match(normalized):
        return False

    first_char = normalized[0]
    numeric_part = (
        _NIE_PREFIX_MAP[first_char] + normalized[1:8]
        if first_char in _NIE_PREFIX_MAP
        else normalized[:8]
    )
    expected_letter = _NIF_CONTROL_LETTERS[int(numeric_part) % 23]
    return normalized[-1] == expected_letter


def validate_spanish_nif(raw_nif: str) -> str:
    """Normalize and strictly validate a Spanish NIF/NIE, raising NIFValidationError if invalid."""
    normalized = normalize_nif(raw_nif)
    if not is_valid_spanish_nif(normalized):
        raise NIFValidationError(
            f"El NIF/NIE '{raw_nif}' no es válido según el algoritmo oficial (módulo 23)."
        )
    return normalized


def mask_nif(nif: str) -> str:
    """Mask middle digits of a NIF/NIE for safe logging and UI display (e.g. 12****78Z)."""
    normalized = normalize_nif(nif)
    if len(normalized) != 9:
        return "***"
    return f"{normalized[:2]}*****{normalized[-2:]}"


def verify_document_nif_ownership(
    authenticated_user_nif: str,
    extracted_document_nif: str | None,
) -> str:
    """Cross-validate that the extracted document NIF matches the authenticated user's NIF.

    Raises:
        NIFValidationError: If the authenticated user's profile NIF is malformed.
        NIFMismatchError: If the document has no NIF or belongs to a different person.
    """
    expected = validate_spanish_nif(authenticated_user_nif)
    if not extracted_document_nif:
        raise NIFMismatchError(
            expected_nif=mask_nif(expected),
            found_nif=None,
            message=(
                "No se ha detectado ningún NIF/NIE del trabajador en el PDF. "
                "Por seguridad, solo se admiten nóminas con NIF/NIE verificable."
            ),
        )

    candidate = normalize_nif(extracted_document_nif)
    if not is_valid_spanish_nif(candidate) or not hmac.compare_digest(expected, candidate):
        raise NIFMismatchError(
            expected_nif=mask_nif(expected),
            found_nif=mask_nif(candidate) if len(candidate) == 9 else candidate,
        )
    return candidate


def hash_password(password: str) -> str:
    """Hash a plaintext password using memory-hard scrypt with a 128-bit random salt."""
    if len(password) < 8:
        raise SecurityError("La contraseña debe tener al menos 8 caracteres.")

    n_param, r_param, p_param = 16384, 8, 1
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n_param,
        r=r_param,
        p=p_param,
        dklen=32,
    )
    return f"scrypt${n_param}${r_param}${p_param}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash in constant time."""
    try:
        scheme, n_str, r_str, p_str, salt_hex, expected_hex = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except (ValueError, TypeError):
        return False


def create_access_token(
    user_id: UUID,
    email: str,
    nif: str,
    *,
    role: str = "user",
    jti: UUID | None = None,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Issue a signed JWT access token bound to an immutable user_id."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=cfg.jwt_access_token_expire_minutes))

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email.lower().strip(),
        "nif": normalize_nif(nif),
        "role": role,
        "purpose": "access",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "iss": "fiscal-payroll-tracker",
        "aud": "authenticated",
    }
    if jti is not None:
        payload["jti"] = str(jti)
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_access_token(
    token: str,
    settings: Settings | None = None,
) -> TokenPayload:
    """Verify and decode a JWT access token into a strictly typed TokenPayload."""
    cfg = settings or get_settings()
    secret = (
        cfg.supabase_jwt_secret
        if cfg.auth_provider == "supabase" and cfg.supabase_jwt_secret
        else cfg.jwt_secret_key
    )
    try:
        decoded: dict[str, Any] = jwt.decode(
            token,
            secret,
            algorithms=[cfg.jwt_algorithm],
            audience="authenticated",
            options={"require": ["sub", "exp", "iat"]},
        )
        if decoded.get("purpose", "access") != "access":
            raise AuthenticationError("Tipo de token inválido para sesión.")
        user_id = UUID(str(decoded["sub"]))
        email = str(decoded.get("email", ""))
        nif = str(decoded.get("nif", ""))
        role = str(decoded.get("role", "user"))
        issued_at = datetime.fromtimestamp(int(decoded["iat"]), tz=UTC)
        expires_at = datetime.fromtimestamp(int(decoded["exp"]), tz=UTC)
        raw_jti = decoded.get("jti")
        parsed_jti = UUID(str(raw_jti)) if raw_jti else None
        return TokenPayload(
            user_id=user_id,
            email=email,
            nif=nif,
            role=role,
            issued_at=issued_at,
            expires_at=expires_at,
            jti=parsed_jti,
        )
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise AuthenticationError("Sesión inválida o expirada. Inicia sesión de nuevo.") from exc


def create_mfa_challenge_token(
    user_id: UUID,
    email: str,
    *,
    settings: Settings | None = None,
    expires_minutes: int = 5,
) -> str:
    """Issue a short-lived MFA challenge token before full session issuance."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=expires_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email.lower().strip(),
        "purpose": "mfa_challenge",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "iss": "fiscal-payroll-tracker",
        "aud": "mfa-challenge",
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_mfa_challenge_token(
    token: str,
    settings: Settings | None = None,
) -> tuple[UUID, str]:
    """Verify and decode a short-lived MFA challenge token into (user_id, email)."""
    cfg = settings or get_settings()
    try:
        decoded: dict[str, Any] = jwt.decode(
            token,
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            audience="mfa-challenge",
            options={"require": ["sub", "email", "purpose", "exp", "iat"]},
        )
        if decoded.get("purpose") != "mfa_challenge":
            raise AuthenticationError("Token MFA inválido.")
        return UUID(str(decoded["sub"])), str(decoded["email"]).lower().strip()
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise AuthenticationError(
            "Desafío 2FA expirado o inválido. Inicia sesión de nuevo."
        ) from exc


def sanitize_upload_filename(raw_name: str | None, *, default: str = "upload.pdf") -> str:
    """Strip directory traversal, control chars, and unsafe characters from upload filenames."""
    base = Path((raw_name or "").replace("\\", "/")).name.strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not cleaned:
        return default
    return cleaned[:120]


def validate_pdf_upload(raw_bytes: bytes, *, max_bytes: int = 10 * 1024 * 1024) -> None:
    """Verify PDF magic header and size bounds before passing bytes to pdfplumber."""
    if not raw_bytes:
        raise SecurityError("El archivo PDF está vacío.")
    if len(raw_bytes) > max_bytes:
        raise SecurityError(
            f"El archivo supera el tamaño máximo permitido ({max_bytes // (1024 * 1024)} MB)."
        )
    if not raw_bytes.lstrip()[:5].startswith(b"%PDF-"):
        raise SecurityError("Archivo rechazado: no tiene cabecera PDF válida (%PDF-).")


def validate_ics_upload(raw_bytes: bytes, *, max_bytes: int = 5 * 1024 * 1024) -> None:
    """Verify iCalendar magic header (BEGIN:VCALENDAR) and size bounds."""
    if not raw_bytes:
        raise SecurityError("El archivo .ics está vacío.")
    if len(raw_bytes) > max_bytes:
        raise SecurityError(
            f"El archivo .ics supera el tamaño máximo permitido ({max_bytes // (1024 * 1024)} MB)."
        )
    text_head = raw_bytes.lstrip()[:256].decode("utf-8", errors="ignore").upper()
    if "BEGIN:VCALENDAR" not in text_head:
        raise SecurityError("Archivo rechazado: no tiene cabecera iCalendar válida (VCALENDAR).")


def create_magic_link_token(
    user_id: UUID,
    email: str,
    *,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Mint a short-lived (15 min) single-use JWT for passwordless email sign-in."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    exp = now + (expires_delta or timedelta(minutes=15))
    payload = {
        "sub": str(user_id),
        "email": email.lower().strip(),
        "purpose": "magic_link",
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return str(jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm))


def decode_magic_link_token(
    token: str, *, settings: Settings | None = None
) -> tuple[UUID, str, str]:
    """Validate a passwordless magic-link JWT and return (user_id, email, jti)."""
    cfg = settings or get_settings()
    try:
        decoded = jwt.decode(
            token,
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["sub", "email", "purpose", "jti", "exp"]},
        )
        if decoded.get("purpose") != "magic_link":
            raise AuthenticationError("Token de acceso inválido.")
        jti = str(UUID(str(decoded["jti"])))
        return UUID(str(decoded["sub"])), str(decoded["email"]).lower().strip(), jti
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise AuthenticationError(
            "El enlace mágico ha expirado o no es válido. Solicita uno nuevo."
        ) from exc


def create_oauth_state_token(nonce: str, *, settings: Settings | None = None) -> str:
    """Create a 10-minute signed OAuth2 anti-CSRF state token."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload = {
        "nonce": nonce,
        "purpose": "oauth_state",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
    }
    return str(jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm))


def decode_oauth_state_token(token: str, *, settings: Settings | None = None) -> str:
    """Validate an OAuth2 anti-CSRF state token and return its nonce."""
    cfg = settings or get_settings()
    try:
        decoded = jwt.decode(
            token,
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            options={"require": ["nonce", "purpose", "exp"]},
        )
        if decoded.get("purpose") != "oauth_state":
            raise AuthenticationError("Estado OAuth inválido.")
        return str(decoded["nonce"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise AuthenticationError("Sesión OAuth expirada. Inténtalo de nuevo.") from exc


def create_email_verification_token(
    user_id: UUID,
    email: str,
    *,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Issue a signed, single-purpose JWT token for confirming a user's email link."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(hours=cfg.email_verification_token_expire_hours))

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email.lower().strip(),
        "purpose": "email_verification",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "iss": "fiscal-payroll-tracker",
        "aud": "email-verification",
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_email_verification_token(
    token: str,
    *,
    settings: Settings | None = None,
) -> EmailVerificationPayload:
    """Verify and decode an email confirmation JWT link token."""
    cfg = settings or get_settings()
    try:
        decoded: dict[str, Any] = jwt.decode(
            token,
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            audience="email-verification",
            options={"require": ["sub", "email", "purpose", "exp", "iat"]},
        )
        if decoded.get("purpose") != "email_verification":
            raise AuthenticationError("El enlace de verificación no es válido.")
        return EmailVerificationPayload(
            user_id=UUID(str(decoded["sub"])),
            email=str(decoded["email"]).lower().strip(),
            issued_at=datetime.fromtimestamp(int(decoded["iat"]), tz=UTC),
            expires_at=datetime.fromtimestamp(int(decoded["exp"]), tz=UTC),
        )
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise AuthenticationError(
            "El enlace de verificación es inválido o ha expirado. Solicita uno nuevo."
        ) from exc


def create_password_reset_token(
    user_id: UUID,
    email: str,
    password_hash: str,
    *,
    settings: Settings | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Issue a signed, stateless single-use password reset JWT (30-min default)."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=30))

    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email.lower().strip(),
        "pwd_fp": password_hash_fingerprint(password_hash),
        "purpose": "password_reset",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "iss": "fiscal-payroll-tracker",
        "aud": "password-reset",
    }
    return jwt.encode(payload, cfg.jwt_secret_key, algorithm=cfg.jwt_algorithm)


def decode_password_reset_token(
    token: str,
    *,
    settings: Settings | None = None,
) -> PasswordResetPayload:
    """Verify and decode a single-use password reset JWT."""
    cfg = settings or get_settings()
    try:
        decoded: dict[str, Any] = jwt.decode(
            token,
            cfg.jwt_secret_key,
            algorithms=[cfg.jwt_algorithm],
            audience="password-reset",
            options={"require": ["sub", "email", "pwd_fp", "purpose", "exp", "iat"]},
        )
        if decoded.get("purpose") != "password_reset":
            raise AuthenticationError("El enlace de recuperación no es válido.")
        return PasswordResetPayload(
            user_id=UUID(str(decoded["sub"])),
            email=str(decoded["email"]).lower().strip(),
            password_fingerprint=str(decoded["pwd_fp"]),
            issued_at=datetime.fromtimestamp(int(decoded["iat"]), tz=UTC),
            expires_at=datetime.fromtimestamp(int(decoded["exp"]), tz=UTC),
        )
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise AuthenticationError(
            "El enlace de recuperación es inválido o ha expirado. Solicita uno nuevo."
        ) from exc


class SupabaseAuthAdapter:
    """Optional Supabase GoTrue REST client for production cloud deployments."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        if not self._settings.supabase_url or not self._settings.supabase_anon_key:
            raise SecurityError(
                "SUPABASE_URL y SUPABASE_ANON_KEY son obligatorios con AUTH_PROVIDER=supabase."
            )
        self._base_url = self._settings.supabase_url.rstrip("/")
        self._headers = {
            "apikey": self._settings.supabase_anon_key,
            "Content-Type": "application/json",
        }

    def sign_up(self, email: str, password: str, full_name: str, nif: str) -> dict[str, Any]:
        """Register a new user in Supabase Auth with NIF metadata."""
        validated_nif = validate_spanish_nif(nif)
        response = httpx.post(
            f"{self._base_url}/auth/v1/signup",
            headers=self._headers,
            json={
                "email": email.lower().strip(),
                "password": password,
                "data": {"full_name": full_name.strip(), "nif": validated_nif},
            },
            timeout=10.0,
        )
        if response.status_code >= 400:
            raise AuthenticationError(f"Error al registrar en Supabase: {response.text}")
        result: dict[str, Any] = response.json()
        return result

    def sign_in(self, email: str, password: str) -> dict[str, Any]:
        """Authenticate an existing user via Supabase password grant."""
        response = httpx.post(
            f"{self._base_url}/auth/v1/token?grant_type=password",
            headers=self._headers,
            json={"email": email.lower().strip(), "password": password},
            timeout=10.0,
        )
        if response.status_code >= 400:
            raise AuthenticationError("Credenciales inválidas en Supabase Auth.")
        result: dict[str, Any] = response.json()
        return result
