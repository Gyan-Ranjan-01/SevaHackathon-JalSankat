"""
Peak Hydrograph Plotting Module.
Generates publication-quality backtest hydrograph plots for the 3 largest flood peaks
per station in the out-of-sample test period (2021-2025).
"""

import json
from pathlib import Path
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd

plt.style.use("seaborn-v0_8-whitegrid" if "seaborn-v0_8-whitegrid" in plt.style.available else "default")
plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial"]

SCREENS_DIR = Path("docs/screens")
SCREENS_DIR.mkdir(parents=True, exist_ok=True)


def plot_station_peaks(station_id: str, st_metrics: dict):
    st_name = st_metrics["station_name"]
    river = st_metrics["river"]
    replay_events = st_metrics.get("replay_events", [])
    thresholds = st_metrics.get("thresholds", {})
    
    watch_th = thresholds.get("watch", 1000.0)
    warning_th = thresholds.get("warning", 2000.0)
    danger_th = thresholds.get("danger", 3000.0)
    
    if not replay_events:
        return
        
    fig, axes = plt.subplots(len(replay_events), 1, figsize=(11, 4.2 * len(replay_events)), sharex=False)
    if len(replay_events) == 1:
        axes = [axes]
        
    fig.suptitle(
        f"JalSanket Out-of-Sample Peak Backtest: {st_name} ({river})\n"
        f"Against GloFAS v4 Reanalysis (2021-2025 Test Period)",
        fontsize=13, fontweight="bold", y=0.99
    )
    
    for idx, (ax, event) in enumerate(zip(axes, replay_events)):
        peak_info = event["peak_event"]
        hydro = event["hydrograph"]
        df_h = pd.DataFrame(hydro)
        df_h["date"] = pd.to_datetime(df_h["date"])
        
        # Plot lines
        ax.plot(df_h["date"], df_h["actual"], color="#0284c7", linewidth=2.5, label="GloFAS Reanalysis Discharge", zorder=4)
        ax.plot(df_h["date"], df_h["pred_h1"], color="#9333ea", linestyle="--", linewidth=2, label="JalSanket ML (t+1d Forecast)", zorder=5)
        ax.fill_between(
            df_h["date"], df_h["pred_q10_h1"], df_h["pred_q90_h1"],
            color="#9333ea", alpha=0.18, label="JalSanket 80% Uncertainty Band [p10, p90]", zorder=2
        )
        ax.plot(df_h["date"], df_h["persist_h1"], color="#64748b", linestyle=":", linewidth=1.5, label="Persistence Baseline", zorder=3)
        
        # Threshold horizontal lines
        ax.axhline(watch_th, color="#eab308", linestyle="-.", linewidth=1.2, label=f"Watch (2yr): {watch_th:.0f} m³/s" if idx == 0 else "")
        ax.axhline(warning_th, color="#f97316", linestyle="-.", linewidth=1.2, label=f"Warning (5yr): {warning_th:.0f} m³/s" if idx == 0 else "")
        ax.axhline(danger_th, color="#ef4444", linestyle="-.", linewidth=1.2, label=f"Danger (20yr): {danger_th:.0f} m³/s" if idx == 0 else "")
        
        ax.set_title(
            f"Event {idx+1}: Peak Crest on {peak_info['date']} ({peak_info['peak_discharge_m3s']} m³/s, Status: {peak_info['level']})",
            fontsize=10.5, fontweight="semibold", pad=8
        )
        ax.set_ylabel("Discharge (m³/s)", fontsize=10)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b %Y"))
        ax.grid(True, linestyle="--", alpha=0.6)
        
        if idx == 0:
            ax.legend(loc="upper right", frameon=True, framealpha=0.9, fontsize=8.5)
            
    plt.tight_layout()
    out_file = SCREENS_DIR / f"peak_hydrographs_{station_id}.png"
    plt.savefig(out_file, dpi=180, bbox_inches="tight")
    plt.close()
    print(f"Saved {out_file}")


def main():
    metrics_path = Path("models/model_metrics.json")
    if not metrics_path.exists():
        raise FileNotFoundError("Missing models/model_metrics.json")
    with open(metrics_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        
    for st_id, st_metrics in data.items():
        plot_station_peaks(st_id, st_metrics)


if __name__ == "__main__":
    main()
