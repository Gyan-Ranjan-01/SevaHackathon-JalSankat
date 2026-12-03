"""
Subscriber / Field-Officer Directory Service for JalSanket.
Allows authenticated operators to register test phone numbers and village
contacts with their preferred alert language (never pre-populates fake numbers).
"""

import json
import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger("jalsanket.subscribers")

PHONE_REGEX = re.compile(r"^\+?[1-9]\d{7,14}$")


class SubscriberService:
    """Persistent JSON-backed directory of verified test & officer recipients."""

    def __init__(self, file_path: str = "data/subscribers.json"):
        self.file_path = Path(file_path)
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self._subscribers: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if self.file_path.exists():
            try:
                with open(self.file_path, "r", encoding="utf-8") as f:
                    self._subscribers = json.load(f)
            except Exception as exc:
                logger.warning("Failed to load subscribers from %s: %s", self.file_path, exc)
                self._subscribers = []

    def _save(self) -> None:
        with open(self.file_path, "w", encoding="utf-8") as f:
            json.dump(self._subscribers, f, indent=2, ensure_ascii=False)

    @staticmethod
    def normalize_phone(phone: str) -> str:
        cleaned = re.sub(r"[\s\-()]", "", phone.strip())
        # Auto-prefix +91 for standard 10-digit Indian mobile numbers
        if re.fullmatch(r"[6-9]\d{9}", cleaned):
            cleaned = f"+91{cleaned}"
        elif not cleaned.startswith("+") and cleaned.isdigit():
            cleaned = f"+{cleaned}"
        if not PHONE_REGEX.match(cleaned):
            raise ValueError(
                "Invalid phone number. Provide E.164 format (e.g. +919876543210) or 10-digit Indian mobile."
            )
        return cleaned

    def list_subscribers(self) -> List[Dict[str, Any]]:
        return list(self._subscribers)

    def add_subscriber(
        self,
        name: str,
        phone: str,
        station_id: str,
        village: str,
        language: str = "hi",
        role_title: str = "Field Officer / Test Contact",
    ) -> Dict[str, Any]:
        norm_phone = self.normalize_phone(phone)
        sub_id = f"SUB-{uuid.uuid4().hex[:8].upper()}"
        entry = {
            "id": sub_id,
            "name": name.strip() or "Operator Contact",
            "phone": norm_phone,
            "station_id": station_id.strip(),
            "village": village.strip(),
            "language": language.strip().lower(),
            "role_title": role_title.strip() or "Field Officer / Test Contact",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._subscribers.insert(0, entry)
        self._save()
        logger.info("Added subscriber %s (%s) for %s", sub_id, village, station_id)
        return entry

    def delete_subscriber(self, sub_id: str) -> bool:
        before = len(self._subscribers)
        self._subscribers = [s for s in self._subscribers if s.get("id") != sub_id]
        if len(self._subscribers) == before:
            return False
        self._save()
        return True
