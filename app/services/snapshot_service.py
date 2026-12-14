"""
Prospective Forecast Snapshot Service for JalSanket.
Records deduplicated daily forecast issuances (JalSanket ML vs GloFAS operational
median/p25/p75) in SQLite when live forecasts are fetched, enabling fair forward verification.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db import Database

logger = logging.getLogger("jalsanket.snapshots")


class SnapshotService:
    """Stores deduplicated prospective forecast snapshots in SQLite."""

    _DEFAULT_FILE_PATH = Path("data/forecast_snapshots.json")

    def __init__(
        self,
        file_path: str = "data/forecast_snapshots.json",
        max_entries: int = 500,
        db: Optional[Database] = None,
    ):
        self.file_path = Path(file_path)
        self.max_entries = max_entries
        self._db = db
        self._db_by_path: Dict[str, Database] = {}
        self._snapshots: List[Dict[str, Any]] = []
        if db is None and self.file_path == self._DEFAULT_FILE_PATH:
            default_db = Database()
            default_db.migrate_legacy_json(snapshots_json=self.file_path)
            self._db = default_db

    def _active_db(self) -> Database:
        if self.file_path != self._DEFAULT_FILE_PATH:
            key = str(self.file_path.resolve())
            if key not in self._db_by_path:
                self.file_path.parent.mkdir(parents=True, exist_ok=True)
                self._db_by_path[key] = Database(self.file_path.with_suffix(".db"))
            return self._db_by_path[key]
        if self._db is None:
            self._db = Database()
        return self._db

    def record_snapshot(self, live_payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Record one prospective snapshot per (station_id, issue_date) when live/cached data exists."""
        if not live_payload or not live_payload.get("is_live_data"):
            return None

        feed_src = live_payload.get("open_meteo_status", {}).get("flood")
        if feed_src not in ("live_api", "cache"):
            return None

        station = live_payload.get("station", {})
        station_id = station.get("id")
        issue_date = live_payload.get("data_as_of")
        ml_3d = live_payload.get("jalsanket_ml_3d_forecast", [])
        glofas_3d = live_payload.get("glofas_7d_forecast", [])[:3]
        if not station_id or not issue_date or not ml_3d:
            return None

        snapshot_id = f"{station_id}_{issue_date}"
        db = self._active_db()
        with db.connect() as conn:
            existing = conn.execute(
                "SELECT * FROM forecast_snapshots WHERE snapshot_id = ?", (snapshot_id,)
            ).fetchone()
            if existing:
                return self._row_to_dict(existing)

            recorded_at = datetime.now(timezone.utc).isoformat()
            j3 = [
                {
                    "date": x.get("date"),
                    "horizon": x.get("horizon"),
                    "point_m3s": x.get("discharge_median_m3s"),
                    "p10_m3s": x.get("p10_m3s"),
                    "p90_m3s": x.get("p90_m3s"),
                }
                for x in ml_3d
            ]
            g3 = [
                {
                    "date": x.get("date"),
                    "median_m3s": x.get("median_m3s"),
                    "p25_m3s": x.get("p25_m3s"),
                    "p75_m3s": x.get("p75_m3s"),
                }
                for x in glofas_3d
            ]

            conn.execute(
                """
                INSERT OR IGNORE INTO forecast_snapshots
                (snapshot_id, station_id, station_name, issue_date, recorded_at_utc,
                 feed_source, alert_level, jalsanket_3d_json, glofas_3d_json, observed_cwc_gauge_m3s)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    snapshot_id,
                    station_id,
                    station.get("name"),
                    issue_date,
                    recorded_at,
                    feed_src,
                    live_payload.get("alert", {}).get("level"),
                    json.dumps(j3, ensure_ascii=False),
                    json.dumps(g3, ensure_ascii=False),
                ),
            )
            row = conn.execute(
                "SELECT * FROM forecast_snapshots WHERE snapshot_id = ?", (snapshot_id,)
            ).fetchone()
            return self._row_to_dict(row)

    @staticmethod
    def _row_to_dict(r: Any, include_internal: bool = False) -> Dict[str, Any]:
        keys = set(r.keys())
        item = {
            "snapshot_id": r["snapshot_id"],
            "station_id": r["station_id"],
            "station_name": r["station_name"],
            "issue_date": r["issue_date"],
            "recorded_at_utc": r["recorded_at_utc"],
            "feed_source": r["feed_source"],
            "alert_level": r["alert_level"],
            "jalsanket_3d": json.loads(r["jalsanket_3d_json"] or "[]"),
            "glofas_3d": json.loads(r["glofas_3d_json"] or "[]"),
            "observed_cwc_gauge_m3s": r["observed_cwc_gauge_m3s"],
            "verified": bool(r["verified_at_utc"]) if "verified_at_utc" in keys else (r["observed_cwc_gauge_m3s"] is not None),
            "verified_at_utc": r["verified_at_utc"] if "verified_at_utc" in keys else None,
        }
        if include_internal:
            item["verified_by"] = r["verified_by"] if "verified_by" in keys else None
            item["verification_note"] = r["verification_note"] if "verification_note" in keys else None
            item["observed_reading_id"] = r["observed_reading_id"] if "observed_reading_id" in keys else None
        return item

    def verify_snapshot(
        self,
        snapshot_id: str,
        observed_cwc_gauge_m3s: float,
        verified_by: str,
        observation_date: Optional[str] = None,
        horizon_days: Optional[int] = None,
        observation_source: str = "CWC Gauge Manual Entry",
        verification_note: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Record a physical CWC discharge observation for a specific forecast target date/horizon and rescore."""
        db = self._active_db()
        now_utc = datetime.now(timezone.utc).isoformat()
        val = round(float(observed_cwc_gauge_m3s), 4)
        src = (observation_source or "CWC Gauge Manual Entry").strip()
        note = verification_note.strip() if verification_note else None

        with db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM forecast_snapshots WHERE snapshot_id = ?", (snapshot_id,)
            ).fetchone()
            if not row:
                return None

            j3 = json.loads(row["jalsanket_3d_json"] or "[]")
            target_date = observation_date.strip() if observation_date else None
            if horizon_days is not None:
                if horizon_days not in (1, 2, 3) or horizon_days > len(j3):
                    raise ValueError("horizon_days must be 1, 2, or 3 within snapshot horizon range")
                target_date = str(j3[horizon_days - 1].get("date") or "")[:10]
            if not target_date:
                target_date = str(j3[0].get("date") or row["issue_date"])[:10] if j3 else str(row["issue_date"])[:10]

            conn.execute(
                """
                INSERT INTO observed_readings
                (station_id, date, discharge_m3s, stage_m, original_value, original_unit, quality_flag, source, imported_at)
                VALUES (?, ?, ?, NULL, ?, 'm3s', 'verified', ?, ?)
                ON CONFLICT(station_id, date, source) DO UPDATE SET
                    discharge_m3s = excluded.discharge_m3s,
                    original_value = excluded.original_value,
                    quality_flag = 'verified',
                    imported_at = excluded.imported_at
                """,
                (row["station_id"], target_date, val, val, src, now_utc),
            )
            obs_row = conn.execute(
                "SELECT id FROM observed_readings WHERE station_id = ? AND date = ? AND source = ?",
                (row["station_id"], target_date, src),
            ).fetchone()
            obs_id = int(obs_row["id"]) if obs_row else None

            conn.execute(
                """
                UPDATE forecast_snapshots
                SET observed_cwc_gauge_m3s = ?,
                    verified_by = ?,
                    verified_at_utc = ?,
                    verification_note = ?,
                    observed_reading_id = ?
                WHERE snapshot_id = ?
                """,
                (val, verified_by, now_utc, note, obs_id, snapshot_id),
            )
            updated = conn.execute(
                "SELECT * FROM forecast_snapshots WHERE snapshot_id = ?", (snapshot_id,)
            ).fetchone()

        from app.services.verification_service import VerificationService
        VerificationService(db=db).score_due_snapshots()

        out = self._row_to_dict(updated, include_internal=True)
        out["observation_date"] = target_date
        out["observation_source"] = src
        return out

    def list_snapshots(
        self, station_id: Optional[str] = None, limit: int = 40, include_internal: bool = False
    ) -> List[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            if station_id:
                rows = conn.execute(
                    """
                    SELECT * FROM forecast_snapshots
                    WHERE station_id = ?
                    ORDER BY issue_date DESC, recorded_at_utc DESC
                    LIMIT ?
                    """,
                    (station_id, min(limit, self.max_entries)),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM forecast_snapshots
                    ORDER BY issue_date DESC, recorded_at_utc DESC
                    LIMIT ?
                    """,
                    (min(limit, self.max_entries),),
                ).fetchall()
        return [self._row_to_dict(r, include_internal=include_internal) for r in rows]

    def get_stats(self) -> Dict[str, Any]:
        db = self._active_db()
        with db.connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM forecast_snapshots").fetchone()[0]
            verified = conn.execute(
                "SELECT COUNT(*) FROM forecast_snapshots WHERE observed_cwc_gauge_m3s IS NOT NULL"
            ).fetchone()[0]
        return {"total_snapshots": int(total), "verified_snapshots": int(verified)}

    def get_latest_snapshot_time(self, station_id: Optional[str] = None) -> Optional[str]:
        snaps = self.list_snapshots(station_id=station_id, limit=1)
        return snaps[0]["recorded_at_utc"] if snaps else None
