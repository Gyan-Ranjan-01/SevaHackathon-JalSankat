"""
Comprehensive tests for JalSanket Backend Hardening, Bug Fixes, RBAC,
and Admin Extra Powers (with full tmp_path persistence isolation).
"""

import concurrent.futures
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.db import Database
from app.main import (
    advisory_service,
    alert_service,
    app,
    auth_service,
    mock_provider,
    msg91_provider,
    observed_service,
    open_meteo_client,
    policy_service,
    snapshot_service,
    station_service,
    subscriber_service,
    twilio_provider,
    verification_service,
)
import app.main as main_mod


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    """Isolates SQLite DB and in-memory state per test."""
    test_db = Database(tmp_path / "test_unified.db")
    monkeypatch.setenv("JALSANKET_DB_PATH", str(tmp_path / "test_unified.db"))
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local,admin2@jalsanket.local")
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "superadmin@jalsanket.local")
    monkeypatch.delenv("TWILIO_ENABLED", raising=False)
    monkeypatch.delenv("MSG91_ENABLED", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)

    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(auth_service, "db", test_db)
    monkeypatch.setattr(advisory_service, "_db", test_db)
    monkeypatch.setattr(advisory_service, "file_path", advisory_service._DEFAULT_FILE_PATH)
    monkeypatch.setattr(subscriber_service, "_db", test_db)
    monkeypatch.setattr(subscriber_service, "file_path", subscriber_service._DEFAULT_FILE_PATH)
    monkeypatch.setattr(snapshot_service, "_db", test_db)
    monkeypatch.setattr(snapshot_service, "file_path", snapshot_service._DEFAULT_FILE_PATH)
    monkeypatch.setattr(mock_provider, "_db", test_db)
    monkeypatch.setattr(mock_provider, "log_path", mock_provider._DEFAULT_LOG_PATH)
    monkeypatch.setattr(policy_service, "_db", test_db)
    policy_service._ensure_default_policy()
    monkeypatch.setattr(verification_service, "_db", test_db)
    monkeypatch.setattr(observed_service, "_db", test_db)
    monkeypatch.setattr(station_service, "_db", test_db)
    auth_service.reset_rate_limits()

    saved_cache = {k: dict(v) for k, v in open_meteo_client._cache.items()}
    saved_errors = dict(open_meteo_client._last_errors)
    saved_revoked = dict(auth_service._revoked_jtis)
    saved_challenges = dict(auth_service._otp_challenges)

    with TestClient(app) as client:
        yield client, tmp_path

    open_meteo_client._cache = saved_cache
    open_meteo_client._last_errors = saved_errors
    auth_service._revoked_jtis = saved_revoked
    auth_service._otp_challenges = saved_challenges


def _admin_headers(email: str = "admin@jalsanket.local") -> dict:
    token = auth_service.create_session_token(email, role="admin")
    return {"Authorization": f"Bearer {token}"}


def _superadmin_headers(email: str = "superadmin@jalsanket.local") -> dict:
    token = auth_service.create_session_token(email, role="superadmin")
    return {"Authorization": f"Bearer {token}"}


