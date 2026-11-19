"""
Comprehensive API integration and smoke test suite for JalSanket.
Tests all endpoints:
- GET /healthz
- GET /api/stations
- GET /api/station/{id}/live
- GET /api/station/{id}/replay?asof=YYYY-MM-DD
- GET /api/metrics
- POST /api/alerts/preview
- POST /api/alerts/send
- GET /api/alerts/log
And tests failure paths:
- Open-Meteo API unreachable (returns 502 with error, or serves stale cache with age)
- Invalid station ID (returns 404)
- Out-of-bounds replay date (returns 400)
"""

from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from app.main import app, open_meteo_client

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
    # Check that thresholds exist on every station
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


def test_preview_alert_endpoint():
    payload = {
        "level": "warning",
        "language": "bn",
        "village": "Arambagh",
        "river": "Darakeswar",
        "window": "24-48 hrs"
    }
    resp = client.post("/api/alerts/preview", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["level"] == "warning"
    assert data["language"] == "bn"
    assert "Arambagh" in data["rendered_text"]
    assert "112" in data["rendered_text"]
    assert data["segment_info"]["segments"] <= 2
    assert data["segment_info"]["fits_in_two_segments"] is True


def test_send_alert_and_log_endpoint():
    payload = {
        "recipient": "+919876543210",
        "station_id": "darakeswar_arambagh",
        "village": "Arambagh",
        "river": "Darakeswar",
        "level": "danger",
        "language": "hi",
        "provider": "mock"
    }
    resp = client.post("/api/alerts/send", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["status"] == "DELIVERED_SIMULATED"
    assert "MOCK-" in data["message_id"]
    
    # Check alert log
    log_resp = client.get("/api/alerts/log?limit=5")
    assert log_resp.status_code == 200
    logs = log_resp.json()["logs"]
    assert len(logs) > 0
    assert logs[0]["message_id"] == data["message_id"]


def test_replay_hindcast_endpoint():
    resp = client.get("/api/station/darakeswar_arambagh/replay?asof=2021-08-01")
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "replay"
    assert "Hindcast" in data["label"]
    assert len(data["predictions_1_to_3d"]) == 3
    assert len(data["hydrograph"]) > 10
    assert len(data["top_peaks"]) == 3


def test_replay_invalid_date():
    resp = client.get("/api/station/darakeswar_arambagh/replay?asof=1990-01-01")
    assert resp.status_code == 400
    assert "Test period" in resp.json()["detail"] or "test period" in resp.json()["detail"]


def test_invalid_station_live():
    resp = client.get("/api/station/nonexistent_station/live")
    assert resp.status_code == 404


def test_open_meteo_unreachable_fallback_behavior():
    """
    Tests failure path when Open-Meteo is completely unreachable.
    1. If no cache exists: returns 502 with error message.
    2. If cache exists: returns last cached data with its age and an honest error banner.
    """
    # 1. Uncached failure
    with patch("requests.get", side_effect=Exception("Connection refused")):
        # Temporarily clear cache
        saved_cache = open_meteo_client._cache.copy()
        open_meteo_client._cache.clear()
        
        resp = client.get("/api/station/darakeswar_arambagh/live")
        assert resp.status_code == 502
        assert "unreachable" in resp.json()["detail"] or "Connection refused" in resp.json()["detail"]
        
        # 2. Cached fallback: inject an existing cache entry
        cache_key_flood = "flood_22.775_87.875_30_7"
        cache_key_rain = "rain_22.775_87.875_30_7"
        
        open_meteo_client._cache[cache_key_flood] = {
            "timestamp": 1000.0,
            "datetime_utc": "2026-01-01T00:00:00Z",
            "data": {
                "daily": {
                    "time": ["2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"],
                    "river_discharge": [50.0, 55.0, 60.0, 65.0, 70.0, 75.0],
                    "river_discharge_median": [50.0, 55.0, 60.0, 65.0, 70.0, 75.0],
                    "river_discharge_p25": [45.0, 50.0, 55.0, 60.0, 65.0, 70.0],
                    "river_discharge_p75": [55.0, 60.0, 65.0, 70.0, 75.0, 80.0]
                }
            }
        }
        open_meteo_client._cache[cache_key_rain] = {
            "timestamp": 1000.0,
            "datetime_utc": "2026-01-01T00:00:00Z",
            "data": {
                "daily": {
                    "time": ["2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"],
                    "precipitation_sum": [5.0, 10.0, 0.0, 0.0, 0.0, 2.0]
                }
            }
        }
        
        # Now call with requests failing: should gracefully serve the cached data!
        cached_resp = client.get("/api/station/darakeswar_arambagh/live")
        assert cached_resp.status_code == 200
        cdata = cached_resp.json()
        assert cdata["open_meteo_status"]["flood"] == "stale_cache"
        assert cdata["open_meteo_status"]["flood_cache_age_min"] is not None
        assert "failed" in cdata["open_meteo_status"]["error"].lower()
        
        # Restore cache
        open_meteo_client._cache = saved_cache
