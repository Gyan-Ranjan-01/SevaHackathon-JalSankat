"""
Comprehensive API integration and smoke test suite for JalSanket.
Tests all endpoints:
- GET /healthz
- GET /api/stations
- GET /api/station/{id}/live
- GET /api/station/{id}/replay?asof=YYYY-MM-DD
- GET /api/metrics
- GET /api/providers/status
- POST /api/alerts/preview
- POST /api/alerts/send (RBAC-protected)
- GET /api/alerts/log (masked for public, unmasked for admin)
And tests failure paths:
- Open-Meteo API unreachable (returns 502 with error, or serves stale cache with age)
- Invalid station ID (returns 404)
- Out-of-bounds replay date (returns 400)
"""

from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app, auth_service, forecast_service, mock_provider, open_meteo_client, snapshot_service

client = TestClient(app)


def test_healthz_endpoint():
    resp = client.get("/healthz")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["stations_loaded"] == 4
    assert data["models_ready"] is True


def test_get_stations_endpoint():
    resp = client.get("/api/stations")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 4
    assert "Open-Meteo" in data["attribution"]
    stations = data["stations"]
    assert len(stations) == 4
    for st in stations:
        assert "thresholds" in st
        assert st["thresholds"]["watch"] < st["thresholds"]["warning"] < st["thresholds"]["danger"]