def _fake_open_meteo_responses(today_str: str):
    start_dt = datetime.strptime(today_str, "%Y-%m-%d") - timedelta(days=20)
    times = [(start_dt + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(28)]
    q_vals = [120.0 + i * 2.0 for i in range(28)]
    r_vals = [4.0 for _ in range(28)]
    flood_resp = MagicMock()
    flood_resp.status_code = 200
    flood_resp.json.return_value = {
        "daily": {
            "time": times,
            "river_discharge": q_vals,
            "river_discharge_median": q_vals,
            "river_discharge_p25": [v * 0.9 for v in q_vals],
            "river_discharge_p75": [v * 1.1 for v in q_vals],
        }
    }
    rain_resp = MagicMock()
    rain_resp.status_code = 200
    rain_resp.json.return_value = {
        "daily": {
            "time": times,
            "precipitation_sum": r_vals,
        }
    }
    return flood_resp, rain_resp


def test_public_alert_log_masks_phone_and_redacts_pii_metadata(isolated_env):
    client, _ = isolated_env
    headers = _superadmin_headers()

    sub_resp = client.post(
        "/api/subscribers",
        json={
            "name": "Priya Officer",
            "phone": "9876543210",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "language": "bn",
        },
        headers=headers,
    )
    assert sub_resp.status_code == 200
    sub_id = sub_resp.json()["id"]

    send_resp = client.post(
        "/api/alerts/send",
        json={
            "recipient": sub_id,
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "river": "Darakeswar",
            "level": "warning",
            "language": "bn",
            "provider": "mock",
        },
        headers=headers,
    )
    assert send_resp.status_code == 200

    # Public viewer: masked recipient + no operator email or subscriber PII
    pub = client.get("/api/alerts/log?limit=10").json()
    assert pub["count"] == 1
    assert pub["total_matching"] == 1
    entry = pub["logs"][0]
    assert "****" in entry["recipient"]
    assert "metadata" not in entry
    assert "dispatched_by" not in entry

    # Public cannot enumerate phone numbers via search query
    probe = client.get("/api/alerts/log?q=9876543210").json()
    assert probe["count"] == 0

    # Admin sees unmasked phone + full metadata
    adm = client.get("/api/alerts/log?q=9876543210", headers=headers).json()
    assert adm["count"] == 1
    assert adm["logs"][0]["recipient"] == "+919876543210"
    assert adm["logs"][0]["metadata"]["dispatched_by"] == "superadmin@jalsanket.local"
    assert adm["logs"][0]["metadata"]["subscriber_name"] == "Priya Officer"


def test_logout_revokes_token_and_missing_role_defaults_public(isolated_env):
    client, _ = isolated_env
    t1 = auth_service.create_session_token("superadmin@jalsanket.local", role="superadmin")
    t2 = auth_service.create_session_token("superadmin@jalsanket.local", role="superadmin")

    me_before = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t1}"}).json()
    assert me_before["authenticated"] is True
    assert me_before["expires_at"] is not None
    assert "dispatch_alerts" in me_before["capabilities"]

    logout_resp = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {t1}"})
    assert logout_resp.status_code == 200

    # t1 is revoked everywhere, t2 stays valid
    assert client.get("/api/subscribers", headers={"Authorization": f"Bearer {t1}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {t1}"}).json()["authenticated"] is False
    assert client.get("/api/subscribers", headers={"Authorization": f"Bearer {t2}"}).status_code == 200

    # Missing or malformed role claim must be rejected cleanly
    with pytest.raises(ValueError):
        auth_service.create_session_token("admin@jalsanket.local", role="")


def test_otp_lockout_after_five_invalid_attempts(isolated_env, monkeypatch):
    client, _ = isolated_env
    monkeypatch.setenv("DEMO_STATIC_OTP", "123456")

    req_resp = client.post("/api/auth/request-otp", json={"email": "admin@jalsanket.local"})
    assert req_resp.status_code == 200

    for attempt in range(5):
        bad = client.post("/api/auth/verify-otp", json={"email": "admin@jalsanket.local", "otp": "999999"})
        assert bad.status_code == 400, f"Expected 400 on attempt {attempt + 1}"
        if attempt == 4:
            assert "too many" in bad.json()["detail"].lower()

    # Even valid OTP fails afterward until a new OTP is requested
    after = client.post("/api/auth/verify-otp", json={"email": "admin@jalsanket.local", "otp": "123456"})
    assert after.status_code == 400


