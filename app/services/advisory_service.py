"""
Station Advisory & Manual Flood Level Override Service for JalSanket.
Allows authenticated operators to issue time-bounded manual advisories or
flood-level overrides (e.g., for CWC gauge verification, DVC dam gate releases,
or local embankment alerts) while keeping the raw GloFAS/ML model output transparent.
"""

import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.services.persistence import atomic_write_json

logger = logging.getLogger("jalsanket.advisories")


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


class AdvisoryService:
    """Thread-safe JSON-backed store for active operator advisories and audit history."""

    def __init__(self, file_path: str = "data/advisories.json", max_history: int = 200):
        self.file_path = Path(file_path)
        self.max_history = max_history
        self._lock = threading.RLock()
        self._active: Dict[str, Dict[str, Any]] = {}
        self._history: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not self.file_path.exists():
            return
        try:
            import json

            with open(self.file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                active = data.get("active", {})
                history = data.get("history", [])
                self._active = active if isinstance(active, dict) else {}
                self._history = history if isinstance(history, list) else []
        except Exception as exc:
            logger.warning("Failed to load advisories from %s: %s", self.file_path, exc)
            self._active = {}
            self._history = []

    def _save_locked(self) -> None:
        payload = {
            "active": self._active,
            "history": self._history[: self.max_history],
        }
        atomic_write_json(self.file_path, payload)

    def _prune_expired_locked(self) -> bool:
        now = datetime.now(timezone.utc)
        expired_keys = []
        for st_id, adv in self._active.items():
            exp_dt = _parse_iso(adv.get("expires_at_utc"))
            if exp_dt is not None and exp_dt <= now:
                expired_keys.append(st_id)

        if not expired_keys:
            return False

        now_iso = now.isoformat()
        for st_id in expired_keys:
            adv = self._active.pop(st_id)
            hist_entry = dict(adv)
            hist_entry["active"] = False
            hist_entry["event"] = "expired"
            hist_entry["ended_at_utc"] = now_iso
            self._history.insert(0, hist_entry)
        self._history = self._history[: self.max_history]
        self._save_locked()
        return True

    def upsert_advisory(
        self,
        station_id: str,
        headline: str,
        message: str,
        issued_by: str,
        override_level: Optional[str] = None,
        source_reference: Optional[str] = None,
        expires_in_hours: int = 24,
    ) -> Dict[str, Any]:
        with self._lock:
            self._prune_expired_locked()
            now = datetime.now(timezone.utc)
            expires_at = now + timedelta(hours=expires_in_hours)

            previous = self._active.get(station_id)
            if previous:
                sup = dict(previous)
                sup["active"] = False
                sup["event"] = "superseded"
                sup["ended_at_utc"] = now.isoformat()
                sup["ended_by"] = issued_by
                self._history.insert(0, sup)

            entry = {
                "advisory_id": f"ADV-{uuid.uuid4().hex[:8].upper()}",
                "station_id": station_id,
                "override_level": override_level.upper() if override_level else None,
                "headline": headline.strip(),
                "message": message.strip(),
                "source_reference": source_reference.strip() if source_reference else None,
                "issued_by": issued_by,
                "issued_at_utc": now.isoformat(),
                "expires_at_utc": expires_at.isoformat(),
                "expires_in_hours": expires_in_hours,
                "active": True,
            }
            self._active[station_id] = entry

            hist_entry = dict(entry)
            hist_entry["event"] = "issued"
            self._history.insert(0, hist_entry)
            self._history = self._history[: self.max_history]
            self._save_locked()
            logger.info(
                "Issued operator advisory %s for %s (override=%s) by %s",
                entry["advisory_id"],
                station_id,
                entry["override_level"],
                issued_by,
            )
            return dict(entry)

    def clear_advisory(self, station_id: str, cleared_by: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._prune_expired_locked()
            adv = self._active.pop(station_id, None)
            if not adv:
                return None
            now_iso = datetime.now(timezone.utc).isoformat()
            cleared_entry = dict(adv)
            cleared_entry["active"] = False
            cleared_entry["event"] = "cleared"
            cleared_entry["ended_at_utc"] = now_iso
            cleared_entry["ended_by"] = cleared_by
            self._history.insert(0, cleared_entry)
            self._history = self._history[: self.max_history]
            self._save_locked()
            logger.info("Cleared advisory %s for %s by %s", adv.get("advisory_id"), station_id, cleared_by)
            return cleared_entry

    def get_effective_advisory(self, station_id: str) -> Optional[Dict[str, Any]]:
        """Returns active station-specific advisory, falling back to 'all' basin-wide advisory."""
        with self._lock:
            self._prune_expired_locked()
            adv = self._active.get(station_id) or self._active.get("all")
            return dict(adv) if adv else None

    def list_active_advisories(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._prune_expired_locked()
            items = [dict(v) for v in self._active.values()]
            items.sort(key=lambda x: x.get("issued_at_utc", ""), reverse=True)
            return items

    def get_history(self, limit: int = 50, station_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            self._prune_expired_locked()
            items = self._history
            if station_id:
                items = [h for h in items if h.get("station_id") == station_id]
            return [dict(h) for h in items[:limit]]

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            self._prune_expired_locked()
            return {
                "active_count": len(self._active),
                "active_station_ids": list(self._active.keys()),
                "history_count": len(self._history),
            }
