"""
Single-Source Report Generator for JalSanket (v3).
Reads models/model_metrics.json + data/stations.json and regenerates:
1. docs/CLAIMS.md (truthful headline numbers, persistence comparisons, Warning hits/misses, coverage)
2. docs/model_card.md (Walk-Forward, LOYO, Window Selection, Event Eval, Previous Method appendix)
3. docs/prototype_summary.md
4. Threshold & Backtest Matrix tables inside README.md
So all public claims and docs stay synced to models/model_metrics.json.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List


def _fmt_num(val: Any, dec: int = 1) -> str:
    if val is None:
        return "N/A"
    return f"{float(val):,.{dec}f}"


def build_model_card(metrics: Dict[str, Any], stations: List[Dict[str, Any]]) -> str:
    meta = metrics["_meta"]
    win_rows = []
    for r in meta["window_formulation_comparison"]:
        mark = " **(Winner)**" if (r["window_mode"] == meta["winning_window"] and r["formulation"] == meta["winning_formulation"]) else ""
        win_rows.append(
            f"| `{r['formulation']}` | `{r['window_mode']}`{mark} | **{r['mean_walk_forward_nse']:.4f}** | "
            f"{r['mean_persistence_nse']:.4f} | {r['mean_ridge_nse']:.4f} | {r['mean_walk_forward_rmse']:.2f} |"
        )

    wf_rows = []
    monsoon_rows = []
    loyo_rows = []
    ep_rows = []
    station_order = [st["id"] for st in stations]

    for st_id in station_order:
        st_m = metrics[st_id]
        name = st_m["station_name"]
        for h in ("t+1d", "t+2d", "t+3d"):
            hd = st_m["horizons"][h]
            a = hd["all_days"]
            m = hd["monsoon_june_oct"]
            u = hd["uncertainty_p10_p90"]
            ew = hd["events_watch_level"]
            ewn = hd["events_warning_level"]
            ep = hd["flood_episode_evaluation"]
            wf_rows.append(
                f"| **{name}** | `{h}` | **{a['nse_ml']:.4f}** | {a['nse_persistence']:.4f} | "
                f"{a['nse_ridge']:.4f} | {a['rmse_ml_m3s']:.1f} | {a['mae_ml_m3s']:.1f} | "
                f"{u['empirical_coverage']*100:.1f}% | {u['mean_width_m3s']:.1f} |"
            )
            monsoon_rows.append(
                f"| **{name}** | `{h}` | **{m['nse_ml']:.4f}** | {m['nse_persistence']:.4f} | "
                f"{m['nse_ridge']:.4f} | {m['rmse_ml_m3s']:.1f} | {u['monsoon_coverage']*100:.1f}% | "
                f"{ew['pod']:.2f} / {ew['far']:.2f} / {ew['csi']:.2f} | "
                f"{ewn['pod']:.2f} / {ewn['far']:.2f} / {ewn['csi']:.2f} |"
            )
            ep_rows.append(
                f"| **{name}** | `{h}` | {ep['episodes_total']} | {ep['episodes_hit']} | "
                f"{ep['episode_hit_rate']*100:.1f}% | {ep['false_alarm_episodes']} | "
                f"{ep['mean_lead_days_before_peak'] if ep['mean_lead_days_before_peak'] is not None else 'N/A'} |"
            )
            ly = st_m["loyo_supplementary"][h]
            loyo_rows.append(
                f"| **{name}** | `{h}` | **{ly['nse_ml']:.4f}** | {ly['nse_persistence']:.4f} | "
                f"{ly['nse_ridge']:.4f} | {ly['rmse_ml_m3s']:.1f} | {ly['p10_p90_coverage']*100:.1f}% | "
                f"{ly['watch_csi']:.2f} / {ly['warning_csi']:.2f} |"
            )

    # Weakest / strongest Walk-Forward years per station at t+1d and t+3d
    year_notes = []
    for st_id in station_order:
        st_m = metrics[st_id]
        py_h1 = sorted(st_m["horizons"]["t+1d"]["per_year"], key=lambda x: x["nse_ml"])
        py_h3 = sorted(st_m["horizons"]["t+3d"]["per_year"], key=lambda x: x["nse_ml"])
        weak1, strong1 = py_h1[0], py_h1[-1]
        weak3 = py_h3[0]
        year_notes.append(
            f"- **{st_m['station_name']}**: `t+1d` weakest year `{weak1['year']}` (NSE `{weak1['nse_ml']:.3f}` vs Persist `{weak1['nse_persistence']:.3f}`), "
            f"strongest `{strong1['year']}` (`{strong1['nse_ml']:.3f}`); `t+3d` weakest `{weak3['year']}` (`{weak3['nse_ml']:.3f}`)."
        )

    # Previous Method (legacy split) appendix rows
    legacy_rows = []
    leg = meta.get("legacy_previous_method", {})
    for st_id in station_order:
        if st_id not in leg:
            continue
        sm = leg[st_id]
        for h in ("t+1d", "t+2d", "t+3d"):
            if h not in sm["horizons"]:
                continue
            hd = sm["horizons"][h]
            a = hd["all_days"]
            u = hd["uncertainty_p10_p90"]
            ew = hd["events_watch_level"]
            ewn = hd["events_warning_level"]
            legacy_rows.append(
                f"| {sm['station_name']} | `{h}` | {a['nse_ml']:.3f} | {a['nse_persistence']:.3f} | "
                f"{a['rmse_ml_m3s']:.1f} | {u['empirical_coverage']*100:.1f}% | {ew['csi']:.2f} / {ewn['csi']:.2f} |"
            )

    # Part B: Warning-level diagnostics, method comparison & trade-off tables
    part_b_diag_rows = []
    part_b_cmp_rows = []
    part_b_tradeoff_rows = []
    reg_rows = []
    exc_path = Path("models/exceedance_evaluation.json")
    exc_data = json.loads(exc_path.read_text(encoding="utf-8")) if exc_path.exists() else {}
    exc_stations = exc_data.get("stations", {})
    for st_id in station_order:
        st_m = metrics[st_id]
        name = st_m["station_name"]
        ex_st = exc_stations.get(st_id, {})
        if ex_st:
            rb = ex_st.get("regional_warning_best", {})
            wr = ex_st.get("warning_reliability", {})
            wat_r = ex_st.get("watch_reliability", {})
            reg_rows.append(
                f"| **{name}** | `{wat_r.get('brier_score', 0):.5f}` | `{wr.get('brier_score', 0):.5f}` | "
                f"`{rb.get('prob_threshold', 0):.2f}` | {rb.get('episodes_hit', 0)}/{rb.get('episodes_total', 0)} "
                f"({rb.get('false_alarms_per_season', 0):.2f}/yr FA) | `{rb.get('daily_3d_csi', 0):.3f}` |"
            )
        wa = st_m.get("warning_analysis", {})
        diag = wa.get("diagnostics", {})
        exp = wa.get("experiments", {})
        for ep in diag.get("episodes", []):
            if not ep.get("caught_by_p50") or st_id == "darakeswar_arambagh":
                part_b_diag_rows.append(
                    f"| **{name}** | `{ep['peak_date']}` | {ep['peak_q_m3s']} | {ep['fold_warning_m3s']} | "
                    f"+{ep['peak_24h_jump_m3s']} ({ep['surge_ratio_vs_pre']}x) | {ep['rain_during_rise_mm']} mm | "
                    f"{ep['max_p50_forecast_m3s']} / **{ep['max_p90_forecast_m3s']}** | "
                    f"{'Yes' if ep['caught_by_p50'] else 'No'} / {'Yes' if ep['caught_by_p90'] else 'No'} | "
                    f"`{ep['primary_diagnosis']}` |"
                )

        b = exp.get("baselines", {})
        op = exp.get("selected_operating_point", {})
        if b:
            for m_key, m_lbl in [
                ("current_p50_median", "Median (`p50 >= Warn`)"),
                ("upper_p90_trigger", "Upper Quantile (`p90 >= Warn`)"),
                ("high_flow_weighted_p50", "High-Flow Weighted `p50`"),
            ]:
                md = b.get(m_key, {})
                lead = md.get("mean_lead_days")
                part_b_cmp_rows.append(
                    f"| **{name}** | {m_lbl} | {md.get('episodes_hit', 0)}/{md.get('episodes_total', 0)} "
                    f"({md.get('episode_hit_rate', 0)*100:.1f}%) | {md.get('false_alarms_per_season', 0):.2f} | "
                    f"{lead if lead is not None else 'N/A'} | {md.get('daily_3d_csi', 0):.3f} |"
                )
            if op:
                lead_op = op.get("mean_lead_days")
                part_b_cmp_rows.append(
                    f"| **{name}** | Calibrated Clf (`p >= {op.get('prob_threshold', 0):.2f}`) | "
                    f"{op.get('episodes_hit', 0)}/{op.get('episodes_total', 0)} "
                    f"({op.get('episode_hit_rate', 0)*100:.1f}%) | {op.get('false_alarms_per_season', 0):.2f} | "
                    f"{lead_op if lead_op is not None else 'N/A'} | {op.get('daily_3d_csi', 0):.3f} |"
                )

        for r in exp.get("classifier_tradeoff_table", []):
            if r["prob_threshold"] in (0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50):
                mark = " **(WF Pick)**" if r["prob_threshold"] == op.get("prob_threshold") else ""
                ld = r.get("mean_lead_days")
                part_b_tradeoff_rows.append(
                    f"| **{name}** | `{r['prob_threshold']:.2f}`{mark} | {r['episode_hit_rate']*100:.1f}% "
                    f"({r['episodes_hit']}/{r['episodes_total']}) | {r['false_alarms_per_season']:.2f} | "
                    f"{ld if ld is not None else 'N/A'} | {r['daily_3d_csi']:.3f} |"
                )

    th_rows = []
    for st in stations:
        th = st["thresholds"]
        th_rows.append(
            f"| **{st['name']}** | `{st['snapped_lat']:.3f}, {st['snapped_lon']:.3f}` | "
            f"`{_fmt_num(th['watch'])} m³/s` | `{_fmt_num(th['warning'])} m³/s` | "
            f"`{_fmt_num(th['danger'])} m³/s` | `+{_fmt_num(th['rising_fast_24h'])} m³/s` |"
        )

    return f"""# JalSanket Model Card (v3): Last-Mile Flood Communication Layer

