"""
Mock Alert Provider & Persistent Audit Logger.
Writes simulated (and recorded external) alert deliveries to an audit log.
Default provider for demonstrations and offline testing.
"""

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
from app.providers.base import AlertProvider

logger = logging.getLogger("jalsanket.providers.mock")


def mask_phone(recipient: str) -> str:
    """Mask phone digits for public audit log view."""
    if not recipient or len(recipient) <= 4:
        return "****"
    return f"{recipient[:3]}****{recipient[-2:]}"


class MockProvider(AlertProvider):
    """Simulated provider that persists sent alerts to an audit log."""

    def __init__(self, log_path: str = "data/alerts_log.json"):
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._memory_log: List[Dict[str, Any]] = []
        self._load_log()

    def _load_log(self) -> None:
        if self.log_path.exists():
            try:
                with open(self.log_path, "r", encoding="utf-8") as f:
                    self._memory_log = json.load(f)
            except Exception as e:
                logger.warning(f"Could not load alert log from {self.log_path}: {e}")
                self._memory_log = []

    def _save_log(self) -> None:
        try:
            with open(self.log_path, "w", encoding="utf-8") as f:
                json.dump(self._memory_log, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to persist alert log: {e}")

    def record_delivery(self, record: Dict[str, Any]) -> None:
        """Append any provider delivery record to the persistent audit log."""
        self._memory_log.insert(0, record)
        self._save_log()

    def send_alert(
        self,
        recipient: str,
        message: str,
        language: str,
        station_id: str,
        level: str,
        village: str,
        metadata: Optional[Dict[str, Any]] = None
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
            "metadata": metadata or {}
        }

        self.record_delivery(record)
        logger.info(f"Simulated alert delivered [{msg_id}] to {recipient} ({village})")
        return record

    def get_logs(self, limit: int = 50, mask_recipients: bool = False) -> List[Dict[str, Any]]:
        slice_logs = self._memory_log[:limit]
        if not mask_recipients:
            return slice_logs
        masked = []
        for entry in slice_logs:
            copy_entry = dict(entry)
            copy_entry["recipient"] = mask_phone(str(entry.get("recipient", "")))
            masked.append(copy_entry)
        return masked