def test_cors_does_not_allow_arbitrary_origin_with_credentials(isolated_env):
    client, _ = isolated_env
    evil = client.options(
        "/api/stations",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert evil.headers.get("access-control-allow-origin") != "*"
    assert evil.headers.get("access-control-allow-origin") != "https://evil.example"

    good = client.options(
        "/api/stations",
        headers={"Origin": "http://localhost:8000", "Access-Control-Request-Method": "GET"},
    )
    assert good.headers.get("access-control-allow-origin") == "http://localhost:8000"


def test_input_validation_and_error_handling_fixes(isolated_env, monkeypatch):
    client, _ = isolated_env
    headers = _superadmin_headers()

    # Unknown provider rejected cleanly (422 schema validation)
    bad_prov = client.post(
        "/api/alerts/send",
        json={
            "recipient": "+919876543210",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "river": "Darakeswar",
            "level": "watch",
            "language": "en",
            "provider": "twillio",
        },
        headers=headers,
    )
    assert bad_prov.status_code == 400

    # Unknown station rejected with 404 on /alerts/send
    bad_st = client.post(
        "/api/alerts/send",
        json={
            "recipient": "+919876543210",
            "station_id": "nonexistent_station",
            "village": "Arambagh",
            "river": "Darakeswar",
            "level": "watch",
            "language": "en",
            "provider": "mock",
        },
        headers=headers,
    )
    assert bad_st.status_code == 404

    # Invalid subscriber language rejected (422), duplicate phone+station rejected (400)
    bad_lang = client.post(
        "/api/subscribers",
        json={
            "name": "Officer A",
            "phone": "9876543210",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "language": "klingon",
        },
        headers=headers,
    )
    assert bad_lang.status_code in (400, 422)

    ok_sub = client.post(
        "/api/subscribers",
        json={
            "name": "Officer A",
            "phone": "9876543210",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "language": "hi",
        },
        headers=headers,
    )
    assert ok_sub.status_code == 200
    dup_sub = client.post(
        "/api/subscribers",
        json={
            "name": "Officer A Duplicate",
            "phone": "+919876543210",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "language": "hi",
        },
        headers=headers,
    )
    assert dup_sub.status_code == 400

    # Twilio HTTP failure returns standardized DELIVERY_FAILED shape; public route blocks live twilio with 403
    monkeypatch.setenv("TWILIO_ENABLED", "true")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC123")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+15005550006")
    fail_resp = MagicMock()
    fail_resp.status_code = 500
    fail_resp.content = b'{"message":"Twilio upstream error"}'
    fail_resp.json.return_value = {"message": "Twilio upstream error"}
    with patch("app.providers.twilio_provider.requests.post", return_value=fail_resp):
        send_fail = client.post(
            "/api/alerts/send",
            json={
                "recipient": "9876543210",
                "station_id": "darakeswar_arambagh",
                "village": "Arambagh",
                "river": "Darakeswar",
                "level": "warning",
                "language": "en",
                "provider": "twilio",
            },
            headers=headers,
        )
        assert send_fail.status_code == 403
        body = twilio_provider.send_alert("+919876543210", "Flood test", "en", "darakeswar_arambagh", "warning", "Arambagh")
        assert body["success"] is False
        assert body["status"] == "DELIVERY_FAILED"
        assert body["recipient"] == "+919876543210"
        assert body["segments"] >= 1

    # Empty upstream daily.time returns 502 (not 404) and preserves cache
    open_meteo_client._cache.clear()
    empty_om = MagicMock()
    empty_om.status_code = 200
    empty_om.json.return_value = {"daily": {"time": []}}
    with patch("app.services.open_meteo_client.requests.get", return_value=empty_om):
        live_err = client.get("/api/station/darakeswar_arambagh/live")
        assert live_err.status_code == 502

    # Replay rejects non-YYYY-MM-DD timestamps cleanly with 400
    bad_replay = client.get("/api/station/darakeswar_arambagh/replay?asof=2021-08-01T12:00:00")
    assert bad_replay.status_code == 400

    # Localized 0-24h window without "0" in text still localizes in Hindi/Bengali
    rendered = alert_service.render("watch", "bn", "Arambagh", "Darakeswar", window="Within next 24 hours")
    assert "২৪ ঘণ্টা" in rendered["rendered_text"]


