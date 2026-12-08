"""Tests for bank-grade crypto, 2FA, sessions, on-call auditor, pensions, billing & FastAPI."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from src.api.main import create_app
from src.billing import FeatureGate, verify_lemonsqueezy_signature
from src.config import Settings
from src.crypto import FieldEncryptor, consume_recovery_code, generate_recovery_codes
from src.database import DatabaseManager, PayrollRepository, UserRepository
from src.engine import (
    compare_new_job_offer,
    compute_fiscal_summary,
    estimate_annual_irpf_liability,
)
from src.models import FiscalSummary, PayrollRead, UserProfileRead, UserRegisterSchema
from src.oncall import (
    CalloutReadSchema,
    RateConfigSchema,
    ShiftReadSchema,
    compute_monthly_oncall_audit,
    parse_ics_shifts,
)
from src.pensions import PensionReadSchema, compute_pension_tax_summary
from src.report import generate_annual_fiscal_report_xlsx
from src.security import validate_pdf_upload


@pytest.fixture
def temp_db(tmp_path: Path) -> Iterator[tuple[DatabaseManager, UserRepository, PayrollRepository]]:
    db_file = tmp_path / "commercial.db"
    settings = Settings(
        app_env="test",
        database_url=f"sqlite:///{db_file}",
        jwt_secret_key="test-commercial-secret-key-at-least-32-bytes!",
        require_email_verification=False,
    )
    manager = DatabaseManager(settings=settings)
    manager.init_db()
    yield manager, UserRepository(manager, settings=settings), PayrollRepository(manager)
    manager.dispose()


def test_field_encryptor_key_rotation_and_blind_index() -> None:
    k1 = Fernet.generate_key().decode("ascii")
    k2 = Fernet.generate_key().decode("ascii")
    s_old = Settings(
        data_encryption_keys=k1,
        blind_index_pepper="pepper-secret-1",
        jwt_secret_key="test-commercial-secret-key-at-least-32-bytes!",
    )
    enc_old = FieldEncryptor(s_old)
    ct = enc_old.encrypt("12345678Z")
    idx1 = enc_old.blind_index_nif("12.345.678-z")

    # Rotate to k2 while keeping k1 as fallback
    s_rot = Settings(
        data_encryption_keys=f"{k2},{k1}",
        blind_index_pepper="pepper-secret-1",
        jwt_secret_key="test-commercial-secret-key-at-least-32-bytes!",
    )
    enc_rot = FieldEncryptor(s_rot)
    assert enc_rot.decrypt(ct) == "12345678Z"
    assert enc_rot.blind_index_nif("12345678Z") == idx1


def test_totp_2fa_recovery_and_session_revocation(
    temp_db: tuple[DatabaseManager, UserRepository, PayrollRepository],
) -> None:
    _, user_repo, _ = temp_db
    reg = user_repo.register_user(
        UserRegisterSchema(
            email="sec2fa@empresa.es",
            password="StrongPassword123!",
            full_name="Sec User",
            nif="12345678Z",
        )
    )
    uid = reg.profile.user_id

    secret, uri, qr_svg = user_repo.begin_totp_setup(uid)
    assert "otpauth://totp/" in uri
    assert "<svg" in qr_svg

    code = pyotp.TOTP(secret).now()
    recovery = user_repo.confirm_totp_setup(uid, code)
    assert len(recovery) == 8

    # Verify with TOTP and with single-use recovery code
    assert user_repo.verify_totp_or_recovery(uid, code).user_id == uid
    assert user_repo.verify_totp_or_recovery(uid, recovery[0]).user_id == uid

    # Reusing the same recovery code must fail
    plain_codes, hashed_json = generate_recovery_codes(2)
    ok, rem = consume_recovery_code(plain_codes[0], hashed_json)
    assert ok is True
    ok_again, _ = consume_recovery_code(plain_codes[0], rem)
    assert ok_again is False

    # Revocable sessions
    _, jti1 = user_repo.issue_session(reg.profile, user_agent_hash="ua1")
    _, jti2 = user_repo.issue_session(reg.profile, user_agent_hash="ua2")
    assert user_repo.is_session_active(uid, jti1) is True
    user_repo.revoke_session(uid, jti1)
    assert user_repo.is_session_active(uid, jti1) is False
    assert user_repo.is_session_active(uid, jti2) is True
    assert user_repo.revoke_all_sessions(uid) == 1
    assert user_repo.is_session_active(uid, jti2) is False


def test_oncall_midnight_split_ics_import_and_reconciliation() -> None:
    ics_payload = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        b"BEGIN:VEVENT\r\nUID:shift-001\r\nSUMMARY:Guardia Fin de Semana\r\n"
        b"DTSTART:20261224T180000Z\r\nDTEND:20261226T080000Z\r\nEND:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    imported = parse_ics_shifts(ics_payload, keyword_filter="Guardia")
    assert len(imported) == 1
    assert imported[0].external_uid == "shift-001"

    uid = uuid4()
    shift = ShiftReadSchema(
        id=uuid4(),
        user_id=uid,
        starts_at=imported[0].starts_at,
        ends_at=imported[0].ends_at,
        shift_type="standby",
        source="ics_import",
        external_uid="shift-001",
        notes="Guardia Navidad",
    )
    callout = CalloutReadSchema(
        id=uuid4(),
        user_id=uid,
        shift_id=shift.id,
        starts_at=datetime(2026, 12, 25, 10, 0, tzinfo=UTC),
        ends_at=datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        is_billable_overtime=True,
        resolution_notes="Incident",
    )
    cfg = RateConfigSchema(
        base_annual_salary=Decimal("35200.00"),  # 20.00 EUR/h at 1760h
        annual_convention_hours=Decimal("1760.00"),
        overtime_holiday_multiplier=Decimal("2.00"),
        standby_weekday_rate=Decimal("30.00"),
        standby_saturday_rate=Decimal("45.00"),
        standby_special_holiday_rate=Decimal("90.00"),
    )
    payroll = PayrollRead(
        id=uuid4(),
        user_id=uid,
        company_name="Cloud S.L.",
        company_cif="B12345678",
        employee_nif="12345678Z",
        year=2026,
        month=12,
        is_extra_pay=False,
        gross_salary=Decimal("3000.00"),
        ss_contribution=Decimal("190.00"),
        irpf_rate=Decimal("18.00"),
        irpf_amount=Decimal("540.00"),
        net_salary=Decimal("2270.00"),
        variable_concepts_json=json.dumps([{"label": "ON CALL", "amount": "100.00"}]),
        source_filename="dic.pdf",
        document_sha256="a" * 64,
        created_at=datetime.now(UTC),
    )
    audit = compute_monthly_oncall_audit(
        year=2026,
        month=12,
        config=cfg,
        shifts=[shift],
        callouts=[callout],
        payrolls=[payroll],
        autonomous_region="Madrid",
    )
    # Dec 24 (weekday 30) + Dec 25 (special 90) + Dec 26 (Saturday 45) = 165.00 standby
    # 2h holiday overtime * 20 * 2.0 = 80.00 overtime -> total 245.00 vs 100.00 paid
    assert audit.theoretical_standby_eur == Decimal("165.00")
    assert audit.theoretical_overtime_eur == Decimal("80.00")
    assert audit.status == "UNDERPAID"
    assert audit.discrepancy_eur == Decimal("-145.00")
    assert "145.00" in audit.hr_claim_draft


def test_pension_tax_savings_flexible_pay_offer_and_xlsx() -> None:
    uid = uuid4()
    contribs = [
        PensionReadSchema(
            id=uuid4(),
            user_id=uid,
            fiscal_year=2026,
            contribution_date=date(2026, 6, 1),
            plan_type="individual",
            amount=Decimal("1000.00"),
            provider_name="Indexa",
            notes="",
        )
    ]
    pen = compute_pension_tax_summary(
        fiscal_year=2026,
        contributions=contribs,
        projected_annual_gross=Decimal("45000.00"),
        projected_annual_ss=Decimal("2900.00"),
        autonomous_region="Madrid",
    )
    assert pen.deductible_amount == Decimal("1000.00")
    assert pen.remaining_individual_margin == Decimal("500.00")
    assert pen.estimated_tax_savings_eur > Decimal("250.00")

    # Flexible exempt reduces IRPF liability
    liab_std = estimate_annual_irpf_liability(Decimal("40000.00"), Decimal("2500.00"))
    liab_flex = estimate_annual_irpf_liability(
        Decimal("40000.00"), Decimal("2500.00"), flexible_exempt_total=Decimal("2000.00")
    )
    assert liab_flex < liab_std

    cmp = compare_new_job_offer(
        current_annual_gross=Decimal("40000.00"),
        offer_annual_gross=Decimal("55000.00"),
    )
    assert Decimal(cmp["monthly_net_delta"]) > Decimal("0.00")

    user = UserProfileRead(
        user_id=uid,
        email="x@empresa.es",
        full_name="Test",
        nif="12345678Z",
        annual_payments=12,
        autonomous_region="Madrid",
        created_at=datetime.now(UTC),
    )
    xlsx = generate_annual_fiscal_report_xlsx(
        user,
        compute_fiscal_summary_helper(uid),
        [],
        contribs,
    )
    assert xlsx.startswith(b"PK\x03\x04")


def compute_fiscal_summary_helper(uid: object) -> FiscalSummary:
    return compute_fiscal_summary([], year=2026)


def test_billing_webhook_signature_and_feature_gate(
    temp_db: tuple[DatabaseManager, UserRepository, PayrollRepository],
) -> None:
    db, _, _ = temp_db
    uid = uuid4()
    gate_off = FeatureGate(db, Settings(billing_enabled=False))
    assert gate_off.has_access(uid, "oncall_auditor") is True

    gate_on = FeatureGate(db, Settings(billing_enabled=True))
    assert gate_on.has_access(uid, "oncall_auditor") is False

    body = b'{"meta":{"event_name":"subscription_created"}}'
    sig = hmac.new(b"whsec_test", body, hashlib.sha256).hexdigest()
    assert verify_lemonsqueezy_signature(body, sig, "whsec_test") is True
    assert verify_lemonsqueezy_signature(body, "bad", "whsec_test") is False


def test_validate_pdf_upload_rejects_non_pdf() -> None:
    from src.security import SecurityError

    with pytest.raises(SecurityError):
        validate_pdf_upload(b"<html>not a pdf</html>")
    validate_pdf_upload(b"%PDF-1.7 valid header")


def test_fastapi_endpoints_and_security_headers() -> None:
    app = create_app()
    client = TestClient(app)

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.headers["X-Content-Type-Options"] == "nosniff"
    assert r_health.headers["X-Frame-Options"] == "DENY"

    r_demo = client.get("/api/v1/demo?year=2026")
    assert r_demo.status_code == 200
    data = r_demo.json()
    assert len(data["payrolls"]) == 8
    assert data["oncall_audit"]["status"] == "UNDERPAID"
    assert Decimal(data["oncall_audit"]["theoretical_standby_eur"]) > Decimal("0.00")
    assert Decimal(data["oncall_audit"]["theoretical_overtime_eur"]) > Decimal("0.00")


def test_fastapi_full_authenticated_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "e2e_api.db"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-e2e-api-secret-key-at-least-32-bytes!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("LEMONSQUEEZY_WEBHOOK_SECRET", "whsec_e2e")

    from src.api import deps
    from src.config import get_settings

    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()

    client = TestClient(create_app())

    # 1. Register & authenticate via HttpOnly cookie
    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "apiuser@empresa.es",
            "password": "StrongPassword123!",
            "full_name": "API User",
            "nif": "12345678Z",
            "annual_payments": 12,
            "autonomous_region": "Madrid",
        },
    )
    assert r_reg.status_code == 200
    assert r_reg.json()["user"]["email"] == "apiuser@empresa.es"

    # 2. Me & profile update
    assert client.get("/api/v1/auth/me").status_code == 200
    r_prof = client.patch(
        "/api/v1/auth/profile",
        json={"dependents_count": 1, "is_beckham_regime": False},
    )
    assert r_prof.status_code == 200
    assert r_prof.json()["user"]["dependents_count"] == 1

    # 3. Create, list, update payroll
    r_pay = client.post(
        "/api/v1/payrolls",
        json={
            "company_name": "Tech Iberia S.L.",
            "company_cif": "B12345678",
            "employee_nif": "12345678Z",
            "year": 2026,
            "month": 11,
            "gross_salary": "4000.00",
            "ss_contribution": "250.00",
            "irpf_rate": "20.00",
            "irpf_amount": "800.00",
            "net_salary": "2950.00",
        },
    )
    assert r_pay.status_code == 200
    pid = r_pay.json()["item"]["id"]
    assert len(client.get("/api/v1/payrolls?year=2026").json()["items"]) == 1
    assert (
        client.patch(
            f"/api/v1/payrolls/{pid}",
            json={
                "company_name": "Tech Iberia S.L.",
                "year": 2026,
                "month": 11,
                "gross_salary": "4100.00",
                "ss_contribution": "250.00",
                "irpf_rate": "20.00",
                "irpf_amount": "820.00",
                "net_salary": "3030.00",
            },
        ).status_code
        == 200
    )
    # Partial PATCH updates only is_extra_pay and preserves other fields
    r_extra = client.patch(f"/api/v1/payrolls/{pid}", json={"is_extra_pay": True})
    assert r_extra.status_code == 200
    assert r_extra.json()["item"]["is_extra_pay"] is True
    assert r_extra.json()["item"]["gross_salary"] == "4100.00"
    assert client.patch(f"/api/v1/payrolls/{pid}", json={"is_extra_pay": False}).status_code == 200

    # 4. Pensions & On-Call
    r_pen = client.post(
        "/api/v1/pensions",
        json={
            "fiscal_year": 2026,
            "contribution_date": "2026-11-15",
            "plan_type": "individual",
            "amount": "1200.00",
            "provider_name": "Indexa",
        },
    )
    assert r_pen.status_code == 200
    assert len(client.get("/api/v1/pensions?year=2026").json()["items"]) == 1

    pen_id = r_pen.json()["item"]["id"]
    r_upd = client.put(
        f"/api/v1/pensions/{pen_id}",
        json={
            "fiscal_year": 2026,
            "contribution_date": "2026-11-20",
            "plan_type": "individual",
            "amount": "900.00",
            "provider_name": "MyInvestor",
        },
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["item"]["amount"] == "900.00"
    assert client.put(f"/api/v1/pensions/{uuid4()}", json=r_upd.json()["item"]).status_code in (
        404,
        422,
    )
    assert client.delete(f"/api/v1/pensions/{pen_id}").status_code == 200
    assert client.get("/api/v1/pensions?year=2026").json()["items"] == []
    client.post(
        "/api/v1/pensions",
        json={
            "fiscal_year": 2026,
            "contribution_date": "2026-11-15",
            "plan_type": "individual",
            "amount": "1200.00",
            "provider_name": "Indexa",
        },
    )
    assert (
        client.put("/api/v1/oncall/config", json={"base_annual_salary": "48000.00"}).status_code
        == 200
    )
    r_sh = client.post(
        "/api/v1/oncall/shifts",
        json={
            "starts_at": "2026-11-06T18:00:00Z",
            "ends_at": "2026-11-09T08:00:00Z",
            "shift_type": "standby",
        },
    )
    assert r_sh.status_code == 200
    assert (
        client.post(
            "/api/v1/oncall/shifts",
            json={
                "starts_at": "2026-11-06T18:00:00Z",
                "ends_at": "2026-11-06T17:00:00Z",
                "shift_type": "standby",
            },
        ).status_code
        == 422
    )
    assert client.get("/api/v1/oncall/audit?year=2026&month=11").status_code == 200

    # 5. Fiscal summary, simulator, offer comparator & exports
    assert client.get("/api/v1/fiscal/summary?year=2026").status_code == 200
    assert (
        client.post(
            "/api/v1/fiscal/simulate",
            json={"year": 2026, "salary_change_pct": "10.00"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/fiscal/compare-offer",
            json={"current_annual_gross": "48000.00", "offer_annual_gross": "60000.00"},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/fiscal/report.pdf?year=2026").content.startswith(b"%PDF-")
    assert client.get("/api/v1/fiscal/report.xlsx?year=2026").content.startswith(b"PK\x03\x04")
    assert client.get("/api/v1/fiscal/export.json").status_code == 200

    # 6. Billing status & webhook + logout
    assert client.get("/api/v1/billing/status").json()["billing_enabled"] is False
    uid = r_reg.json()["user"]["user_id"]
    wh_body = json.dumps(
        {
            "meta": {"event_name": "subscription_created", "custom_data": {"user_id": uid}},
            "data": {"id": "sub_1", "attributes": {"customer_id": "cus_1", "status": "active"}},
        }
    ).encode("utf-8")
    wh_sig = hmac.new(b"whsec_e2e", wh_body, hashlib.sha256).hexdigest()
    assert (
        client.post(
            "/api/v1/webhooks/lemonsqueezy",
            content=wh_body,
            headers={"X-Signature": wh_sig},
        ).status_code
        == 200
    )

    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401

    deps.get_db_manager().dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()


def test_fastapi_email_verification_and_password_reset_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "e2e_verify.db"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-verify-secret-key-at-least-32-bytes!!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "true")

    from src.api import deps
    from src.config import get_settings
    from src.security import create_email_verification_token, create_password_reset_token

    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
    client = TestClient(create_app())

    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "verify@empresa.es",
            "password": "InitialPassword123!",
            "full_name": "Verify User",
            "nif": "12345678Z",
            "annual_payments": 12,
            "autonomous_region": "Madrid",
        },
    )
    assert r_reg.status_code == 200
    assert r_reg.json()["requires_verification"] is True
    uid = r_reg.json()["user"]["user_id"]

    # Login blocked before verification
    r_blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "verify@empresa.es", "password": "InitialPassword123!"},
    )
    assert r_blocked.status_code == 403

    # Resend verification (anti-enumeration)
    assert (
        client.post(
            "/api/v1/auth/resend-verification", json={"email": "verify@empresa.es"}
        ).status_code
        == 200
    )

    # Verify email with signed token
    from uuid import UUID

    ver_token = create_email_verification_token(
        user_id=UUID(uid), email="verify@empresa.es", settings=get_settings()
    )
    assert (
        client.post("/api/v1/auth/verify-email", json={"token": ver_token}).json()["verified"]
        is True
    )
    assert (
        client.post("/api/v1/auth/verify-email", json={"token": "invalid-token-value"}).status_code
        == 400
    )

    # Login succeeds now
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "verify@empresa.es", "password": "InitialPassword123!"},
        ).status_code
        == 200
    )

    # Forgot + reset password rotates password & revokes sessions
    assert (
        client.post("/api/v1/auth/forgot-password", json={"email": "verify@empresa.es"}).status_code
        == 200
    )
    with deps.get_db_manager().session() as s:
        from sqlalchemy import select

        from src.models import UserProfile

        u = s.scalar(select(UserProfile).where(UserProfile.email == "verify@empresa.es"))
        assert u is not None
        pwd_hash = u.password_hash

    rst_token = create_password_reset_token(
        user_id=UUID(uid),
        email="verify@empresa.es",
        password_hash=pwd_hash,
        settings=get_settings(),
    )
    assert (
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": rst_token, "new_password": "NewStrongPassword456!"},
        ).json()["reset"]
        is True
    )
    # Single-use: second attempt fails
    assert (
        client.post(
            "/api/v1/auth/reset-password",
            json={"token": rst_token, "new_password": "AnotherPassword789!"},
        ).status_code
        == 400
    )
    # Existing session was revoked
    assert client.get("/api/v1/auth/me").status_code == 401
    # New password works
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "verify@empresa.es", "password": "NewStrongPassword456!"},
        ).status_code
        == 200
    )

    deps.get_db_manager().dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()


def test_oncall_standby_hourly_rate_and_ics_validation() -> None:
    from src.security import SecurityError, validate_ics_upload

    uid = uuid4()
    cfg = RateConfigSchema(standby_hourly_rate=Decimal("4.50"))
    sh = ShiftReadSchema(
        id=uuid4(),
        user_id=uid,
        starts_at=datetime(2026, 11, 6, 18, 0, tzinfo=UTC),
        ends_at=datetime(2026, 11, 6, 22, 0, tzinfo=UTC),
        shift_type="standby",
        source="manual",
        external_uid="",
        notes="",
    )
    audit = compute_monthly_oncall_audit(
        year=2026, month=11, config=cfg, shifts=[sh], callouts=[], payrolls=[]
    )
    assert audit.theoretical_standby_eur == Decimal("18.00")

    with pytest.raises(SecurityError):
        validate_ics_upload(b"NOT A CALENDAR FILE")
    validate_ics_upload(b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR")


def test_oncall_hourly_by_day_mode_and_split_overtime_multipliers() -> None:
    uid = uuid4()
    cfg = RateConfigSchema(
        base_annual_salary=Decimal("40000.00"),
        annual_convention_hours=Decimal("1768.00"),
        overtime_weekday_multiplier=Decimal("1.75"),
        overtime_saturday_multiplier=Decimal("1.75"),
        overtime_holiday_multiplier=Decimal("2.50"),
        standby_billing_mode="hourly",
        standby_weekday_rate=Decimal("3.66"),
        standby_saturday_rate=Decimal("4.50"),
        standby_sunday_holiday_rate=Decimal("4.50"),
        standby_special_holiday_rate=Decimal("9.00"),
    )
    # Standby Fri 2026-12-25 (10h @9.00=90.00) + Sat 2026-12-26 (10h @4.50=45.00)
    shifts = [
        ShiftReadSchema(
            id=uuid4(),
            user_id=uid,
            starts_at=datetime(2026, 12, 25, 13, 0, tzinfo=UTC),  # 14:00 Madrid (10h on Fri 25)
            ends_at=datetime(2026, 12, 26, 9, 0, tzinfo=UTC),  # 10:00 Madrid (10h on Sat 26)
            shift_type="standby",
            source="manual",
            external_uid="",
            notes="",
        )
    ]
    # 2h callout on Sunday 2026-12-27 @ 2.50x + 2h callout on Mon 2026-12-28 @ 1.75x
    callouts = [
        CalloutReadSchema(
            id=uuid4(),
            user_id=uid,
            shift_id=None,
            starts_at=datetime(2026, 12, 27, 10, 0, tzinfo=UTC),
            ends_at=datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
            is_billable_overtime=True,
            resolution_notes="Sunday",
        ),
        CalloutReadSchema(
            id=uuid4(),
            user_id=uid,
            shift_id=None,
            starts_at=datetime(2026, 12, 28, 10, 0, tzinfo=UTC),
            ends_at=datetime(2026, 12, 28, 12, 0, tzinfo=UTC),
            is_billable_overtime=True,
            resolution_notes="Monday",
        ),
    ]
    audit = compute_monthly_oncall_audit(
        year=2026, month=12, config=cfg, shifts=shifts, callouts=callouts, payrolls=[]
    )
    assert audit.theoretical_standby_eur == Decimal("135.00")
    assert audit.overtime_hours == Decimal("4.00")
    # (40000 / 1768) * (2*2.50 + 2*1.75) = 22.624434... * 8.5 = 192.31 EUR
    assert audit.theoretical_overtime_eur == Decimal("192.31")

    # 7-day rotation crossing 8 calendar dates (Dec 7 08:00 -> Dec 14 07:59 Madrid = 167.98h)
    week_shift = ShiftReadSchema(
        id=uuid4(),
        user_id=uid,
        starts_at=datetime(2026, 12, 7, 7, 0, tzinfo=UTC),
        ends_at=datetime(2026, 12, 14, 6, 59, tzinfo=UTC),
        shift_type="standby",
        source="manual",
        external_uid="",
        notes="7-day week",
    )
    week_audit = compute_monthly_oncall_audit(
        year=2026, month=12, config=cfg, shifts=[week_shift], callouts=[], payrolls=[]
    )
    assert week_audit.standby_days == 7
    assert week_audit.standby_hours == Decimal("168.00")


def test_change_password_ics_export_and_spa_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "hardening.db"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-hardening-secret-key-at-least-32-bytes!!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "false")

    from src.api import deps
    from src.config import get_settings

    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
    client = TestClient(create_app())

    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "hardening@empresa.es",
            "password": "FirstPassword123!",
            "full_name": "Hardening User",
            "nif": "12345678Z",
            "annual_payments": 12,
            "autonomous_region": "Madrid",
        },
    )
    assert r_reg.status_code == 200

    # Reject forged .ics upload without BEGIN:VCALENDAR
    r_bad_ics = client.post(
        "/api/v1/oncall/import-ics",
        files={"file": ("evil.ics", b"#!/bin/sh\nrm -rf /", "text/calendar")},
    )
    assert r_bad_ics.status_code == 400

    # Art. 20 GDPR export includes oncall bundle
    r_exp = client.get("/api/v1/fiscal/export.json")
    assert r_exp.status_code == 200
    assert "oncall" in r_exp.json()

    # Change password succeeds and works on re-login
    r_chg = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "FirstPassword123!", "new_password": "RotatedPassword456!"},
    )
    assert r_chg.status_code == 200
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "hardening@empresa.es", "password": "RotatedPassword456!"},
        ).status_code
        == 200
    )

    # SPA refresh fallback serves HTML on app sub-routes and 404 JSON on unknown /api/*
    r_spa = client.get("/dashboard")
    assert r_spa.status_code == 200
    assert "FiscalTracker" in r_spa.text
    assert r_spa.headers.get("cache-control") == "no-store"
    assert client.get("/api/v1/does-not-exist").status_code == 404

    deps.get_db_manager().dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()


def test_oauth_magic_link_sample_csv_and_pwa_icons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "v2_features.db"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-v2-features-secret-key-at-least-32-bytes!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("GOOGLE_API_KEY", "")

    from src.api import deps
    from src.config import get_settings
    from src.security import create_magic_link_token

    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
    client = TestClient(create_app())

    # 1. Auth providers endpoint reflects Google OAuth & Drive Picker config
    r_prov = client.get("/api/v1/auth/providers")
    assert r_prov.status_code == 200
    prov = r_prov.json()
    assert prov["google_enabled"] is True
    assert prov["google_drive_enabled"] is False

    # 2. PWA PNG icons served with image/png
    for icon_path in ("/icon-192.png", "/icon-512.png"):
        r_icon = client.get(icon_path)
        assert r_icon.status_code == 200
        assert r_icon.headers.get("content-type", "").startswith("image/png")

    # 3. Google OAuth user provisioning + 1-step NIF onboarding
    dbm = deps.get_db_manager()
    u_repo = UserRepository(dbm)
    g_user, created = u_repo.get_or_create_google_user(
        google_sub="google-sub-12345",
        email="google.user@empresa.es",
        full_name="Google Test User",
    )
    assert created is True
    assert g_user.oauth_provider == "google"
    assert g_user.nif.startswith("TMP")

    # 4. Magic link request + verify logs in the user
    r_ml = client.post("/api/v1/auth/magic-link", json={"email": "google.user@empresa.es"})
    assert r_ml.status_code == 200
    tok = create_magic_link_token(g_user.user_id, g_user.email)
    r_ver = client.post("/api/v1/auth/magic-link/verify", json={"token": tok})
    assert r_ver.status_code == 200
    assert r_ver.json()["user"]["email"] == "google.user@empresa.es"

    # 5. Complete NIF onboarding so sample payroll matches user's NIF
    r_prof = client.patch(
        "/api/v1/auth/profile",
        json={"nif": "12345678Z", "autonomous_region": "Madrid", "annual_payments": 14},
    )
    assert r_prof.status_code == 200
    assert r_prof.json()["user"]["nif"] == "12345678Z"

    # 6. 1-click sample payroll creation
    r_sample = client.post("/api/v1/payrolls/sample")
    assert r_sample.status_code == 200
    assert r_sample.json()["item"]["company_name"] == "Mi Empresa Ejemplo S.L."

    # 7. Pensions CSV bulk import
    csv_bytes = (
        b"fecha;importe;tipo;descripcion\n"
        b"15/01/2026;125,50;individual;Aportacion Enero\n"
        b"2026-02-15;150.00;company;Plan Empleo\n"
    )
    r_csv = client.post(
        "/api/v1/pensions/import-csv",
        files={"file": ("pensiones.csv", csv_bytes, "text/csv")},
    )
    assert r_csv.status_code == 200
    assert r_csv.json()["imported_count"] == 2

    # 8. On-call audit returns daily_breakdown & demo simulator/offer endpoints use real LIRPF
    r_demo = client.get("/api/v1/demo")
    assert r_demo.status_code == 200
    assert len(r_demo.json()["oncall_audit"]["daily_breakdown"]) > 0

    r_demo_offer = client.post(
        "/api/v1/demo/compare-offer",
        json={"current_annual_gross": "51360", "offer_annual_gross": "150000"},
    )
    assert r_demo_offer.status_code == 200
    assert 30.0 < float(r_demo_offer.json()["comparison"]["offer_effective_rate"]) < 45.0

    r_demo_sim = client.post(
        "/api/v1/demo/simulate",
        json={"year": 2026, "salary_change_pct": "10", "extra_bonus_eur": "3000"},
    )
    assert r_demo_sim.status_code == 200
    assert float(r_demo_sim.json()["simulation"]["simulated_annual_gross"]) > 55000.0

    dbm.dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()


def test_boe_calendar_2026_2027_oncall_holidays_and_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.holidays import CANONICAL_REGIONS, get_holidays_for_region

    # 1. Verify BOE 2026 & 2027 exact regional holiday counts and dates across all 19 CCAA
    non_state_regions = [r for r in CANONICAL_REGIONS if r != "Estatal (Referencia)"]
    assert len(non_state_regions) == 19
    for year in (2026, 2027):
        for region in non_state_regions:
            hols = get_holidays_for_region(year, region)
            expected = 11 if region == "Canarias" else 12
            assert len(hols) == expected, f"{year} {region} returned {len(hols)}"

    mad_2026 = {h.date for h in get_holidays_for_region(2026, "Madrid")}
    assert {date(2026, 5, 2), date(2026, 11, 2), date(2026, 12, 7)}.issubset(mad_2026)

    cat_2026 = {h.date for h in get_holidays_for_region(2026, "Cataluña")}
    assert {date(2026, 4, 6), date(2026, 9, 11), date(2026, 12, 26)}.issubset(cat_2026)
    assert date(2026, 4, 2) not in cat_2026

    gal_2026 = {h.date for h in get_holidays_for_region(2026, "Galicia")}
    assert {date(2026, 3, 19), date(2026, 6, 24), date(2026, 7, 25)}.issubset(gal_2026)

    mad_2027 = {h.date for h in get_holidays_for_region(2027, "Madrid")}
    assert {date(2027, 3, 19), date(2027, 3, 25), date(2027, 8, 16)}.issubset(mad_2027)
    assert date(2027, 5, 3) not in mad_2027

    and_2027 = {h.date for h in get_holidays_for_region(2027, "Andalucía")}
    assert date(2027, 3, 1) in and_2027
    ext_2027 = {h.date for h in get_holidays_for_region(2027, "Extremadura")}
    assert date(2027, 10, 11) in ext_2027
    pv_2027 = {h.date for h in get_holidays_for_region(2027, "País Vasco (Régimen Foral — ref.)")}
    assert date(2027, 10, 7) in pv_2027

    # 2. On-Call audit bills Madrid May 2 regional holiday & May 15 local holiday at holiday rate
    uid = uuid4()
    cfg = RateConfigSchema(
        standby_billing_mode="daily",
        standby_weekday_rate=Decimal("30.00"),
        standby_saturday_rate=Decimal("45.00"),
        standby_sunday_holiday_rate=Decimal("60.00"),
    )
    sh_may2 = ShiftReadSchema(
        id=uuid4(),
        user_id=uid,
        starts_at=datetime(2026, 5, 2, 8, 0, tzinfo=UTC),
        ends_at=datetime(2026, 5, 2, 20, 0, tzinfo=UTC),
        shift_type="standby",
        source="manual",
        external_uid="",
        notes="",
    )
    sh_may15 = ShiftReadSchema(
        id=uuid4(),
        user_id=uid,
        starts_at=datetime(2026, 5, 15, 8, 0, tzinfo=UTC),
        ends_at=datetime(2026, 5, 15, 20, 0, tzinfo=UTC),
        shift_type="standby",
        source="manual",
        external_uid="",
        notes="",
    )
    audit = compute_monthly_oncall_audit(
        year=2026,
        month=5,
        config=cfg,
        shifts=[sh_may2, sh_may15],
        callouts=[],
        payrolls=[],
        autonomous_region="Madrid",
        local_holidays=[(date(2026, 5, 15), "San Isidro")],
    )
    assert audit.theoretical_standby_eur == Decimal("120.00")
    assert any("Madrid" in d["day_type"] for d in audit.daily_breakdown)
    assert any("San Isidro" in d["day_type"] for d in audit.daily_breakdown)

    # 3. API E2E for Demo Calendar, Authenticated Local Holidays (max 2) & .ics export
    db_file = tmp_path / "calendar.db"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-calendar-secret-key-at-least-32-bytes!!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "false")

    from src.api import deps
    from src.config import get_settings

    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
    client = TestClient(create_app())

    r_demo_cal = client.get("/api/v1/demo/holidays?year=2027&region=Madrid")
    assert r_demo_cal.status_code == 200
    assert r_demo_cal.json()["calendar"]["boe_reference"] == "BOE-A-2026-21254"
    assert r_demo_cal.json()["calendar"]["total_holidays"] == 12

    r_demo_ics = client.get("/api/v1/demo/holidays.ics?year=2027&region=Madrid")
    assert r_demo_ics.status_code == 200
    assert "BEGIN:VCALENDAR" in r_demo_ics.text

    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "cal@empresa.es",
            "password": "StrongPassword123!",
            "full_name": "Calendar User",
            "nif": "12345678Z",
            "annual_payments": 12,
            "autonomous_region": "Madrid",
        },
    )
    assert r_reg.status_code == 200

    r_put = client.put(
        "/api/v1/calendar/local-holidays",
        json={
            "year": 2026,
            "holidays": [
                {"holiday_date": "2026-05-15", "name": "San Isidro"},
                {"holiday_date": "2026-11-09", "name": "La Almudena"},
            ],
        },
    )
    assert r_put.status_code == 200
    assert r_put.json()["calendar"]["total_holidays"] == 14
    assert len(r_put.json()["local_holidays"]) == 2

    # Reject wrong year or >2 holidays
    r_bad_yr = client.put(
        "/api/v1/calendar/local-holidays",
        json={"year": 2026, "holidays": [{"holiday_date": "2027-05-15", "name": "Wrong Year"}]},
    )
    assert r_bad_yr.status_code == 400
    r_bad_cnt = client.put(
        "/api/v1/calendar/local-holidays",
        json={
            "year": 2026,
            "holidays": [
                {"holiday_date": "2026-05-15", "name": "H1"},
                {"holiday_date": "2026-11-09", "name": "H2"},
                {"holiday_date": "2026-06-10", "name": "H3"},
            ],
        },
    )
    assert r_bad_cnt.status_code == 422

    r_cal = client.get("/api/v1/calendar/holidays?year=2026")
    assert r_cal.status_code == 200
    assert r_cal.json()["calendar"]["boe_reference"] == "BOE-A-2025-21667"

    r_ics = client.get("/api/v1/calendar/holidays.ics?year=2026")
    assert r_ics.status_code == 200
    assert "San Isidro" in r_ics.text

    deps.get_db_manager().dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
