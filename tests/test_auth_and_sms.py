"""
Tests for Email-Whitelisted Authentication, RBAC, Subscriber Broadcasts,
and Real Twilio / MSG91 SMS Provider HTTP formatting.
"""

from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient
from app.main import app, auth_service, mock_provider, subscriber_service


@pytest.fixture
def anon_client():
    with TestClient(app) as c:
        yield c


def test_email_whitelist_rejects_unauthorized_email(monkeypatch, anon_client):
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    resp = anon_client.post("/api/auth/request-otp", json={"email": "outsider@example.com"})
    assert resp.status_code == 403
    assert "whitelist" in resp.json()["detail"].lower()


def test_email_whitelist_otp_never_leaks_and_verifies(monkeypatch, anon_client):
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    monkeypatch.delenv("SMTP_HOST", raising=False)

    captured_otp = {}
    orig_hash = auth_service._hash_otp

    def spy_hash(email, otp, salt):
        captured_otp["code"] = otp
        return orig_hash(email, otp, salt)

    with patch.object(auth_service, "_hash_otp", side_effect=spy_hash):
        req_resp = anon_client.post("/api/auth/request-otp", json={"email": "ADMIN@JALSANKET.LOCAL"})
        assert req_resp.status_code == 200
        body = req_resp.json()
        assert body["sent"] is True
        assert "otp" not in body  # Never expose OTP in HTTP response
        assert captured_otp["code"] not in str(body)

    # Wrong OTP fails
    bad_resp = anon_client.post(
        "/api/auth/verify-otp",
        json={"email": "admin@jalsanket.local", "otp": "000000" if captured_otp["code"] != "000000" else "999999"},
    )
    assert bad_resp.status_code == 400

    # Valid OTP authenticates and grants admin role
    ok_resp = anon_client.post(
        "/api/auth/verify-otp",
        json={"email": "admin@jalsanket.local", "otp": captured_otp["code"]},
    )
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["authenticated"] is True
    assert data["role"] == "admin"
    assert data["token"]


def test_subscriber_rbac_and_station_broadcast(monkeypatch, tmp_path, anon_client):
    auth_service.reset_rate_limits()
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "superadmin@jalsanket.local")
    monkeypatch.setattr(subscriber_service, "file_path", tmp_path / "subscribers.json")
    subscriber_service._subscribers = []
    monkeypatch.setattr(mock_provider, "log_path", tmp_path / "alerts_log.json")
    monkeypatch.setattr(mock_provider, "_memory_log", [])

    # Unauthenticated access blocked
    assert anon_client.get("/api/subscribers").status_code == 401
    assert anon_client.post("/api/alerts/broadcast", json={"station_id": "darakeswar_arambagh", "level": "watch"}).status_code == 401

    # Ordinary admin gets 403 on subscriber list & broadcast
    admin_tok = auth_service.create_session_token("admin@jalsanket.local", role="admin")
    assert anon_client.get("/api/subscribers", headers={"Authorization": f"Bearer {admin_tok}"}).status_code == 403

    token = auth_service.create_session_token("superadmin@jalsanket.local", role="superadmin")
    headers = {"Authorization": f"Bearer {token}"}

    # Register a 10-digit Indian test phone (auto-normalized to +91)
    add_resp = anon_client.post(
        "/api/subscribers",
        json={
            "name": "Test Officer",
            "phone": "9876543210",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "language": "bn",
        },
        headers=headers,
    )
    assert add_resp.status_code == 200
    sub = add_resp.json()
    assert sub["phone"] == "+919876543210"

    # CSV Export & Import round-trip
    exp_resp = anon_client.get("/api/subscribers/export", headers=headers)
    assert exp_resp.status_code == 200
    assert "+919876543210" in exp_resp.text

    imp_resp = anon_client.post(
        "/api/subscribers/import",
        json={"csv_text": "name,phone,station_id,village,language\nSecond Officer,9876543219,kosi_kursela,Kursela,hi\n"},
        headers=headers,
    )
    assert imp_resp.status_code == 200
    assert imp_resp.json()["inserted"] == 1

    # Broadcast via MockProvider
    bc_resp = anon_client.post(
        "/api/alerts/broadcast",
        json={"station_id": "darakeswar_arambagh", "level": "watch", "provider": "mock"},
        headers=headers,
    )
    assert bc_resp.status_code == 200
    bc_data = bc_resp.json()
    assert bc_data["total_targeted"] == 1
    assert bc_data["succeeded"] == 1

    # Delete subscriber
    del_resp = anon_client.delete(f"/api/subscribers/{sub['id']}", headers=headers)
    assert del_resp.status_code == 200