def test_admin_live_feed_force_refresh(isolated_env):
    client, _ = isolated_env
    assert client.post("/api/admin/feeds/refresh", json={}).status_code == 401

    headers = _admin_headers()
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    flood_resp, rain_resp = _fake_open_meteo_responses(today_str)

    # Pre-seed fresh cache with older timestamp to confirm force_refresh bypasses it
    st = station_service.get_station("darakeswar_arambagh")
    fkey = f"flood_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7"
    rkey = f"rain_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7"
    open_meteo_client._set_cache(fkey, flood_resp.json())
    open_meteo_client._set_cache(rkey, rain_resp.json())
    open_meteo_client._cache[fkey]["timestamp"] -= 600
    open_meteo_client._cache[rkey]["timestamp"] -= 600

    with patch("app.services.open_meteo_client.requests.get", side_effect=[flood_resp, rain_resp, flood_resp]) as mock_get:
        resp = client.post(
            "/api/admin/feeds/refresh",
            json={"station_id": "darakeswar_arambagh"},
            headers=headers,
        )
        assert resp.status_code == 200
        assert mock_get.call_count >= 2
        data = resp.json()
        assert data["count"] == 1
        assert data["results"][0]["flood_source"] == "live_api"

    # Unknown station returns 404
    assert client.post("/api/admin/feeds/refresh", json={"station_id": "missing"}, headers=headers).status_code == 404


