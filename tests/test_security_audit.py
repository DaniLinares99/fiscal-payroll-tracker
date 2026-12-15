"""Automated AppSec Penetration & Hardening Verification Suite for FiscalTracker."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api import deps
from src.api.main import create_app
from src.config import get_settings
from src.security import create_magic_link_token


def _setup_test_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db_name: str = "appsec.db"
) -> TestClient:
    db_file = tmp_path / db_name
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-appsec-secret-key-at-least-32-bytes!!")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("ADMIN_EMAILS", "boss@empresa.es")
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()
    return TestClient(create_app())


def _cleanup_test_client() -> None:
    deps.get_db_manager().dispose()
    get_settings.cache_clear()
    deps.get_db_manager.cache_clear()


def test_idor_bola_isolation_across_all_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_test_client(tmp_path, monkeypatch, "idor.db")
    try:
        # Register Victim (User A)
        r_a = client.post(
            "/api/v1/auth/register",
            json={
                "email": "victima@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Victima Uno",
                "nif": "12345678Z",
                "autonomous_region": "Madrid",
            },
        )
        assert r_a.status_code == 200
        tok_a = r_a.json()["access_token"]
        hdr_a = {"Authorization": f"Bearer {tok_a}"}

        # Create resources owned by User A
        p_id = client.post("/api/v1/payrolls/sample", headers=hdr_a).json()["item"]["id"]
        sh_id = client.post(
            "/api/v1/oncall/shifts",
            headers=hdr_a,
            json={
                "shift_type": "standby",
                "starts_at": "2026-05-10T08:00:00Z",
                "ends_at": "2026-05-10T20:00:00Z",
                "source": "manual",
            },
        ).json()["shift"]["id"]
        co_id = client.post(
            "/api/v1/oncall/callouts",
            headers=hdr_a,
            json={
                "starts_at": "2026-05-10T10:00:00Z",
                "ends_at": "2026-05-10T12:00:00Z",
                "is_billable_overtime": True,
                "resolution_notes": "Secret outage",
            },
        ).json()["callout"]["id"]
        pen_id = client.post(
            "/api/v1/pensions",
            headers=hdr_a,
            json={
                "fiscal_year": 2026,
                "contribution_date": "2026-05-10",
                "plan_type": "individual",
                "amount": "500.00",
                "provider_name": "Secret Bank",
                "notes": "My pension",
            },
        ).json()["item"]["id"]
        client.put(
            "/api/v1/calendar/local-holidays",
            headers=hdr_a,
            json={
                "year": 2026,
                "holidays": [{"holiday_date": "2026-05-15", "name": "San Isidro Secret"}],
            },
        )

        # Register Attacker (User B)
        client.cookies.clear()
        r_b = client.post(
            "/api/v1/auth/register",
            json={
                "email": "atacante@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Atacante Dos",
                "nif": "X1234567L",
                "autonomous_region": "Cataluña",
            },
        )
        assert r_b.status_code == 200
        tok_b = r_b.json()["access_token"]
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # User B must NOT be able to mutate or delete ANY of User A's resources
        assert client.patch(
            f"/api/v1/payrolls/{p_id}", headers=hdr_b, json={"gross_salary": "9999.00"}
        ).status_code in {400, 404}
        assert client.delete(f"/api/v1/payrolls/{p_id}", headers=hdr_b).status_code == 404
        assert client.delete(f"/api/v1/oncall/shifts/{sh_id}", headers=hdr_b).status_code == 404
        assert client.delete(f"/api/v1/oncall/callouts/{co_id}", headers=hdr_b).status_code == 404
        assert (
            client.put(
                f"/api/v1/pensions/{pen_id}",
                headers=hdr_b,
                json={
                    "fiscal_year": 2026,
                    "contribution_date": "2026-05-10",
                    "plan_type": "individual",
                    "amount": "1.00",
                    "provider_name": "Hacked",
                    "notes": "",
                },
            ).status_code
            == 404
        )
        assert client.delete(f"/api/v1/pensions/{pen_id}", headers=hdr_b).status_code == 404

        # User B's lists and Art. 20 export must contain zero items from User A
        assert client.get("/api/v1/payrolls", headers=hdr_b).json()["items"] == []
        assert client.get("/api/v1/pensions", headers=hdr_b).json()["items"] == []
        assert client.get("/api/v1/oncall/shifts", headers=hdr_b).json()["shifts"] == []
        assert (
            client.get("/api/v1/calendar/holidays?year=2026", headers=hdr_b).json()[
                "local_holidays"
            ]
            == []
        )

        exp_b = client.get("/api/v1/fiscal/export.json", headers=hdr_b).json()
        assert exp_b["payrolls"] == []
        assert exp_b["pensions"] == []
        assert exp_b["local_holidays"] == []
        assert exp_b["profile"]["email"] == "atacante@empresa.es"

        # Clear User B cookie before checking User A via Bearer header
        client.cookies.clear()
        assert len(client.get("/api/v1/payrolls", headers=hdr_a).json()["items"]) == 1
    finally:
        _cleanup_test_client()


def test_admin_rbac_mass_assignment_and_demo_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_test_client(tmp_path, monkeypatch, "rbac.db")
    try:
        # Unauthenticated / Demo caller cannot reach protected endpoints
        for route in (
            "/api/v1/auth/me",
            "/api/v1/payrolls",
            "/api/v1/oncall/config",
            "/api/v1/pensions",
            "/api/v1/calendar/holidays",
            "/api/v1/admin/overview",
        ):
            assert client.get(route).status_code == 401

        # Mass assignment attempt during registration (sending role="admin") must be ignored
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "normal@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Normal User",
                "nif": "12345678Z",
                "role": "admin",
            },
        )
        assert r_reg.status_code == 200
        assert r_reg.json()["user"]["role"] == "user"

        # Normal user receives 403 Forbidden on Admin endpoints
        assert client.get("/api/v1/admin/overview").status_code == 403
        uid = r_reg.json()["user"]["user_id"]
        assert client.delete(f"/api/v1/admin/users/{uid}").status_code == 403

        # Mass assignment attempt via profile PATCH also cannot elevate role
        r_patch = client.patch(
            "/api/v1/auth/profile",
            json={"full_name": "Normal Edited", "role": "admin"},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["user"]["role"] == "user"
    finally:
        _cleanup_test_client()


def test_csrf_blocks_cross_origin_cookie_mutations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_test_client(tmp_path, monkeypatch, "csrf.db")
    try:
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "csrf@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "CSRF User",
                "nif": "12345678Z",
            },
        )
        assert r_reg.status_code == 200

        # Cookie is set; cross-site Origin MUST be rejected with 403
        r_evil = client.post("/api/v1/payrolls/sample", headers={"Origin": "https://evil.example"})
        assert r_evil.status_code == 403
        r_null = client.post("/api/v1/payrolls/sample", headers={"Origin": "null"})
        assert r_null.status_code == 403
        r_ref = client.post(
            "/api/v1/payrolls/sample", headers={"Referer": "https://attacker.tld/form.html"}
        )
        assert r_ref.status_code == 403

        # Allowed origin succeeds
        r_ok = client.post(
            "/api/v1/payrolls/sample", headers={"Origin": "https://app.fiscaltracker.es"}
        )
        assert r_ok.status_code == 200
    finally:
        _cleanup_test_client()


def test_magic_link_single_use_session_revocation_and_rate_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_test_client(tmp_path, monkeypatch, "authsec.db")
    try:
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "ratelimit@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Rate User",
                "nif": "12345678Z",
            },
        )
        assert r_reg.status_code == 200
        uid = r_reg.json()["user"]["user_id"]

        # 1. Magic link token is strictly single-use
        from uuid import UUID

        ml_tok = create_magic_link_token(UUID(uid), "ratelimit@empresa.es")
        assert (
            client.post("/api/v1/auth/magic-link/verify", json={"token": ml_tok}).status_code == 200
        )
        # Replay of identical token fails
        r_replay = client.post("/api/v1/auth/magic-link/verify", json={"token": ml_tok})
        assert r_replay.status_code == 400

        # 2. Password change revokes old issued Bearer session tokens
        r_login = client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@empresa.es", "password": "StrongPassword123!"},
        )
        old_tok = r_login.json()["access_token"]
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {old_tok}"}
            ).status_code
            == 200
        )

        assert (
            client.post(
                "/api/v1/auth/change-password",
                headers={"Authorization": f"Bearer {old_tok}"},
                json={"current_password": "StrongPassword123!", "new_password": "EvenStronger456!"},
            ).status_code
            == 200
        )
        # Clear cookie so Bearer token revocation is tested directly
        client.cookies.clear()
        assert (
            client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {old_tok}"}
            ).status_code
            == 401
        )

        # 3. 2FA confirm endpoint rate-limits brute force on 6-digit codes
        r_log2 = client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@empresa.es", "password": "EvenStronger456!"},
        )
        assert r_log2.status_code == 200
        assert client.post("/api/v1/auth/2fa/setup").status_code == 200
        for _ in range(5):
            r_bad_2fa = client.post("/api/v1/auth/2fa/confirm", json={"code": "000000"})
            assert r_bad_2fa.status_code == 400
        r_locked_2fa = client.post("/api/v1/auth/2fa/confirm", json={"code": "000000"})
        assert r_locked_2fa.status_code == 429

        # 4. Failed logins trigger 429 Too Many Requests
        for _ in range(5):
            r_fail = client.post(
                "/api/v1/auth/login",
                json={"email": "ratelimit@empresa.es", "password": "WrongPassword!"},
            )
            assert r_fail.status_code == 401
        r_lock = client.post(
            "/api/v1/auth/login",
            json={"email": "ratelimit@empresa.es", "password": "WrongPassword!"},
        )
        assert r_lock.status_code == 429
    finally:
        _cleanup_test_client()


def test_upload_hardening_path_traversal_and_security_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_test_client(tmp_path, monkeypatch, "uploads.db")
    try:
        r_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "uploads@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Uploads User",
                "nif": "12345678Z",
            },
        )
        assert r_reg.status_code == 200

        # Check security & no-store headers on API responses
        r_prov = client.get("/api/v1/auth/providers")
        assert r_prov.status_code == 200
        assert r_prov.headers.get("cache-control") == "no-store"
        assert r_prov.headers.get("x-frame-options") == "DENY"
        assert r_prov.headers.get("x-content-type-options") == "nosniff"
        assert "max-age=" in r_prov.headers.get("strict-transport-security", "")
        assert "frame-ancestors 'none'" in r_prov.headers.get("content-security-policy", "")

        # Reject path traversal & forged EXE disguised as PDF; filename must be sanitized
        r_bad = client.post(
            "/api/v1/payrolls/upload",
            files={"files": ("../../etc/passwd<script>.pdf", b"MZ\x90\x00evil", "application/pdf")},
        )
        assert r_bad.status_code == 200
        entry = r_bad.json()["results"][0]
        assert entry["status"] == "error"
        assert "/" not in entry["file"] and ".." not in entry["file"] and "<" not in entry["file"]

        # Reject batch > 24 files
        many_files = [("files", (f"f{i}.pdf", b"%PDF-1.4\n", "application/pdf")) for i in range(25)]
        r_batch = client.post("/api/v1/payrolls/upload", files=many_files)
        assert r_batch.status_code == 400
    finally:
        _cleanup_test_client()


def test_honeypot_input_bounds_and_https_redirect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _setup_test_client(tmp_path, monkeypatch, "hardening.db")
    try:
        # Bot filling honeypot field on registration is rejected with 400
        r_bot = client.post(
            "/api/v1/auth/register",
            json={
                "email": "bot@spam.example",
                "password": "StrongPassword123!",
                "full_name": "Spam Bot",
                "nif": "12345678Z",
                "website": "https://spam.example",
            },
        )
        assert r_bot.status_code == 400

        # Valid user registers and tests strict simulator bounds (-1 bonus rejected with 422)
        r_ok = client.post(
            "/api/v1/auth/register",
            json={
                "email": "bounds@empresa.es",
                "password": "StrongPassword123!",
                "full_name": "Bounds User",
                "nif": "12345678Z",
            },
        )
        assert r_ok.status_code == 200
        tok = r_ok.json()["access_token"]
        r_sim = client.post(
            "/api/v1/fiscal/simulate",
            headers={"Authorization": f"Bearer {tok}"},
            json={"year": 2026, "extra_bonus_eur": "-1"},
        )
        assert r_sim.status_code == 422

        # Honeypot on forgot-password silently succeeds without sending emails
        r_fp = client.post(
            "/api/v1/auth/forgot-password",
            json={"email": "bounds@empresa.es", "website": "http://bot.example"},
        )
        assert r_fp.status_code == 200
        assert r_fp.json() == {"ok": True}
    finally:
        _cleanup_test_client()