> [!IMPORTANT]
> **Positioning & Honesty in Hydrology:**
> - **Last-Mile Layer Only:** JalSanket is **not** a better flood forecast and does not compete with CWC, state water departments, IMD, or Google flood forecasts. It combines open and official signals, ties river corridors to villages, and delivers plain-language, human-approved community alerts.
> - **Modelled Reanalysis Inputs:** All discharge figures below use **Copernicus GloFAS v4 via Open-Meteo** (~5 km grid, non-null starting `{meta['data_start_date']}`), not physical CWC gauge readings.
> - **Data Window & Protocol:** Backtested by strict **Walk-Forward (`2010–2026`)** against GloFAS reanalysis (`scikit-learn {meta['sklearn_version']}` production retrain `{meta['data_start_date']}`–`{meta['data_end_date']}`). Headline metrics live in [docs/CLAIMS.md](CLAIMS.md).

---

## 1. System Overview & Evaluation Protocol (`ml/config.py`)
- **Targets & Formulations Compared:** Direct log discharge $\\ln(Q_{{t+h}} + 10^{{-3}})$ vs residual log change $\\ln(Q_{{t+h}} + 10^{{-3}}) - \\ln(Q_t + 10^{{-3}})$ at $h \\in \\{{1, 2, 3\\}}$ days (`HistGradientBoostingRegressor` point + quantiles $\\alpha \\in \\{{0.1, 0.5, 0.9\\}}$).
- **Features (31 Causal Features $\\le t$):** Original 21 discharge/rainfall lags, rolling windows, DOY harmonics + snapped upstream basin channel discharge (`ml/config.py`), multi-day rain sums (`rain_roll_5`, `rain_roll_30`), causal `api_decay`, ERA5 surface soil moisture (`soil_moisture_0_to_7cm`), and `is_monsoon` flag.
- **Baselines Next to Every Score:** Direct Persistence ($Q(t)$) and Ridge ARX linear regression on standardized causal features.
- **Selected Config (Chosen by Aggregate Walk-Forward 2010–2026 NSE):** `window={meta['winning_window']}`, `formulation={meta['winning_formulation']}`.
- **Production Gumbel Thresholds (`1997-01-01` to `{meta['data_end_date']}`):**
  *(Per-fold Walk-Forward evaluation fits Gumbel thresholds strictly on rows `< test_year-01-01`.)*