def test_advisories_override_preserves_model_honesty_and_history(isolated_env):
    client, _ = isolated_env
    headers = _admin_headers()

    payload = {
        "station_id": "darakeswar_arambagh",
        "override_level": "WARNING",
        "headline": "DVC Gate Release Advisory",
        "message": "Physical CWC field report indicates downstream rise.",
        "source_reference": "CWC Gauge / DVC Control",
        "expires_in_hours": 12,
    }
    assert client.post("/api/admin/advisories", json=payload).status_code == 401
    assert client.get("/api/admin/advisories/history").status_code == 401

    created = client.post("/api/admin/advisories", json=payload, headers=headers)
    assert created.status_code == 200
    adv = created.json()
    assert adv["override_level"] == "WARNING"
    assert adv["issued_by"] == "admin@jalsanket.local"

    # Public active advisories lists it without leaking issued_by PII
    pub_advs = client.get("/api/advisories").json()
    assert pub_advs["count"] == 1
    assert "issued_by" not in pub_advs["advisories"][0]

    # /live attaches operator_override + effective_level while keeping raw model alert honest
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    flood_resp, rain_resp = _fake_open_meteo_responses(today_str)
    st = station_service.get_station("darakeswar_arambagh")
    open_meteo_client._set_cache(f"flood_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7", flood_resp.json())
    open_meteo_client._set_cache(f"rain_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7", rain_resp.json())

    live_data = client.get("/api/station/darakeswar_arambagh/live").json()
    assert live_data["alert"]["level"] == "NORMAL"
    assert live_data["effective_level"] == "WARNING"
    assert live_data["operator_override"]["headline"] == "DVC Gate Release Advisory"

    # Clear override & verify audit history records issued + cleared
    del_resp = client.delete("/api/admin/advisories/darakeswar_arambagh", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["cleared"] is True

    live_after = client.get("/api/station/darakeswar_arambagh/live").json()
    assert live_after["operator_override"] is None
    assert live_after["effective_level"] == "NORMAL"

    hist = client.get("/api/admin/advisories/history", headers=headers).json()["history"]
    events = [h["action"] for h in hist]
    assert "cleared" in events and "issued" in events


def test_subscriber_patch_search_and_multi_station_broadcast_dry_run(isolated_env):
    client, _ = isolated_env
    headers = _superadmin_headers()
    admin_headers = _admin_headers("admin2@jalsanket.local")

    s1 = client.post(
        "/api/subscribers",
        json={
            "name": "Ramesh Kumar",
            "phone": "9876543211",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "language": "bn",
        },
        headers=headers,
    ).json()
    s2 = client.post(
        "/api/subscribers",
        json={
            "name": "Sita Devi",
            "phone": "9876543212",
            "station_id": "kosi_kursela",
            "village": "Kursela",
            "language": "mai",
        },
        headers=headers,
    ).json()

    # Search filter
    found = client.get("/api/subscribers?q=Sita", headers=headers).json()
    assert found["count"] == 1
    assert found["subscribers"][0]["id"] == s2["id"]

    # PATCH update + mute active=False
    patched = client.patch(
        f"/api/subscribers/{s1['id']}",
        json={"village": "Khanakul", "language": "hi", "active": False},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["village"] == "Khanakul"
    assert patched.json()["active"] is False

    # Inactive subscriber excluded from dry-run single-station broadcast
    dry_single = client.post(
        "/api/alerts/broadcast",
        json={"station_id": "darakeswar_arambagh", "level": "watch", "dry_run": True},
        headers=headers,
    ).json()
    assert dry_single["dry_run"] is True
    assert dry_single["total_targeted"] == 0

    # Re-activate s1 and set Watch override on Darakeswar while Kosi stays Normal
    client.patch(f"/api/subscribers/{s1['id']}", json={"active": True}, headers=headers)
    client.post(
        "/api/admin/advisories",
        json={
            "station_id": "darakeswar_arambagh",
            "override_level": "WATCH",
            "headline": "Watch Notice",
            "message": "Manual threshold watch.",
            "expires_in_hours": 6,
        },
        headers=headers,
    )

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    flood_resp, rain_resp = _fake_open_meteo_responses(today_str)
    for st in station_service.list_stations():
        open_meteo_client._set_cache(f"flood_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7", flood_resp.json())
        open_meteo_client._set_cache(f"rain_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7", rain_resp.json())

    # Multi-station dry run: only darakeswar_arambagh qualifies (>= WATCH)
    assert client.post("/api/admin/alerts/broadcast-multi", json={"min_level": "WATCH"}).status_code == 401
    dry_multi = client.post(
        "/api/admin/alerts/broadcast-multi",
        json={"min_level": "WATCH", "dry_run": True},
        headers=headers,
    ).json()
    assert dry_multi["dry_run"] is True
    assert dry_multi["total_targeted_recipients"] == 1
    assert [q["station_id"] for q in dry_multi["qualifying_stations"]] == ["darakeswar_arambagh"]
    assert len(mock_provider.get_logs(limit=50)) == 0

    # Governed multi-station dispatch without approved draft_ids is rejected (400)
    ungoverned = client.post(
        "/api/admin/alerts/broadcast-multi",
        json={"min_level": "WATCH", "dry_run": False, "provider": "mock"},
        headers=headers,
    )
    assert ungoverned.status_code == 400

    # Create & approve draft as distinct operator (dual control), then dispatch governed batch
    previews = {
        lg: alert_service.render("watch", lg, "Khanakul", "Darakeswar")["rendered_text"]
        for lg in ("en", "hi", "bn", "bho", "mai")
    }
    draft = policy_service.create_draft(
        station_id="darakeswar_arambagh",
        village="Khanakul",
        river="Darakeswar",
        level="watch",
        window_str="24-48 hrs",
        rendered_by_lang=previews,
        previews_viewed=["en", "hi", "bn", "bho", "mai"],
        created_by="admin@jalsanket.local",
        actor_role="admin",
    )
    policy_service.approve_draft(draft["draft_id"], "admin2@jalsanket.local", "admin")

    real_multi = client.post(
        "/api/admin/alerts/broadcast-multi",
        json={"min_level": "WATCH", "dry_run": False, "provider": "mock", "draft_ids": [draft["draft_id"]]},
        headers=headers,
    ).json()
    assert real_multi["succeeded"] == 1
    assert real_multi["results"][0]["village"] == "Khanakul"
    assert real_multi["results"][0]["metadata"]["multi_broadcast"] is True


def test_alert_log_export_csv_injection_and_simulated_clear(isolated_env):
    client, _ = isolated_env
    headers = _superadmin_headers()

    # Record one simulated log with dangerous CSV formula prefix in village + one live log
    mock_provider.send_alert(
        recipient="+919876543210",
        message="Test simulated",
        language="en",
        station_id="darakeswar_arambagh",
        level="watch",
        village="=CMD|calc",
        metadata={"dispatched_by": "admin@jalsanket.local"},
    )
    mock_provider.record_delivery({
        "success": True,
        "message_id": "SM-LIVE-1",
        "provider": "Twilio (Real SMS)",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "recipient": "+919876543210",
        "village": "Arambagh",
        "station_id": "kosi_kursela",
        "level": "danger",
        "language": "en",
        "message": "Real SMS test",
        "char_count": 13,
        "segments": 1,
        "encoding": "GSM-7",
        "status": "LIVE_SMS_QUEUED",
        "metadata": {"dispatched_by": "admin@jalsanket.local"},
    })

    # RBAC checks
    assert client.get("/api/admin/alerts/export?format=csv").status_code == 401
    assert client.delete("/api/admin/alerts/log").status_code == 401

    # Filtered log query
    filtered = client.get("/api/alerts/log?station_id=kosi_kursela&level=danger", headers=headers).json()
    assert filtered["total_matching"] == 1
    assert filtered["logs"][0]["message_id"] == "SM-LIVE-1"

    # CSV export neutralizes leading '=' and '+' and starts with UTF-8 BOM
    csv_resp = client.get("/api/admin/alerts/export?format=csv", headers=headers)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    csv_text = csv_resp.content.decode("utf-8")
    assert csv_text.startswith("\ufeff")
    assert "'=CMD|calc" in csv_text
    assert "+919876543210" in csv_text

    # JSON export
    json_resp = client.get("/api/admin/alerts/export?format=json", headers=headers)
    assert json_resp.status_code == 200
    assert json_resp.json()["count"] == 2

    # Clear simulated preserves real Twilio record
    clr_sim = client.delete("/api/admin/alerts/log?scope=simulated", headers=headers).json()
    assert clr_sim["cleared"] == 1
    assert clr_sim["remaining"] == 1
    assert mock_provider.get_logs(limit=10)[0]["message_id"] == "SM-LIVE-1"

    # Clear all wipes remaining
    clr_all = client.delete("/api/admin/alerts/log?scope=all", headers=headers).json()
    assert clr_all["cleared"] == 1
    assert clr_all["remaining"] == 0


def test_snapshot_cwc_gauge_verification_and_admin_telemetry(isolated_env, monkeypatch):
    client, _ = isolated_env
    headers = _admin_headers()
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "super_secret_do_not_expose")

    snap = snapshot_service.record_snapshot({
        "is_live_data": True,
        "data_as_of": "2026-12-04",
        "station": {"id": "kosi_kursela", "name": "Kosi near Kursela"},
        "open_meteo_status": {"flood": "live_api"},
        "alert": {"level": "NORMAL"},
        "jalsanket_ml_3d_forecast": [
            {"date": "2026-12-05", "horizon": "t+1d", "discharge_median_m3s": 2500.0, "p10_m3s": 2100.0, "p90_m3s": 2900.0}
        ],
        "glofas_7d_forecast": [
            {"date": "2026-12-05", "median_m3s": 2550.0, "p25_m3s": 2300.0, "p75_m3s": 2800.0}
        ],
    })
    assert snap is not None

    assert client.patch(
        f"/api/admin/snapshots/{snap['snapshot_id']}",
        json={"observed_cwc_gauge_m3s": 2400.0},
    ).status_code == 401

    verify_resp = client.patch(
        f"/api/admin/snapshots/{snap['snapshot_id']}",
        json={"observed_cwc_gauge_m3s": 2400.0, "verification_note": "CWC Kursela gauge manual entry"},
        headers=headers,
    )
    assert verify_resp.status_code == 200
    verified_snap = verify_resp.json()
    assert verified_snap["observed_cwc_gauge_m3s"] == 2400.0
    assert verified_snap["verified_by"] == "admin@jalsanket.local"
    assert verified_snap["observation_date"] == "2026-12-05"

    assert client.patch(
        "/api/admin/snapshots/missing_snap",
        json={"observed_cwc_gauge_m3s": 100.0},
        headers=headers,
    ).status_code == 404

    # Telemetry RBAC & schema + secret safety
    assert client.get("/api/admin/telemetry").status_code == 401
    tel_resp = client.get("/api/admin/telemetry", headers=headers)
    assert tel_resp.status_code == 200
    tel = tel_resp.json()
    assert tel["operator"]["email"] == "admin@jalsanket.local"
    assert len(tel["feeds_cache"]) == 4
    assert tel["counts"]["snapshots"]["verified_snapshots"] == 1
    assert "super_secret_do_not_expose" not in json.dumps(tel)


def test_concurrent_persistence_thread_safety(isolated_env):
    _, tmp_path = isolated_env

    def write_alert(i: int):
        return mock_provider.send_alert(
            recipient=f"+9198765432{i % 10}{i % 10}",
            message=f"Concurrent alert #{i}",
            language="en",
            station_id="darakeswar_arambagh",
            level="watch",
            village="Arambagh",
        )

    def write_snap(i: int):
        return snapshot_service.record_snapshot({
            "is_live_data": True,
            "data_as_of": f"2026-12-{(i % 5) + 1:02d}",
            "station": {"id": "darakeswar_arambagh", "name": "Darakeswar at Arambagh"},
            "open_meteo_status": {"flood": "live_api"},
            "alert": {"level": "NORMAL"},
            "jalsanket_ml_3d_forecast": [
                {"date": "2026-12-06", "horizon": "t+1d", "discharge_median_m3s": 50.0, "p10_m3s": 40.0, "p90_m3s": 60.0}
            ],
            "glofas_7d_forecast": [
                {"date": "2026-12-06", "median_m3s": 52.0, "p25_m3s": 45.0, "p75_m3s": 58.0}
            ],
        })

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        alert_futs = [pool.submit(write_alert, i) for i in range(20)]
        snap_futs = [pool.submit(write_snap, i) for i in range(20)]
        for f in alert_futs + snap_futs:
            f.result()

    assert len(mock_provider.get_logs(limit=50)) == 20
    assert len(snapshot_service.list_snapshots(limit=50)) == 5
    assert main_mod.db.health_check() is True


def test_advisory_auto_expiry_and_basin_wide_fallback(isolated_env):
    client, _ = isolated_env
    headers = _admin_headers()

    # Basin-wide advisory applies to any station lacking a station-specific override
    resp = client.post(
        "/api/admin/advisories",
        json={
            "station_id": "all",
            "override_level": "WATCH",
            "headline": "Monsoon Preparedness",
            "message": "Statewide watch bulletin.",
            "expires_in_hours": 1,
        },
        headers=headers,
    )
    assert resp.status_code == 200
    assert advisory_service.get_effective_advisory("kosi_kursela")["station_id"] == "all"

    # Force expiry into the past and verify auto-pruning & history recording
    past_exp = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    with advisory_service._active_db().connect() as conn:
        conn.execute("UPDATE operator_advisories SET expires_at_utc = ? WHERE station_id = 'all'", (past_exp,))
    assert advisory_service.get_effective_advisory("kosi_kursela") is None
    assert client.get("/api/advisories").json()["count"] == 0
    hist = client.get("/api/admin/advisories/history", headers=headers).json()["history"]
    assert hist[0]["action"] == "expired"


def test_msg91_standardized_success_and_error_shapes(isolated_env, monkeypatch):
    client, _ = isolated_env
    headers = _superadmin_headers()

    # Disabled MSG91 via route returns 403; direct provider returns standardized fields
    assert client.post(
        "/api/alerts/send",
        json={
            "recipient": "+919876543210",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "river": "Darakeswar",
            "level": "watch",
            "language": "hi",
            "provider": "msg91",
        },
        headers=headers,
    ).status_code == 403

    disabled_res = msg91_provider.send_alert("+919876543210", "Flood watch", "hi", "darakeswar_arambagh", "watch", "Arambagh")
    assert disabled_res["success"] is False
    assert disabled_res["status"] == "PROVIDER_DISABLED"
    assert disabled_res["station_id"] == "darakeswar_arambagh"
    assert disabled_res["segments"] >= 1

    # Enabled MSG91 success returns LIVE_SMS_QUEUED
    monkeypatch.setenv("MSG91_ENABLED", "true")
    monkeypatch.setenv("MSG91_AUTH_KEY", "key123")
    monkeypatch.setenv("MSG91_DLT_TEMPLATE_ID", "tmpl123")
    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.content = b'{"type":"success","request_id":"MSG91-REQ-42"}'
    ok_resp.json.return_value = {"type": "success", "request_id": "MSG91-REQ-42"}
    with patch("app.providers.msg91_provider.requests.post", return_value=ok_resp):
        sent = msg91_provider.send_alert("9876543210", "Flood warning", "en", "darakeswar_arambagh", "warning", "Arambagh")
        assert sent["success"] is True
        assert sent["message_id"] == "MSG91-REQ-42"
        assert sent["status"] == "LIVE_SMS_QUEUED"


def test_durable_stop_suppression_and_role_promotion_invalidation(isolated_env, monkeypatch):
    """STOP suppression survives deletion/re-add/edit, and role promotion invalidates existing session tokens."""
    from cryptography.fernet import Fernet
    from app.services.consent import ConsentRegistry

    client, _ = isolated_env
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("JALSANKET_PHONE_KEY", key)
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "promo@jalsanket.local")
    monkeypatch.delenv("SUPERADMIN_WHITELIST_EMAILS", raising=False)

    # 1. Role promotion invalidates old admin session token
    tok_as_admin = auth_service.create_session_token("promo@jalsanket.local", role="admin")
    assert auth_service.verify_token(tok_as_admin)["role"] == "admin"
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "superadmin@jalsanket.local,promo@jalsanket.local")
    assert auth_service.verify_token(tok_as_admin) is None

    # 2. Durable STOP suppression survives subscriber delete + re-add + edit
    super_headers = _superadmin_headers()
    sub = client.post(
        "/api/subscribers",
        json={
            "name": "Resident Test",
            "phone": "+919811122233",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "language": "bn",
        },
        headers=super_headers,
    ).json()

    reg = ConsentRegistry(main_mod.db)
    reg.register("panchayat", "phone,command,language,consent,lgd_code,station_id\n+919811122233,STOP,bn,,0,darakeswar_arambagh\n")
    assert reg.is_suppressed("+919811122233") is True

    # Editing subscriber or re-adding after delete must NOT reinstate eligibility
    patched = client.patch(f"/api/subscribers/{sub['id']}", json={"active": True, "village": "Khanakul"}, headers=super_headers).json()
    assert patched["opted_out"] is True
    assert patched["suppressed"] is True

    client.delete(f"/api/subscribers/{sub['id']}", headers=super_headers)
    readded = client.post(
        "/api/subscribers",
        json={
            "name": "Resident Readded",
            "phone": "9811122233",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "language": "bn",
        },
        headers=super_headers,
    ).json()
    assert readded["opted_out"] is True
    assert readded["suppressed"] is True


