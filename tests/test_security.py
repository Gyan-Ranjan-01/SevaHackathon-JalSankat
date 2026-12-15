"""Security, rate-limiting, fail-closed auth config, CSRF, and HTTP header tests."""

import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.db import Database
from app.main import app, auth_service, subscriber_service
from app.services.auth_service import AuthService


def test_production_fails_closed_without_auth_secret(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AUTH_SECRET_KEY", "change-me-to-a-long-random-secret")
    with pytest.raises(RuntimeError):
        AuthService()


def test_otp_rate_limiting_and_xff_spoof_resistance(monkeypatch):
    auth_service.reset_rate_limits()
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    with TestClient(app) as client:
        for i in range(5):
            r = client.post(
                "/api/auth/request-otp",
                json={"email": "admin@jalsanket.local"},
                headers={"X-Forwarded-For": f"10.0.0.{i + 1}"},
            )
            assert r.status_code == 200
        # Rotating X-Forwarded-For must NOT bypass IP or email rate limiting
        blocked = client.post(
            "/api/auth/request-otp",
            json={"email": "admin@jalsanket.local"},
            headers={"X-Forwarded-For": "10.0.0.99"},
        )
        assert blocked.status_code == 429
    auth_service.reset_rate_limits()


def test_otp_brute_force_invalidates_challenge_and_rate_limits(monkeypatch):
    auth_service.reset_rate_limits()
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    monkeypatch.setenv("JALSANKET_DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_STATIC_OTP", "654321")
    with TestClient(app) as client:
        assert client.post("/api/auth/request-otp", json={"email": "admin@jalsanket.local"}).status_code == 200
        # 5 wrong attempts exhaust challenge; 6th returns 403/429
        for _ in range(5):
            r = client.post("/api/auth/verify-otp", json={"email": "admin@jalsanket.local", "otp": "111111"})
            assert r.status_code == 400
        locked = client.post("/api/auth/verify-otp", json={"email": "admin@jalsanket.local", "otp": "654321"})
        assert locked.status_code in (400, 403)
        # Continuing past MAX_VERIFY_ATTEMPTS_PER_WINDOW triggers 429
        for _ in range(3):
            res = client.post("/api/auth/verify-otp", json={"email": "admin@jalsanket.local", "otp": "654321"})
        assert res.status_code == 429
    auth_service.reset_rate_limits()


def test_session_fixation_logout_revocation_and_role_escalation(monkeypatch):
    auth_service.reset_rate_limits()
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "super@jalsanket.local")
    monkeypatch.setenv("JALSANKET_DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_STATIC_OTP", "123456")

    with TestClient(app) as client:
        # Attacker holds old token for admin@jalsanket.local and attempts privilege claim as superadmin
        stale_priv_tok = auth_service.create_session_token("admin@jalsanket.local", role="superadmin")
        assert auth_service.verify_token(stale_priv_tok) is None
        esc_resp = client.get("/api/subscribers", headers={"Authorization": f"Bearer {stale_priv_tok}"})
        assert esc_resp.status_code == 401

        # Valid login issues fresh JTI & revokes any prior cookie token
        old_tok = auth_service.create_session_token("admin@jalsanket.local", role="admin")
        client.cookies.set("jalsanket_session", old_tok)
        assert client.post("/api/auth/request-otp", json={"email": "admin@jalsanket.local"}).status_code == 200
        ver = client.post("/api/auth/verify-otp", json={"email": "admin@jalsanket.local", "otp": "123456"})
        assert ver.status_code == 200
        new_tok = ver.json()["token"]
        assert new_tok != old_tok
        assert auth_service.verify_token(old_tok) is None

        # Logout revokes current token on server side
        assert client.post("/api/auth/logout").status_code == 200
        assert auth_service.verify_token(new_tok) is None
    auth_service.reset_rate_limits()


def test_cookie_csrf_enforcement_and_security_headers(monkeypatch):
    auth_service.reset_rate_limits()
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "super@jalsanket.local")
    with TestClient(app) as client:
        token = auth_service.create_session_token("super@jalsanket.local", role="superadmin")
        client.cookies.set("jalsanket_session", token)
        client.cookies.set("jalsanket_csrf", "csrf-token-xyz")

        # Missing CSRF header with cookie auth -> 403
        bad = client.post(
            "/api/alerts/send",
            json={
                "recipient": "+919876543210",
                "station_id": "darakeswar_arambagh",
                "village": "Arambagh",
                "river": "Darakeswar",
                "level": "watch",
                "language": "en",
                "provider": "mock",
            },
        )
        assert bad.status_code == 403
        assert "csrf" in bad.json()["detail"].lower()

        # Security headers present on HTML/API responses
        res = client.get("/healthz")
        assert res.headers.get("X-Content-Type-Options") == "nosniff"
        assert res.headers.get("X-Frame-Options") == "DENY"
        assert "Content-Security-Policy" in res.headers