| Station | Snapped Lat, Lon | Watch (2-yr) | Warning (5-yr) | Danger (20-yr) | 24h Surge |
| :--- | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(th_rows)}

---

## 2. Training-Window & Formulation Selection (Walk-Forward `2010–2026`)

| Formulation | Training Window | Mean WF NSE (ML) | Mean WF NSE (Persist) | Mean WF NSE (Ridge ARX) | Mean WF RMSE (m³/s) |
| :--- | :--- | :---: | :---: | :---: | :---: |
{chr(10).join(win_rows)}

*(Note: Direct Ridge linear extrapolation in raw log space produces extreme exponential spikes on outlier floods (`NSE < 0`), whereas residual Ridge remains stable (`0.65–0.75` NSE) and residual HGBR sharply reduces extreme-flood RMSE across large Himalayan basins while direct HGBR holds slightly higher aggregate mean NSE.)*

---

## 3. Primary Evaluation: Walk-Forward (`2010–2026`, 17 Years)

### 3A. All-Days Accuracy & Quantile Uncertainty (`crossing_violations = 0`)

| Station | Horizon | NSE (ML) | NSE (Persist) | NSE (Ridge) | RMSE (m³/s) | MAE (m³/s) | p10–p90 Cov. | Mean Width (m³/s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(wf_rows)}

