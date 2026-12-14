"""Model artifact smoke & sklearn version parity tests."""

import warnings
from pathlib import Path
import joblib
import pandas as pd
import sklearn

from app.services.forecast_service import ForecastService
from app.services.station_service import StationService
from ml.features import extract_features_at_date


def test_all_joblib_models_load_without_version_warning():
    """Every production bundle must match installed sklearn without unpickle warnings."""
    models_dir = Path("models")
    bundle_paths = sorted(models_dir.glob("*_models.joblib"))
    assert len(bundle_paths) == 4, f"Expected 4 model bundles, found {len(bundle_paths)}"

    for p in bundle_paths:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            bundle = joblib.load(p)
        ver_warnings = [w for w in caught if "InconsistentVersion" in w.category.__name__]
        assert not ver_warnings, f"{p.name} triggered InconsistentVersionWarning: {ver_warnings}"
        assert bundle.get("sklearn_version") == sklearn.__version__
        assert bundle.get("formulation") in ("direct", "residual")
        assert set(bundle.get("horizons", {}).keys()) == {"h1", "h2", "h3"}


def test_production_inference_smoke():
    """ForecastService produces ordered [p10, p50, p90] 3-day predictions on synthetic window."""
    svc = ForecastService(StationService())
    svc._get_models("darakeswar_arambagh")

    dates = pd.date_range("2026-10-01", periods=35, freq="D")
    df_hist = pd.DataFrame(
        {
            "date": dates,
            "river_discharge": [150.0 + i * 2.0 for i in range(35)],
            "precipitation_sum": [5.0] * 35,
            "soil_moisture": [0.25] * 35,
            "upstream_discharge": [180.0 + i * 2.0 for i in range(35)],
        }
    )
    feat_row = extract_features_at_date(df_hist, dates[-1])
    preds, medians = svc._predict_3d_from_features(
        "darakeswar_arambagh", feat_row, float(df_hist.iloc[-1]["river_discharge"]), dates[-1]
    )
    assert len(preds) == 3 and len(medians) == 3
    for p in preds:
        assert 0.0 <= p["p10_m3s"] <= p["discharge_median_m3s"] <= p["p90_m3s"]
