"""Phase 1 tests: Observed data pipeline, Track Record prospective scoring, Official rating curves, Exceedance summary."""

from pathlib import Path

from fastapi.testclient import TestClient


def test_observed_csv_importer_units_and_quality_flags(tmp_path):
    from app.db import Database
    from app.services.observed_service import CUSEC_TO_M3S, ObservedService

    db = Database(tmp_path / "obs.db")
    obs = ObservedService(db=db)
    csv_text = (
        "date,station_id,discharge_val,discharge_unit,stage_val,stage_unit,quality_flag,source\n"
        "2026-10-01,kosi_kursela,100000,cusec,3120,cm,good,CWC Sample\n"
        "2026-10-02,kosi_kursela,50000,m3s,32.5,m,provisional,CWC Sample\n"
        "2026-10-03,kosi_kursela,99999,m3s,33.0,m,suspect,Bad Sensor\n"
        "2026-10-04,kosi_kursela,,m3s,,m,missing,Offline\n"
    )
    res = obs.import_csv(csv_text, valid_stations={"kosi_kursela", "darakeswar_arambagh"})
    assert res["imported"] == 2
    assert res["skipped_quality_flag"] == 2

    rows = obs.list_readings("kosi_kursela")
    assert len(rows) == 2
    r1 = next(r for r in rows if r["date"] == "2026-10-01")
    assert abs(r1["discharge_m3s"] - round(100000 * CUSEC_TO_M3S, 4)) < 0.05
    assert abs(r1["stage_m"] - 31.2) < 1e-4


def test_observed_eval_skips_when_empty(tmp_path):
    from ml.evaluate_observed import evaluate_observed_directory

    empty_dir = tmp_path / "empty_obs"
    empty_dir.mkdir()
    res = evaluate_observed_directory(observed_dir=empty_dir, db_path=tmp_path / "empty.db")
    assert res["status"] == "skipped"


def test_prospective_track_record_scores_against_outcomes(tmp_path):
    from app.db import Database
    from app.services.observed_service import ObservedService
    from app.services.snapshot_service import SnapshotService
    from app.services.station_service import StationService
    from app.services.verification_service import VerificationService

    db = Database(tmp_path / "track.db")
    st_svc = StationService(db=db)
    snap_svc = SnapshotService(db=db)
    obs_svc = ObservedService(db=db)
    ver_svc = VerificationService(db=db, station_service=st_svc)

    # Record a forecast snapshot for 2026-11-10 predicting 2026-11-11..13
    snap_svc.record_snapshot({
        "is_live_data": True,
        "open_meteo_status": {"flood": "live_api"},
        "station": {"id": "darakeswar_arambagh", "name": "Darakeswar at Arambagh"},
        "data_as_of": "2026-11-10",
        "feed_mode": "live",
        "alert": {"level": "WATCH"},
        "jalsanket_ml_3d_forecast": [
            {"date": "2026-11-11", "discharge_median_m3s": 510.0, "p90_m3s": 600.0},
            {"date": "2026-11-12", "discharge_median_m3s": 530.0, "p90_m3s": 620.0},
        ],
        "glofas_7d_forecast": [
            {"date": "2026-11-11", "median_m3s": 420.0},
            {"date": "2026-11-12", "median_m3s": 450.0},
        ],
    })

    # Import observed outcomes for 2026-11-10..12
    obs_svc.import_csv(
        "date,station_id,discharge_val,discharge_unit,quality_flag,source\n"
        "2026-11-10,darakeswar_arambagh,480.0,m3s,good,TestGauge\n"
        "2026-11-11,darakeswar_arambagh,520.0,m3s,good,TestGauge\n"
        "2026-11-12,darakeswar_arambagh,540.0,m3s,good,TestGauge\n",
        valid_stations={"darakeswar_arambagh"},
    )

    tr = ver_svc.get_track_record(station_id="darakeswar_arambagh")
    assert tr["baselines"]["jalsanket"]["scored_forecasts"] == 2
    assert tr["baselines"]["jalsanket"]["watch_hits"] == 2
    assert tr["baselines"]["glofas"]["watch_misses"] == 2
    assert tr["baselines"]["persistence"]["watch_misses"] == 2
    assert tr["physical_observed_count"] == 6
    assert tr["by_ground_truth"]["physical_observed"]["baselines"]["jalsanket"]["watch_hits"] == 2
    assert tr["by_ground_truth"]["glofas_reanalysis"]["sample_count"] == 0


def test_rating_curve_required_before_unit_conversion(tmp_path):
    from app.db import Database
    from app.services.station_service import StationService
    import pytest

    db = Database(tmp_path / "rc.db")
    st_svc = StationService(db=db)
    st = st_svc.get_station("darakeswar_arambagh")
    assert st["official_threshold_registry"]["active_mode"] == "model_relative"

    # Must refuse without sourced rating curve
    with pytest.raises(ValueError, match="No sourced rating curve"):
        st_svc.convert_discharge_to_stage_m("darakeswar_arambagh", 500.0)

    # Register a valid sourced rating curve table
    st_svc.set_official_threshold_and_curve(
        station_id="darakeswar_arambagh",
        active_mode="official_cwc_gauge",
        cwc_warning_m=18.5,
        cwc_danger_m=19.8,
        rating_curve={"type": "table", "points": [[100.0, 14.0], [600.0, 19.0]]},
        curve_source="WB IWD Gauge Ledger Ref #2026",
        verified_by="superadmin@jalsanket.local",
    )
    stage_m = st_svc.convert_discharge_to_stage_m("darakeswar_arambagh", 350.0)
    assert abs(stage_m - 16.5) < 1e-3


def test_track_record_and_exceedance_endpoints():
    from app.main import app

    client = TestClient(app)
    tr = client.get("/api/verification/track-record")
    assert tr.status_code == 200
    assert "baselines" in tr.json()

    # Stage conversion endpoint blocks missing rating curve safely
    conv = client.post("/api/stations/kosi_kursela/convert-stage", json={"discharge_m3s": 25000.0})
    assert conv.status_code == 400
    assert "rating curve" in conv.json()["detail"].lower()

    if Path("models/exceedance_evaluation.json").exists():
        ex = client.get("/api/verification/exceedance-summary")
        assert ex.status_code == 200
        assert "stations" in ex.json()
        assert Path("docs/screens/reliability_warning.png").exists()
