"""
Mock Alert Provider & Persistent Audit Logger.
Writes simulated (and recorded external) alert deliveries to an atomic,
thread-safe JSON audit log with PII masking, filtering, CSV/JSON export,
and simulated log purging.
Default provider for demonstrations and offline testing.
"""

import csv
import io
import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.providers.base import AlertProvider
from app.services.persistence import atomic_write_json

logger = logging.getLogger("jalsanket.providers.mock")

SENSITIVE_METADATA_KEYS = {"dispatched_by", "subscriber_name", "subscriber_id"}
CSV_INJECTION_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def mask_phone(recipient: str) -> str:
    """Mask phone digits for public audit log view."""
    if not recipient or len(recipient) <= 4:
        return "****"
    return f"{recipient[:3]}****{recipient[-2:]}"


def _csv_safe(value: Any) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in CSV_INJECTION_PREFIXES:
        return f"'{text}"
    return text


def _sanitize_public_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    copy_entry = dict(entry)
    copy_entry["recipient"] = mask_phone(str(entry.get("recipient", "")))
    meta = entry.get("metadata")
    if isinstance(meta, dict):
        copy_entry["metadata"] = {
            k: v for k, v in meta.items() if k not in SENSITIVE_METADATA_KEYS
        }
    return copy_entry


