"""
Prospective Forecast Snapshot Service for JalSanket.
Records lightweight daily forecast issuances (JalSanket ML vs GloFAS operational
median/p25/p75) when live forecasts are fetched, enabling future fair prospective
comparisons against GloFAS forecasts and physical CWC gauge readings during pilots.
"""

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.services.persistence import atomic_write_json

logger = logging.getLogger("jalsanket.snapshots")


class SnapshotService:
    """Thread-safe deduplicated prospective forecast snapshots backed by atomic JSON."""

    def __init__(self, file_path: str = "data/forecast_snapshots.json", max_entries: int = 200):
        self.file_path = Path(file_path)
        self.max_entries = max_entries
        self._lock = threading.RLock()
        self._snapshots: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if self.file_path.exists():
            try:
                with open(self.file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self._snapshots = data
            except Exception as exc:
                logger.warning("Failed to load forecast snapshots from %s: %s", self.file_path, exc)
                self._snapshots = []

    def _save_locked(self) -> None:
        try:
            atomic_write_json(self.file_path, self._snapshots[: self.max_entries])
        except Exception as exc:
            logger.error("Failed to save forecast snapshots: %s", exc)

    def record_snapshot(self, live_payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Records a single prospective snapshot per (station_id, issue_date) when
        fresh live/cached-live feed data and 3-day forecasts exist.
        """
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

        with self._lock:
            for existing in self._snapshots:
                if existing.get("station_id") == station_id and existing.get("issue_date") == issue_date:
                    return dict(existing)

            entry = {
                "snapshot_id": f"{station_id}_{issue_date}",
                "station_id": station_id,
                "station_name": station.get("name"),
                "issue_date": issue_date,
                "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
                "feed_source": feed_src,
                "alert_level": live_payload.get("alert", {}).get("level"),
                "jalsanket_3d": [
                    {
                        "date": x.get("date"),
                        "horizon": x.get("horizon"),
                        "point_m3s": x.get("discharge_median_m3s"),
                        "p10_m3s": x.get("p10_m3s"),
                        "p90_m3s": x.get("p90_m3s"),
                    }
                    for x in ml_3d
                ],
                "glofas_3d": [
                    {
                        "date": x.get("date"),
                        "median_m3s": x.get("median_m3s"),
                        "p25_m3s": x.get("p25_m3s"),
                        "p75_m3s": x.get("p75_m3s"),
                    }
                    for x in glofas_3d
                ],
                "observed_cwc_gauge_m3s": None,
            }

            self._snapshots.insert(0, entry)
            self._snapshots = self._snapshots[: self.max_entries]
            self._save_locked()
            return dict(entry)

    def verify_snapshot(
        self,
        snapshot_id: str,
        observed_cwc_gauge_m3s: float,
        verified_by: str,
        verification_note: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Attaches an operator-recorded physical CWC gauge observation to a snapshot."""
        with self._lock:
            for idx, snap in enumerate(self._snapshots):
                if snap.get("snapshot_id") == snapshot_id:
                    updated = dict(snap)
                    obs = round(float(observed_cwc_gauge_m3s), 2)
                    updated["observed_cwc_gauge_m3s"] = obs
                    updated["verified_by"] = verified_by
                    updated["verified_at_utc"] = datetime.now(timezone.utc).isoformat()
                    if verification_note is not None:
                        updated["verification_note"] = verification_note

                    ml_3d = updated.get("jalsanket_3d") or []
                    gl_3d = updated.get("glofas_3d") or []
                    if ml_3d and ml_3d[0].get("point_m3s") is not None:
                        updated["jalsanket_t1d_diff_m3s"] = round(float(ml_3d[0]["point_m3s"]) - obs, 2)
                    if gl_3d and gl_3d[0].get("median_m3s") is not None:
                        updated["glofas_t1d_diff_m3s"] = round(float(gl_3d[0]["median_m3s"]) - obs, 2)

                    self._snapshots[idx] = updated
                    self._save_locked()
                    logger.info("Recorded CWC gauge reading %.2f m3/s on snapshot %s", obs, snapshot_id)
                    return dict(updated)
        return None

    def list_snapshots(
        self, station_id: Optional[str] = None, limit: int = 40
    ) -> List[Dict[str, Any]]:
        with self._lock:
            items = [dict(s) for s in self._snapshots]
        if station_id:
            items = [s for s in items if s.get("station_id") == station_id]
        return items[:limit]

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            total = len(self._snapshots)
            verified = sum(1 for s in self._snapshots if s.get("observed_cwc_gauge_m3s") is not None)
            stations = sorted({str(s.get("station_id")) for s in self._snapshots if s.get("station_id")})
            return {
                "total": total,
                "verified_cwc_count": verified,
                "stations_covered": stations,
            }
