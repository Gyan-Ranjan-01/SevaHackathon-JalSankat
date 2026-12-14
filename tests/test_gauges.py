"""Synthetic fixtures validate data handling only."""
import pytest

from app.services import gauge_service as gs


def fixture(*pairs):
    header = f"Station,Agency,Latitude,Longitude,District,State,Data Acquisition Time,{gs.LEVEL}"
    return (header + "\n" + "\n".join(f"Fixture,CWC,23,87,D,S,{t},{v}" for t, v in pairs)).encode()


def test_most_recent_by_source_time_and_conflicts():
    first = ("29-09-2026 10:00", "3")
    latest = ("01-10-2026 10:00", "4")
    assert gs.parse_csv(fixture(latest, first, latest), "CWC")["stations"][0]["stage_m"] == 4
    for bad in ("nan", "", "inf", "5"):
        result = gs.parse_csv(fixture(first, latest, (latest[0], bad)), "CWC")
        assert result["stations"][0]["stage_m"] is None
    with pytest.raises(ValueError):
        gs.parse_csv(fixture(first), "Bihar")


def test_no_network_in_demo_and_snapshot_survives_invalid_update(tmp_path, monkeypatch):
    monkeypatch.setenv("JALSANKET_DEMO_MODE", "true")
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(gs, "download", lambda url: pytest.fail("network in demo"))
    with pytest.raises(ValueError, match="offline demo"):
        gs.refresh("cwc", tmp_path)
    monkeypatch.setenv("JALSANKET_DEMO_MODE", "false")
    monkeypatch.setattr(gs, "download", lambda url: fixture(("01-10-2026 10:00", "4")))
    assert gs.refresh("cwc", tmp_path) == 1
    snap = gs.snapshots(tmp_path)
    assert snap["used_for_alerts"] is False
    assert snap["feeds"]["bihar"]["stations"] == []
    monkeypatch.setattr(gs, "download", lambda url: b"unavailable")
    with pytest.raises(ValueError):
        gs.refresh("cwc", tmp_path)
    assert snap == gs.snapshots(tmp_path)