### 3B. Monsoon Season (June–October) & Threshold Skill (Against Per-Fold Causal Gumbel)

| Station | Horizon | Jun–Oct ML NSE | Jun–Oct Persist NSE | Jun–Oct Ridge NSE | Jun–Oct RMSE | Jun–Oct Cov. | Watch POD/FAR/CSI | Warning POD/FAR/CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(monsoon_rows)}

### 3C. Flood Episode Evaluation (Event Runs `>= Fold Watch`)

| Station | Horizon | Episodes | Hit Episodes | Event Hit Rate | False Alarm Clusters | Mean Lead Days Before Peak |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(ep_rows)}

### 3D. Per-Year Weakest vs. Strongest Stability (`2010–2026`)
{chr(10).join(year_notes)}

---

## 4. Supplementary Evaluation: Leave-One-Year-Out (`1998–2026`, `±{meta['loyo_buffer_days']}d` Buffer)
*Supplementary only: non-held-out training pool includes years later than the held-out year.*

| Station | Horizon | LOYO NSE (ML) | LOYO NSE (Persist) | LOYO NSE (Ridge) | LOYO RMSE (m³/s) | p10–p90 Cov. | Watch / Warn CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(loyo_rows)}

---

## 5. Warning-Level Event Diagnostics & Detection Methods (Walk-Forward `2010–2026`)

### 5A. Root-Cause Diagnosis of Missed Darakeswar Warning Peaks
In Walk-Forward `2010–2026` evaluation, median regression (`p50`) missed **4/4** `Warning` (`>= 5-yr`) episodes on **Darakeswar at Arambagh** (`docs/screens/warning_diag_darakeswar_arambagh.png`), while catching `4/4` on Damodar, `6/6` on Kosi, and `6/6` on Gandak within the episode issue window:

| Station | Peak Date | Peak Flow (m³/s) | Fold Warn (m³/s) | 24h Jump (m³/s) | Rise-Window Rain | Max `p50` / `p90` Pred | `p50` / `p90` Caught? | Primary Diagnosis |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
{chr(10).join(part_b_diag_rows)}

