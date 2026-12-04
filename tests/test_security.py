"""Security tests: NIF/NIE validation, anti-error blocking, JWT, and tenant isolation."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from src.config import Settings
from src.database import (
    AdminRepository,
    DatabaseLoginRateLimiter,
    DatabaseManager,
    DuplicateRecordError,
    PayrollRepository,
    UserRepository,
)
from src.mailer import EmailDeliveryError, EmailService
from src.models import AdminUserSummary, PayrollCreate, PayrollUpdate, UserRegisterSchema
from src.security import (
    AdminAccessError,
    AuthenticationError,
    EmailNotVerifiedError,
    NIFMismatchError,
    NIFValidationError,
    RateLimitError,
    SecurityError,
    TenantAccessError,
    create_access_token,
    create_email_verification_token,
    decode_access_token,
    decode_email_verification_token,
    hash_password,
    is_valid_spanish_nif,
    mask_nif,
    validate_spanish_nif,
    verify_document_nif_ownership,
    verify_password,
)


@pytest.fixture
def isolated_db(
    tmp_path: Path,
) -> Iterator[tuple[DatabaseManager, UserRepository, PayrollRepository, AdminRepository, Settings]]:
    db_file = tmp_path / "test_multitenant.db"
    settings = Settings(
        app_env="test",
        app_base_url="https://fiscal-payroll-tracker.onrender.com",
        database_url=f"sqlite:///{db_file.as_posix()}",
        jwt_secret_key="test-secret-key-with-sufficient-entropy-for-hs256!",
        require_email_verification=True,
        admin_emails="admin@empresa.es",
    )
    manager = DatabaseManager(settings=settings)
    manager.init_db()
    try:
        yield (
            manager,
            UserRepository(manager, settings=settings),
            PayrollRepository(manager),
            AdminRepository(manager),
            settings,
        )
    finally:
        manager.dispose()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12345678Z", "12345678Z"),
        ("12.345.678-z", "12345678Z"),
        ("00000000T", "00000000T"),
        ("X1234567L", "X1234567L"),
        ("x-1234567-l", "X1234567L"),
        ("Y1234567X", "Y1234567X"),
    ],
)
def test_valid_spanish_nif_and_nie(raw: str, expected: str) -> None:
    assert is_valid_spanish_nif(raw) is True
    assert validate_spanish_nif(raw) == expected


@pytest.mark.parametrize(
    "invalid_nif",
    [
        "12345678A",  # Wrong checksum letter (should be Z)
        "B87654321",  # Company CIF, not employee NIF/NIE
        "1234567Z",  # Too short
        "W1234567L",  # Invalid NIE prefix
        "",
    ],
)
def test_invalid_spanish_nif_rejected(invalid_nif: str) -> None:
    assert is_valid_spanish_nif(invalid_nif) is False
    with pytest.raises(NIFValidationError):
        validate_spanish_nif(invalid_nif)


def test_nif_cross_validation_antierror() -> None:
    assert verify_document_nif_ownership("12345678Z", "12.345.678-z") == "12345678Z"

    with pytest.raises(NIFMismatchError) as exc_info:
        verify_document_nif_ownership("12345678Z", "00000000T")
    assert "12*****8Z" in str(exc_info.value)
    assert "00*****0T" in str(exc_info.value)

    with pytest.raises(NIFMismatchError):
        verify_document_nif_ownership("12345678Z", None)

    assert mask_nif("12345678Z") == "12*****8Z"


def test_password_hashing_and_jwt_lifecycle() -> None:
    stored = hash_password("SuperSecure!2025")
    assert stored.startswith("scrypt$")
    assert verify_password("SuperSecure!2025", stored) is True
    assert verify_password("WrongPassword", stored) is False

    settings = Settings(
        app_env="test",
        jwt_secret_key="jwt-unit-test-secret-key-minimum-32-bytes-long!",
    )
    from uuid import uuid4

    uid = uuid4()
    token = create_access_token(uid, "ana@empresa.es", "12345678Z", settings=settings)
    claims = decode_access_token(token, settings=settings)
    assert claims.user_id == uid
    assert claims.email == "ana@empresa.es"
    assert claims.nif == "12345678Z"

    # Expired token must fail
    expired_token = create_access_token(
        uid,
        "ana@empresa.es",
        "12345678Z",
        settings=settings,
        expires_delta=timedelta(seconds=-10),
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(expired_token, settings=settings)

    # Tampered signature must fail
    with pytest.raises(AuthenticationError):
        decode_access_token(f"{token}tampered", settings=settings)


def test_multitenant_isolation_and_foreign_nif_upload_blocked(
    isolated_db: tuple[
        DatabaseManager, UserRepository, PayrollRepository, AdminRepository, Settings
    ],
) -> None:
    _, user_repo, payroll_repo, _, settings = isolated_db

    reg_a = user_repo.register_user(
        UserRegisterSchema(
            email="alice@empresa.es",
            password="AlicePassword123!",
            full_name="Alice Pérez",
            nif="12345678Z",
        )
    )
    reg_b = user_repo.register_user(
        UserRegisterSchema(
            email="bob@empresa.es",
            password="BobPassword123!",
            full_name="Bob García",
            nif="X1234567L",
        )
    )
    user_a = reg_a.profile
    user_b = reg_b.profile
    assert reg_a.requires_verification is True
    assert reg_a.verification_token is not None

    # Unverified user cannot log in until confirming email link
    with pytest.raises(EmailNotVerifiedError):
        user_repo.authenticate_user("alice@empresa.es", "AlicePassword123!")

    verified_a = user_repo.verify_email_token(reg_a.verification_token)
    assert verified_a.is_email_verified is True

    # 1. Alice uploads her own payroll -> allowed
    payroll_a = payroll_repo.create_for_user(
        user_id=user_a.user_id,
        authenticated_user_nif=user_a.nif,
        payload=PayrollCreate(
            company_name="Tech Iberia S.L.",
            employee_nif="12345678Z",
            year=2025,
            month=3,
            gross_salary=Decimal("3200.00"),
            ss_contribution=Decimal("206.40"),
            irpf_rate=Decimal("18.00"),
            irpf_amount=Decimal("576.00"),
            net_salary=Decimal("2417.60"),
        ),
    )
    assert payroll_a.user_id == user_a.user_id

    # 2. Alice attempts to upload Bob's payroll (NIF mismatch) -> BLOCKED!
    with pytest.raises(NIFMismatchError):
        payroll_repo.create_for_user(
            user_id=user_a.user_id,
            authenticated_user_nif=user_a.nif,
            payload=PayrollCreate(
                company_name="Otra Empresa S.A.",
                employee_nif="X1234567L",
                year=2025,
                month=4,
                gross_salary=Decimal("2900.00"),
                ss_contribution=Decimal("187.05"),
                irpf_rate=Decimal("16.00"),
                irpf_amount=Decimal("464.00"),
                net_salary=Decimal("2248.95"),
            ),
        )
    assert len(payroll_repo.list_for_user(user_a.user_id)) == 1

    # 3. Tenant isolation: Bob MUST NOT see, fetch, or delete Alice's payroll
    assert payroll_repo.list_for_user(user_b.user_id) == []
    assert payroll_repo.get_for_user(user_b.user_id, payroll_a.id) is None

    with pytest.raises(TenantAccessError):
        payroll_repo.delete_for_user(user_b.user_id, payroll_a.id)

    # Alice's record remains intact
    assert payroll_repo.get_for_user(user_a.user_id, payroll_a.id) is not None

    # 4. Duplicate registration with existing email/NIF rejected
    with pytest.raises(DuplicateRecordError):
        user_repo.register_user(
            UserRegisterSchema(
                email="alice@empresa.es",
                password="AnotherPassword123!",
                full_name="Duplicate",
                nif="00000000T",
            )
        )

    # 5. Authentication, profile update, available years, and owner delete work cleanly
    auth_profile, token = user_repo.authenticate_user("alice@empresa.es", "AlicePassword123!")
    assert auth_profile.user_id == user_a.user_id
    assert decode_access_token(token, settings=settings).user_id == user_a.user_id

    with pytest.raises(AuthenticationError):
        user_repo.authenticate_user("alice@empresa.es", "WrongPass999!")

    updated = user_repo.update_profile(
        user_a.user_id,
        full_name="Alice Pérez Gómez",
        annual_payments=14,
        autonomous_region="Madrid",
    )
    assert updated.user_id == user_a.user_id
    assert updated.annual_payments == 14
    assert updated.autonomous_region == "Madrid"

    assert payroll_repo.list_available_years(user_a.user_id) == [2025]
    payroll_repo.delete_for_user(user_a.user_id, payroll_a.id)
    assert payroll_repo.list_for_user(user_a.user_id) == []


def test_email_verification_token_separation_and_mailer(
    isolated_db: tuple[
        DatabaseManager, UserRepository, PayrollRepository, AdminRepository, Settings
    ],
) -> None:
    _, user_repo, _, _, settings = isolated_db
    reg = user_repo.register_user(
        UserRegisterSchema(
            email="verify@empresa.es",
            password="VerifyPassword123!",
            full_name="Verify User",
            nif="12345678Z",
        )
    )
    assert reg.verification_token is not None

    # Verification token cannot be abused as an access session token
    with pytest.raises(AuthenticationError):
        decode_access_token(reg.verification_token, settings=settings)

    # Access token cannot be abused as an email verification token
    session_token = create_access_token(
        reg.profile.user_id, str(reg.profile.email), reg.profile.nif, settings=settings
    )
    with pytest.raises(AuthenticationError):
        decode_email_verification_token(session_token, settings=settings)

    # Resend verification token works for unverified account
    _, fresh_token = user_repo.create_resend_verification_token("verify@empresa.es")
    mailer = EmailService(settings=settings)
    dispatch = mailer.send_verification_email(
        recipient_email="verify@empresa.es",
        recipient_name="Verify User",
        verification_token=fresh_token,
    )
    assert dispatch.provider == "dev-preview"
    assert "https://fiscal-payroll-tracker.onrender.com/?verify_token=" in dispatch.verification_url

    # Production without email provider fails safely instead of leaking links
    prod_settings = Settings(app_env="production", resend_api_key="", smtp_host="")
    with pytest.raises(EmailDeliveryError):
        EmailService(settings=prod_settings).send_verification_email(
            recipient_email="verify@empresa.es",
            recipient_name="Verify User",
            verification_token=fresh_token,
        )

    # Expired verification token rejected
    expired_vtoken = create_email_verification_token(
        reg.profile.user_id,
        "verify@empresa.es",
        settings=settings,
        expires_delta=timedelta(seconds=-5),
    )
    with pytest.raises(AuthenticationError):
        user_repo.verify_email_token(expired_vtoken)


def test_rgpd_admin_panel_data_minimization_and_erasure(
    isolated_db: tuple[
        DatabaseManager, UserRepository, PayrollRepository, AdminRepository, Settings
    ],
) -> None:
    _, user_repo, payroll_repo, admin_repo, _ = isolated_db

    admin_reg = user_repo.register_user(
        UserRegisterSchema(
            email="admin@empresa.es",
            password="AdminPassword123!",
            full_name="Admin User",
            nif="00000000T",
        )
    )
    fake_reg = user_repo.register_user(
        UserRegisterSchema(
            email="fake@empresa.es",
            password="FakePassword123!",
            full_name="Fake Account",
            nif="12345678Z",
        )
    )
    assert admin_reg.profile.role == "admin"
    assert fake_reg.profile.role == "user"

    # Regular user CANNOT access RGPD admin repository
    with pytest.raises(AdminAccessError):
        admin_repo.list_users_minimized(fake_reg.profile.user_id)
    with pytest.raises(AdminAccessError):
        admin_repo.get_platform_metrics(fake_reg.profile.user_id)

    # Fake user uploads a payroll
    payroll_repo.create_for_user(
        user_id=fake_reg.profile.user_id,
        authenticated_user_nif=fake_reg.profile.nif,
        payload=PayrollCreate(
            company_name="Secret Salary Corp S.L.",
            employee_nif="12345678Z",
            year=2026,
            month=3,
            gross_salary=Decimal("5000.00"),
            ss_contribution=Decimal("300.00"),
            irpf_rate=Decimal("24.00"),
            irpf_amount=Decimal("1200.00"),
            net_salary=Decimal("3500.00"),
        ),
    )

    # Admin sees ONLY RGPD-minimized metrics & masked NIFs (zero salary fields!)
    metrics = admin_repo.get_platform_metrics(admin_reg.profile.user_id)
    assert metrics.total_users == 2
    assert metrics.total_payrolls_stored == 1

    directory = admin_repo.list_users_minimized(admin_reg.profile.user_id)
    fake_entry = next(u for u in directory if u.user_id == fake_reg.profile.user_id)
    assert isinstance(fake_entry, AdminUserSummary)
    assert fake_entry.masked_nif == "12*****8Z"
    assert fake_entry.payrolls_count == 1
    assert "gross_salary" not in AdminUserSummary.model_fields
    assert "nif" not in AdminUserSummary.model_fields

    # Admin cannot self-delete from admin panel
    with pytest.raises(SecurityError):
        admin_repo.delete_user_account(admin_reg.profile.user_id, admin_reg.profile.user_id)

    # Admin deletes fake account -> cascades payrolls + creates privacy-safe audit log
    admin_repo.delete_user_account(
        actor_user_id=admin_reg.profile.user_id,
        target_user_id=fake_reg.profile.user_id,
        reason="Limpieza cuenta prueba",
    )
    assert user_repo.get_by_id(fake_reg.profile.user_id) is None
    assert payroll_repo.list_for_user(fake_reg.profile.user_id) == []

    logs = admin_repo.list_audit_logs(admin_reg.profile.user_id)
    assert any(log.action == "ADMIN_DELETE_USER" for log in logs)

    # Self-service Art. 17 RGPD deletion works for regular users
    user_self = user_repo.register_user(
        UserRegisterSchema(
            email="selfdelete@empresa.es",
            password="SelfDelete123!",
            full_name="Self Delete",
            nif="X1234567L",
        )
    )
    user_repo.delete_own_account(user_self.profile.user_id)
    assert user_repo.get_by_id(user_self.profile.user_id) is None


def test_login_rate_limiter_and_single_use_password_reset(
    isolated_db: tuple[
        DatabaseManager, UserRepository, PayrollRepository, AdminRepository, Settings
    ],
) -> None:
    _, user_repo, _, _, settings = isolated_db

    reg = user_repo.register_user(
        UserRegisterSchema(
            email="resetme@empresa.es",
            password="OldPassword123!",
            full_name="Reset User",
            nif="12345678Z",
        )
    )
    assert reg.verification_token is not None
    user_repo.verify_email_token(reg.verification_token)

    # Anti-enumeration: unknown email returns None
    assert user_repo.create_password_reset_request("nobody@empresa.es") is None

    # 5 failed logins trigger brute-force RateLimitError on the 6th attempt
    for _ in range(5):
        with pytest.raises(AuthenticationError):
            user_repo.authenticate_user("resetme@empresa.es", "WrongPassword!")
    with pytest.raises(RateLimitError):
        user_repo.authenticate_user("resetme@empresa.es", "OldPassword123!")

    # Single-use password reset rotates password, clears lockout, and invalidates replay
    req = user_repo.create_password_reset_request("resetme@empresa.es")
    assert req is not None
    prof, reset_token = req
    dispatch = EmailService(settings=settings).send_password_reset_email(
        recipient_email=str(prof.email),
        recipient_name=prof.full_name,
        reset_token=reset_token,
    )
    assert "?reset_token=" in dispatch.verification_url

    user_repo.reset_password_with_token(reset_token, "BrandNewPass456!")

    # Replaying the exact same reset token MUST fail (pwd_fp changed!)
    with pytest.raises(AuthenticationError):
        user_repo.reset_password_with_token(reset_token, "ThirdPass789!")

    # New password works immediately and lockout was cleared
    authed, _ = user_repo.authenticate_user("resetme@empresa.es", "BrandNewPass456!")
    assert authed.user_id == reg.profile.user_id


def test_settings_postgres_scheme_normalization() -> None:
    s1 = Settings(database_url="postgres://user:pass@host:5432/db")
    s2 = Settings(database_url="postgresql://user:pass@host:5432/db")
    assert s1.database_url == "postgresql+psycopg://user:pass@host:5432/db"
    assert s2.database_url == "postgresql+psycopg://user:pass@host:5432/db"
    assert s1.is_postgres is True
    assert s1.max_upload_size_bytes == 10 * 1024 * 1024


def test_rls_migration_sql_contains_required_policies() -> None:
    sql_001 = Path("migrations/001_initial_schema.sql").read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in sql_001
    assert "FORCE ROW LEVEL SECURITY" in sql_001
    assert "CREATE POLICY user_isolation_policy" in sql_001
    assert "USING (auth.uid() = user_id)" in sql_001
    assert "prevent_user_id_mutation" in sql_001

    sql_002 = Path("migrations/002_rgpd_admin_and_email_verification.sql").read_text(
        encoding="utf-8"
    )
    assert "is_email_verified" in sql_002
    assert "audit_logs" in sql_002
    assert "FORCE ROW LEVEL SECURITY" in sql_002

    sql_003 = Path("migrations/003_security_lockdown_and_rate_limiter.sql").read_text(
        encoding="utf-8"
    )
    assert "login_attempts" in sql_003
    assert "REVOKE ALL ON TABLE public.payrolls" in sql_003


def test_database_rate_limiter_persists_across_restarts(
    isolated_db: tuple[
        DatabaseManager, UserRepository, PayrollRepository, AdminRepository, Settings
    ],
) -> None:
    db_manager, _, _, _, _ = isolated_db
    limiter_instance_a = DatabaseLoginRateLimiter(db_manager, max_attempts=3, window_seconds=900)
    for _ in range(3):
        limiter_instance_a.record_failure("persist@empresa.es")

    # Simulate a Render restart / cold start with a brand-new limiter instance
    limiter_instance_b = DatabaseLoginRateLimiter(db_manager, max_attempts=3, window_seconds=900)
    with pytest.raises(RateLimitError):
        limiter_instance_b.check_allowed("persist@empresa.es")

    # Clearing on success unlocks across instances too
    limiter_instance_b.record_success("persist@empresa.es")
    limiter_instance_a.check_allowed("persist@empresa.es")


def test_payroll_update_tenant_isolation(
    isolated_db: tuple[
        DatabaseManager, UserRepository, PayrollRepository, AdminRepository, Settings
    ],
) -> None:
    _, user_repo, payroll_repo, _, _ = isolated_db
    owner = user_repo.register_user(
        UserRegisterSchema(
            email="owner@empresa.es",
            password="OwnerPassword123!",
            full_name="Owner User",
            nif="12345678Z",
        )
    )
    intruder = user_repo.register_user(
        UserRegisterSchema(
            email="intruder@empresa.es",
            password="IntruderPassword123!",
            full_name="Intruder User",
            nif="00000000T",
        )
    )
    created = payroll_repo.create_for_user(
        user_id=owner.profile.user_id,
        authenticated_user_nif=owner.profile.nif,
        payload=PayrollCreate(
            company_name="Iberia Tech S.L.",
            employee_nif="12345678Z",
            year=2026,
            month=5,
            gross_salary=Decimal("3000.00"),
            ss_contribution=Decimal("190.00"),
            irpf_rate=Decimal("18.00"),
            irpf_amount=Decimal("540.00"),
            net_salary=Decimal("2270.00"),
        ),
    )

    updated = payroll_repo.update_for_user(
        user_id=owner.profile.user_id,
        payroll_id=created.id,
        payload=PayrollUpdate(
            company_name="Iberia Tech S.L.",
            year=2026,
            month=5,
            is_extra_pay=False,
            gross_salary=Decimal("3200.00"),
            ss_contribution=Decimal("200.00"),
            irpf_rate=Decimal("19.00"),
            irpf_amount=Decimal("608.00"),
            net_salary=Decimal("2392.00"),
        ),
    )
    assert updated.gross_salary == Decimal("3200.00")
    assert updated.net_salary == Decimal("2392.00")

    # Cross-tenant update MUST be blocked
    with pytest.raises(TenantAccessError):
        payroll_repo.update_for_user(
            user_id=intruder.profile.user_id,
            payroll_id=created.id,
            payload=PayrollUpdate(
                company_name="Hacked Corp",
                year=2026,
                month=5,
                is_extra_pay=False,
                gross_salary=Decimal("1.00"),
                ss_contribution=Decimal("0.00"),
                irpf_rate=Decimal("0.00"),
                irpf_amount=Decimal("0.00"),
                net_salary=Decimal("1.00"),
            ),
        )