def test_xss_csv_injection_and_oversized_payload_defenses(monkeypatch, tmp_path):
    auth_service.reset_rate_limits()
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "super@jalsanket.local")
    monkeypatch.setattr(subscriber_service, "file_path", tmp_path / "subs_sec.json")
    subscriber_service._subscribers = []

    token = auth_service.create_session_token("super@jalsanket.local", role="superadmin")
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # 1. XSS blocked in subscriber name and preview village
        xss_sub = client.post(
            "/api/subscribers",
            json={
                "name": "<script>alert(1)</script>",
                "phone": "+919876543210",
                "station_id": "darakeswar_arambagh",
                "village": "Arambagh",
                "language": "en",
            },
            headers=headers,
        )
        assert xss_sub.status_code == 422

        xss_prev = client.post(
            "/api/alerts/preview",
            json={"level": "watch", "language": "en", "village": "<img src=x onerror=alert(1)>", "river": "Kosi"},
        )
        assert xss_prev.status_code == 422

        # 2. CSV formula injection blocked in create/import & escaped in export
        csv_inj = client.post(
            "/api/subscribers",
            json={
                "name": "=cmd|' /C calc'!A0",
                "phone": "+919876543210",
                "station_id": "darakeswar_arambagh",
                "village": "Arambagh",
                "language": "en",
            },
            headers=headers,
        )
        assert csv_inj.status_code == 422

        # Even if a legacy row starts with '=', export_csv prefixes single-quote
        db = subscriber_service._active_db()
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO subscribers (id, name, phone, station_id, village, language, role_title, opted_out, created_at) "
                "VALUES ('sub_evil', '=HYPERLINK(\"http://evil\")', '+919876543299', 'kosi_kursela', 'Kursela', 'hi', 'Test', 0, '2026-01-01')"
            )
        exp = client.get("/api/subscribers/export", headers=headers)
        assert exp.status_code == 200
        assert "'=HYPERLINK" in exp.text

        # 3. Oversized payload (> 512 KB) returns 413
        huge = json.dumps({"csv_text": "name,phone,station_id,village,language\n" + ("A" * 600_000)})
        big_resp = client.post(
            "/api/subscribers/import",
            content=huge,
            headers={**headers, "Content-Type": "application/json"},
        )
        assert big_resp.status_code == 413


def test_sqlite_persistence_survives_instance_recreation(tmp_path):
    db_file = tmp_path / "restart_check.db"
    db1 = Database(db_file)
    with db1.connect() as conn:
        conn.execute(
            "INSERT INTO forecast_snapshots (snapshot_id, station_id, station_name, issue_date, recorded_at_utc, feed_source, alert_level, jalsanket_3d_json, glofas_3d_json) "
            "VALUES ('s1', 'kosi_kursela', 'Kosi', '2026-12-05', '2026-12-05T00:00:00Z', 'live_api', 'NORMAL', '[]', '[]')"
        )
    # Reopen from cold instance pointing at same SQLite file
    db2 = Database(db_file)
    with db2.connect() as conn:
        row = conn.execute("SELECT snapshot_id, alert_level FROM forecast_snapshots WHERE snapshot_id = 's1'").fetchone()
    assert row is not None and row["alert_level"] == "NORMAL"


def test_vercel_headers_include_x_frame_options():
    config = json.loads(Path("vercel.json").read_text(encoding="utf-8"))
    global_rules = [rule for rule in config.get("headers", []) if rule.get("source") == "/(.*)"]
    assert global_rules, "vercel.json must define global /(.*) header rules"
    headers_map = {h["key"]: h["value"] for rule in global_rules for h in rule.get("headers", [])}
    assert headers_map.get("X-Frame-Options") == "DENY"


def test_vercel_headers_include_hardening_defaults():
    config = json.loads(Path("vercel.json").read_text(encoding="utf-8"))
    global_rules = [rule for rule in config.get("headers", []) if rule.get("source") == "/(.*)"]
    assert global_rules, "vercel.json must define global /(.*) header rules"
    headers_map = {h["key"]: h["value"] for rule in global_rules for h in rule.get("headers", [])}
    csp = headers_map.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert headers_map.get("X-Content-Type-Options") == "nosniff"
    assert headers_map.get("Permissions-Policy") == "geolocation=(), camera=(), microphone=()"
    assert headers_map.get("Referrer-Policy") == "strict-origin-when-cross-origin"


def test_role_promotion_and_persistent_revocation_hardening(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTH_SECRET_KEY", "unit-test-secret-32bytes-minimum-key")
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "promo@jalsanket.local")
    monkeypatch.delenv("SUPERADMIN_WHITELIST_EMAILS", raising=False)

    db_file = tmp_path / "auth_rev.db"
    auth1 = AuthService(db=Database(db_file))

    with pytest.raises(ValueError):
        auth1.create_session_token("promo@jalsanket.local", role="invalid")

    # 1. Forged/unsigned token revocation does not pollute memory or DB
    auth1.revoke_token("eyJqdGkiOiJmYWtlIn0.bad_sig")
    assert auth1._revoked_jtis == {}

    # 2. Role promotion invalidates prior admin token (forces re-authentication)
    admin_tok = auth1.create_session_token("promo@jalsanket.local", role="admin")
    assert auth1.verify_token(admin_tok)["role"] == "admin"
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "promo@jalsanket.local")
    assert auth1.verify_token(admin_tok) is None

    # 3. Revoked token remains revoked across a fresh AuthService(db=...) instance
    super_tok = auth1.create_session_token("promo@jalsanket.local", role="superadmin")
    auth1.revoke_token(super_tok)
    auth2 = AuthService(db=Database(db_file))
    assert auth2.verify_token(super_tok) is None
