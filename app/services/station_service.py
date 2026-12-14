"""
Station Service: reads metadata, return-period thresholds, configured villages,
and optional superadmin threshold overrides stored in SQLite.
"""

import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db import Database

STATIONS_PATH = Path("data/stations.json")


class StationService:
    def __init__(self, stations_path: Path = STATIONS_PATH, db: Optional[Database] = None):
        self.stations_path = stations_path
        self._db = db
        self._stations: Dict[str, Dict[str, Any]] = {}
        self.load()

    def _get_db(self) -> Database:
        if self._db is None:
            self._db = Database()
        return self._db

    def load(self) -> None:
        if not self.stations_path.exists():
            raise FileNotFoundError(f"Missing stations file at {self.stations_path}")
        with open(self.stations_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            self._stations = {st["id"]: st for st in data}

    def _apply_override(self, st: Dict[str, Any]) -> Dict[str, Any]:
        st_copy = json.loads(json.dumps(st))
        try:
            db = self._get_db()
            with db.connect() as conn:
                villages = conn.execute(
                    "SELECT village, source_status FROM lgd_villages WHERE station_id=? ORDER BY village", (st["id"],)
                ).fetchall()
                if villages:
                    st_copy["villages"] = [v["village"] for v in villages]
                    st_copy["village_source"] = villages[0]["source_status"]
                row = conn.execute(
                    "SELECT * FROM threshold_overrides WHERE station_id = ?", (st["id"],)
                ).fetchone()
                ot_row = conn.execute(
                    "SELECT * FROM official_thresholds_curves WHERE station_id = ?", (st["id"],)
                ).fetchone()
            if row:
                st_copy["thresholds"] = {
                    **st_copy.get("thresholds", {}),
                    "watch": float(row["watch"]),
                    "warning": float(row["warning"]),
                    "danger": float(row["danger"]),
                    "rising_fast_24h": float(row["rising_fast_24h"]),
                    "override_note": row["note"],
                    "override_by": row["updated_by"],
                    "override_at": row["updated_at"],
                }
            if ot_row:
                curve = json.loads(ot_row["rating_curve_json"]) if ot_row["rating_curve_json"] else None
                st_copy["official_threshold_registry"] = {
                    "active_mode": ot_row["active_mode"],
                    "cwc_warning_m": ot_row["cwc_warning_m"],
                    "cwc_danger_m": ot_row["cwc_danger_m"],
                    "rating_curve": curve,
                    "curve_source": ot_row["curve_source"],
                    "verified_by": ot_row["verified_by"],
                    "verified_at": ot_row["verified_at"],
                }
            else:
                st_copy["official_threshold_registry"] = {
                    "active_mode": "model_relative",
                    "cwc_warning_m": None,
                    "cwc_danger_m": None,
                    "rating_curve": None,
                    "curve_source": None,
                    "verified_by": None,
                    "verified_at": None,
                }
        except Exception:
            st_copy.setdefault("official_threshold_registry", {"active_mode": "model_relative"})
        return st_copy

    def list_stations(self) -> List[Dict[str, Any]]:
        return [self._apply_override(st) for st in self._stations.values()]

    def get_station(self, station_id: str) -> Optional[Dict[str, Any]]:
        st = self._stations.get(station_id)
        if not st:
            return None
        return self._apply_override(st)

    @staticmethod
    def _dual_control(conn: Any, station: str, kind: str, content: list, actor: str) -> bool:
        payload = json.dumps(content, sort_keys=True, allow_nan=False)
        now = datetime.now(timezone.utc)
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM threshold_proposals WHERE station=? AND kind=?", (station, kind)).fetchone()
        approve = False
        if row and datetime.fromisoformat(row["created_at"]) > now - timedelta(hours=24):
            if row["payload"] != payload:
                raise ValueError("Another proposal is pending for this station. Review it or wait for expiry.")
            if row["proposer"].casefold() == actor.casefold():
                raise ValueError("A second superadmin must submit the identical change")
            approve = True
            conn.execute("DELETE FROM threshold_proposals WHERE station=? AND kind=?", (station, kind))
        else:
            conn.execute("INSERT OR REPLACE INTO threshold_proposals VALUES (?,?,?,?,?)",
                         (station, kind, payload, actor, now.isoformat()))
        conn.execute(
            "INSERT INTO approval_audit_log(timestamp_utc,draft_id,actor_email,actor_role,action,reason,sources_snapshot_json) "
            "VALUES (?,?,?,?,?,?,?)",
            (now.isoformat(), station, actor, "superadmin", "APPLY" if approve else "PROPOSE", kind, payload),
        )
        return approve

    def set_threshold_override(
        self,
        station_id: str,
        watch: float,
        warning: float,
        danger: float,
        rising_fast_24h: float,
        updated_by: str,
        note: Optional[str] = None,
        dual_control: bool = False,
    ) -> Dict[str, Any]:
        if station_id not in self._stations:
            raise KeyError(f"Unknown station: {station_id}")
        if not (0 < watch < warning < danger) or rising_fast_24h <= 0:
            raise ValueError("Thresholds must satisfy 0 < watch < warning < danger and rising_fast_24h > 0")
        now_utc = datetime.now(timezone.utc).isoformat()
        db = self._get_db()
        with db.connect() as conn:
            if dual_control and not self._dual_control(conn, station_id, "threshold_overrides", [watch, warning, danger, rising_fast_24h, note], updated_by):
                return {"status": "awaiting_second_superadmin", "station_id": station_id}
            conn.execute(
                """
                INSERT OR REPLACE INTO threshold_overrides
                (station_id, watch, warning, danger, rising_fast_24h, note, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    station_id,
                    float(watch),
                    float(warning),
                    float(danger),
                    float(rising_fast_24h),
                    note or "Superadmin operational override",
                    updated_by,
                    now_utc,
                ),
            )
        return self.get_station(station_id)  # type: ignore[return-value]

    def set_official_threshold_and_curve(
        self,
        station_id: str,
        active_mode: str,
        cwc_warning_m: Optional[float],
        cwc_danger_m: Optional[float],
        rating_curve: Optional[Dict[str, Any]],
        curve_source: Optional[str],
        verified_by: str,
        dual_control: bool = False,
    ) -> Dict[str, Any]:
        if station_id not in self._stations:
            raise KeyError(f"Unknown station: {station_id}")
        if active_mode not in ("model_relative", "official_cwc_gauge"):
            raise ValueError("active_mode must be 'model_relative' or 'official_cwc_gauge'")
        if active_mode == "official_cwc_gauge":
            if cwc_warning_m is None or cwc_danger_m is None or cwc_warning_m >= cwc_danger_m:
                raise ValueError("Official CWC mode requires cwc_warning_m < cwc_danger_m")
            if not rating_curve or not curve_source:
                raise ValueError("Cannot activate official CWC gauge mode without a sourced rating_curve and curve_source")

        now_utc = datetime.now(timezone.utc).isoformat()
        db = self._get_db()
        with db.connect() as conn:
            if dual_control and not self._dual_control(conn, station_id, "official_thresholds_curves", [active_mode, cwc_warning_m, cwc_danger_m, rating_curve, curve_source], verified_by):
                return {"status": "awaiting_second_superadmin", "station_id": station_id}
            conn.execute(
                """
                INSERT OR REPLACE INTO official_thresholds_curves
                (station_id, active_mode, cwc_warning_m, cwc_danger_m, rating_curve_json, curve_source, verified_by, verified_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    station_id,
                    active_mode,
                    float(cwc_warning_m) if cwc_warning_m is not None else None,
                    float(cwc_danger_m) if cwc_danger_m is not None else None,
                    json.dumps(rating_curve) if rating_curve is not None else None,
                    curve_source,
                    verified_by,
                    now_utc,
                ),
            )
        return self.get_station(station_id)  # type: ignore[return-value]

    def convert_discharge_to_stage_m(self, station_id: str, discharge_m3s: float) -> float:
        """
        Convert discharge (m3/s) to stage (m) strictly via a verified station rating curve.
        Never fabricates conversions without a sourced rating curve.
        """
        st = self.get_station(station_id)
        if not st:
            raise KeyError(f"Unknown station: {station_id}")
        reg = st.get("official_threshold_registry") or {}
        curve = reg.get("rating_curve")
        if not curve or not reg.get("curve_source"):
            raise ValueError(
                f"No sourced rating curve registered for {station_id}; keeping discharge in model-relative m3/s."
            )
        ctype = curve.get("type")
        if ctype == "table":
            pts = sorted([(float(q), float(h)) for q, h in curve.get("points", [])], key=lambda x: x[0])
            if len(pts) < 2:
                raise ValueError("Rating curve table requires at least 2 (discharge, stage) points")
            q = float(discharge_m3s)
            if q <= pts[0][0]:
                return round(pts[0][1], 3)
            if q >= pts[-1][0]:
                return round(pts[-1][1], 3)
            for (q0, h0), (q1, h1) in zip(pts, pts[1:]):
                if q0 <= q <= q1 and q1 > q0:
                    return round(h0 + (q - q0) * (h1 - h0) / (q1 - q0), 3)
        elif ctype == "power_law":
            # Stage H = h0 + a * (Q ** b)
            h0 = float(curve.get("h0", 0.0))
            a = float(curve["a"])
            b = float(curve["b"])
            return round(h0 + a * (max(float(discharge_m3s), 0.0) ** b), 3)
        raise ValueError(f"Unsupported rating curve type: {ctype}")
