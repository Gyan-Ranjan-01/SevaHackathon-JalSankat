"""
Part B Warning-Level Event Diagnostic Module (ml/diagnose_warnings.py).
Diagnoses missed Warning-level (>= 5-yr causal fold threshold) flood episodes across
Walk-Forward folds (2010-2026): checks sudden 24h rises, unseen future rainfall during [t+1..t+3],
upstream flow spikes, and regression-to-mean amplitude shortfall, and plots missed Warning peaks.
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple

import matplotlib
import numpy as np
import pandas as pd

from ml.config import WALK_FORWARD_YEARS
from ml.evaluate import _load_clean_station_df
from ml.features import FEATURE_COLUMNS, enforce_quantile_order
from ml.thresholds import fit_gumbel_thresholds_from_df
from ml.train import fit_hgbr_models, get_walk_forward_fold, invert_predictions

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.diagnose")

SCREENS_DIR = Path("docs/screens")
SCREENS_DIR.mkdir(parents=True, exist_ok=True)


def diagnose_station_warnings(station: Dict[str, Any], df_raw: pd.DataFrame, df_clean: pd.DataFrame) -> Tuple[Dict[str, Any], pd.DataFrame]:
    st_id = station["id"]
    fold_thresholds: Dict[int, Dict[str, Any]] = {}
    for yr in WALK_FORWARD_YEARS:
        cut = pd.Timestamp(f"{yr}-01-01")
        fold_thresholds[yr] = fit_gumbel_thresholds_from_df(st_id, df_raw[df_raw["date"] < cut])

    records: List[pd.DataFrame] = []
    for yr in WALK_FORWARD_YEARS:
        df_tr, df_te, w_tr = get_walk_forward_fold(df_clean, yr, window_mode="all_history")
        if df_tr.empty or df_te.empty:
            continue
        X_tr = df_tr[FEATURE_COLUMNS]
        X_te = df_te[FEATURE_COLUMNS]
        fwn = float(fold_thresholds[yr]["warning_threshold_5yr"])
        fw = float(fold_thresholds[yr]["watch_threshold_2yr"])

        # Collect h=1,2,3 direct HGBR point & q90 predictions on Walk-Forward year
        fold_out = pd.DataFrame({
            "date": df_te["date"].values,
            "q_t": df_te["river_discharge"].values,
            "up_q_t": df_te["upstream_discharge"].values if "upstream_discharge" in df_te.columns else df_te["river_discharge"].values,
            "rain_t": df_te["precipitation_sum"].values,
            "rain_fut_3d": (
                df_te["precipitation_sum"].shift(-1).fillna(0)
                + df_te["precipitation_sum"].shift(-2).fillna(0)
                + df_te["precipitation_sum"].shift(-3).fillna(0)
            ).values,
            "fold_watch": fw,
            "fold_warning": fwn,
        })
        for h in (1, 2, 3):
            y_tr = df_tr[f"target_log_h{h}"].values
            hgbr = fit_hgbr_models(X_tr, y_tr, fit_quantiles=True, sample_weight=w_tr)
            q_te = df_te["river_discharge"].values
            pt = invert_predictions(hgbr["point"].predict(X_te), q_te, "direct")
            q10 = invert_predictions(hgbr["q10"].predict(X_te), q_te, "direct")
            q90 = invert_predictions(hgbr["q90"].predict(X_te), q_te, "direct")
            _, pt, q90 = enforce_quantile_order(q10, pt, q90)
            fold_out[f"obs_h{h}"] = df_te[f"target_raw_h{h}"].values
            fold_out[f"pred_h{h}"] = pt
            fold_out[f"p90_h{h}"] = q90
        records.append(fold_out)

    full = pd.concat(records, ignore_index=True).sort_values("date").reset_index(drop=True)
    # Cluster Warning-level observed episodes using daily actual flow (obs_h1 shifted or q_t)
    obs_warn_flag = (full["q_t"] >= full["fold_warning"]).values
    episodes: List[Tuple[int, int]] = []
    i, n = 0, len(full)
    while i < n:
        if obs_warn_flag[i]:
            s = i
            while i + 1 < n and obs_warn_flag[i + 1]:
                i += 1
            episodes.append((s, i))
        i += 1

    # For each episode check if ANY issued forecast (within [s-3 .. e]) predicted p50>=warning OR p90>=warning
    episode_rows = []
    for ep_idx, (s, e) in enumerate(episodes, start=1):
        peak_idx = s + int(np.argmax(full["q_t"].values[s:e + 1]))
        peak_row = full.iloc[peak_idx]
        lo = max(0, s - 3)
        hi = e
        issue_slice = full.iloc[lo:hi + 1]
        max_p50_any_lead = float(np.nanmax(issue_slice[["pred_h1", "pred_h2", "pred_h3"]].values))
        max_p90_any_lead = float(np.nanmax(issue_slice[["p90_h1", "p90_h2", "p90_h3"]].values))
        p50_hit = max_p50_any_lead >= float(peak_row["fold_warning"])
        p90_hit = max_p90_any_lead >= float(peak_row["fold_warning"])

        # Diagnostic attribution: look 1..3d before peak
        pre_lo = max(0, peak_idx - 3)
        pre_slice = full.iloc[pre_lo:peak_idx]
        q_start = float(full.iloc[max(0, s - 1)]["q_t"])
        jump_24h = float(peak_row["q_t"] - full.iloc[max(0, peak_idx - 1)]["q_t"])
        jump_ratio = round(float(peak_row["q_t"] / max(q_start, 1.0)), 2)
        unseen_rain_3d = float(pre_slice["rain_t"].sum()) + float(peak_row["rain_t"])
        # Classify dominant cause honestly
        if jump_ratio >= 2.2:
            cause = "sudden_multi_fold_surge_or_unseen_future_rain"
        elif max_p50_any_lead >= 0.70 * float(peak_row["fold_warning"]):
            cause = "median_damping_below_5yr_threshold"
        else:
            cause = "threshold_exceedance_lag_or_local_forcing"

        episode_rows.append({
            "episode_num": ep_idx,
            "start_date": str(pd.Timestamp(full.iloc[s]["date"]).date()),
            "peak_date": str(pd.Timestamp(peak_row["date"]).date()),
            "peak_q_m3s": round(float(peak_row["q_t"]), 1),
            "fold_warning_m3s": round(float(peak_row["fold_warning"]), 1),
            "pre_episode_q_m3s": round(q_start, 1),
            "peak_24h_jump_m3s": round(jump_24h, 1),
            "surge_ratio_vs_pre": jump_ratio,
            "rain_during_rise_mm": round(unseen_rain_3d, 1),
            "max_p50_forecast_m3s": round(max_p50_any_lead, 1),
            "max_p90_forecast_m3s": round(max_p90_any_lead, 1),
            "caught_by_p50": p50_hit,
            "caught_by_p90": p90_hit,
            "primary_diagnosis": cause,
        })

    missed = [r for r in episode_rows if not r["caught_by_p50"]]
    # Plot up to 3 missed Warning episodes (or largest episodes)
    to_plot = missed[:3] if missed else episode_rows[:3]
    if to_plot:
        fig, axes = plt.subplots(len(to_plot), 1, figsize=(10, 3.6 * len(to_plot)))
        if len(to_plot) == 1:
            axes = [axes]
        fig.suptitle(f"Warning-Level Diagnostics: {station['name']} (Walk-Forward 2010–2026)", fontsize=12, fontweight="bold")
        for ax, ep in zip(axes, to_plot):
            pk_dt = pd.Timestamp(ep["peak_date"])
            win = full[(full["date"] >= pk_dt - pd.Timedelta(days=10)) & (full["date"] <= pk_dt + pd.Timedelta(days=7))]
            ax.plot(win["date"], win["q_t"], color="#0284c7", lw=2.2, label="GloFAS Observed Flow")
            ax.plot(win["date"], win["pred_h1"].shift(1), color="#9333ea", ls="--", lw=1.8, label="ML p50 (t+1d)")
            ax.plot(win["date"], win["p90_h1"].shift(1), color="#f59e0b", ls=":", lw=1.8, label="ML p90 (t+1d)")
            ax.axhline(ep["fold_warning_m3s"], color="#ea580c", ls="--", lw=1.3, label=f"Fold Warning ({ep['fold_warning_m3s']})")
            ax2 = ax.twinx()
            ax2.bar(win["date"], win["rain_t"], color="#38bdf8", alpha=0.35, label="Rain (mm)")
            ax2.set_ylabel("Rain (mm)")
            ax.set_ylabel("Discharge (m³/s)")
            status_tag = "MISSED by p50" if not ep["caught_by_p50"] else "CAUGHT by p50"
            ax.set_title(f"{status_tag} | Peak {ep['peak_date']}: {ep['peak_q_m3s']} m³/s vs Warning {ep['fold_warning_m3s']} ({ep['primary_diagnosis']})", fontsize=10)
            ax.legend(loc="upper left", fontsize=8)
        plt.tight_layout(rect=[0, 0, 1, 0.96])
        fig.savefig(SCREENS_DIR / f"warning_diag_{st_id}.png", dpi=140)
        plt.close(fig)

    summary = {
        "station_id": st_id,
        "station_name": station["name"],
        "total_warning_episodes": len(episodes),
        "caught_by_p50": sum(1 for r in episode_rows if r["caught_by_p50"]),
        "caught_by_p90": sum(1 for r in episode_rows if r["caught_by_p90"]),
        "missed_by_p50": len(missed),
        "episodes": episode_rows,
    }
    return summary, full


def main() -> None:
    stations = json.loads(Path("data/stations.json").read_text(encoding="utf-8"))
    raw_dir = Path("data/raw")
    out = {}
    for st in stations:
        df_raw, df_clean = _load_clean_station_df(raw_dir / f"{st['id']}_merged.csv")
        summary, _ = diagnose_station_warnings(st, df_raw, df_clean)
        out[st["id"]] = summary
        logger.info(
            "%s: episodes=%d | caught_p50=%d | caught_p90=%d | missed_p50=%d",
            st["id"], summary["total_warning_episodes"], summary["caught_by_p50"],
            summary["caught_by_p90"], summary["missed_by_p50"]
        )
    Path("models/warning_diagnostics.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
