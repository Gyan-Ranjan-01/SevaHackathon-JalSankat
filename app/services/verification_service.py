"""
Prospective Verification & Public Track Record Service (Phase 1).
Scores saved forecast snapshots strictly AFTER outcome dates arrive against
observed gauge CSVs (when imported) and/or later GloFAS reanalysis, comparing
JalSanket (p50 & p90), GloFAS median, and persistence baseline side-by-side.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

from app.db import Database
from app.services.station_service import StationService

logger = logging.getLogger("jalsanket.verification")


class VerificationService:
    """Evaluates logged prospective forecast snapshots once outcome dates pass."""

    def __init__(self, db: Optional[Database] = None, station_service: Optional[StationService] = None) -> None:
        self._db = db
        self._station_service = station_service

    def _get_db(self) -> Database:
        if self._db is None:
            self._db = Database()
        return self._db

    def _get_stations(self) -> StationService:
        if self._station_service is None:
            self._station_service = StationService(db=self._get_db())
        return self._station_service

    def _load_actuals_map(self, station_id: str) -> Dict[str, tuple[float, str]]:
        """Map YYYY-MM-DD -> (discharge_m3s, source_label). Observed gauge rows take priority."""
        actuals: Dict[str, tuple[float, str]] = {}
        raw_path = Path(f"data/raw/{station_id}_merged.csv")
        if raw_path.exists():
            try:
                df = pd.read_csv(raw_path)
                for _, row in df.iterrows():
                    val = row.get("river_discharge")
                    if pd.notna(val):
                        actuals[str(row["date"])[:10]] = (float(val), "glofas_reanalysis")
            except Exception as exc:
                logger.warning("Could not load raw reanalysis for %s: %s", station_id, exc)

        db = self._get_db()
        with db.connect() as conn:
            obs_rows = conn.execute(
                """
                SELECT date, discharge_m3s, source FROM observed_readings
                WHERE station_id = ? AND discharge_m3s IS NOT NULL
                ORDER BY imported_at ASC, id ASC
                """,
                (station_id,),
            ).fetchall()
        for r in obs_rows:
            actuals[str(r["date"])[:10]] = (float(r["discharge_m3s"]), f"observed:{r['source']}")
        return actuals

    def score_due_snapshots(self) -> Dict[str, int]:
        """Score any logged snapshot horizon dates whose actual outcomes now exist."""
        db = self._get_db()
        stations = self._get_stations()
        now_utc = datetime.now(timezone.utc).isoformat()
        scored_new = 0

        with db.connect() as conn:
            snaps = conn.execute("SELECT * FROM forecast_snapshots ORDER BY issue_date ASC").fetchall()

        actual_cache: Dict[str, Dict[str, tuple[float, str]]] = {}

        with db.connect() as conn:
            for snap in snaps:
                st_id = snap["station_id"]
                st = stations.get_station(st_id)
                if not st:
                    continue
                if st_id not in actual_cache:
                    actual_cache[st_id] = self._load_actuals_map(st_id)
                actuals = actual_cache[st_id]
                if not actuals:
                    continue

                th = st["thresholds"]
                watch_th = float(th["watch"])
                warn_th = float(th["warning"])
                issue_date = str(snap["issue_date"])[:10]

                js_list = json.loads(snap["jalsanket_3d_json"] or "[]")
                gl_list = json.loads(snap["glofas_3d_json"] or "[]")

                # Persistence anchor from issue_date outcome when available
                persist_entry = actuals.get(issue_date)
                persist_q = persist_entry[0] if persist_entry else None

                # Score JalSanket horizons
                for idx, item in enumerate(js_list[:3], start=1):
                    target_date = str(item.get("date") or "")[:10]
                    if not issue_date < target_date < now_utc[:10] or target_date not in actuals:
                        continue
                    pred_q = item.get("point_m3s", item.get("discharge_median_m3s"))
                    if pred_q is None:
                        continue
                    pred_q = float(pred_q)
                    p90_q = float(item["p90_m3s"]) if item.get("p90_m3s") is not None else None
                    act_q, act_src = actuals[target_date]

                    score_id = f"{snap['snapshot_id']}::jalsanket::h{idx}"
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO prospective_scores
                        (score_id, snapshot_id, station_id, issue_date, target_date, horizon_days,
                         baseline_source, predicted_m3s, p90_m3s, actual_m3s, actual_source,
                         predicted_exceed_watch, predicted_exceed_warn, actual_exceed_watch,
                         actual_exceed_warn, abs_error_m3s, scored_at_utc)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            score_id, snap["snapshot_id"], st_id, issue_date, target_date, idx,
                            "jalsanket", pred_q, p90_q, act_q, act_src,
                            1 if pred_q >= watch_th else 0,
                            1 if pred_q >= warn_th else 0,
                            1 if act_q >= watch_th else 0,
                            1 if act_q >= warn_th else 0,
                            round(abs(pred_q - act_q), 2),
                            now_utc,
                        ),
                    )
                    scored_new += 1

                    # Persistence comparison baseline for the same target_date
                    if persist_q is not None:
                        p_score_id = f"{snap['snapshot_id']}::persistence::h{idx}"
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO prospective_scores
                            (score_id, snapshot_id, station_id, issue_date, target_date, horizon_days,
                             baseline_source, predicted_m3s, p90_m3s, actual_m3s, actual_source,
                             predicted_exceed_watch, predicted_exceed_warn, actual_exceed_watch,
                             actual_exceed_warn, abs_error_m3s, scored_at_utc)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                p_score_id, snap["snapshot_id"], st_id, issue_date, target_date, idx,
                                "persistence", persist_q, None, act_q, act_src,
                                1 if persist_q >= watch_th else 0,
                                1 if persist_q >= warn_th else 0,
                                1 if act_q >= watch_th else 0,
                                1 if act_q >= warn_th else 0,
                                round(abs(persist_q - act_q), 2),
                                now_utc,
                            ),
                        )

                # Score GloFAS comparison baseline
                for idx, item in enumerate(gl_list[:3], start=1):
                    target_date = str(item.get("date") or "")[:10]
                    if not issue_date < target_date < now_utc[:10] or target_date not in actuals:
                        continue
                    gl_q = item.get("median_m3s")
                    if gl_q is None:
                        continue
                    gl_q = float(gl_q)
                    act_q, act_src = actuals[target_date]
                    g_score_id = f"{snap['snapshot_id']}::glofas::h{idx}"
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO prospective_scores
                        (score_id, snapshot_id, station_id, issue_date, target_date, horizon_days,
                         baseline_source, predicted_m3s, p90_m3s, actual_m3s, actual_source,
                         predicted_exceed_watch, predicted_exceed_warn, actual_exceed_watch,
                         actual_exceed_warn, abs_error_m3s, scored_at_utc)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            g_score_id, snap["snapshot_id"], st_id, issue_date, target_date, idx,
                            "glofas", gl_q, None, act_q, act_src,
                            1 if gl_q >= watch_th else 0,
                            1 if gl_q >= warn_th else 0,
                            1 if act_q >= watch_th else 0,
                            1 if act_q >= warn_th else 0,
                            round(abs(gl_q - act_q), 2),
                            now_utc,
                        ),
                    )

        return {"snapshots_checked": len(snaps), "scored_entries": scored_new}

    @staticmethod
    def _summarize_group(rows: list[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        summary: Dict[str, Dict[str, Any]] = {}
        for src in ("jalsanket", "glofas", "persistence"):
            sub = [r for r in rows if r["baseline_source"] == src]
            n = len(sub)
            watch_hits = sum(1 for r in sub if r["predicted_exceed_watch"] == 1 and r["actual_exceed_watch"] == 1)
            watch_misses = sum(1 for r in sub if r["predicted_exceed_watch"] == 0 and r["actual_exceed_watch"] == 1)
            watch_fa = sum(1 for r in sub if r["predicted_exceed_watch"] == 1 and r["actual_exceed_watch"] == 0)
            mae = round(sum(r["abs_error_m3s"] for r in sub) / n, 2) if n else None
            hit_leads = [r["horizon_days"] for r in sub if r["predicted_exceed_watch"] == 1 and r["actual_exceed_watch"] == 1]
            obs_events = watch_hits + watch_misses
            summary[src] = {
                "scored_forecasts": n,
                "watch_hits": watch_hits,
                "watch_misses": watch_misses,
                "watch_false_alarms": watch_fa,
                "watch_hit_rate": round(watch_hits / obs_events, 3) if obs_events > 0 else None,
                "mean_lead_days": round(sum(hit_leads) / len(hit_leads), 2) if hit_leads else None,
                "mae_m3s": mae,
            }
        return summary

    def get_track_record(self, station_id: Optional[str] = None) -> Dict[str, Any]:
        """Run due scoring and summarize Track Record, separating physical gauge vs reanalysis."""
        self.score_due_snapshots()
        db = self._get_db()
        sql = "SELECT * FROM prospective_scores"
        params: tuple[Any, ...] = ()
        if station_id:
            sql += " WHERE station_id = ?"
            params = (station_id,)
        with db.connect() as conn:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

        by_source = self._summarize_group(rows)
        physical_rows = [r for r in rows if str(r.get("actual_source", "")).startswith("observed:")]
        reanalysis_rows = [r for r in rows if r.get("actual_source") == "glofas_reanalysis"]

        return {
            "station_id": station_id or "all",
            "total_scored_predictions": len(rows),
            "physical_observed_count": len(physical_rows),
            "glofas_reanalysis_count": len(reanalysis_rows),
            "baselines": by_source,
            "by_ground_truth": {
                "physical_observed": {
                    "sample_count": len(physical_rows),
                    "baselines": self._summarize_group(physical_rows),
                },
                "glofas_reanalysis": {
                    "sample_count": len(reanalysis_rows),
                    "baselines": self._summarize_group(reanalysis_rows),
                },
            },
            "recent_records": rows[-20:][::-1],
            "note": (
                "Prospective live snapshots are scored automatically against GloFAS reanalysis and imported CWC/state "
                "observations once target dates pass (physical observed and reanalysis scores are reported separately)."
                if rows
                else "No due snapshots have outcome dates yet. As daily snapshots mature past target dates (or when observed CSVs are imported), scores populate automatically."
            ),
        }