def test_get_metrics_endpoint():
    resp = client.get("/api/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert "darakeswar_arambagh" in data
    assert "kosi_kursela" in data
    st_m = data["darakeswar_arambagh"]
    assert "horizons" in st_m
    assert "t+1d" in st_m["horizons"]


def test_providers_status_endpoint():
    resp = client.get("/api/providers/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "providers" in data
    assert data["providers"]["mock"]["ready"] is True


def test_preview_alert_endpoint():
    payload = {
        "level": "warning",
        "language": "bn",
        "village": "Arambagh",
        "river": "Darakeswar",
        "window": "24-48 hrs",
    }
    resp = client.post("/api/alerts/preview", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["level"] == "warning"
    assert data["language"] == "bn"
    assert "আরামবাগ" in data["rendered_text"]
    assert "112" in data["rendered_text"]
    assert data["segment_info"]["segments"] <= 2
    assert data["segment_info"]["fits_in_two_segments"] is True


def test_send_alert_requires_auth_and_logs_when_authenticated(monkeypatch, tmp_path):
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "operator@jalsanket.local")
    monkeypatch.setattr(mock_provider, "log_path", tmp_path / "alerts_log.json")
    monkeypatch.setattr(mock_provider, "_memory_log", [])
    payload = {
        "recipient": "+919876543210",
        "station_id": "darakeswar_arambagh",
        "village": "Arambagh",
        "river": "Darakeswar",
        "level": "danger",
        "language": "hi",
        "provider": "mock",
    }

    # Public unauthenticated send must be rejected
    unauth_resp = client.post("/api/alerts/send", json=payload)
    assert unauth_resp.status_code == 401

    # Ordinary admin (compose-only) must receive 403 on dispatch
    admin_token = auth_service.create_session_token("admin@jalsanket.local", role="admin")
    admin_resp = client.post(
        "/api/alerts/send",
        json=payload,
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_resp.status_code == 403

    # Superadmin send succeeds
    token = auth_service.create_session_token("operator@jalsanket.local", role="superadmin")
    headers = {"Authorization": f"Bearer {token}"}
    resp = client.post("/api/alerts/send", json=payload, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["status"] == "DELIVERED_SIMULATED"
    assert "MOCK-" in data["message_id"]

    # Public log masks recipient phone number
    pub_log_resp = client.get("/api/alerts/log?limit=5")
    assert pub_log_resp.status_code == 200
    pub_logs = pub_log_resp.json()["logs"]
    assert len(pub_logs) > 0
    assert pub_logs[0]["message_id"] == data["message_id"]
    assert "****" in pub_logs[0]["recipient"]

    # Operator log shows full recipient phone number
    admin_log_resp = client.get("/api/alerts/log?limit=5", headers=headers)
    assert admin_log_resp.status_code == 200
    admin_logs = admin_log_resp.json()["logs"]
    assert admin_logs[0]["recipient"] == "+919876543210"


def test_dry_run_daily_cap_config_status_and_webhooks(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "super@jalsanket.local")
    monkeypatch.setenv("DAILY_SMS_CAP", "1")
    monkeypatch.setattr(mock_provider, "log_path", tmp_path / "alerts_cap.json")
    monkeypatch.setattr(mock_provider, "_memory_log", [])

    token = auth_service.create_session_token("super@jalsanket.local", role="superadmin")
    headers = {"Authorization": f"Bearer {token}"}

    # Config and status endpoints respond cleanly
    cfg = client.get("/api/config").json()
    assert cfg["replay_min_date"] == "2010-01-01"
    st = client.get("/api/status").json()
    assert st["schema_version"] >= 2

    # Dry run dispatch succeeds without counting against cap
    dry_resp = client.post(
        "/api/alerts/send",
        json={
            "recipient": "+919876543210",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "river": "Darakeswar",
            "level": "watch",
            "language": "en",
            "provider": "mock",
            "dry_run": True,
        },
        headers=headers,
    )
    assert dry_resp.status_code == 200
    assert dry_resp.json()["dry_run"] is True

    # First live-mock send succeeds (count reaches cap=1)
    first_send = client.post(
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
        headers=headers,
    )
    assert first_send.status_code == 200
    msg_id = first_send.json()["message_id"]

    # Webhook updates delivery status cleanly
    wh = client.post("/api/webhooks/sms", data={"MessageSid": msg_id, "MessageStatus": "delivered"})
    assert wh.status_code == 200
    assert wh.json()["updated"] is True

    # Second send hits DAILY_SMS_CAP (429)
    cap_resp = client.post(
        "/api/alerts/send",
        json={
            "recipient": "+919876543211",
            "station_id": "darakeswar_arambagh",
            "village": "Arambagh",
            "river": "Darakeswar",
            "level": "watch",
            "language": "en",
            "provider": "mock",
        },
        headers=headers,
    )
    assert cap_resp.status_code == 429


def test_replay_hindcast_endpoint():
    resp = client.get("/api/station/darakeswar_arambagh/replay?asof=2024-09-16")
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "replay"
    assert "Hindcast" in data["label"]
    assert len(data["predictions_1_to_3d"]) == 3
    assert len(data["hydrograph"]) > 10
    assert len(data["top_peaks"]) == 3
    assert "action_intelligence" in data


def test_replay_invalid_date():
    resp = client.get("/api/station/darakeswar_arambagh/replay?asof=1990-01-01")
    assert resp.status_code == 400
    assert "replay" in resp.json()["detail"].lower() or "date" in resp.json()["detail"].lower()


def test_invalid_station_live():
    resp = client.get("/api/station/nonexistent_station/live")
    assert resp.status_code == 404


def test_open_meteo_unreachable_fallback_behavior():
    """
    Tests failure path when Open-Meteo is completely unreachable.
    1. If no cache exists: returns 502 with error message.
    2. If cache exists (even a short 6-day slice): returns last cached data with age.
    """
    with patch("requests.get", side_effect=Exception("Connection refused")):
        saved_cache = open_meteo_client._cache.copy()
        open_meteo_client._cache.clear()

        resp = client.get("/api/station/darakeswar_arambagh/live")
        assert resp.status_code == 502
        assert "unreachable" in resp.json()["detail"] or "Connection refused" in resp.json()["detail"]

        from app.main import station_service
        st = station_service.get_station("darakeswar_arambagh")
        cache_key_flood = f"flood_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7"
        cache_key_rain = f"rain_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7"

        open_meteo_client._cache[cache_key_flood] = {
            "timestamp": 1000.0,
            "datetime_utc": "2026-01-01T00:00:00Z",
            "is_seeded": False,
            "data": {
                "daily": {
                    "time": ["2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"],
                    "river_discharge": [50.0, 55.0, 60.0, 65.0, 70.0, 75.0],
                    "river_discharge_median": [50.0, 55.0, 60.0, 65.0, 70.0, 75.0],
                    "river_discharge_p25": [45.0, 50.0, 55.0, 60.0, 65.0, 70.0],
                    "river_discharge_p75": [55.0, 60.0, 65.0, 70.0, 75.0, 80.0],
                }
            },
        }
        open_meteo_client._cache[cache_key_rain] = {
            "timestamp": 1000.0,
            "datetime_utc": "2026-01-01T00:00:00Z",
            "is_seeded": False,
            "data": {
                "daily": {
                    "time": ["2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"],
                    "precipitation_sum": [5.0, 10.0, 0.0, 0.0, 0.0, 2.0],
                }
            },
        }

        cached_resp = client.get("/api/station/darakeswar_arambagh/live")
        assert cached_resp.status_code == 200
        cdata = cached_resp.json()
        assert cdata["open_meteo_status"]["flood"] == "stale_cache"
        assert cdata["open_meteo_status"]["flood_cache_age_min"] is not None
        assert cdata["is_live_data"] is False
        assert cdata["forecast_status"] == "forecast unavailable"
        assert "failed" in cdata["open_meteo_status"]["error"].lower()

        # Also verify seeded_archive fallback honesty when only local archive exists
        open_meteo_client._cache[cache_key_flood]["is_seeded"] = True
        open_meteo_client._cache[cache_key_flood]["archive_end_date"] = "2025-12-31"
        open_meteo_client._cache[cache_key_rain]["is_seeded"] = True
        seeded_resp = client.get("/api/station/darakeswar_arambagh/live")
        assert seeded_resp.status_code == 200
        sdata = seeded_resp.json()
        assert sdata["open_meteo_status"]["flood"] == "seeded_archive"
        assert sdata["is_live_data"] is False
        assert "archive" in sdata["data_source_disclaimer"].lower()

        open_meteo_client._cache = saved_cache


def test_glofas_day1_crossing_window_not_shifted_to_72h():
    """Ensures GloFAS Day 1 crossing is reported as 0-24 hours even when JalSanket stays normal."""
    thresholds = {"watch": 100.0, "warning": 200.0, "danger": 300.0, "rising_fast_24h": 50.0}
    res = forecast_service.determine_alert_level(
        glofas_medians=[320.0, 250.0, 200.0],
        jalsanket_medians=[50.0, 60.0, 70.0],
        current_discharge=40.0,
        prev_discharge=35.0,
        thresholds=thresholds,
    )
    assert res["level"] == "DANGER"
    assert res["expected_window"] == "Within 0 to 24 hours"


def test_rainfall_caveat_and_quantile_metrics_contract():
    caveat = forecast_service.compute_rainfall_caveat(
        hist_series=[{"rain_mm": 62.5}],
        glofas_forecast=[{"rain_forecast_mm": 45.0}, {"rain_forecast_mm": 10.0}],
        alert_level="NORMAL",
    )
    assert caveat["elevated_local_rain"] is True
    assert caveat["max_24h_rain_mm"] == 62.5
    assert "flash flooding" in caveat["caveat_note"].lower()

    metrics = client.get("/api/metrics").json()
    for st_m in metrics.values():
        for h_data in st_m["horizons"].values():
            unc = h_data["uncertainty_p10_p90"]
            assert unc["crossing_violations"] == 0
            assert "mean_width_m3s" in unc
            assert "monsoon_coverage" in unc


def test_forecast_snapshots_endpoint_and_recording(monkeypatch, tmp_path):
    monkeypatch.setattr(snapshot_service, "file_path", tmp_path / "snapshots.json")
    snapshot_service._snapshots = []

    sample_live = {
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
    }
    rec1 = snapshot_service.record_snapshot(sample_live)
    rec2 = snapshot_service.record_snapshot(sample_live)
    assert rec1 is not None and rec2 is not None
    assert len(snapshot_service.list_snapshots()) == 1  # deduplicated per station+date

    resp = client.get("/api/forecasts/snapshots?station_id=kosi_kursela")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 1
    assert body["snapshots"][0]["station_id"] == "kosi_kursela"


def test_yesterday_comparison_contract_on_live_forecast(monkeypatch):
    monkeypatch.setenv("JALSANKET_DEMO_MODE", "true")
    resp = client.get("/api/station/kosi_kursela/live")
    assert resp.status_code == 200
    yc = resp.json().get("yesterday_comparison")
    assert yc is not None
    assert yc["yesterday_date"] < yc["target_date"]
    assert yc["yesterday_predicted_m3s"] > 0
    assert yc["today_actual_m3s"] > 0
    assert isinstance(yc["within_p10_p90"], bool)
    assert yc["tomorrow_forecast"] is not None
    assert yc["tomorrow_forecast"]["date"] > yc["target_date"]


def test_rainfall_429_falls_back_to_archive_and_met_no():
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock, patch
    from app.services.open_meteo_client import OpenMeteoClient

    om = OpenMeteoClient(cache_ttl=1800)
    om._cache.clear()
    today = datetime.now(timezone.utc).date()

    def fake_get(url, **kwargs):
        resp = MagicMock()
        if "api.open-meteo.com" in url:
            resp.status_code = 429
            return resp
        if "archive-api.open-meteo.com" in url:
            resp.status_code = 200
            resp.json.return_value = {
                "daily": {
                    "time": [(today - timedelta(days=i)).isoformat() for i in range(30, -1, -1)],
                    "precipitation_sum": [1.5] * 31,
                }
            }
            return resp
        if "api.met.no" in url:
            resp.status_code = 200
            resp.raise_for_status = MagicMock()
            ts = [
                {
                    "time": f"{(today + timedelta(days=d)).isoformat()}T06:00:00Z",
                    "data": {"next_6_hours": {"details": {"precipitation_amount": 2.4}}},
                }
                for d in range(0, 8)
            ]
            resp.json.return_value = {"properties": {"timeseries": ts}}
            return resp
        raise AssertionError(f"Unexpected URL: {url}")

    with patch("app.services.open_meteo_client.requests.get", side_effect=fake_get):
        out = om.fetch_live_rainfall(22.925, 87.725, past_days=30, forecast_days=7)
    assert out["source"] == "live_api"
    assert out["is_stale"] is False
    assert len(out["data"]["daily"]["time"]) == 38
    assert out["data"]["daily"]["precipitation_sum"][-1] == 2.4
