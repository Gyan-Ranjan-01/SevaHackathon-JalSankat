"""
Subscriber / Field-Officer Directory Service for JalSanket.
SQLite-backed directory of verified test & officer recipients with E.164 phone normalization,
CSV import/export, opt-out handling, and phone deduplication. Never pre-populates fake numbers.
"""

import csv
import io
import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db import Database
from app.phones import protect, reveal

logger = logging.getLogger("jalsanket.subscribers")

PHONE_REGEX = re.compile(r"^\+[1-9]\d{7,14}$")


class SubscriberService:
    """Persistent SQLite-backed directory of verified test & officer recipients."""

    _DEFAULT_FILE_PATH = Path("data/subscribers.json")

    def __init__(self, file_path: str = "data/subscribers.json", db: Optional[Database] = None):
        self.file_path = Path(file_path)
        self._db = db
        self._db_by_path: Dict[str, Database] = {}
        self._subscribers: List[Dict[str, Any]] = []
        if db is None and self.file_path == self._DEFAULT_FILE_PATH:
            default_db = Database()
            default_db.migrate_legacy_json(subscribers_json=self.file_path)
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

    def list_subscribers(self, include_opted_out: bool = True) -> List[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            q = "SELECT * FROM subscribers "
            if not include_opted_out:
                q += "WHERE opted_out = 0 "
            q += "ORDER BY created_at DESC"
            rows = conn.execute(q).fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "phone": reveal(r["phone"], "directory"),
                "station_id": r["station_id"],
                "village": r["village"],
                "language": r["language"],
                "role_title": r["role_title"],
                "opted_out": bool(r["opted_out"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def add_subscriber(
        self,
        name: str,
        phone: str,
        station_id: str,
        village: str,
        language: str = "hi",
        role_title: str = "Field Officer / Test Contact",
        allow_update_existing: bool = False,
    ) -> Dict[str, Any]:
        norm_phone = protect(self.normalize_phone(phone), "directory")
        db = self._active_db()
        now_utc = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            existing = conn.execute(
                "SELECT * FROM subscribers WHERE phone = ?", (norm_phone,)
            ).fetchone()
            if existing:
                if not allow_update_existing:
                    raise ValueError("Duplicate phone number already registered")
                conn.execute(
                    """
                    UPDATE subscribers
                    SET name = ?, station_id = ?, village = ?, language = ?, role_title = ?
                    WHERE phone = ?
                    """,
                    (
                        name.strip() or existing["name"],
                        station_id.strip(),
                        village.strip(),
                        language.strip().lower(),
                        role_title.strip() or existing["role_title"],
                        norm_phone,
                    ),
                )
                row = conn.execute("SELECT * FROM subscribers WHERE phone = ?", (norm_phone,)).fetchone()
                return {
                    "id": row["id"],
                    "name": row["name"],
                    "phone": reveal(row["phone"], "directory"),
                    "station_id": row["station_id"],
                    "village": row["village"],
                    "language": row["language"],
                    "role_title": row["role_title"],
                    "opted_out": bool(row["opted_out"]),
                    "created_at": row["created_at"],
                }

            sub_id = f"SUB-{uuid.uuid4().hex[:8].upper()}"
            conn.execute(
                """
                INSERT INTO subscribers
                (id, name, phone, station_id, village, language, role_title, opted_out, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    sub_id,
                    name.strip() or "Operator Contact",
                    norm_phone,
                    station_id.strip(),
                    village.strip(),
                    language.strip().lower(),
                    role_title.strip() or "Field Officer / Test Contact",
                    now_utc,
                ),
            )

        logger.info("Added subscriber %s (%s) for %s", sub_id, village, station_id)
        return {
            "id": sub_id,
            "name": name.strip() or "Operator Contact",
            "phone": reveal(norm_phone, "directory"),
            "station_id": station_id.strip(),
            "village": village.strip(),
            "language": language.strip().lower(),
            "role_title": role_title.strip() or "Field Officer / Test Contact",
            "opted_out": False,
            "created_at": now_utc,
        }

    def set_opt_out(self, sub_id: str, opted_out: bool) -> Optional[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            cur = conn.execute(
                "UPDATE subscribers SET opted_out = ? WHERE id = ?",
                (1 if opted_out else 0, sub_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM subscribers WHERE id = ?", (sub_id,)).fetchone()
            return {
                "id": row["id"],
                "name": row["name"],
                "phone": reveal(row["phone"], "directory"),
                "station_id": row["station_id"],
                "village": row["village"],
                "language": row["language"],
                "role_title": row["role_title"],
                "opted_out": bool(row["opted_out"]),
                "created_at": row["created_at"],
            }

    def delete_subscriber(self, sub_id: str) -> bool:
        db = self._active_db()
        with db.connect() as conn:
            cur = conn.execute("DELETE FROM subscribers WHERE id = ?", (sub_id,))
            return cur.rowcount > 0

    @staticmethod
    def _csv_safe_cell(val: Any, is_phone: bool = False) -> Any:
        if not isinstance(val, str):
            return val
        if is_phone and re.fullmatch(r"\+[0-9]{8,15}", val.strip()):
            return val
        if val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
            return f"'{val}"
        return val

    def export_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=["id", "name", "phone", "station_id", "village", "language", "role_title", "opted_out", "created_at"],
        )
        writer.writeheader()
        for row in self.list_subscribers():
            safe_row = {
                k: self._csv_safe_cell(v, is_phone=(k == "phone"))
                for k, v in row.items()
            }
            writer.writerow(safe_row)
        return buf.getvalue()

    def import_csv(self, csv_text: str, valid_stations: Optional[set[str]] = None) -> Dict[str, Any]:
        reader = csv.DictReader(io.StringIO(csv_text.strip()))
        inserted, skipped_duplicates, errors = 0, 0, []
        for idx, row in enumerate(reader, start=2):
            try:
                station_id = (row.get("station_id") or "").strip()
                if valid_stations and station_id not in valid_stations:
                    raise ValueError(f"Unknown station_id '{station_id}'")
                phone = (row.get("phone") or "").strip()
                village = (row.get("village") or "").strip()
                name = (row.get("name") or "CSV Contact").strip()
                role_title = (row.get("role_title") or "Field Officer / Test Contact").strip()
                if not phone or not village:
                    raise ValueError("Missing required phone or village")
                for txt in (name, village, role_title):
                    if "<" in txt or ">" in txt or (txt and txt[0] in ("=", "+", "-", "@", "\t", "\r")):
                        raise ValueError("Unsafe HTML or spreadsheet formula characters blocked in CSV import")
                self.add_subscriber(
                    name=name,
                    phone=phone,
                    station_id=station_id,
                    village=village,
                    language=(row.get("language") or "hi").strip().lower(),
                    role_title=role_title,
                    allow_update_existing=False,
                )
                inserted += 1
            except ValueError as exc:
                if "Duplicate phone" in str(exc):
                    skipped_duplicates += 1
                else:
                    errors.append(f"Row {idx}: {exc}")
        return {"inserted": inserted, "skipped_duplicates": skipped_duplicates, "errors": errors}
