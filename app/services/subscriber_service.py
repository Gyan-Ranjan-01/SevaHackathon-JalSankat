"""
Subscriber / Field-Officer Directory Service for JalSanket.
Allows authenticated operators to register, search, edit, mute/unmute, and remove
test phone numbers and village contacts with preferred alert language
(never pre-populates fake numbers).
"""

import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.services.persistence import atomic_write_json

logger = logging.getLogger("jalsanket.subscribers")

PHONE_REGEX = re.compile(r"^\+?[1-9]\d{7,14}$")
SUPPORTED_LANGUAGES = {"en", "bn", "hi", "bho", "mai"}


class SubscriberService:
    """Thread-safe persistent JSON-backed directory of verified test & officer recipients."""

    def __init__(self, file_path: str = "data/subscribers.json"):
        self.file_path = Path(file_path)
        self._lock = threading.RLock()
        self._subscribers: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if self.file_path.exists():
            try:
                with open(self.file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self._subscribers = data
            except Exception as exc:
                logger.warning("Failed to load subscribers from %s: %s", self.file_path, exc)
                self._subscribers = []

    def _save_locked(self) -> None:
        atomic_write_json(self.file_path, self._subscribers)

    @staticmethod
    def normalize_phone(phone: str) -> str:
        cleaned = re.sub(r"[\s\-()]", "", phone.strip())
        if re.fullmatch(r"[6-9]\d{9}", cleaned):
            cleaned = f"+91{cleaned}"
        elif not cleaned.startswith("+") and cleaned.isdigit():
            cleaned = f"+{cleaned}"
        if not PHONE_REGEX.match(cleaned):
            raise ValueError(
                "Invalid phone number. Provide E.164 format (e.g. +919876543210) or 10-digit Indian mobile."
            )
        return cleaned

    @staticmethod
    def validate_language(language: str) -> str:
        lang = language.strip().lower()
        if lang not in SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language '{language}'. Valid: {', '.join(sorted(SUPPORTED_LANGUAGES))}"
            )
        return lang

    def list_subscribers(
        self,
        station_id: Optional[str] = None,
        language: Optional[str] = None,
        active: Optional[bool] = None,
        q: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            items = [dict(s) for s in self._subscribers]

        if station_id:
            items = [s for s in items if s.get("station_id") == station_id]
        if language:
            lang_norm = language.strip().lower()
            items = [s for s in items if str(s.get("language", "")).lower() == lang_norm]
        if active is not None:
            items = [s for s in items if bool(s.get("active", True)) is active]
        if q:
            needle = q.strip().lower()
            items = [
                s
                for s in items
                if needle in str(s.get("name", "")).lower()
                or needle in str(s.get("phone", "")).lower()
                or needle in str(s.get("village", "")).lower()
                or needle in str(s.get("role_title", "")).lower()
                or needle in str(s.get("id", "")).lower()
            ]
        return items

    def get_subscriber(self, sub_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for s in self._subscribers:
                if s.get("id") == sub_id:
                    return dict(s)
        return None

    def add_subscriber(
        self,
        name: str,
        phone: str,
        station_id: str,
        village: str,
        language: str = "hi",
        role_title: str = "Field Officer / Test Contact",
    ) -> Dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Contact name must not be empty.")
        clean_village = village.strip()
        if not clean_village:
            raise ValueError("Village name must not be empty.")
        clean_station = station_id.strip()
        if not clean_station:
            raise ValueError("Station ID must not be empty.")
        norm_phone = self.normalize_phone(phone)
        norm_lang = self.validate_language(language)

        with self._lock:
            for existing in self._subscribers:
                if existing.get("phone") == norm_phone and existing.get("station_id") == clean_station:
                    raise ValueError(
                        f"Phone {norm_phone} is already registered for station '{clean_station}'."
                    )

            sub_id = f"SUB-{uuid.uuid4().hex[:8].upper()}"
            entry = {
                "id": sub_id,
                "name": clean_name,
                "phone": norm_phone,
                "station_id": clean_station,
                "village": clean_village,
                "language": norm_lang,
                "role_title": role_title.strip() or "Field Officer / Test Contact",
                "active": True,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._subscribers.insert(0, entry)
            self._save_locked()
        logger.info("Added subscriber %s (%s) for %s", sub_id, clean_village, clean_station)
        return dict(entry)

    def update_subscriber(self, sub_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            target_idx = None
            for idx, s in enumerate(self._subscribers):
                if s.get("id") == sub_id:
                    target_idx = idx
                    break
            if target_idx is None:
                return None

            current = dict(self._subscribers[target_idx])
            if "name" in updates and updates["name"] is not None:
                clean_name = str(updates["name"]).strip()
                if not clean_name:
                    raise ValueError("Contact name must not be empty.")
                current["name"] = clean_name
            if "phone" in updates and updates["phone"] is not None:
                current["phone"] = self.normalize_phone(str(updates["phone"]))
            if "station_id" in updates and updates["station_id"] is not None:
                clean_st = str(updates["station_id"]).strip()
                if not clean_st:
                    raise ValueError("Station ID must not be empty.")
                current["station_id"] = clean_st
            if "village" in updates and updates["village"] is not None:
                clean_vil = str(updates["village"]).strip()
                if not clean_vil:
                    raise ValueError("Village name must not be empty.")
                current["village"] = clean_vil
            if "language" in updates and updates["language"] is not None:
                current["language"] = self.validate_language(str(updates["language"]))
            if "role_title" in updates and updates["role_title"] is not None:
                current["role_title"] = str(updates["role_title"]).strip() or "Field Officer / Test Contact"
            if "active" in updates and updates["active"] is not None:
                current["active"] = bool(updates["active"])

            for existing in self._subscribers:
                if (
                    existing.get("id") != sub_id
                    and existing.get("phone") == current["phone"]
                    and existing.get("station_id") == current["station_id"]
                ):
                    raise ValueError(
                        f"Phone {current['phone']} is already registered for station '{current['station_id']}'."
                    )

            current["updated_at"] = datetime.now(timezone.utc).isoformat()
            self._subscribers[target_idx] = current
            self._save_locked()
            logger.info("Updated subscriber %s", sub_id)
            return dict(current)

    def delete_subscriber(self, sub_id: str) -> bool:
        with self._lock:
            before = len(self._subscribers)
            self._subscribers = [s for s in self._subscribers if s.get("id") != sub_id]
            if len(self._subscribers) == before:
                return False
            self._save_locked()
            return True

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            total = len(self._subscribers)
            active = sum(1 for s in self._subscribers if s.get("active", True))
            by_station: Dict[str, int] = {}
            for s in self._subscribers:
                st = str(s.get("station_id", "unknown"))
                by_station[st] = by_station.get(st, 0) + 1
            return {
                "total": total,
                "active": active,
                "inactive": total - active,
                "by_station": by_station,
            }