class MockProvider(AlertProvider):
    """Simulated provider that persists sent alerts to an atomic audit log."""

    def __init__(self, log_path: str = "data/alerts_log.json", max_entries: int = 1000):
        self.log_path = Path(log_path)
        self.max_entries = max_entries
        self._lock = threading.RLock()
        self._memory_log: List[Dict[str, Any]] = []
        self._load_log()

    def _load_log(self) -> None:
        if self.log_path.exists():
            try:
                with open(self.log_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self._memory_log = data
            except Exception as e:
                logger.warning(f"Could not load alert log from {self.log_path}: {e}")
                self._memory_log = []

    def _save_log_locked(self) -> None:
        try:
            atomic_write_json(self.log_path, self._memory_log[: self.max_entries])
        except Exception as e:
            logger.error(f"Failed to persist alert log: {e}")

    def record_delivery(self, record: Dict[str, Any]) -> None:
        """Append any provider delivery record to the persistent audit log."""
        with self._lock:
            self._memory_log.insert(0, record)
            self._memory_log = self._memory_log[: self.max_entries]
            self._save_log_locked()

    def send_alert(
        self,
        recipient: str,
        message: str,
        language: str,
        station_id: str,
        level: str,
        village: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        msg_id = f"MOCK-{uuid.uuid4().hex[:8].upper()}"
        ts = datetime.now(timezone.utc).isoformat()

        from app.services.alert_service import compute_sms_segments

        segment_info = compute_sms_segments(message)

        record = {
            "success": True,
            "message_id": msg_id,
            "provider": "MockProvider (Simulated)",
            "timestamp": ts,
            "recipient": recipient,
            "village": village,
            "station_id": station_id,
            "level": level,
            "language": language,
            "message": message,
            "char_count": segment_info["char_count"],
            "segments": segment_info["segments"],
            "encoding": segment_info["encoding"],
            "status": "DELIVERED_SIMULATED",
            "metadata": metadata or {},
        }

        self.record_delivery(record)
        logger.info(f"Simulated alert delivered [{msg_id}] to {recipient} ({village})")
        return record

    def query_logs(
        self,
        *,
        limit: int = 50,
        mask_recipients: bool = False,
        station_id: Optional[str] = None,
        level: Optional[str] = None,
        status: Optional[str] = None,
        provider: Optional[str] = None,
        q: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            items = list(self._memory_log)

        if station_id:
            items = [e for e in items if e.get("station_id") == station_id]
        if level:
            lvl_norm = level.strip().lower()
            items = [e for e in items if str(e.get("level", "")).lower() == lvl_norm]
        if status:
            st_norm = status.strip().upper()
            items = [e for e in items if str(e.get("status", "")).upper() == st_norm]
        if provider:
            prov_norm = provider.strip().lower()
            items = [e for e in items if prov_norm in str(e.get("provider", "")).lower()]
        if q:
            needle = q.strip().lower()
            filtered = []
            for e in items:
                haystack = " ".join(
                    [
                        str(e.get("message_id", "")),
                        str(e.get("village", "")),
                        str(e.get("station_id", "")),
                        str(e.get("message", "")),
                        "" if mask_recipients else str(e.get("recipient", "")),
                    ]
                ).lower()
                if needle in haystack:
                    filtered.append(e)
            items = filtered

        total_matching = len(items)
        slice_logs = items[:limit]
        if mask_recipients:
            out_logs = [_sanitize_public_entry(e) for e in slice_logs]
        else:
            out_logs = [dict(e) for e in slice_logs]

        return {"logs": out_logs, "total_matching": total_matching}

    def get_logs(self, limit: int = 50, mask_recipients: bool = False) -> List[Dict[str, Any]]:
        return self.query_logs(limit=limit, mask_recipients=mask_recipients)["logs"]

    def clear_logs(self, scope: str = "simulated") -> Dict[str, int]:
        with self._lock:
            before = len(self._memory_log)
            if scope == "all":
                self._memory_log = []
            else:
                self._memory_log = [
                    e
                    for e in self._memory_log
                    if not (
                        e.get("status") == "DELIVERED_SIMULATED"
                        or "MockProvider" in str(e.get("provider", ""))
                    )
                ]
            self._save_log_locked()
            remaining = len(self._memory_log)
        return {
            "deleted_count": before - remaining,
            "remaining_count": remaining,
        }

    def export_csv(
        self,
        *,
        limit: int = 500,
        station_id: Optional[str] = None,
        level: Optional[str] = None,
        status: Optional[str] = None,
        provider: Optional[str] = None,
        q: Optional[str] = None,
    ) -> str:
        logs = self.query_logs(
            limit=limit,
            mask_recipients=False,
            station_id=station_id,
            level=level,
            status=status,
            provider=provider,
            q=q,
        )["logs"]

        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            [
                "message_id",
                "timestamp",
                "station_id",
                "village",
                "recipient",
                "level",
                "language",
                "provider",
                "status",
                "encoding",
                "segments",
                "char_count",
                "dispatched_by",
                "message",
            ]
        )
        for e in logs:
            meta = e.get("metadata") if isinstance(e.get("metadata"), dict) else {}
            writer.writerow(
                [
                    _csv_safe(e.get("message_id", "")),
                    _csv_safe(e.get("timestamp", "")),
                    _csv_safe(e.get("station_id", "")),
                    _csv_safe(e.get("village", "")),
                    _csv_safe(e.get("recipient", "")),
                    _csv_safe(e.get("level", "")),
                    _csv_safe(e.get("language", "")),
                    _csv_safe(e.get("provider", "")),
                    _csv_safe(e.get("status", "")),
                    _csv_safe(e.get("encoding", "")),
                    e.get("segments", ""),
                    e.get("char_count", ""),
                    _csv_safe(meta.get("dispatched_by", "")),
                    _csv_safe(e.get("message", "")),
                ]
            )
        return "\ufeff" + buf.getvalue()

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            items = list(self._memory_log)

        total = len(items)
        simulated = sum(1 for e in items if e.get("status") == "DELIVERED_SIMULATED")
        failed = sum(1 for e in items if not e.get("success", True))
        live = sum(
            1
            for e in items
            if e.get("success", True) and e.get("status") != "DELIVERED_SIMULATED"
        )
        by_level: Dict[str, int] = {}
        for e in items:
            lvl = str(e.get("level", "unknown")).lower()
            by_level[lvl] = by_level.get(lvl, 0) + 1

        return {
            "total": total,
            "simulated": simulated,
            "live": live,
            "failed": failed,
            "by_level": by_level,
        }
