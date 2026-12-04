"""
Threshold calculation module for JalSanket.
Fits Gumbel distribution (scipy.stats.gumbel_r) to PRE-TEST annual maximum
daily discharge (1984-2020) so 2021-2025 out-of-sample test metrics never suffer
from threshold leakage.
Computes return periods:
- Watch: >= 2-year return level (T=2, non-exceedance p=0.50)
- Warning: >= 5-year return level (T=5, non-exceedance p=0.80)
- Danger: >= 20-year return level (T=20, non-exceedance p=0.95)
Also computes 24-hour rate of rise threshold for the "rising fast" flag.
"""

import json
import logging
from pathlib import Path
from typing import Dict, Any, List
import numpy as np
import pandas as pd
from scipy import stats

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.thresholds")

THRESHOLD_END_DATE = pd.Timestamp("2020-12-31")


def compute_station_thresholds(station_id: str, csv_path: Path) -> Dict[str, Any]:
    if not csv_path.exists():
        raise FileNotFoundError(f"Missing dataset at {csv_path}")
        
    df = pd.read_csv(csv_path)
    df["date"] = pd.to_datetime(df["date"])
    # Strictly exclude the 2021-2025 out-of-sample test period when fitting thresholds
    df = df[df["date"] <= THRESHOLD_END_DATE].copy()
    df["year"] = df["date"].dt.year
    
    # 1. Extract annual maximum discharge
    annual_max = df.groupby("year")["river_discharge"].max().dropna()
    years_count = len(annual_max)
    
    if years_count < 10:
        raise ValueError(f"Insufficient years ({years_count}) to fit extreme value distribution for {station_id}")
        
    # 2. Fit Gumbel distribution (right-skewed Gumbel)
    loc, scale = stats.gumbel_r.fit(annual_max.values)
    
    # Non-exceedance probabilities: F = 1 - 1/T
    # 2-year: F = 0.50
    # 5-year: F = 0.80
    # 20-year: F = 0.95
    q_2yr = float(stats.gumbel_r.ppf(0.50, loc=loc, scale=scale))
    q_5yr = float(stats.gumbel_r.ppf(0.80, loc=loc, scale=scale))
    q_20yr = float(stats.gumbel_r.ppf(0.95, loc=loc, scale=scale))
    
    # Safeguard physical reality: discharge must be positive
    q_2yr = max(q_2yr, float(annual_max.quantile(0.40)))
    q_5yr = max(q_5yr, q_2yr * 1.15)
    q_20yr = max(q_20yr, q_5yr * 1.20)
    
    # 3. 24-hour positive change for 'rising fast' flag
    # Delta Q(t) - Q(t-1)
    df["delta_q_24h"] = df["river_discharge"].diff(1)
    monsoon_df = df[df["date"].dt.month.isin([6, 7, 8, 9, 10])]
    pos_deltas = monsoon_df[monsoon_df["delta_q_24h"] > 0]["delta_q_24h"]
    
    # Use 90th percentile of positive daily surge during monsoon, or at least 15% of 2-year level
    p90_surge = float(pos_deltas.quantile(0.90)) if len(pos_deltas) > 0 else q_2yr * 0.15
    rising_fast_threshold = max(round(p90_surge, 1), round(q_2yr * 0.15, 1))
    
    logger.info(
        f"Station {station_id}: Watch (2-yr)={q_2yr:.1f} m³/s, "
        f"Warning (5-yr)={q_5yr:.1f} m³/s, Danger (20-yr)={q_20yr:.1f} m³/s, "
        f"Rising Fast (24h)={rising_fast_threshold:.1f} m³/s"
    )
    
    return {
        "station_id": station_id,
        "method": "Gumbel (GEV Type I) fit to pre-test annual maximum discharge (1984-2020)",
        "fit_period": "1984-01-01 to 2020-12-31",
        "loc": round(float(loc), 3),
        "scale": round(float(scale), 3),
        "years_analyzed": int(years_count),
        "empirical_annual_max_mean": round(float(annual_max.mean()), 2),
        "empirical_annual_max_peak": round(float(annual_max.max()), 2),
        "watch_threshold_2yr": round(q_2yr, 2),
        "warning_threshold_5yr": round(q_5yr, 2),
        "danger_threshold_20yr": round(q_20yr, 2),
        "rising_fast_threshold_24h": round(rising_fast_threshold, 2),
        "cwc_gauge_note": (
            "Model-relative hydrological thresholds derived from pre-test GloFAS v4 reanalysis (1984-2020). "
            "Not official CWC gauge warning/danger levels."
        )
    }


def main():
    stations_path = Path("data/stations.json")
    if not stations_path.exists():
        raise FileNotFoundError("Missing data/stations.json")
        
    with open(stations_path, "r", encoding="utf-8") as f:
        stations = json.load(f)
        
    thresholds_dict = {}
    for st in stations:
        st_id = st["id"]
        csv_path = Path(f"data/raw/{st_id}_merged.csv")
        th = compute_station_thresholds(st_id, csv_path)
        thresholds_dict[st_id] = th
        
        # Also attach to station metadata
        st["thresholds"] = {
            "watch": th["watch_threshold_2yr"],
            "warning": th["warning_threshold_5yr"],
            "danger": th["danger_threshold_20yr"],
            "rising_fast_24h": th["rising_fast_threshold_24h"],
            "method": th["method"],
            "cwc_note": th["cwc_gauge_note"]
        }
        
    # Save standalone thresholds file
    with open("data/thresholds.json", "w", encoding="utf-8") as f:
        json.dump(thresholds_dict, f, indent=2)
        
    # Update stations.json with thresholds
    with open(stations_path, "w", encoding="utf-8") as f:
        json.dump(stations, f, indent=2, ensure_ascii=False)
        
    logger.info("Successfully updated thresholds in data/thresholds.json and data/stations.json")


if __name__ == "__main__":
    main()
