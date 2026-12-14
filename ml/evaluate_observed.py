"""
Observed-Data Evaluation Harness (Phase 1).
Evaluates stored forecasts or model predictions against physical CWC/state CSV files
when present in data/observed/. Skips gracefully with an honest status if no files exist.
Never fabricates or interpolates large gaps.
"""

import json
import sys
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pandas as pd

from app.db import Database
from app.services.observed_service import ObservedService


def evaluate_observed_directory(
    observed_dir: Path = Path("data/observed"),
    raw_dir: Path = Path("data/raw"),
    db_path: Path | None = None,
) -> Dict[str, Any]:
    stations_data = json.loads(Path("data/stations.json").read_text(encoding="utf-8"))
    valid_ids = {s["id"] for s in stations_data}

    db = Database(db_path) if db_path else Database()
    obs_svc = ObservedService(db=db)
    imp = obs_svc.load_directory_into_db(observed_dir, valid_stations=valid_ids)
    if imp.get("status") == "skipped" or imp.get("imported", 0) == 0:
        return {
            "status": "skipped",
            "reason": imp.get("reason", "No valid observed CSV rows available yet."),
            "stations": {},
        }

    per_station: Dict[str, Any] = {}
    for st in stations_data:
        st_id = st["id"]
        obs_rows = obs_svc.list_readings(st_id, limit=5000)
        q_rows = [r for r in obs_rows if r.get("discharge_m3s") is not None]
        if not q_rows:
            per_station[st_id] = {"status": "skipped", "reason": "No discharge_m3s rows in observed data"}
            continue
        obs_df = pd.DataFrame(q_rows)[["date", "discharge_m3s"]].rename(columns={"discharge_m3s": "obs_m3s"})
        raw_path = raw_dir / f"{st_id}_merged.csv"
        if not raw_path.exists():
            per_station[st_id] = {"status": "skipped", "reason": "Missing reference reanalysis CSV"}
            continue
        glofas_df = pd.read_csv(raw_path)[["date", "river_discharge"]].rename(columns={"river_discharge": "glofas_m3s"})
        merged = obs_df.merge(glofas_df, on="date", how="inner").dropna()
        if merged.empty:
            per_station[st_id] = {"status": "no_date_overlap", "observed_count": len(q_rows)}
            continue
        y = merged["obs_m3s"].values
        yhat = merged["glofas_m3s"].values
        mae = float(np.mean(np.abs(y - yhat)))
        per_station[st_id] = {
            "status": "evaluated",
            "matched_days": int(len(merged)),
            "mae_glofas_vs_observed_m3s": round(mae, 2),
        }

    return {"status": "evaluated", "import_summary": imp, "stations": per_station}


if __name__ == "__main__":
    res = evaluate_observed_directory()
    print(json.dumps(res, indent=2))
    sys.exit(0)
