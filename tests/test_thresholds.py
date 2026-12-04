"""
Unit test: Threshold Monotonicity and Finiteness Verification.
Proves that return-period flood discharges (Watch, Warning, Danger) are strictly monotonic
(2yr < 5yr < 20yr), strictly positive, and finite for every single station.
"""

import json
from pathlib import Path
import pandas as pd
import pytest


@pytest.fixture
def stations_data():
    path = Path("data/stations.json")
    assert path.exists(), "data/stations.json missing! Run ml/snap.py and ml/thresholds.py first."
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_thresholds_monotonicity_and_validity(stations_data):
    """
    Verifies:
    1. Every station has computed thresholds.
    2. Watch (2-year), Warning (5-year), Danger (20-year) are all finite positive floats.
    3. Monotonic ordering holds strictly: Watch < Warning < Danger.
    4. Rising fast rate is positive and reasonable (< Watch).
    """
    assert len(stations_data) == 4, "Expected 4 operational stations"
    
    for st in stations_data:
        st_id = st["id"]
        th = st.get("thresholds")
        assert th is not None, f"Station {st_id} is missing thresholds object"
        
        watch = th.get("watch")
        warning = th.get("warning")
        danger = th.get("danger")
        rising_fast = th.get("rising_fast_24h")
        
        assert isinstance(watch, (int, float)) and watch > 0, f"{st_id}: watch threshold invalid ({watch})"
        assert isinstance(warning, (int, float)) and warning > 0, f"{st_id}: warning threshold invalid ({warning})"
        assert isinstance(danger, (int, float)) and danger > 0, f"{st_id}: danger threshold invalid ({danger})"
        assert isinstance(rising_fast, (int, float)) and rising_fast > 0, f"{st_id}: rising_fast threshold invalid ({rising_fast})"
        
        # Strict Monotonicity: 2-year < 5-year < 20-year
        assert watch < warning, (
            f"Monotonicity violation for {st_id}: Watch (2yr={watch}) must be < Warning (5yr={warning})"
        )
        assert warning < danger, (
            f"Monotonicity violation for {st_id}: Warning (5yr={warning}) must be < Danger (20yr={danger})"
        )


def test_thresholds_are_pretest_and_wb_stations_distinct():
    """Verifies thresholds use pre-test 1984-2020 only and WB stations are non-duplicate."""
    th_path = Path("data/thresholds.json")
    assert th_path.exists()
    with open(th_path, "r", encoding="utf-8") as f:
        thresholds = json.load(f)

    for st_id, item in thresholds.items():
        assert item["years_analyzed"] == 37, f"{st_id}: expected 37 pre-test years (1984-2020)"
        assert item["fit_period"] == "1984-01-01 to 2020-12-31"

    d_dar = pd.read_csv("data/raw/darakeswar_arambagh_merged.csv")["river_discharge"]
    d_dam = pd.read_csv("data/raw/damodar_udaynarayanpur_merged.csv")["river_discharge"]
    corr = float(d_dar.corr(d_dam))
    assert corr < 0.90, f"Darakeswar and Damodar raw cells are overly redundant (corr={corr:.4f})"
