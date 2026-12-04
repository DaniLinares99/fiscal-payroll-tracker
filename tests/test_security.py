"""Security tests: NIF/NIE validation, anti-error blocking, JWT, and tenant isolation."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from src.config import Settings
from src.database import DatabaseManager, DuplicateRecordError, PayrollRepository, UserRepository
from src.models import PayrollCreate, UserRegisterSchema
from src.security import (
    AuthenticationError,
    NIFMismatchError,
    NIFValidationError,
    TenantAccessError,
    create_access_token,
    decode_access_token,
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
) -> Iterator[tuple[DatabaseManager, UserRepository, PayrollRepository, Settings]]:
    db_file = tmp_path / "test_multitenant.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        jwt_secret_key="test-secret-key-with-sufficient-entropy-for-hs256!",
    )
    manager = DatabaseManager(settings=settings)
    manager.init_db()
    try:
        yield (
            manager,
            UserRepository(manager, settings=settings),
            PayrollRepository(manager),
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
    isolated_db: tuple[DatabaseManager, UserRepository, PayrollRepository, Settings],
) -> None:
    _, user_repo, payroll_repo, _ = isolated_db

    user_a, _ = user_repo.register_user(
        UserRegisterSchema(
            email="alice@empresa.es",
            password="AlicePassword123!",
            full_name="Alice Pérez",
            nif="12345678Z",
        )
    )
    user_b, _ = user_repo.register_user(
        UserRegisterSchema(
            email="bob@empresa.es",
            password="BobPassword123!",
            full_name="Bob García",
            nif="X1234567L",
        )
    )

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
    assert decode_access_token(token, settings=isolated_db[3]).user_id == user_a.user_id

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


def test_settings_postgres_scheme_normalization() -> None:
    s1 = Settings(database_url="postgres://user:pass@host:5432/db")
    s2 = Settings(database_url="postgresql://user:pass@host:5432/db")
    assert s1.database_url == "postgresql+psycopg://user:pass@host:5432/db"
    assert s2.database_url == "postgresql+psycopg://user:pass@host:5432/db"
    assert s1.is_postgres is True
    assert s1.max_upload_size_bytes == 10 * 1024 * 1024


def test_rls_migration_sql_contains_required_policies() -> None:
    migration_path = Path("migrations/001_initial_schema.sql")
    sql = migration_path.read_text(encoding="utf-8")

    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "CREATE POLICY user_isolation_policy" in sql
    assert "USING (auth.uid() = user_id)" in sql
    assert "prevent_user_id_mutation" in sql
