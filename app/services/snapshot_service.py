"""
Prospective Forecast Snapshot Service for JalSanket.
Records lightweight daily forecast issuances (JalSanket ML vs GloFAS operational
median/p25/p75) when live forecasts are fetched, enabling future fair prospective
comparisons against GloFAS forecasts and physical CWC gauge readings during pilots.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("jalsanket.snapshots")


class SnapshotService:
    """Stores deduplicated prospective forecast snapshots in JSON."""

    def __init__(self, file_path: str = "data/forecast_snapshots.json", max_entries: int = 200):
        self.file_path = Path(file_path)
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_entries = max_entries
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

    def _save(self) -> None:
        try:
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump(self._snapshots[:self.max_entries], f, indent=2, ensure_ascii=False)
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

        # Deduplicate per (station_id, issue_date)
        for existing in self._snapshots:
            if existing.get("station_id") == station_id and existing.get("issue_date") == issue_date:
                return existing

        entry = {
            "snapshot_id": f"{station_id}_{issue_date}",
            "station_id": station_id,
            "station_name": station.get("name"),
            "issue_date": issue_date,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "feed_source": live_payload.get("open_meteo_status", {}).get("flood"),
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
        self._snapshots = self._snapshots[:self.max_entries]
        self._save()
        return entry

    def list_snapshots(
        self, station_id: Optional[str] = None, limit: int = 40
    ) -> List[Dict[str, Any]]:
        items = self._snapshots
        if station_id:
            items = [s for s in items if s.get("station_id") == station_id]
        return items[:limit]
