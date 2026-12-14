"""
Phase 1 Event-Focused Exceedance & Regional Comparison (ml/exceedance.py).
Strictly uses the Walk-Forward protocol in ml/config.py (2010..2026, never tuned on final year).
Generates:
  1. Calibrated Watch & Warning exceedance probability reliability bins & Brier scores
  2. False-alarm cost table across probability cutoffs
  3. One pooled regional classifier (with categorical station_idx embedding) vs per-station models
  4. docs/screens/reliability_warning.png + models/exceedance_evaluation.json
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List

import matplotlib
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.isotonic import IsotonicRegression  # noqa: E402
from sklearn.metrics import brier_score_loss  # noqa: E402

from ml.config import WALK_FORWARD_YEARS  # noqa: E402
from ml.evaluate import _load_clean_station_df  # noqa: E402
from ml.thresholds import fit_gumbel_thresholds_from_df  # noqa: E402
from ml.train import get_walk_forward_fold  # noqa: E402
from ml.warning_experiments import (  # noqa: E402
    CLF_FEATURES,
    add_causal_classifier_features,
    eval_warning_rule,
    fit_temporal_calibrated_classifier,
    predict_calibrated_proba,
)

matplotlib.use("Agg")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.exceedance")

REGIONAL_FEATURES = CLF_FEATURES + ["station_idx"]


def compute_reliability_bins(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 8) -> Dict[str, Any]:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    brier = float(brier_score_loss(y_true, y_prob)) if len(y_true) > 0 else 0.0
    rows = []
    ece = 0.0
    total = max(len(y_true), 1)
    for lo, hi in zip(bins[:-1], bins[1:]):
        mask = (y_prob >= lo) & (y_prob <= hi if hi == 1.0 else y_prob < hi)
        cnt = int(np.sum(mask))
        if cnt == 0:
            continue
        mp = float(np.mean(y_prob[mask]))
        ef = float(np.mean(y_true[mask]))
        ece += (cnt / total) * abs(mp - ef)
        rows.append({
            "bin": f"{lo:.2f}-{hi:.2f}",
            "count": cnt,
            "mean_pred": round(mp, 4),
            "empirical_freq": round(ef, 4),
        })
    return {"brier_score": round(brier, 5), "ece": round(float(ece), 5), "bins": rows}


def run_exceedance_and_regional() -> Dict[str, Any]:
    stations = json.loads(Path("data/stations.json").read_text(encoding="utf-8"))
    raw_dir = Path("data/raw")

    station_dfs: Dict[str, tuple[pd.DataFrame, pd.DataFrame]] = {}
    for st in stations:
        station_dfs[st["id"]] = _load_clean_station_df(raw_dir / f"{st['id']}_merged.csv")

    per_station_out: Dict[str, Any] = {}
    regional_preds: Dict[str, List[Dict[str, np.ndarray]]] = {st["id"]: [] for st in stations}

    # Prepare pooled regional frames per fold (strictly causal < test_year)
    for test_year in WALK_FORWARD_YEARS:
        reg_train_parts = []
        reg_test_parts: Dict[str, tuple[pd.DataFrame, float]] = {}

        for st_idx, st in enumerate(stations):
            st_id = st["id"]
            df_raw, df_clean = station_dfs[st_id]
            df_tr, df_te, _ = get_walk_forward_fold(df_clean, test_year, window_mode="all_history")
            if len(df_tr) < 365 or df_te.empty:
                continue

            cutoff = pd.Timestamp(f"{test_year - 1}-12-31")
            df_raw_fold = df_raw[df_raw["date"] <= cutoff]
            fold_th = fit_gumbel_thresholds_from_df(st_id, df_raw_fold)
            fw = float(fold_th["watch_threshold_2yr"])
            fwn = float(fold_th["warning_threshold_5yr"])

            tr_f = add_causal_classifier_features(df_tr, fw, fwn)
            te_f = add_causal_classifier_features(df_te, fw, fwn)
            tr_f["station_idx"] = st_idx
            te_f["station_idx"] = st_idx

            max_fut_tr = np.maximum.reduce([
                tr_f["target_raw_h1"].values,
                tr_f["target_raw_h2"].values,
                tr_f["target_raw_h3"].values,
            ])
            tr_f["exceed_watch_3d"] = (max_fut_tr >= fw).astype(int)
            tr_f["exceed_warn_3d"] = (max_fut_tr >= fwn).astype(int)

            reg_train_parts.append(tr_f)
            reg_test_parts[st_id] = (te_f, fwn)

        if not reg_train_parts:
            continue

        reg_tr_df = pd.concat(reg_train_parts, ignore_index=True).sort_values("date").reset_index(drop=True)
        n_reg = len(reg_tr_df)
        split = int(n_reg * 0.72)
        fit_df = reg_tr_df.iloc[:split]
        cal_df = reg_tr_df.iloc[split:]

        if int(fit_df["exceed_warn_3d"].sum()) < 3 or int(cal_df["exceed_warn_3d"].sum()) < 2:
            # Skip uncalibrated regional fold if positives unavailable strictly inside chronological split
            for st_id, (te_f, fwn) in reg_test_parts.items():
                regional_preds[st_id].append({
                    "dates": te_f["date"].values,
                    "q_obs": te_f["river_discharge"].values,
                    "warn_th": np.full(len(te_f), fwn),
                    "prob": np.zeros(len(te_f), dtype=float),
                })
            continue

        reg_clf = HistGradientBoostingClassifier(
            max_iter=180,
            learning_rate=0.05,
            max_depth=5,
            min_samples_leaf=25,
            l2_regularization=2.0,
            categorical_features=["station_idx"],
            random_state=42,
        )
        y_fit = fit_df["exceed_warn_3d"].values
        pos_cnt = max(int(y_fit.sum()), 1)
        neg_cnt = max(len(y_fit) - pos_cnt, 1)
        pos_w = min(neg_cnt / pos_cnt, 12.0)
        sw = np.where(y_fit == 1, pos_w, 1.0)
        reg_clf.fit(fit_df[REGIONAL_FEATURES], y_fit, sample_weight=sw)

        raw_cal = reg_clf.predict_proba(cal_df[REGIONAL_FEATURES])[:, 1]
        reg_iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
        reg_iso.fit(raw_cal, cal_df["exceed_warn_3d"].values)

        for st_id, (te_f, fwn) in reg_test_parts.items():
            raw_te = reg_clf.predict_proba(te_f[REGIONAL_FEATURES])[:, 1]
            cal_te = np.clip(reg_iso.predict(raw_te), 0.0, 1.0)
            regional_preds[st_id].append({
                "dates": te_f["date"].values,
                "q_obs": te_f["river_discharge"].values,
                "warn_th": np.full(len(te_f), fwn),
                "prob": cal_te,
            })

    # Per-station calibrated Watch & Warning reliability evaluation
    fig, axes = plt.subplots(2, 2, figsize=(11, 8))
    axes_flat = axes.flatten()

    for idx, st in enumerate(stations):
        st_id = st["id"]
        df_raw, df_clean = station_dfs[st_id]

        watch_y_all, watch_p_all = [], []
        warn_y_all, warn_p_all = [], []

        for test_year in WALK_FORWARD_YEARS:
            df_tr, df_te, _ = get_walk_forward_fold(df_clean, test_year, window_mode="all_history")
            if len(df_tr) < 365 or df_te.empty:
                continue
            cutoff = pd.Timestamp(f"{test_year - 1}-12-31")
            fold_th = fit_gumbel_thresholds_from_df(st_id, df_raw[df_raw["date"] <= cutoff])
            fw = float(fold_th["watch_threshold_2yr"])
            fwn = float(fold_th["warning_threshold_5yr"])

            tr_m = np.maximum.reduce([df_tr["target_raw_h1"].values, df_tr["target_raw_h2"].values, df_tr["target_raw_h3"].values])
            te_m = np.maximum.reduce([df_te["target_raw_h1"].values, df_te["target_raw_h2"].values, df_te["target_raw_h3"].values])
            df_tr_c = df_tr.copy()
            df_tr_c["exceed_watch_3d"] = (tr_m >= fw).astype(int)
            df_tr_c["exceed_warn_3d"] = (tr_m >= fwn).astype(int)

            w_clf, w_iso = fit_temporal_calibrated_classifier(df_tr_c, "exceed_watch_3d", fw, fwn)
            wp = predict_calibrated_proba(w_clf, w_iso, df_te, fw, fwn)
            watch_y_all.append((te_m >= fw).astype(int))
            watch_p_all.append(wp)

            wn_clf, wn_iso = fit_temporal_calibrated_classifier(df_tr_c, "exceed_warn_3d", fw, fwn)
            wnp = predict_calibrated_proba(wn_clf, wn_iso, df_te, fw, fwn)
            warn_y_all.append((te_m >= fwn).astype(int))
            warn_p_all.append(wnp)

        wy = np.concatenate(watch_y_all)
        wp_arr = np.concatenate(watch_p_all)
        wny = np.concatenate(warn_y_all)
        wnp_arr = np.concatenate(warn_p_all)

        watch_rel = compute_reliability_bins(wy, wp_arr, n_bins=8)
        warn_rel = compute_reliability_bins(wny, wnp_arr, n_bins=8)

        # Evaluate pooled regional classifier on same station folds across thresholds
        reg_chunks = regional_preds[st_id]
        reg_dates = pd.Series(np.concatenate([c["dates"] for c in reg_chunks]))
        reg_q = np.concatenate([c["q_obs"] for c in reg_chunks])
        reg_wth = np.concatenate([c["warn_th"] for c in reg_chunks])
        reg_prob = np.concatenate([c["prob"] for c in reg_chunks])

        reg_tradeoffs = []
        for thr in (0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50):
            ev = eval_warning_rule(reg_dates, reg_q, reg_wth, reg_prob >= thr)
            reg_tradeoffs.append({"prob_threshold": thr, **ev})

        eligible = [r for r in reg_tradeoffs if r["false_alarms_per_season"] <= 1.5 and r["episodes_hit"] > 0]
        reg_best = (
            max(eligible, key=lambda r: (r["episode_f1"], r["episode_hit_rate"], -r["false_alarms_per_season"]))
            if eligible
            else max(reg_tradeoffs, key=lambda r: (r["episode_f1"], -r["false_alarms_per_season"]))
        )

        per_station_out[st_id] = {
            "station_name": st["name"],
            "watch_reliability": watch_rel,
            "warning_reliability": warn_rel,
            "regional_warning_best": reg_best,
            "regional_tradeoff_table": reg_tradeoffs,
        }

        ax = axes_flat[idx]
        ax.plot([0, 1], [0, 1], "--", color="#64748B", label="Perfect calibration")
        if warn_rel["bins"]:
            xs = [b["mean_pred"] for b in warn_rel["bins"]]
            ys = [b["empirical_freq"] for b in warn_rel["bins"]]
            ax.plot(xs, ys, "o-", color="#EA580C", label=f"Warning Brier={warn_rel['brier_score']:.4f}")
        if watch_rel["bins"]:
            xs2 = [b["mean_pred"] for b in watch_rel["bins"]]
            ys2 = [b["empirical_freq"] for b in watch_rel["bins"]]
            ax.plot(xs2, ys2, "s--", color="#0284C7", label=f"Watch Brier={watch_rel['brier_score']:.4f}")
        ax.set_title(st["name"], fontsize=10, fontweight="bold")
        ax.set_xlabel("Forecast Exceedance Prob (1–3d)")
        ax.set_ylabel("Observed Frequency")
        ax.set_xlim(-0.03, 1.03)
        ax.set_ylim(-0.03, 1.03)
        ax.grid(True, alpha=0.25)
        ax.legend(fontsize=8, loc="upper left")

    fig.suptitle("JalSanket Calibrated 1–3d Exceedance Reliability (Walk-Forward 2010–2026)", fontsize=12, fontweight="bold")
    plt.tight_layout()
    plot_path = Path("docs/screens/reliability_warning.png")
    plot_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(plot_path, dpi=140)
    plt.close(fig)

    out_payload = {
        "protocol": "Walk-Forward 2010-2026 (strictly causal per-fold Gumbel thresholds)",
        "regional_architecture": "Pooled HistGradientBoostingClassifier with categorical station_idx embedding + Isotonic calibration",
        "reliability_plot": str(plot_path).replace("\\", "/"),
        "stations": per_station_out,
    }
    Path("models/exceedance_evaluation.json").write_text(json.dumps(out_payload, indent=2), encoding="utf-8")
    logger.info("Saved models/exceedance_evaluation.json and %s", plot_path)
    return out_payload


if __name__ == "__main__":
    run_exceedance_and_regional()