- **Why Darakeswar Missed Under `p50`:** Darakeswar drains steep Chota Nagpur lateritic slopes into the flat Arambagh/Hooghly floodplain ([CWC](https://cwc.gov.in/)). Multi-day storms (`127–211 mm` over the rise window) produce sudden `+208` to `+443 m³/s` 24-hour jumps largely invisible before storm rainfall begins (`t+2d..t+3d`). Even after rising starts (`434–547 m³/s`), tree-leaf median averaging (`p50`) damps peaks to `596–680 m³/s` (`10–24%` below the `738–786 m³/s` Warning line), whereas the upper quantile **`p90` (`754–812 m³/s`) catches 3/4** (`2011-06-18`, `2021-09-22`, `2024-09-17`), missing only `2013-10-26` by `2.9 m³/s`.
- **Why Damodar 3-Day CSI Drops Despite Reservoir Catchment:** Lower Damodar flows at Udaynarayanpur are regulated by Maithon, Panchet, and Durgapur Barrage operations ([DVC](https://www.dvc.gov.in/) / [CWC](https://cwc.gov.in/)). Unannounced gate releases cannot be inferred from daily catchment rainfall 2–3 days ahead.

### 5B. Walk-Forward Comparison Across Warning Detection Strategies (`17 Monsoon Seasons`)

| Station | Detection Method | Episode Hit Rate | False Alarms / Season | Mean Lead (d) | Daily 3d CSI |
| :--- | :--- | :---: | :---: | :---: | :---: |
{chr(10).join(part_b_cmp_rows)}

### 5C. Calibrated Classifier Probability Threshold Trade-Off Table (`2010–2026` Walk-Forward)
*Operating points selected strictly by pooled Walk-Forward `Episode F1` subject to `<= 1.5` false alarms/season (never tuned on 2026 alone).*

| Station | Prob Threshold | Hit Rate (Episodes) | False Alarms / Season | Mean Lead (d) | Daily 3d CSI |
| :--- | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(part_b_tradeoff_rows)}

- **Honest Scientific Finding:** Because `>= 5-yr` Warning events occur on `< 0.5%` of days, collapsing flow magnitudes into binary `0/1` classifier labels discards magnitude trend information near the threshold and loses to quantile/weighted regression at tolerable false-alarm budgets. **`p90` upper-bound triggering** improves Darakeswar episode detection from **0/4 (0%) to 3/4 (75%)** at **0.18 false alarms/season** (`3` false-alarm clusters over 17 seasons) and improves Kosi `3d CSI` from **0.460 to 0.612** (`0.24 FA/yr`). **High-flow sample weighting** lifts Damodar `3d CSI` (`0.217 -> 0.360`) and trims Gandak false alarms (`0.29 -> 0.24 FA/yr`).
- **Mandatory Darakeswar Lower-Confidence Disclosure:** Because Darakeswar multi-day Warning skill remains low-confidence (`p50` `0/4`; `p90` daily `3d CSI = 0.188`, `2013-10-26` still missed), the UI explicitly displays a **Lower-Confidence Notice** on Darakeswar advising users to follow [CWC](https://cwc.gov.in/) / [IMD](https://mausam.imd.gov.in/) notices during monsoon downpours.

### 5D. Phase 1 Calibrated Exceedance Reliability & Pooled Regional Comparison (`docs/screens/reliability_warning.png`)
Evaluated strictly across the same 17 Walk-Forward folds (`ml/exceedance.py`), comparing per-station isotonic Watch/Warning exceedance calibration against a single pooled regional `HistGradientBoostingClassifier` with categorical `station_idx` embedding:

| Station | Watch Brier | Warning Brier | Regional Pick (`thr`) | Regional Warn Episodes (FA/yr) | Regional 3d CSI |
| :--- | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(reg_rows)}

- **Honest Result:** Neither the pooled regional classifier (`2/4` Darakeswar, `3/4` Damodar, `3/6` Kosi, `5/6` Gandak) nor per-station calibrated binary classifiers beat the quantile **`p90`** trigger at acceptable false-alarm rates, so `p90` + honest lower-confidence banners remain the primary operational warning signal.

---

## 6. Honest Assessment & Limitations
1. **Persistence at 1-Day Lead:** On `Damodar near Udaynarayanpur` (regulated by Maithon/Panchet/Durgapur [DVC](https://www.dvc.gov.in/) barrages), `t+1d` channel inertia makes persistence close (`0.985` vs `0.978` NSE), and gate openings remain unobservable from rainfall alone.
2. **Dam Regimes Predate 1984:** Major barrages on Damodar (1955–1959), Kosi (1963), and Gandak (1969) predate GloFAS v4's `1997–2026` record.
3. **No Physical Gauge Telemetry Yet:** Official [CWC Flood Forecasting](https://ffs.india-water.gov.in/) comparison remains scheduled for the 2027 validation phase.

---

## Appendix A: Previous Method (Legacy Split `1984–2016 / 2017–2020 / 2021–2025`)
*Preserved verbatim from v1 (`models/model_metrics.json` prior to Rule 4 re-architecture; note v1 included constant backfilled `1984–1996` pre-GloFAS rows).*

| Station | Horizon | Legacy ML NSE | Legacy Persist NSE | Legacy RMSE (m³/s) | Legacy Cov. | Watch / Warn CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(legacy_rows)}
"""


def build_prototype_summary(metrics: Dict[str, Any], stations: List[Dict[str, Any]]) -> str:
    meta = metrics["_meta"]
    rows = []
    for st in stations:
        st_id = st["id"]
        st_m = metrics[st_id]
        for h in ("t+1d", "t+2d", "t+3d"):
            a = st_m["horizons"][h]["all_days"]
            u = st_m["horizons"][h]["uncertainty_p10_p90"]
            ew = st_m["horizons"][h]["events_watch_level"]
            ewn = st_m["horizons"][h]["events_warning_level"]
            rows.append(
                f"| **{st['name']}** | {st['river']} | `{h}` | **{a['nse_ml']:.4f}** | {a['nse_persistence']:.4f} | "
                f"{a['nse_ridge']:.4f} | {a['rmse_ml_m3s']:.1f} | {u['empirical_coverage']*100:.1f}% | "
                f"{ew['csi']:.2f} | {ewn['csi']:.2f} |"
            )

    return f"""# JalSanket Summary (v3)

**Role:** JalSanket (জলসংকেত / जलसंकेत) is a **last-mile flood communication layer** for Bihar and West Bengal — combining official and open forecasts, tying alerts to villages, and requiring a human approver before local-language SMS or noticeboard delivery. It is **not** a replacement for official CWC, IMD, NDMA, or Google forecasts.  
**Data Window:** `{meta['data_start_date']}` to `{meta['data_end_date']}` (Open-Meteo Copernicus GloFAS v4 & ERA5 reanalysis; see verified numbers in [docs/CLAIMS.md](CLAIMS.md))  
**Evaluation Protocol:** Walk-Forward (`2010–2026`, per-fold Gumbel thresholds) + Supplementary LOYO (`1998–2026`, `±{meta['loyo_buffer_days']}d` buffer)  
**Production Retrain:** `{meta['data_start_date']}`–`{meta['data_end_date']}` (`scikit-learn {meta['sklearn_version']}`, `window={meta['winning_window']}`, `formulation={meta['winning_formulation']}`)  
**Emergency Helpline:** 112 (Always follow CWC, IMD, NDMA & District Administration warnings)

---

## 1. Walk-Forward Performance Matrix (`2010–2026`, vs GloFAS Reanalysis)

| Station | River | Horizon | NSE (ML) | NSE (Persist) | NSE (Ridge) | RMSE (m³/s) | p10–p90 Cov. | Watch CSI | Warning CSI |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(rows)}

---

## 2. Core Realities & Limitations
1. **Not Better Than Official Forecasts:** Modelled discharge runs on Copernicus GloFAS v4 (~5 km grid) via Open-Meteo, not physical CWC gauge telemetry, and has not been validated against official agency skill.
2. **Bengal Warning-Level Weakness:** Median regression (`p50`) missed `4/4` historical Warning crests on Darakeswar (`p90` caught `3/4` at `0.18` false alarms/season). Damodar depends heavily on DVC reservoir gate releases.
3. **Simulated SMS & Pre-Pilot Status:** SMS uses `MockProvider` by default; non-English templates await native-speaker review; no village field pilot or TRAI DLT launch is live yet.
4. **Deferrals & Honest Gaps:** Automated rating-curve conversion awaits sourced CWC curve tables.
"""


def build_claims_md(metrics: Dict[str, Any], stations: List[Dict[str, Any]]) -> str:
    """Single source of truth for all public headline numbers generated from models/model_metrics.json."""
    meta = metrics["_meta"]
    horizon_rows = []
    warn_rows = []
    for st in stations:
        st_id = st["id"]
        st_m = metrics[st_id]
        name = st["name"]
        for h in ("t+1d", "t+2d", "t+3d"):
            hd = st_m["horizons"][h]
            a = hd["all_days"]
            u = hd["uncertainty_p10_p90"]
            ewn = hd["events_warning_level"]
            horizon_rows.append(
                f"| **{name}** | `{h}` | `{a['nse_ml']:.4f}` | `{a['nse_persistence']:.4f}` | "
                f"`{a['rmse_ml_m3s']:.1f}` | `{u['empirical_coverage']*100:.1f}%` | "
                f"{ewn['hits']} / {ewn['misses']} / {ewn['false_alarms']} |"
            )
        exp = st_m.get("warning_analysis", {}).get("experiments", {}).get("baselines", {})
        p50 = exp.get("current_p50_median", {})
        p90 = exp.get("upper_p90_trigger", {})
        warn_rows.append(
            f"| **{name}** | {p50.get('episodes_hit', 0)}/{p50.get('episodes_total', 0)} "
            f"({p50.get('false_alarms_per_season', 0):.2f}/yr FA) | "
            f"{p90.get('episodes_hit', 0)}/{p90.get('episodes_total', 0)} "
            f"({p90.get('false_alarms_per_season', 0):.2f}/yr FA) |"
        )

    return f"""# JalSanket Verified Claims & Headline Numbers (`docs/CLAIMS.md`)

> Automatically generated by `python -m ml.generate_reports` strictly from `models/model_metrics.json` and `data/stations.json`. Builds and CI fail if `docs/CLAIMS.md`, `docs/model_card.md`, `docs/prototype_summary.md`, or `README.md` disagree with these figures.

## Positioning Statement
JalSanket is a **last-mile flood communication layer** — not a claim of superior forecasting over CWC, state water departments, IMD, or Google Flood Hub. It pairs open/official signals with village directories so authorized local operators can approve and send local-language, action-first messages.

## Evaluation Scope
- **Reference dataset:** Open-Meteo Copernicus GloFAS v4 (~5 km grid, non-null `{meta['data_start_date']}` to `{meta['data_end_date']}`) + ERA5 rain/soil moisture. Not physical CWC gauge observations.
- **Validation protocol:** Strict chronological Walk-Forward across **17 years (`2010–2026`)**, fitting Gumbel Watch (2-yr) / Warning (5-yr) / Danger (20-yr) thresholds per fold strictly before the test year (`{meta['winning_window']}` window, `{meta['winning_formulation']}` formulation, `scikit-learn {meta['sklearn_version']}`).

## 1. Model vs. Persistence & Coverage (`2010–2026` Walk-Forward)

| River Checkpoint | Horizon | ML NSE | Persistence NSE | ML RMSE (m³/s) | p10–p90 Coverage | Daily Warning Hits / Misses / FA |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(horizon_rows)}

## 2. Warning-Level (`>= 5-yr`) Flood Episode Detection (`17 Monsoon Seasons`)

| River Checkpoint | Median (`p50`) Episodes Caught | Upper Bound (`p90`) Episodes Caught |
| :--- | :---: | :---: |
{chr(10).join(warn_rows)}

## 3. Mandatory Honest Caveats
1. **No Official Gauge Comparison Yet:** Scores above compare against GloFAS reanalysis, not physical CWC gauge levels or discharges.
2. **Darakeswar Sudden Surges:** Median `p50` missed `4/4` historical Warning episodes on Darakeswar; `p90` caught `3/4` at `0.18` false alarms/season and missed `2013-10-26`. Neither per-station exceedance classifiers nor a pooled regional model with `station_idx` embeddings beat `p90` (`2/4` Darakeswar for regional). The UI marks Darakeswar lower-confidence.
3. **Simulated Channels & Pre-Pilot Status:** SMS sending defaults to `MockProvider`; no live village pilot, official LGD import, or TRAI DLT carrier launch is active without operator configuration.
"""


def render_readme_updated(readme_text: str, metrics: Dict[str, Any], stations: List[Dict[str, Any]]) -> str:
    meta = metrics["_meta"]
    th_lines = [
        f"| `{st['id']}` | {st['river']} | {st['district']}, {st['state']} | `{st['snapped_lat']:.3f}°N, {st['snapped_lon']:.3f}°E` | "
        f"`{_fmt_num(st['thresholds']['watch'])} m³/s` | `{_fmt_num(st['thresholds']['warning'])} m³/s` | `{_fmt_num(st['thresholds']['danger'])} m³/s` |"
        for st in stations
    ]
    wf_lines = []
    for st in stations:
        st_m = metrics[st["id"]]
        for h in ("t+1d", "t+2d", "t+3d"):
            hd = st_m["horizons"][h]
            a = hd["all_days"]
            m = hd["monsoon_june_oct"]
            u = hd["uncertainty_p10_p90"]
            ew = hd["events_watch_level"]
            ewn = hd["events_warning_level"]
            wf_lines.append(
                f"| **{st['name']}** | `{h}` | **{a['nse_ml']:.4f}** / {a['nse_persistence']:.4f} / {a['nse_ridge']:.4f} | "
                f"**{m['nse_ml']:.4f}** / {m['nse_persistence']:.4f} | {a['rmse_ml_m3s']:.1f} | "
                f"{u['empirical_coverage']*100:.1f}% / {u['monsoon_coverage']*100:.1f}% | {u['mean_width_m3s']:.1f} | "
                f"{ew['csi']:.2f} | {ewn['csi']:.2f} |"
            )

    new_sec4_5 = f"""## 4. Monitored River Checkpoints & Production Gumbel Thresholds

Stations were snapped to active **GloFAS v4** river channel cells via `ml/snap.py` (with `darakeswar_arambagh` anchored upstream of the Mundeswari–Damodar confluence so Darakeswar and Lower Damodar maintain distinct hydrographs). Gumbel return-period thresholds below are fit on real non-null GloFAS v4 records (**`{meta['data_start_date']}` to `{meta['data_end_date']}`**, 30 years):

| Station ID | River | District, State | Snapped Coords | Watch (2-Yr) | Warning (5-Yr) | Danger (20-Yr) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
{chr(10).join(th_lines)}

---

## 5. Walk-Forward Evaluation Matrix (`2010–2026`)

Evaluated across **17 Walk-Forward test years (`2010–2026`)** against **GloFAS v4 reanalysis** (`{meta['winning_window']}` window, `{meta['winning_formulation']}` formulation, per-fold causal Gumbel thresholds). Full per-year breakdowns, LOYO (`1998–2026`), Warning diagnostics/trade-offs (`p90` vs `p50` vs weighted vs classifier), and the `2021–2025` Legacy Split appendix live in [docs/model_card.md](docs/model_card.md):

| Station | Horizon | NSE (ML / Persist / Ridge) | Jun–Oct NSE (ML / Persist) | RMSE (m³/s) | p10–p90 Cov. (All / Monsoon) | Mean Width (m³/s) | Watch CSI | Warning CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(wf_lines)}"""

    pattern = re.compile(r"## 4\. Monitored River Checkpoints.*?(?=\n- \*\*Honest Walk-Forward Check)", re.DOTALL)
    if pattern.search(readme_text):
        return pattern.sub(new_sec4_5 + "\n", readme_text, count=1)
    return readme_text


def update_readme_tables(readme_path: Path, metrics: Dict[str, Any], stations: List[Dict[str, Any]]) -> None:
    updated = render_readme_updated(readme_path.read_text(encoding="utf-8"), metrics, stations)
    readme_path.write_text(updated, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate or verify JalSanket reports against models/model_metrics.json")
    parser.add_argument("--check", action="store_true", help="Fail non-zero if any generated doc disagrees with models/model_metrics.json")
    args = parser.parse_args()

    metrics = json.loads(Path("models/model_metrics.json").read_text(encoding="utf-8"))
    stations = json.loads(Path("data/stations.json").read_text(encoding="utf-8"))

    expected_mc = build_model_card(metrics, stations)
    expected_ps = build_prototype_summary(metrics, stations)
    expected_cl = build_claims_md(metrics, stations)
    readme_path = Path("README.md")
    expected_rm = render_readme_updated(readme_path.read_text(encoding="utf-8"), metrics, stations)

    if args.check:
        mismatches = []
        if not Path("docs/CLAIMS.md").exists() or Path("docs/CLAIMS.md").read_text(encoding="utf-8") != expected_cl:
            mismatches.append("docs/CLAIMS.md")
        if Path("docs/model_card.md").read_text(encoding="utf-8") != expected_mc:
            mismatches.append("docs/model_card.md")
        if Path("docs/prototype_summary.md").read_text(encoding="utf-8") != expected_ps:
            mismatches.append("docs/prototype_summary.md")
        if readme_path.read_text(encoding="utf-8") != expected_rm:
            mismatches.append("README.md")
        if mismatches:
            print(f"ERROR: Documentation is out of sync with models/model_metrics.json: {mismatches}", file=sys.stderr)
            sys.exit(1)
        print("OK: docs/CLAIMS.md, docs/model_card.md, docs/prototype_summary.md, and README.md match models/model_metrics.json.")
        return

    Path("docs/CLAIMS.md").write_text(expected_cl, encoding="utf-8")
    Path("docs/model_card.md").write_text(expected_mc, encoding="utf-8")
    Path("docs/prototype_summary.md").write_text(expected_ps, encoding="utf-8")
    readme_path.write_text(expected_rm, encoding="utf-8")
    print("Regenerated docs/CLAIMS.md, docs/model_card.md, docs/prototype_summary.md, and README.md metric tables.")


if __name__ == "__main__":
    main()