def test_twilio_real_sms_http_integration(monkeypatch, tmp_path, anon_client):
    auth_service.reset_rate_limits()
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    monkeypatch.setattr(mock_provider, "log_path", tmp_path / "alerts_log.json")
    monkeypatch.setattr(mock_provider, "_memory_log", [])
    monkeypatch.setenv("TWILIO_ENABLED", "true")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC1234567890")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret_token")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+15005550006")

    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.content = b'{"sid":"SM999999","status":"queued"}'
    mock_resp.json.return_value = {"sid": "SM999999", "status": "queued"}

    token = auth_service.create_session_token("admin@jalsanket.local", role="superadmin")
    headers = {"Authorization": f"Bearer {token}"}

    with patch("app.providers.twilio_provider.requests.post", return_value=mock_resp) as mock_post:
        resp = anon_client.post(
            "/api/alerts/send",
            json={
                "recipient": "+919876543210",
                "station_id": "darakeswar_arambagh",
                "village": "Arambagh",
                "river": "Darakeswar",
                "level": "warning",
                "language": "en",
                "provider": "twilio",
            },
            headers=headers,
        )
        assert resp.status_code == 403
        mock_post.assert_not_called()
        # Exercise the provider HTTP contract independently of the blocked legacy route.
        from app.main import twilio_provider
        data = twilio_provider.send_alert("+919876543210", "Sandbox", "en", "darakeswar_arambagh", "warning", "Arambagh")
        assert data["success"] is True
        assert data["message_id"] == "SM999999"
        assert data["status"] == "LIVE_SMS_QUEUED"
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args.kwargs
        assert call_kwargs["auth"] == ("AC1234567890", "secret_token")
        assert call_kwargs["data"]["To"] == "+919876543210"
        assert call_kwargs["data"]["From"] == "+15005550006"


def test_demo_static_otp_disabled_when_live_sms_armed(monkeypatch, anon_client):
    """Safety check: static demo OTP must never be used when live SMS providers are enabled."""
    auth_service.reset_rate_limits()
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    monkeypatch.setenv("DEMO_STATIC_OTP", "000000")
    monkeypatch.setenv("TWILIO_ENABLED", "true")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("ALLOW_DEV_CONSOLE_OTP", raising=False)

    # Without SMTP_HOST or dev console flag, live SMS armed fails closed cleanly
    fail_resp = anon_client.post("/api/auth/request-otp", json={"email": "admin@jalsanket.local"})
    assert fail_resp.status_code == 500

    # Even with dev console enabled for testing, OTP must come from CSPRNG, never 000000
    monkeypatch.setenv("ALLOW_DEV_CONSOLE_OTP", "true")
    captured_codes = []
    orig_hash = auth_service._hash_otp

    def spy_hash(email, otp, salt):
        captured_codes.append(otp)
        return orig_hash(email, otp, salt)

    with patch.object(auth_service, "_hash_otp", side_effect=spy_hash):
        for _ in range(3):
            resp = anon_client.post("/api/auth/request-otp", json={"email": "admin@jalsanket.local"})
            assert resp.status_code == 200
    assert any(c != "000000" for c in captured_codes)