def test_track_record_separates_physical_observed_and_reanalysis(isolated_env):
    """Inline CWC snapshot verification feeds observed_readings and Track Record separates physical vs reanalysis."""
    client, _ = isolated_env
    headers = _admin_headers()

    snap = snapshot_service.record_snapshot({
        "is_live_data": True,
        "data_as_of": "2024-09-10",
        "station": {"id": "kosi_kursela", "name": "Kosi near Kursela"},
        "open_meteo_status": {"flood": "live_api"},
        "alert": {"level": "WATCH"},
        "jalsanket_ml_3d_forecast": [
            {"date": "2024-09-11", "horizon": "t+1d", "discharge_median_m3s": 4200.0, "p10_m3s": 3600.0, "p90_m3s": 4900.0},
            {"date": "2024-09-12", "horizon": "t+2d", "discharge_median_m3s": 4500.0, "p10_m3s": 3800.0, "p90_m3s": 5200.0},
        ],
        "glofas_7d_forecast": [
            {"date": "2024-09-11", "median_m3s": 4100.0, "p25_m3s": 3700.0, "p75_m3s": 4600.0},
        ],
    })
    assert snap is not None

    ver = client.patch(
        f"/api/admin/snapshots/{snap['snapshot_id']}",
        json={"observed_cwc_gauge_m3s": 4350.0, "horizon_days": 1, "observation_source": "CWC Kursela Physical"},
        headers=headers,
    )
    assert ver.status_code == 200
    assert ver.json()["observation_date"] == "2024-09-11"

    tr = client.get("/api/verification/track-record?station_id=kosi_kursela").json()
    assert tr["physical_observed_count"] >= 1
    assert tr["by_ground_truth"]["physical_observed"]["sample_count"] >= 1
    assert "glofas_reanalysis" in tr["by_ground_truth"]
