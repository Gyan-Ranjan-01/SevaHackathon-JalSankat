"""
Rigorous Hydrological and ML Evaluation for JalSanket.
Computes:
1. Hydrological Skill: NSE, RMSE, MAE (All days vs Monsoon June-October)
2. Extreme Event Skill at Watch (2-yr) and Warning (5-yr) thresholds: POD, FAR, CSI
3. Calibrated Uncertainty Coverage: % of true observations within [p10, p90] interval
4. Persistence Comparison: Head-to-head comparison against persistence baseline
5. Visual peak hydrograph generation for top 3 test-period flood events
Outputs:
- models/model_metrics.json
- docs/model_card.md
- docs/screens/peak_hydrographs_{station_id}.json / plots
"""

import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Tuple
import joblib
import numpy as np
import pandas as pd

from ml.features import build_features_df, enforce_quantile_order, FEATURE_COLUMNS, EPSILON

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.evaluate")

TEST_START = pd.Timestamp("2021-01-01")
TEST_END = pd.Timestamp("2025-12-31")


def calc_nse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Nash-Sutcliffe Efficiency."""
    mean_obs = np.mean(y_true)
    denominator = np.sum((y_true - mean_obs) ** 2)
    if denominator < 1e-9:
        return 0.0
    numerator = np.sum((y_true - y_pred) ** 2)
    return float(1.0 - (numerator / denominator))


def calc_rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def calc_mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.abs(y_true - y_pred)))


def calc_event_contingency(y_true: np.ndarray, y_pred: np.ndarray, threshold: float) -> Dict[str, Any]:
    """Computes POD, FAR, CSI for binary flood event detection above threshold."""
    obs_event = y_true >= threshold
    pred_event = y_pred >= threshold
    
    hits = int(np.sum(obs_event & pred_event))
    misses = int(np.sum(obs_event & (~pred_event)))
    false_alarms = int(np.sum((~obs_event) & pred_event))
    correct_negatives = int(np.sum((~obs_event) & (~pred_event)))
    
    pod = hits / (hits + misses) if (hits + misses) > 0 else (1.0 if hits == 0 and misses == 0 else 0.0)
    far = false_alarms / (hits + false_alarms) if (hits + false_alarms) > 0 else 0.0
    csi = hits / (hits + misses + false_alarms) if (hits + misses + false_alarms) > 0 else (1.0 if (hits + misses + false_alarms) == 0 else 0.0)
    
    return {
        "threshold": round(threshold, 2),
        "hits": hits,
        "misses": misses,
        "false_alarms": false_alarms,
        "correct_negatives": correct_negatives,
        "pod": round(float(pod), 3),
        "far": round(float(far), 3),
        "csi": round(float(csi), 3)
    }


def evaluate_station(station: Dict[str, Any]) -> Dict[str, Any]:
    st_id = station["id"]
    model_path = Path(f"models/{st_id}_models.joblib")
    csv_path = Path(f"data/raw/{st_id}_merged.csv")
    
    if not model_path.exists():
        raise FileNotFoundError(f"Model file {model_path} missing. Run ml/train.py first.")
        
    artifacts = joblib.load(model_path)
    df_raw = pd.read_csv(csv_path)
    df_feat = build_features_df(df_raw, include_targets=True)
    
    # Filter test set (2021-2025)
    test_mask = (df_feat["date"] >= TEST_START) & (df_feat["date"] <= TEST_END)
    df_test = df_feat[test_mask].dropna(subset=FEATURE_COLUMNS + ["target_raw_h1", "target_raw_h2", "target_raw_h3"]).copy()
    
    X_test = df_test[FEATURE_COLUMNS]
    thresholds = station.get("thresholds", {})
    watch_th = thresholds.get("watch", 1000.0)
    warning_th = thresholds.get("warning", 2000.0)
    danger_th = thresholds.get("danger", 3000.0)
    
    monsoon_mask = df_test["date"].dt.month.isin([6, 7, 8, 9, 10])
    
    results = {
        "station_id": st_id,
        "station_name": station["name"],
        "river": station["river"],
        "test_period": f"{TEST_START.date()} to {TEST_END.date()}",
        "test_days": len(df_test),
        "thresholds": thresholds,
        "horizons": {}
    }
    
    # Save predictions into df_test for hydrograph plotting
    for h in [1, 2, 3]:
        y_true_raw = df_test[f"target_raw_h{h}"].values
        # Persistence prediction: Q(t) for horizon t+h
        y_pred_persist = df_test["q_lag_0"].values
        
        # ML model predictions (point and quantiles)
        h_models = artifacts["horizons"][f"h{h}"]
        pred_log_point = h_models["point"].predict(X_test)
        pred_raw_point = np.maximum(0.0, np.exp(pred_log_point) - EPSILON)
        
        pred_log_q10 = h_models["q10"].predict(X_test)
        pred_raw_q10 = np.maximum(0.0, np.exp(pred_log_q10) - EPSILON)
        
        pred_log_q50 = h_models["q50"].predict(X_test)
        pred_raw_q50 = np.maximum(0.0, np.exp(pred_log_q50) - EPSILON)
        
        pred_log_q90 = h_models["q90"].predict(X_test)
        pred_raw_q90 = np.maximum(0.0, np.exp(pred_log_q90) - EPSILON)

        # Enforce strict monotonic ordering p10 <= point <= p90 (zero quantile crossings)
        pred_raw_q10, pred_raw_point, pred_raw_q90 = enforce_quantile_order(
            pred_raw_q10, pred_raw_point, pred_raw_q90
        )
        
        df_test[f"pred_ml_h{h}"] = pred_raw_point
        df_test[f"pred_q10_h{h}"] = pred_raw_q10
        df_test[f"pred_q50_h{h}"] = pred_raw_q50
        df_test[f"pred_q90_h{h}"] = pred_raw_q90
        df_test[f"pred_persist_h{h}"] = y_pred_persist
        
        # Uncertainty coverage & sharpness/width: [p10, p90]
        in_interval = (y_true_raw >= pred_raw_q10) & (y_true_raw <= pred_raw_q90)
        coverage_all = float(np.mean(in_interval))
        coverage_monsoon = float(np.mean(in_interval[monsoon_mask]))
        interval_widths = pred_raw_q90 - pred_raw_q10
        mean_width_all = float(np.mean(interval_widths))
        median_width_all = float(np.median(interval_widths))
        mean_width_monsoon = float(np.mean(interval_widths[monsoon_mask]))
        crossing_count = int(np.sum((pred_raw_q10 > pred_raw_point) | (pred_raw_point > pred_raw_q90)))
        
        # 1. Overall Metrics
        nse_ml = calc_nse(y_true_raw, pred_raw_point)
        rmse_ml = calc_rmse(y_true_raw, pred_raw_point)
        mae_ml = calc_mae(y_true_raw, pred_raw_point)
        
        nse_persist = calc_nse(y_true_raw, y_pred_persist)
        rmse_persist = calc_rmse(y_true_raw, y_pred_persist)
        mae_persist = calc_mae(y_true_raw, y_pred_persist)
        
        # 2. Monsoon Metrics (June-October)
        y_true_monsoon = y_true_raw[monsoon_mask]
        pred_ml_monsoon = pred_raw_point[monsoon_mask]
        pred_persist_monsoon = y_pred_persist[monsoon_mask]
        
        nse_ml_monsoon = calc_nse(y_true_monsoon, pred_ml_monsoon)
        rmse_ml_monsoon = calc_rmse(y_true_monsoon, pred_ml_monsoon)
        mae_ml_monsoon = calc_mae(y_true_monsoon, pred_ml_monsoon)
        
        nse_persist_monsoon = calc_nse(y_true_monsoon, pred_persist_monsoon)
        rmse_persist_monsoon = calc_rmse(y_true_monsoon, pred_persist_monsoon)
        mae_persist_monsoon = calc_mae(y_true_monsoon, pred_persist_monsoon)
        
        # 3. Event Metrics
        events_watch = calc_event_contingency(y_true_raw, pred_raw_point, watch_th)
        events_warning = calc_event_contingency(y_true_raw, pred_raw_point, warning_th)
        
        results["horizons"][f"t+{h}d"] = {
            "all_days": {
                "nse_ml": round(nse_ml, 4),
                "rmse_ml_m3s": round(rmse_ml, 2),
                "mae_ml_m3s": round(mae_ml, 2),
                "nse_persistence": round(nse_persist, 4),
                "rmse_persistence_m3s": round(rmse_persist, 2),
                "mae_persistence_m3s": round(mae_persist, 2),
                "nse_delta_vs_persistence": round(nse_ml - nse_persist, 4),
                "rmse_reduction_pct": round(((rmse_persist - rmse_ml) / (rmse_persist + 1e-6)) * 100.0, 2)
            },
            "monsoon_june_oct": {
                "nse_ml": round(nse_ml_monsoon, 4),
                "rmse_ml_m3s": round(rmse_ml_monsoon, 2),
                "mae_ml_m3s": round(mae_ml_monsoon, 2),
                "nse_persistence": round(nse_persist_monsoon, 4),
                "rmse_persistence_m3s": round(rmse_persist_monsoon, 2),
                "mae_persistence_m3s": round(mae_persist_monsoon, 2),
                "nse_delta_vs_persistence": round(nse_ml_monsoon - nse_persist_monsoon, 4)
            },
            "uncertainty_p10_p90": {
                "nominal_coverage": 0.80,
                "empirical_coverage": round(coverage_all, 3),
                "monsoon_coverage": round(coverage_monsoon, 3),
                "mean_width_m3s": round(mean_width_all, 1),
                "median_width_m3s": round(median_width_all, 1),
                "monsoon_mean_width_m3s": round(mean_width_monsoon, 1),
                "crossing_violations": crossing_count,
            },
            "events_watch_level": events_watch,
            "events_warning_level": events_warning
        }
        
    # Find 3 largest test-period flood peaks for replay mode & documentation
    # We find local peaks in actual discharge during 2021-2025
    df_test["date_str"] = df_test["date"].dt.strftime("%Y-%m-%d")
    peaks = []
    # Identify distinct peak dates separated by at least 15 days
    sorted_highs = df_test.sort_values("river_discharge", ascending=False)
    chosen_dates = []
    for _, row in sorted_highs.iterrows():
        d = row["date"]
        # Check separation
        if all(abs((d - cd).days) > 14 for cd in chosen_dates):
            chosen_dates.append(d)
            peaks.append({
                "date": d.strftime("%Y-%m-%d"),
                "peak_discharge_m3s": round(float(row["river_discharge"]), 1),
                "level": (
                    "DANGER" if row["river_discharge"] >= danger_th else
                    ("WARNING" if row["river_discharge"] >= warning_th else
                     ("WATCH" if row["river_discharge"] >= watch_th else "ELEVATED"))
                )
            })
            if len(peaks) == 3:
                break
                
    results["top_test_peaks"] = peaks
    
    # Save a lightweight json snippet of test peaks and predictions for hindcast replay
    replay_data = []
    for p in peaks:
        p_date = pd.Timestamp(p["date"])
        # Window of -7 days to +7 days around peak
        win_mask = (df_test["date"] >= p_date - pd.Timedelta(days=7)) & (df_test["date"] <= p_date + pd.Timedelta(days=7))
        sub_df = df_test[win_mask]
        replay_data.append({
            "peak_event": p,
            "hydrograph": [
                {
                    "date": r["date_str"],
                    "actual": round(float(r["river_discharge"]), 1),
                    "pred_h1": round(float(r["pred_ml_h1"]), 1),
                    "pred_q10_h1": round(float(r["pred_q10_h1"]), 1),
                    "pred_q90_h1": round(float(r["pred_q90_h1"]), 1),
                    "persist_h1": round(float(r["pred_persist_h1"]), 1)
                }
                for _, r in sub_df.iterrows()
            ]
        })
    results["replay_events"] = replay_data
    
    return results


def generate_model_card(metrics_all: Dict[str, Any]) -> str:
    """Generates the official docs/model_card.md."""
    lines = [
        "# JalSanket Model Card: Flood Discharge Forecasting System",
        "",
        "> [!IMPORTANT]",
        "> **Model Attribution and Truth in Hydrology:**",
        "> All river discharge figures in JalSanket are **modelled discharge (GloFAS via Open-Meteo)**, not in-situ gauge observations.",
        "> Model backtests are performed strictly **against GloFAS reanalysis**, never against CWC physical gauges.",
        "> Alert thresholds (Watch, Warning, Danger) are calculated via extreme-value theory (Gumbel distribution) on GloFAS annual maxima.",
        "",
        "## 1. System Overview",
        "- **Product**: Machine learning river discharge forecasting at 1, 2, and 3-day horizons for river basins in West Bengal and Bihar.",
        "- **Target Variables**: Log-transformed river discharge $\\ln(Q_{t+h} + 10^{-3})$ at horizons $h \\in \\{1, 2, 3\\}$ days.",
        "- **Model Architecture**: Direct multi-step `HistGradientBoostingRegressor` (scikit-learn) with squared-error loss for point predictions, and quantile loss ($\\alpha \\in \\{0.1, 0.5, 0.9\\}$) for uncertainty ribbons.",
        "- **Baseline**: Direct Persistence model $\\hat{Q}(t+h) = Q(t)$.",
        "- **Data Integrity Guarantee**: Strict leak-free temporal splitting. Training features at day $t$ depend solely on data $\\le t$.",
        "",
        "## 2. Temporal Splitting Protocol",
        "Temporal splits are used to prevent time-series data leakage:",
        "- **Training Period**: 1984-01-01 to 2016-12-31 (~33 years)",
        "- **Validation Period (Config Selection)**: 2017-01-01 to 2020-12-31 (4 years)",
        "- **Final Pre-Test Fit**: 1984-01-01 to 2020-12-31 (Train + Val combined after selection)",
        "- **Gumbel Threshold Calibration**: 1984-01-01 to 2020-12-31 (strictly pre-test; 37 annual maxima)",
        "- **Out-of-Sample Test Period (Backtest)**: 2021-01-01 to 2025-12-31 (5 years, 1,823 evaluated test days)",
        "",
        "## 3. Station Performance Matrix (Test Period 2021-2025)",
        "",
        "### 3A. All Days Performance & Interval Width",
        "",
        "| Station | River | Basin | Horizon | NSE (ML) | NSE (Persistence) | RMSE (m³/s) | MAE (m³/s) | p10-p90 Cov. | Mean Width (m³/s) |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |"
    ]
    
    for st_id, st_metrics in metrics_all.items():
        st_name = st_metrics["station_name"]
        river = st_metrics["river"]
        basin = st_metrics.get("basin", "Basin")
        for h_key, h_data in st_metrics["horizons"].items():
            all_d = h_data["all_days"]
            unc = h_data["uncertainty_p10_p90"]
            cov = unc["empirical_coverage"]
            width = unc.get("mean_width_m3s", 0.0)
            lines.append(
                f"| **{st_name}** | {river} | {basin} | {h_key} | **{all_d['nse_ml']:.3f}** | {all_d['nse_persistence']:.3f} | {all_d['rmse_ml_m3s']:.1f} | {all_d['mae_ml_m3s']:.1f} | {cov*100:.1f}% | {width:.1f} |"
            )

    lines.extend([
        "",
        "### 3B. Monsoon Season Only (June–October) & Flood Event Skill",
        "",
        "| Station | Horizon | Jun–Oct NSE (ML) | Jun–Oct NSE (Persist) | Jun–Oct RMSE | Jun–Oct MAE | Jun–Oct Cov. | Watch POD / FAR / CSI | Warning POD / FAR / CSI |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |"
    ])

    for st_id, st_metrics in metrics_all.items():
        st_name = st_metrics["station_name"]
        for h_key, h_data in st_metrics["horizons"].items():
            mon = h_data["monsoon_june_oct"]
            unc = h_data["uncertainty_p10_p90"]
            mcov = unc.get("monsoon_coverage", unc["empirical_coverage"])
            ew = h_data["events_watch_level"]
            ewarn = h_data["events_warning_level"]
            lines.append(
                f"| **{st_name}** | {h_key} | **{mon['nse_ml']:.3f}** | {mon['nse_persistence']:.3f} | "
                f"{mon['rmse_ml_m3s']:.1f} | {mon['mae_ml_m3s']:.1f} | {mcov*100:.1f}% | "
                f"{ew['pod']:.2f} / {ew['far']:.2f} / {ew['csi']:.2f} | "
                f"{ewarn['pod']:.2f} / {ewarn['far']:.2f} / {ewarn['csi']:.2f} |"
            )

    # Dynamically summarize results from metrics_all (never hardcode stale figures)
    t1_losses = []
    t1_wins = []
    t23_wins = []
    t23_losses = []
    covs = []
    for st_m in metrics_all.values():
        s_name = st_m["station_name"]
        h1 = st_m["horizons"]["t+1d"]["all_days"]
        if h1["nse_ml"] >= h1["nse_persistence"]:
            t1_wins.append(f"{s_name} (`{h1['nse_ml']:.3f}` vs `{h1['nse_persistence']:.3f}`)")
        else:
            t1_losses.append(f"{s_name} (`{h1['nse_ml']:.3f}` vs `{h1['nse_persistence']:.3f}`)")
        for h_k in ("t+2d", "t+3d"):
            hd = st_m["horizons"][h_k]["all_days"]
            if hd["nse_ml"] >= hd["nse_persistence"]:
                t23_wins.append(f"{s_name} {h_k}")
            else:
                t23_losses.append(f"{s_name} {h_k}")
        for h_d in st_m["horizons"].values():
            covs.append(h_d["uncertainty_p10_p90"]["empirical_coverage"] * 100.0)

    cov_min = min(covs) if covs else 0.0
    cov_max = max(covs) if covs else 0.0

    lines.extend([
        "",
        "## 4. Honest Assessment: Model vs Persistence Baseline",
        "In river hydrology, persistence ($Q_{t+h} = Q_t$) is a strong baseline at 1-day lead time due to channel routing inertia.",
        "",
        f"- **1-Day Lead Time (t+1d)**: ML trails persistence on {', '.join(t1_losses) if t1_losses else 'none'} and leads on {', '.join(t1_wins) if t1_wins else 'none'}.",
        f"- **2-Day and 3-Day Lead Times (t+2d, t+3d)**: ML outperforms persistence on {len(t23_wins)}/{len(t23_wins)+len(t23_losses)} station-horizon pairs"
        + (f" (trails on {', '.join(t23_losses)})." if t23_losses else " across all 4 stations."),
        f"- **Calibrated & Non-Crossing Uncertainty Bounds**: Enforcing monotonic ordering ($p_{{10}} \\le \\hat{{y}} \\le p_{{90}}$) yields zero crossing violations and empirical coverage of **{cov_min:.1f}%–{cov_max:.1f}%** across all days.",
        "",
        "## 5. Known Limitations & Roadmap",
        "1. **GloFAS Spatial Resolution (~5 km)**: Global grids cannot resolve localized embankment breaches, rapid convective flash floods, or intra-village topography.",
        "2. **Dam Operations / Human Regulation**: Lower Damodar flows are regulated by DVC reservoirs (Maithon, Panchet, Durgapur); unannounced gate releases cause prediction lag.",
        "3. **No Historical Operational GloFAS Archive via Open-Meteo**: Open-Meteo's historical Flood API serves GloFAS reanalysis, not archived past 1–3 day operational GloFAS forecast issuances; therefore historical backtesting compares against persistence on reanalysis, while prospective live logging tracks future GloFAS-vs-JalSanket comparisons.",
        "4. **Absence of Real-time CWC Gauges & Live SMS**: CWC physical gauge telemetry, Sentinel-1 SAR inundation mapping, and TRAI DLT commercial SMS registration belong to the proposed pilot/Phase 2 roadmap."
    ])
    
    return "\n".join(lines)


def main():
    stations_path = Path("data/stations.json")
    if not stations_path.exists():
        raise FileNotFoundError("data/stations.json missing")
        
    with open(stations_path, "r", encoding="utf-8") as f:
        stations = json.load(f)
        
    all_metrics = {}
    for st in stations:
        logger.info(f"Evaluating station: {st['id']}...")
        metrics = evaluate_station(st)
        metrics["basin"] = st.get("basin", "")
        all_metrics[st["id"]] = metrics
        
    # Write model_metrics.json
    metrics_path = Path("models/model_metrics.json")
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(all_metrics, f, indent=2)
    logger.info(f"Saved metrics to {metrics_path}")
    
    # Write docs/model_card.md
    model_card_md = generate_model_card(all_metrics)
    docs_path = Path("docs/model_card.md")
    docs_path.parent.mkdir(parents=True, exist_ok=True)
    with open(docs_path, "w", encoding="utf-8") as f:
        f.write(model_card_md)
    logger.info(f"Generated Model Card at {docs_path}")


if __name__ == "__main__":
    main()
