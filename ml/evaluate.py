"""
Comprehensive Evaluation & Selection Pipeline for JalSanket (v2).
Executes Rule 4 & Phase 1 experiments strictly on Walk-Forward (2010-2026) and
Leave-One-Year-Out (1998-2026 with +/-14d buffer), compares ML (Direct & Residual HGBR)
against Persistence and Ridge ARX baselines, evaluates flood event hit-rate/lead-time,
selects winning window & formulation by aggregate Walk-Forward score, retrains production
models on 1997-2026-12-04, and writes models/model_metrics.json.
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
import sklearn

from ml.config import (
    DATA_END_DATE,
    DATA_START_DATE,
    LEGACY_SPLIT,
    LOYO_BUFFER_DAYS,
    LOYO_YEARS,
    TRAINING_WINDOWS,
    WALK_FORWARD_YEARS,
)
from ml.features import FEATURE_COLUMNS, build_features_df, enforce_quantile_order
from ml.thresholds import fit_gumbel_thresholds_from_df
from ml.train import (
    fit_arx_linear,
    fit_hgbr_models,
    get_loyo_fold,
    get_walk_forward_fold,
    invert_predictions,
    train_production_models,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.evaluate")


def calc_nse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    denom = float(np.sum((y_true - np.mean(y_true)) ** 2))
    if denom < 1e-9:
        return 0.0
    return float(1.0 - np.sum((y_true - y_pred) ** 2) / denom)


def calc_rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def calc_mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.abs(y_true - y_pred)))


def calc_event_metrics(
    y_true: np.ndarray, y_pred: np.ndarray, threshold: float
) -> Dict[str, Any]:
    obs = y_true >= threshold
    prd = y_pred >= threshold
    hits = int(np.sum(obs & prd))
    misses = int(np.sum(obs & (~prd)))
    false_alarms = int(np.sum((~obs) & prd))
    correct_neg = int(np.sum((~obs) & (~prd)))
    pod = float(hits / (hits + misses)) if (hits + misses) > 0 else 0.0
    far = float(false_alarms / (hits + false_alarms)) if (hits + false_alarms) > 0 else 0.0
    csi = float(hits / (hits + misses + false_alarms)) if (hits + misses + false_alarms) > 0 else 0.0
    return {
        "threshold": round(float(threshold), 2),
        "hits": hits,
        "misses": misses,
        "false_alarms": false_alarms,
        "correct_negatives": correct_neg,
        "pod": round(pod, 3),
        "far": round(far, 3),
        "csi": round(csi, 3),
    }


def calc_flood_episode_skill(
    dates: pd.Series,
    y_true: np.ndarray,
    y_pred: np.ndarray,
    thresholds_by_row: np.ndarray,
    horizon_days: int,
) -> Dict[str, Any]:
    """
    Cluster consecutive days where observed discharge >= fold_watch into distinct flood episodes.
    An episode is 'hit' if forecast exceeds fold_watch on any day inside [episode_start - 3d, episode_end].
    Lead days measures days from earliest warning issuance before or at episode peak.
    """
    obs_flag = y_true >= thresholds_by_row
    pred_flag = y_pred >= thresholds_by_row

    episodes: List[Tuple[int, int]] = []
    i = 0
    n = len(obs_flag)
    while i < n:
        if obs_flag[i]:
            start = i
            while i + 1 < n and obs_flag[i + 1]:
                i += 1
            episodes.append((start, i))
        i += 1

    hits = 0
    lead_days_list: List[int] = []
    in_any_obs = np.zeros(n, dtype=bool)
    for s, e in episodes:
        lo = max(0, s - 3)
        hi = min(n - 1, e)
        in_any_obs[lo:(hi + 1)] = True
        peak_idx = s + int(np.argmax(y_true[s:(e + 1)]))
        hit_indices = [k for k in range(lo, hi + 1) if pred_flag[k]]
        if hit_indices:
            hits += 1
            earliest = hit_indices[0]
            # Target date is earliest + horizon_days; lead relative to peak
            lead = max(0, (peak_idx - earliest) + horizon_days)
            lead_days_list.append(lead)

    # False alarm clusters outside +/-3d of real episodes
    fa_episodes = 0
    j = 0
    while j < n:
        if pred_flag[j] and not in_any_obs[j]:
            fa_episodes += 1
            while j + 1 < n and pred_flag[j + 1] and not in_any_obs[j + 1]:
                j += 1
        j += 1

    total = len(episodes)
    return {
        "episodes_total": total,
        "episodes_hit": hits,
        "episode_hit_rate": round(float(hits / total), 3) if total > 0 else 0.0,
        "false_alarm_episodes": fa_episodes,
        "mean_lead_days_before_peak": round(float(np.mean(lead_days_list)), 2) if lead_days_list else None,
    }


def _load_clean_station_df(csv_path: Path) -> Tuple[pd.DataFrame, pd.DataFrame]:
    df_raw = pd.read_csv(csv_path)
    df_raw["date"] = pd.to_datetime(df_raw["date"])
    df_raw = df_raw[df_raw["date"] >= pd.Timestamp(DATA_START_DATE)].sort_values("date").reset_index(drop=True)
    df_feat = build_features_df(df_raw, include_targets=True)
    df_clean = df_feat.dropna(
        subset=FEATURE_COLUMNS + ["target_log_h1", "target_log_h2", "target_log_h3"]
    ).copy()
    return df_raw, df_clean


def run_window_and_formulation_selection(
    station_dfs: Dict[str, Tuple[pd.DataFrame, pd.DataFrame]]
) -> Tuple[List[Dict[str, Any]], str, str]:
    """
    Evaluate all 4 Rule 4 windows x {direct, residual} across Walk-Forward 2010..2026 (fast point pass).
    Selects (winning_window, winning_formulation) strictly by aggregate Walk-Forward mean NSE.
    """
    summary: List[Dict[str, Any]] = []
    best_score = -1e9
    best_cfg = ("all_history", "direct")

    for formulation in ("direct", "residual"):
        target_prefix = "target_res_h" if formulation == "residual" else "target_log_h"
        for window_mode in TRAINING_WINDOWS:
            pair_nses: List[float] = []
            pair_rmses: List[float] = []
            persist_nses: List[float] = []
            ridge_nses: List[float] = []

            for st_id, (_df_raw, df_clean) in station_dfs.items():
                for h in (1, 2, 3):
                    all_y, all_ml, all_per, all_rid = [], [], [], []
                    for yr in WALK_FORWARD_YEARS:
                        df_tr, df_te, w_tr = get_walk_forward_fold(df_clean, yr, window_mode=window_mode)
                        if df_tr.empty or df_te.empty:
                            continue
                        X_tr, y_tr = df_tr[FEATURE_COLUMNS], df_tr[f"{target_prefix}{h}"].values
                        X_te, y_te_raw = df_te[FEATURE_COLUMNS], df_te[f"target_raw_h{h}"].values
                        q_te = df_te["river_discharge"].values

                        models = fit_hgbr_models(X_tr, y_tr, fit_quantiles=False, sample_weight=w_tr)
                        ridge = fit_arx_linear(X_tr, y_tr, sample_weight=w_tr)

                        pred_ml = invert_predictions(models["point"].predict(X_te), q_te, formulation)
                        pred_rid = invert_predictions(ridge.predict(X_te), q_te, formulation)

                        all_y.append(y_te_raw)
                        all_ml.append(pred_ml)
                        all_per.append(q_te)
                        all_rid.append(pred_rid)

                    yt = np.concatenate(all_y)
                    ym = np.concatenate(all_ml)
                    yp = np.concatenate(all_per)
                    yrg = np.concatenate(all_rid)
                    pair_nses.append(calc_nse(yt, ym))
                    pair_rmses.append(calc_rmse(yt, ym))
                    persist_nses.append(calc_nse(yt, yp))
                    ridge_nses.append(calc_nse(yt, yrg))

            mean_nse = float(np.mean(pair_nses))
            row = {
                "formulation": formulation,
                "window_mode": window_mode,
                "mean_walk_forward_nse": round(mean_nse, 4),
                "mean_walk_forward_rmse": round(float(np.mean(pair_rmses)), 2),
                "mean_persistence_nse": round(float(np.mean(persist_nses)), 4),
                "mean_ridge_nse": round(float(np.mean(ridge_nses)), 4),
            }
            summary.append(row)
            logger.info(
                "Selection [%s | %s]: WF Mean NSE=%.4f (Persist=%.4f, Ridge=%.4f) | Mean RMSE=%.2f",
                formulation,
                window_mode,
                row["mean_walk_forward_nse"],
                row["mean_persistence_nse"],
                row["mean_ridge_nse"],
                row["mean_walk_forward_rmse"],
            )
            if mean_nse > best_score:
                best_score = mean_nse
                best_cfg = (window_mode, formulation)

    logger.info("Selected winning config by Walk-Forward NSE: window=%s, formulation=%s", best_cfg[0], best_cfg[1])
    return summary, best_cfg[0], best_cfg[1]


def evaluate_station_full(
    station: Dict[str, Any],
    df_raw: pd.DataFrame,
    df_clean: pd.DataFrame,
    window_mode: str,
    formulation: str,
    prod_thresholds: Dict[str, Any],
) -> Dict[str, Any]:
    st_id = station["id"]
    target_prefix = "target_res_h" if formulation == "residual" else "target_log_h"

    # Pre-compute strictly causal per-year Gumbel thresholds for Walk-Forward years
    fold_thresholds: Dict[int, Dict[str, Any]] = {}
    for yr in WALK_FORWARD_YEARS:
        cut = pd.Timestamp(f"{yr}-01-01")
        hist_slice = df_raw[df_raw["date"] < cut]
        fold_thresholds[yr] = fit_gumbel_thresholds_from_df(st_id, hist_slice)

    wf_horizons: Dict[str, Any] = {}
    loyo_horizons: Dict[str, Any] = {}

    for h in (1, 2, 3):
        # 1) Walk-Forward (2010..2026) with point + quantiles + Ridge + Persistence + per-year
        dates_all, y_true_all, ml_pt_all, ml_10_all, ml_90_all = [], [], [], [], []
        per_all, rid_all, watch_arr, warn_arr = [], [], [], []
        per_year_rows: List[Dict[str, Any]] = []

        for yr in WALK_FORWARD_YEARS:
            df_tr, df_te, w_tr = get_walk_forward_fold(df_clean, yr, window_mode=window_mode)
            if df_tr.empty or df_te.empty:
                continue

            X_tr = df_tr[FEATURE_COLUMNS]
            y_tr = df_tr[f"{target_prefix}{h}"].values
            X_te = df_te[FEATURE_COLUMNS]
            y_te = df_te[f"target_raw_h{h}"].values
            q_te = df_te["river_discharge"].values

            hgbr = fit_hgbr_models(X_tr, y_tr, fit_quantiles=True, sample_weight=w_tr)
            ridge = fit_arx_linear(X_tr, y_tr, sample_weight=w_tr)

            raw_pt = hgbr["point"].predict(X_te)
            raw_10 = hgbr["q10"].predict(X_te)
            raw_90 = hgbr["q90"].predict(X_te)
            raw_rid = ridge.predict(X_te)

            pt = invert_predictions(raw_pt, q_te, formulation)
            q10 = invert_predictions(raw_10, q_te, formulation)
            q90 = invert_predictions(raw_90, q_te, formulation)
            q10, pt, q90 = enforce_quantile_order(q10, pt, q90)
            rid = invert_predictions(raw_rid, q_te, formulation)

            fth = fold_thresholds[yr]
            fw = float(fth["watch_threshold_2yr"])
            fwn = float(fth["warning_threshold_5yr"])

            per_year_rows.append(
                {
                    "year": yr,
                    "n_days": int(len(y_te)),
                    "nse_ml": round(calc_nse(y_te, pt), 4),
                    "nse_persistence": round(calc_nse(y_te, q_te), 4),
                    "nse_ridge": round(calc_nse(y_te, rid), 4),
                    "rmse_ml_m3s": round(calc_rmse(y_te, pt), 2),
                    "p10_p90_cov": round(float(np.mean((y_te >= q10) & (y_te <= q90))), 3),
                    "watch_csi": calc_event_metrics(y_te, pt, fw)["csi"],
                    "warning_csi": calc_event_metrics(y_te, pt, fwn)["csi"],
                }
            )

            dates_all.append(df_te["date"])
            y_true_all.append(y_te)
            ml_pt_all.append(pt)
            ml_10_all.append(q10)
            ml_90_all.append(q90)
            per_all.append(q_te)
            rid_all.append(rid)
            watch_arr.append(np.full(len(y_te), fw))
            warn_arr.append(np.full(len(y_te), fwn))

        d_all = pd.concat(dates_all, ignore_index=True)
        yt = np.concatenate(y_true_all)
        ym = np.concatenate(ml_pt_all)
        y10 = np.concatenate(ml_10_all)
        y90 = np.concatenate(ml_90_all)
        yp = np.concatenate(per_all)
        yrg = np.concatenate(rid_all)
        w_th = np.concatenate(watch_arr)
        wn_th = np.concatenate(warn_arr)

        mon_mask = d_all.dt.month.isin([6, 7, 8, 9, 10]).values
        nse_ml = calc_nse(yt, ym)
        nse_p = calc_nse(yt, yp)
        nse_r = calc_nse(yt, yrg)
        rmse_ml = calc_rmse(yt, ym)
        rmse_p = calc_rmse(yt, yp)

        # Threshold exceedance pooled over fold-specific causal thresholds
        obs_w = yt >= w_th
        prd_w = ym >= w_th
        hits_w = int(np.sum(obs_w & prd_w))
        miss_w = int(np.sum(obs_w & (~prd_w)))
        fa_w = int(np.sum((~obs_w) & prd_w))
        obs_wn = yt >= wn_th
        prd_wn = ym >= wn_th
        hits_wn = int(np.sum(obs_wn & prd_wn))
        miss_wn = int(np.sum(obs_wn & (~prd_wn)))
        fa_wn = int(np.sum((~obs_wn) & prd_wn))

        episode_skill = calc_flood_episode_skill(d_all, yt, ym, w_th, h)

        wf_horizons[f"t+{h}d"] = {
            "all_days": {
                "nse_ml": round(nse_ml, 4),
                "rmse_ml_m3s": round(rmse_ml, 2),
                "mae_ml_m3s": round(calc_mae(yt, ym), 2),
                "nse_persistence": round(nse_p, 4),
                "rmse_persistence_m3s": round(rmse_p, 2),
                "nse_ridge": round(nse_r, 4),
                "rmse_ridge_m3s": round(calc_rmse(yt, yrg), 2),
                "nse_delta_vs_persistence": round(nse_ml - nse_p, 4),
                "rmse_reduction_pct": round(((rmse_p - rmse_ml) / rmse_p) * 100.0, 2) if rmse_p > 0 else 0.0,
            },
            "monsoon_june_oct": {
                "nse_ml": round(calc_nse(yt[mon_mask], ym[mon_mask]), 4),
                "rmse_ml_m3s": round(calc_rmse(yt[mon_mask], ym[mon_mask]), 2),
                "mae_ml_m3s": round(calc_mae(yt[mon_mask], ym[mon_mask]), 2),
                "nse_persistence": round(calc_nse(yt[mon_mask], yp[mon_mask]), 4),
                "nse_ridge": round(calc_nse(yt[mon_mask], yrg[mon_mask]), 4),
            },
            "uncertainty_p10_p90": {
                "nominal_coverage": 0.80,
                "empirical_coverage": round(float(np.mean((yt >= y10) & (yt <= y90))), 3),
                "monsoon_coverage": round(float(np.mean((yt[mon_mask] >= y10[mon_mask]) & (yt[mon_mask] <= y90[mon_mask]))), 3),
                "mean_width_m3s": round(float(np.mean(y90 - y10)), 1),
                "crossing_violations": int(np.sum((y10 > ym + 1e-6) | (ym > y90 + 1e-6))),
            },
            "events_watch_level": {
                "hits": hits_w,
                "misses": miss_w,
                "false_alarms": fa_w,
                "pod": round(float(hits_w / (hits_w + miss_w)), 3) if (hits_w + miss_w) > 0 else 0.0,
                "far": round(float(fa_w / (hits_w + fa_w)), 3) if (hits_w + fa_w) > 0 else 0.0,
                "csi": round(float(hits_w / (hits_w + miss_w + fa_w)), 3) if (hits_w + miss_w + fa_w) > 0 else 0.0,
            },
            "events_warning_level": {
                "hits": hits_wn,
                "misses": miss_wn,
                "false_alarms": fa_wn,
                "pod": round(float(hits_wn / (hits_wn + miss_wn)), 3) if (hits_wn + miss_wn) > 0 else 0.0,
                "far": round(float(fa_wn / (hits_wn + fa_wn)), 3) if (hits_wn + fa_wn) > 0 else 0.0,
                "csi": round(float(hits_wn / (hits_wn + miss_wn + fa_wn)), 3) if (hits_wn + miss_wn + fa_wn) > 0 else 0.0,
            },
            "flood_episode_evaluation": episode_skill,
            "per_year": per_year_rows,
        }

        # 2) Supplementary Leave-One-Year-Out (LOYO 1998..2026 with +/-14d buffer)
        loyo_y, loyo_m, loyo_p, loyo_r, loyo_10, loyo_90 = [], [], [], [], [], []
        for yr in LOYO_YEARS:
            d_tr, d_te = get_loyo_fold(df_clean, yr, buffer_days=LOYO_BUFFER_DAYS)
            if d_tr.empty or d_te.empty:
                continue
            X_tr, y_tr = d_tr[FEATURE_COLUMNS], d_tr[f"{target_prefix}{h}"].values
            X_te, y_te = d_te[FEATURE_COLUMNS], d_te[f"target_raw_h{h}"].values
            q_te = d_te["river_discharge"].values

            hgbr = fit_hgbr_models(X_tr, y_tr, fit_quantiles=True)
            ridge = fit_arx_linear(X_tr, y_tr)
            pt = invert_predictions(hgbr["point"].predict(X_te), q_te, formulation)
            q10 = invert_predictions(hgbr["q10"].predict(X_te), q_te, formulation)
            q90 = invert_predictions(hgbr["q90"].predict(X_te), q_te, formulation)
            q10, pt, q90 = enforce_quantile_order(q10, pt, q90)
            rid = invert_predictions(ridge.predict(X_te), q_te, formulation)

            loyo_y.append(y_te)
            loyo_m.append(pt)
            loyo_p.append(q_te)
            loyo_r.append(rid)
            loyo_10.append(q10)
            loyo_90.append(q90)

        ly = np.concatenate(loyo_y)
        lm = np.concatenate(loyo_m)
        lp = np.concatenate(loyo_p)
        lrg = np.concatenate(loyo_r)
        l10 = np.concatenate(loyo_10)
        l90 = np.concatenate(loyo_90)
        loyo_horizons[f"t+{h}d"] = {
            "nse_ml": round(calc_nse(ly, lm), 4),
            "nse_persistence": round(calc_nse(ly, lp), 4),
            "nse_ridge": round(calc_nse(ly, lrg), 4),
            "rmse_ml_m3s": round(calc_rmse(ly, lm), 2),
            "p10_p90_coverage": round(float(np.mean((ly >= l10) & (ly <= l90))), 3),
            "watch_csi": calc_event_metrics(ly, lm, prod_thresholds["watch"])["csi"],
            "warning_csi": calc_event_metrics(ly, lm, prod_thresholds["warning"])["csi"],
        }

    # Top 3 annual peaks across 2010..2026 Walk-Forward window
    wf_df = df_raw[df_raw["date"].dt.year.isin(WALK_FORWARD_YEARS)].copy()
    wf_df["year"] = wf_df["date"].dt.year
    ann_idx = wf_df.groupby("year")["river_discharge"].idxmax()
    top_peaks_df = wf_df.loc[ann_idx].sort_values("river_discharge", ascending=False).head(3)
    top_test_peaks = []
    for _, r in top_peaks_df.iterrows():
        q_pk = float(r["river_discharge"])
        lvl = "DANGER" if q_pk >= prod_thresholds["danger"] else (
            "WARNING" if q_pk >= prod_thresholds["warning"] else (
                "WATCH" if q_pk >= prod_thresholds["watch"] else "NORMAL"
            )
        )
        top_test_peaks.append({
            "date": str(r["date"].date()),
            "peak_discharge_m3s": round(q_pk, 1),
            "level": lvl,
        })

    return {
        "station_id": st_id,
        "station_name": station["name"],
        "river": station["river"],
        "test_period": f"{WALK_FORWARD_YEARS[0]}-01-01 to {DATA_END_DATE}",
        "data_end_date": DATA_END_DATE,
        "test_days": int(len(wf_df)),
        "thresholds": prod_thresholds,
        "horizons": wf_horizons,
        "loyo_supplementary": loyo_horizons,
        "top_test_peaks": top_test_peaks,
    }


def main() -> None:
    stations = json.loads(Path("data/stations.json").read_text(encoding="utf-8"))
    raw_dir = Path("data/raw")
    station_dfs: Dict[str, Tuple[pd.DataFrame, pd.DataFrame]] = {}
    for st in stations:
        station_dfs[st["id"]] = _load_clean_station_df(raw_dir / f"{st['id']}_merged.csv")

    selection_table, winner_window, winner_formulation = run_window_and_formulation_selection(station_dfs)

    out_metrics: Dict[str, Any] = {}
    for st in stations:
        st_id = st["id"]
        df_raw, df_clean = station_dfs[st_id]
        out_metrics[st_id] = evaluate_station_full(
            st,
            df_raw,
            df_clean,
            window_mode=winner_window,
            formulation=winner_formulation,
            prod_thresholds=st["thresholds"],
        )

    # Retrain production bundles on ALL history up to DATA_END_DATE
    train_production_models(formulation=winner_formulation, window_mode=winner_window)

    legacy_path = Path("data/legacy_metrics_snapshot.json")
    legacy_data = json.loads(legacy_path.read_text(encoding="utf-8")) if legacy_path.exists() else {}

    out_metrics["_meta"] = {
        "protocol": "Rule 4 Walk-Forward (2010-2026) + LOYO (1998-2026, +/-14d buffer) + Production Fit (1997-2026-12-04)",
        "data_start_date": DATA_START_DATE,
        "data_end_date": DATA_END_DATE,
        "walk_forward_years": WALK_FORWARD_YEARS,
        "loyo_years": LOYO_YEARS,
        "loyo_buffer_days": LOYO_BUFFER_DAYS,
        "winning_window": winner_window,
        "winning_formulation": winner_formulation,
        "window_formulation_comparison": selection_table,
        "sklearn_version": sklearn.__version__,
        "legacy_split": LEGACY_SPLIT,
        "legacy_previous_method": legacy_data,
        "note": (
            "Open-Meteo Flood API (GloFAS v4) provides non-null discharge starting 1997-01-01; "
            "all scores are evaluated strictly against GloFAS v4 reanalysis (not physical CWC gauges)."
        ),
    }

    Path("models/model_metrics.json").write_text(json.dumps(out_metrics, indent=2), encoding="utf-8")
    logger.info("Saved full v2 evaluation & metrics to models/model_metrics.json")


if __name__ == "__main__":
    main()
