"""
Part B Walk-Forward Experiments (ml/warning_experiments.py).
Compares 4 Warning-level detection methods strictly on pooled Walk-Forward folds (2010-2026):
  1. Baseline Median (p50 >= fold_warning)
  2. Upper Quantile Trigger (p90 >= fold_warning)
  3. High-Flow Sample-Weighted HGBR (p50_weighted >= fold_warning)
  4. Temporally-Calibrated Binary Exceedance Classifier (P(max_{1..3d} Q >= fold_warning) >= prob_thr)
     plus Watch classifier (P(max_{1..3d} Q >= fold_watch)).

Outputs trade-off tables per river across probability thresholds:
  - Episode hit rate (%)
  - False alarms per monsoon season (17 seasons: 2010-2026)
  - Mean lead days before Warning peak
  - Daily POD / FAR / CSI
And selects an operating threshold per river ONLY from Walk-Forward scores.
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.isotonic import IsotonicRegression

from ml.config import WALK_FORWARD_YEARS
from ml.evaluate import _load_clean_station_df
from ml.features import FEATURE_COLUMNS, enforce_quantile_order
from ml.thresholds import fit_gumbel_thresholds_from_df
from ml.train import MODELS_DIR, fit_hgbr_models, get_walk_forward_fold, invert_predictions

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.warning_exp")

PROB_THRESHOLDS = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50]

CLF_EXTRA_COLS = [
    "q_ratio_watch",
    "q_ratio_warn",
    "up_local_ratio",
    "rain_3d_sum",
]
CLF_FEATURES = FEATURE_COLUMNS + CLF_EXTRA_COLS


def add_causal_classifier_features(df_clean: pd.DataFrame, watch_th: float, warn_th: float) -> pd.DataFrame:
    """Add strictly causal threshold-ratio and 3-day cumulative rain features (no future leak)."""
    out = df_clean.copy()
    q0 = out["river_discharge"].values
    up0 = out["upstream_discharge"].values if "upstream_discharge" in out.columns else q0
    out["q_ratio_watch"] = q0 / max(watch_th, 1.0)
    out["q_ratio_warn"] = q0 / max(warn_th, 1.0)
    out["up_local_ratio"] = up0 / np.maximum(q0, 1.0)
    out["rain_3d_sum"] = pd.Series(out["precipitation_sum"].values, index=out.index).rolling(3, min_periods=1).sum().values
    return out


def eval_warning_rule(
    dates: pd.Series,
    q_obs: np.ndarray,
    warn_th_arr: np.ndarray,
    trigger_arr: np.ndarray,
) -> Dict[str, Any]:
    """
    Evaluate Warning-level exceedance trigger strictly on episode and daily metrics.
    An observed Warning episode is consecutive days with q_obs >= warn_th_arr.
    An episode is 'hit' if trigger_arr is True on any issue day inside [s - 3 .. e]
    (where issue day t forecasts t+1..t+3).
    """
    obs_flag = q_obs >= warn_th_arr
    trig = np.asarray(trigger_arr, dtype=bool)
    n = len(obs_flag)

    episodes: List[Tuple[int, int]] = []
    i = 0
    while i < n:
        if obs_flag[i]:
            s = i
            while i + 1 < n and obs_flag[i + 1]:
                i += 1
            episodes.append((s, i))
        i += 1

    hits = 0
    leads: List[int] = []
    in_obs_window = np.zeros(n, dtype=bool)
    for s, e in episodes:
        lo = max(0, s - 3)
        hi = e
        in_obs_window[lo:hi + 1] = True
        peak_idx = s + int(np.argmax(q_obs[s:e + 1]))
        hit_days = [k for k in range(lo, hi + 1) if trig[k]]
        if hit_days:
            hits += 1
            leads.append(max(0, peak_idx - hit_days[0]))

    fa_clusters = 0
    j = 0
    while j < n:
        if trig[j] and not in_obs_window[j]:
            fa_clusters += 1
            while j + 1 < n and trig[j + 1] and not in_obs_window[j + 1]:
                j += 1
        j += 1

    n_seasons = max(1, len(pd.to_datetime(dates).dt.year.unique()))
    # Daily check against max_{1..3d} observed exceedance
    obs_fut_any = np.zeros(n, dtype=bool)
    for shift in (1, 2, 3):
        shifted = np.zeros(n, dtype=bool)
        if shift < n:
            shifted[:-shift] = obs_flag[shift:]
        obs_fut_any |= shifted

    tp = int(np.sum(obs_fut_any & trig))
    fn = int(np.sum(obs_fut_any & (~trig)))
    fp = int(np.sum((~obs_fut_any) & trig))
    csi = round(tp / (tp + fn + fp), 3) if (tp + fn + fp) > 0 else 0.0
    pod = round(tp / (tp + fn), 3) if (tp + fn) > 0 else 0.0
    far = round(fp / (tp + fp), 3) if (tp + fp) > 0 else 0.0

    ep_rate = round(hits / len(episodes), 3) if episodes else 0.0
    fa_per_yr = round(fa_clusters / n_seasons, 2)
    ep_precision = (hits / (hits + fa_clusters)) if (hits + fa_clusters) > 0 else 0.0
    ep_f1 = round((2 * ep_rate * ep_precision) / (ep_rate + ep_precision), 3) if (ep_rate + ep_precision) > 0 else 0.0

    return {
        "episodes_total": len(episodes),
        "episodes_hit": hits,
        "episode_hit_rate": ep_rate,
        "false_alarm_clusters": fa_clusters,
        "false_alarms_per_season": fa_per_yr,
        "episode_f1": ep_f1,
        "mean_lead_days": round(float(np.mean(leads)), 2) if leads else None,
        "daily_3d_pod": pod,
        "daily_3d_far": far,
        "daily_3d_csi": csi,
    }


def fit_temporal_calibrated_classifier(
    df_tr: pd.DataFrame,
    y_col: str,
    watch_th: float,
    warn_th: float,
) -> Tuple[Any, Optional[IsotonicRegression]]:
    """
    Train binary HGBClassifier + Isotonic calibrator strictly inside causal training window:
      - earliest 75% of fold dates fit classifier
      - latest 25% of fold dates calibrate probabilities cleanly (zero future leakage)
      - final classifier refit on 100% of fold training rows
    """
    df_f = add_causal_classifier_features(df_tr, watch_th, warn_th)
    X_all = df_f[CLF_FEATURES]
    y_all = df_f[y_col].astype(int).values

    clf_base = HistGradientBoostingClassifier(
        max_iter=120,
        learning_rate=0.05,
        max_depth=4,
        min_samples_leaf=20,
        l2_regularization=2.0,
        random_state=42,
    )
    if len(np.unique(y_all)) < 2 or int(np.sum(y_all)) < 4:
        clf_base.fit(X_all, y_all)
        return clf_base, None

    split_idx = int(len(df_f) * 0.75)
    y_pre, y_cal = y_all[:split_idx], y_all[split_idx:]
    iso: Optional[IsotonicRegression] = None
    if len(np.unique(y_pre)) == 2 and len(np.unique(y_cal)) == 2 and int(np.sum(y_cal)) >= 3:
        clf_tmp = HistGradientBoostingClassifier(
            max_iter=120,
            learning_rate=0.05,
            max_depth=4,
            min_samples_leaf=20,
            l2_regularization=2.0,
            random_state=42,
        )
        clf_tmp.fit(X_all.iloc[:split_idx], y_pre)
        cal_probs = clf_tmp.predict_proba(X_all.iloc[split_idx:])[:, 1]
        iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
        iso.fit(cal_probs, y_cal)

    clf_base.fit(X_all, y_all)
    return clf_base, iso


def predict_calibrated_proba(
    clf: Any,
    iso: Optional[IsotonicRegression],
    df_te: pd.DataFrame,
    watch_th: float,
    warn_th: float,
) -> np.ndarray:
    df_f = add_causal_classifier_features(df_te, watch_th, warn_th)
    X_te = df_f[CLF_FEATURES]
    if hasattr(clf, "classes_") and len(clf.classes_) == 1:
        raw_p = np.full(len(X_te), float(clf.classes_[0]))
    else:
        raw_p = clf.predict_proba(X_te)[:, 1]
    if iso is not None:
        return np.clip(iso.predict(raw_p), 0.0, 1.0)
    return np.clip(raw_p, 0.0, 1.0)


def run_station_experiments(station: Dict[str, Any], df_raw: pd.DataFrame, df_clean: pd.DataFrame) -> Dict[str, Any]:
    st_id = station["id"]
    fold_thresholds = {
        yr: fit_gumbel_thresholds_from_df(st_id, df_raw[df_raw["date"] < pd.Timestamp(f"{yr}-01-01")])
        for yr in WALK_FORWARD_YEARS
    }

    dates_all, q_obs_all, warn_th_all = [], [], []
    trig_p50_all, trig_p90_all, trig_weighted_all = [], [], []
    clf_probs_warn_all = []

    for yr in WALK_FORWARD_YEARS:
        df_tr, df_te, _ = get_walk_forward_fold(df_clean, yr, window_mode="all_history")
        if df_tr.empty or df_te.empty:
            continue
        fw = float(fold_thresholds[yr]["watch_threshold_2yr"])
        fwn = float(fold_thresholds[yr]["warning_threshold_5yr"])

        # Build causal binary target in df_tr for Warning exceedance in [t+1..t+3]
        max_fut_tr = np.maximum.reduce([
            df_tr["target_raw_h1"].values,
            df_tr["target_raw_h2"].values,
            df_tr["target_raw_h3"].values,
        ])
        df_tr = df_tr.copy()
        df_tr["exceed_warn_3d"] = (max_fut_tr >= fwn).astype(int)

        X_tr, X_te = df_tr[FEATURE_COLUMNS], df_te[FEATURE_COLUMNS]
        q_te = df_te["river_discharge"].values

        # High-flow sample weighting: focus capacity on near-Watch/Warning & monsoon days
        hf_weights = 1.0 + 4.0 * np.clip(df_tr["river_discharge"].values / max(fw, 1.0), 0.0, 2.0)

        p50_max = np.zeros(len(df_te))
        p90_max = np.zeros(len(df_te))
        wt_max = np.zeros(len(df_te))

        for h in (1, 2, 3):
            y_tr = df_tr[f"target_log_h{h}"].values
            base_m = fit_hgbr_models(X_tr, y_tr, fit_quantiles=True, sample_weight=None)
            p_b = invert_predictions(base_m["point"].predict(X_te), q_te, "direct")
            p_90 = invert_predictions(base_m["q90"].predict(X_te), q_te, "direct")
            p_10 = invert_predictions(base_m["q10"].predict(X_te), q_te, "direct")
            _, p_b, p_90 = enforce_quantile_order(p_10, p_b, p_90)
            p50_max = np.maximum(p50_max, p_b)
            p90_max = np.maximum(p90_max, p_90)

            wt_m = HistGradientBoostingRegressor(
                max_iter=150, learning_rate=0.06, max_depth=5,
                min_samples_leaf=25, l2_regularization=1.5, random_state=42,
            )
            wt_m.fit(X_tr, y_tr, sample_weight=hf_weights)
            p_wt = invert_predictions(wt_m.predict(X_te), q_te, "direct")
            wt_max = np.maximum(wt_max, p_wt)

        clf, iso = fit_temporal_calibrated_classifier(df_tr, "exceed_warn_3d", fw, fwn)
        probs = predict_calibrated_proba(clf, iso, df_te, fw, fwn)

        dates_all.append(df_te["date"])
        q_obs_all.append(q_te)
        warn_th_all.append(np.full(len(df_te), fwn))
        trig_p50_all.append(p50_max >= fwn)
        trig_p90_all.append(p90_max >= fwn)
        trig_weighted_all.append(wt_max >= fwn)
        clf_probs_warn_all.append(probs)

    d_cat = pd.concat(dates_all, ignore_index=True)
    q_cat = np.concatenate(q_obs_all)
    w_cat = np.concatenate(warn_th_all)
    prob_cat = np.concatenate(clf_probs_warn_all)

    baselines = {
        "current_p50_median": eval_warning_rule(d_cat, q_cat, w_cat, np.concatenate(trig_p50_all)),
        "upper_p90_trigger": eval_warning_rule(d_cat, q_cat, w_cat, np.concatenate(trig_p90_all)),
        "high_flow_weighted_p50": eval_warning_rule(d_cat, q_cat, w_cat, np.concatenate(trig_weighted_all)),
    }

    tradeoff_table = []
    for p_thr in PROB_THRESHOLDS:
        res = eval_warning_rule(d_cat, q_cat, w_cat, prob_cat >= p_thr)
        tradeoff_table.append({"prob_threshold": p_thr, **res})

    # Choose operating threshold by Walk-Forward episode_f1 with false_alarms_per_season <= 1.5
    eligible = [r for r in tradeoff_table if r["false_alarms_per_season"] <= 1.5 and r["episodes_hit"] > 0]
    if eligible:
        chosen = max(eligible, key=lambda r: (r["episode_f1"], r["episode_hit_rate"], -r["false_alarms_per_season"]))
    else:
        chosen = max(tradeoff_table, key=lambda r: (r["episode_f1"], -r["false_alarms_per_season"]))

    # Fit production Warning & Watch classifiers on ALL data and save into station artifact
    prod_th = station["thresholds"]
    max_fut_prod = np.maximum.reduce([
        df_clean["target_raw_h1"].values,
        df_clean["target_raw_h2"].values,
        df_clean["target_raw_h3"].values,
    ])
    df_prod = df_clean.copy()
    df_prod["exceed_watch_3d"] = (max_fut_prod >= float(prod_th["watch"])).astype(int)
    df_prod["exceed_warn_3d"] = (max_fut_prod >= float(prod_th["warning"])).astype(int)

    watch_clf, watch_iso = fit_temporal_calibrated_classifier(
        df_prod, "exceed_watch_3d", float(prod_th["watch"]), float(prod_th["warning"])
    )
    warn_clf, warn_iso = fit_temporal_calibrated_classifier(
        df_prod, "exceed_warn_3d", float(prod_th["watch"]), float(prod_th["warning"])
    )

    bundle_path = MODELS_DIR / f"{st_id}_models.joblib"
    if bundle_path.exists():
        bundle = joblib.load(bundle_path)
        bundle["warning_classifier"] = {
            "clf": warn_clf,
            "iso": warn_iso,
            "watch_clf": watch_clf,
            "watch_iso": watch_iso,
            "operating_prob_threshold": chosen["prob_threshold"],
            "feature_columns": CLF_FEATURES,
            "prod_watch_th": float(prod_th["watch"]),
            "prod_warn_th": float(prod_th["warning"]),
            "low_confidence_warning": bool(chosen["episode_hit_rate"] < 0.40 or chosen["false_alarms_per_season"] > 1.0),
        }
        joblib.dump(bundle, bundle_path)

    return {
        "station_id": st_id,
        "station_name": station["name"],
        "baselines": baselines,
        "classifier_tradeoff_table": tradeoff_table,
        "selected_operating_point": chosen,
        "darakeswar_or_low_confidence_flag": bool(chosen["episode_hit_rate"] < 0.40 or chosen["daily_3d_csi"] < 0.25),
    }


def main() -> None:
    stations = json.loads(Path("data/stations.json").read_text(encoding="utf-8"))
    raw_dir = Path("data/raw")
    results: Dict[str, Any] = {}
    for st in stations:
        df_raw, df_clean = _load_clean_station_df(raw_dir / f"{st['id']}_merged.csv")
        res = run_station_experiments(st, df_raw, df_clean)
        results[st["id"]] = res
        op = res["selected_operating_point"]
        logger.info(
            "%s | Base p50 hit=%.2f (FA/yr=%.2f) | p90 hit=%.2f (FA/yr=%.2f) | Wt p50 hit=%.2f (FA/yr=%.2f) | Best Clf thr=%.2f hit=%.2f FA/yr=%.2f CSI=%.3f",
            st["id"],
            res["baselines"]["current_p50_median"]["episode_hit_rate"],
            res["baselines"]["current_p50_median"]["false_alarms_per_season"],
            res["baselines"]["upper_p90_trigger"]["episode_hit_rate"],
            res["baselines"]["upper_p90_trigger"]["false_alarms_per_season"],
            res["baselines"]["high_flow_weighted_p50"]["episode_hit_rate"],
            res["baselines"]["high_flow_weighted_p50"]["false_alarms_per_season"],
            op["prob_threshold"], op["episode_hit_rate"], op["false_alarms_per_season"], op["daily_3d_csi"],
        )
    Path("models/warning_experiments.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
