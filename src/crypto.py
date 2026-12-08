"""Bank-grade field encryption (MultiFernet), HMAC blind indexing, and TOTP 2FA."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import secrets
from typing import cast

import pyotp
import qrcode
import qrcode.image.svg
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from src.config import Settings, get_settings
from src.security import hash_password, normalize_nif, verify_password


def _derive_fernet_key(seed: str) -> bytes:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


class FieldEncryptor:
    """Authenticated symmetric encryption at rest with MultiFernet key rotation."""

    def __init__(self, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        raw_keys = [k.strip() for k in cfg.data_encryption_keys.split(",") if k.strip()]
        legacy_fernet = Fernet(_derive_fernet_key(f"enc:{cfg.jwt_secret_key}"))
        if raw_keys:
            fernets = [Fernet(k.encode("utf-8")) for k in raw_keys] + [legacy_fernet]
        else:
            fernets = [legacy_fernet]
        self._cipher = MultiFernet(fernets)
        self._pepper = (cfg.blind_index_pepper or f"pepper:{cfg.jwt_secret_key}").encode("utf-8")

    def encrypt(self, plaintext: str) -> str:
        """Encrypt a sensitive string into a URL-safe authenticated ciphertext."""
        return self._cipher.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt an authenticated ciphertext back to plaintext."""
        try:
            return self._cipher.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt protected field with configured keys.") from exc

    def blind_index(self, normalized_value: str) -> str:
        """Return a deterministic HMAC-SHA256 digest for equality lookups without plaintext."""
        return hmac.new(
            self._pepper,
            normalized_value.strip().upper().encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def blind_index_nif(self, raw_nif: str) -> str:
        """Compute deterministic blind index for a Spanish NIF/NIE."""
        return self.blind_index(normalize_nif(raw_nif))


def generate_totp_secret() -> str:
    """Generate a random base32 TOTP secret (160-bit)."""
    return pyotp.random_base32()


def build_totp_provisioning_uri(secret: str, *, email: str, issuer: str = "FiscalTracker") -> str:
    """Build otpauth:// URI for Google Authenticator / Authy / Apple Passwords."""
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=email, issuer_name=issuer)


def build_totp_qr_svg(uri: str) -> str:
    """Render an inline SVG QR code for the TOTP provisioning URI (no Pillow needed)."""
    factory = qrcode.image.svg.SvgPathImage
    img = qrcode.make(uri, image_factory=factory, box_size=8)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def verify_totp_code(secret: str, code: str) -> bool:
    """Verify a 6-digit TOTP code allowing a 30-second clock skew window."""
    cleaned = code.strip().replace(" ", "")
    if not cleaned.isdigit() or len(cleaned) != 6:
        return False
    return bool(pyotp.TOTP(secret).verify(cleaned, valid_window=1))


def generate_recovery_codes(count: int = 8) -> tuple[list[str], str]:
    """Generate single-use 2FA recovery codes and their scrypt-hashed JSON payload."""
    plain_codes: list[str] = []
    hashed_codes: list[str] = []
    for _ in range(count):
        part_a = secrets.token_hex(2).upper()
        part_b = secrets.token_hex(2).upper()
        code = f"{part_a}-{part_b}"
        plain_codes.append(code)
        hashed_codes.append(hash_password(code))
    return plain_codes, json.dumps(hashed_codes)


def consume_recovery_code(candidate: str, stored_hashes_json: str) -> tuple[bool, str]:
    """Check a recovery code against scrypt hashes and burn it if matched."""
    cleaned = candidate.strip().upper()
    try:
        hashes = cast(list[str], json.loads(stored_hashes_json or "[]"))
    except ValueError:
        return False, stored_hashes_json

    for idx, h in enumerate(hashes):
        if verify_password(cleaned, h):
            remaining = [*hashes[:idx], *hashes[idx + 1 :]]
            return True, json.dumps(remaining)
    return False, stored_hashes_json
