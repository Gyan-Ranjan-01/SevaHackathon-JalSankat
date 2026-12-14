"""
Threshold calculation module for JalSanket (v2).
Fits Gumbel distribution (scipy.stats.gumbel_r) strictly to training-cutoff annual
maximum daily discharge (never peeking into any fold's test period!).
- Per fold in Walk-Forward / LOYO: fits on training rows strictly <= cutoff / outside buffer.
- Production thresholds (data/thresholds.json, data/stations.json): fit across all real
  GloFAS v4 records (DATA_START_DATE..DATA_END_DATE).
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd
from scipy import stats

from ml.config import DATA_END_DATE, DATA_START_DATE

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.thresholds")


def fit_gumbel_thresholds_from_df(
    station_id: str,
    df: pd.DataFrame,
    fit_label: Optional[str] = None,
) -> Dict[str, Any]:
    """Fit 2/5/20-year Gumbel return thresholds + 24h surge trigger from an isolated dataframe."""
    work = df.copy()
    work["date"] = pd.to_datetime(work["date"])
    work = work.sort_values("date").reset_index(drop=True)
    work["year"] = work["date"].dt.year

    annual_max = work.groupby("year")["river_discharge"].max().dropna()
    years_count = len(annual_max)
    if years_count < 8:
        raise ValueError(f"Insufficient years ({years_count}) to fit Gumbel distribution for {station_id}")

    loc, scale = stats.gumbel_r.fit(annual_max.values)
    q_2yr = float(stats.gumbel_r.ppf(0.50, loc=loc, scale=scale))
    q_5yr = float(stats.gumbel_r.ppf(0.80, loc=loc, scale=scale))
    q_20yr = float(stats.gumbel_r.ppf(0.95, loc=loc, scale=scale))

    q_2yr = max(q_2yr, float(annual_max.quantile(0.40)))
    q_5yr = max(q_5yr, q_2yr * 1.15)
    q_20yr = max(q_20yr, q_5yr * 1.20)

    work["delta_q_24h"] = work["river_discharge"].diff(1)
    monsoon_df = work[work["date"].dt.month.isin([6, 7, 8, 9, 10])]
    pos_deltas = monsoon_df[monsoon_df["delta_q_24h"] > 0]["delta_q_24h"]
    p90_surge = float(pos_deltas.quantile(0.90)) if len(pos_deltas) > 0 else q_2yr * 0.15
    rising_fast_threshold = max(round(p90_surge, 1), round(q_2yr * 0.15, 1))

    d_min = str(work["date"].min().date())
    d_max = str(work["date"].max().date())
    period_str = fit_label or f"{d_min} to {d_max}"

    return {
        "station_id": station_id,
        "method": f"Gumbel (GEV Type I) fit to GloFAS v4 annual maximum discharge ({d_min[:4]}-{d_max[:4]})",
        "fit_period": period_str,
        "loc": round(float(loc), 3),
        "scale": round(float(scale), 3),
        "years_analyzed": years_count,
        "empirical_annual_max_mean": round(float(annual_max.mean()), 2),
        "empirical_annual_max_peak": round(float(annual_max.max()), 2),
        "watch_threshold_2yr": round(q_2yr, 2),
        "warning_threshold_5yr": round(q_5yr, 2),
        "danger_threshold_20yr": round(q_20yr, 2),
        "rising_fast_threshold_24h": rising_fast_threshold,
        "cwc_gauge_note": (
            f"Model-relative hydrological thresholds derived from GloFAS v4 reanalysis "
            f"({d_min[:4]}-{d_max[:4]}). Not official CWC gauge warning/danger levels."
        ),
    }


def compute_station_thresholds(
    station_id: str,
    csv_path: Path,
    end_date: str = DATA_END_DATE,
) -> Dict[str, Any]:
    if not csv_path.exists():
        raise FileNotFoundError(f"Missing dataset at {csv_path}")
    df = pd.read_csv(csv_path)
    df["date"] = pd.to_datetime(df["date"])
    df = df[(df["date"] >= pd.Timestamp(DATA_START_DATE)) & (df["date"] <= pd.Timestamp(end_date))]
    res = fit_gumbel_thresholds_from_df(station_id, df)
    logger.info(
        "Station %s (%d yrs %s): Watch=%.1f, Warning=%.1f, Danger=%.1f, Rising=%.1f m3/s",
        station_id,
        res["years_analyzed"],
        res["fit_period"],
        res["watch_threshold_2yr"],
        res["warning_threshold_5yr"],
        res["danger_threshold_20yr"],
        res["rising_fast_threshold_24h"],
    )
    return res


def main() -> None:
    stations_file = Path("data/stations.json")
    raw_dir = Path("data/raw")
    stations = json.loads(stations_file.read_text(encoding="utf-8"))
    thresholds_summary = {}

    for st in stations:
        st_id = st["id"]
        th = compute_station_thresholds(st_id, raw_dir / f"{st_id}_merged.csv")
        thresholds_summary[st_id] = th
        st["thresholds"] = {
            "watch": th["watch_threshold_2yr"],
            "warning": th["warning_threshold_5yr"],
            "danger": th["danger_threshold_20yr"],
            "rising_fast_24h": th["rising_fast_threshold_24h"],
            "method": th["method"],
            "cwc_note": th["cwc_gauge_note"],
        }

    stations_file.write_text(json.dumps(stations, indent=2), encoding="utf-8")
    Path("data/thresholds.json").write_text(json.dumps(thresholds_summary, indent=2), encoding="utf-8")
    logger.info("Updated production Gumbel thresholds through %s.", DATA_END_DATE)


if __name__ == "__main__":
    main()
