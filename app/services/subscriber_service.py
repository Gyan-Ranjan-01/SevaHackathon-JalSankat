"""
Subscriber / Field-Officer Directory Service for JalSanket.
SQLite-backed directory of verified test & officer recipients with E.164 phone normalization,
CSV import/export, opt-out & active flags, search/filtering, partial updates,
and durable STOP suppression enforcement.
"""

import csv
import hashlib
import hmac
import io
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet

from app.db import Database
from app.phones import protect, reveal

logger = logging.getLogger("jalsanket.subscribers")

PHONE_REGEX = re.compile(r"^\+[1-9]\d{7,14}$")
SUPPORTED_LANGUAGES = {"hi", "bn", "bho", "mai", "en"}


def _consent_tag_if_configured(normalized_phone: str) -> Optional[str]:
    key = os.environ.get("JALSANKET_PHONE_KEY", "").strip()
    if not key:
        return None
    try:
        Fernet(key.encode())
    except Exception as exc:
        raise ValueError("Invalid JALSANKET_PHONE_KEY configuration") from exc
    index_key = hmac.digest(key.encode(), b"consent lookup", hashlib.sha256)
    return hmac.digest(index_key, normalized_phone.encode(), "sha256").hex()


class SubscriberService:
    """Persistent SQLite-backed directory of verified test & officer recipients."""

    _DEFAULT_FILE_PATH = Path("data/subscribers.json")

    def __init__(self, file_path: str = "data/subscribers.json", db: Optional[Database] = None):
        self.file_path = Path(file_path)
        self._db = db
        self._db_by_path: Dict[str, Database] = {}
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

    @staticmethod
    def _validate_language(language: str) -> str:
        lang = language.strip().lower()
        if lang not in SUPPORTED_LANGUAGES:
            raise ValueError(f"Unsupported language '{language}'. Use one of: {sorted(SUPPORTED_LANGUAGES)}")
        return lang

    @staticmethod
    def _row_to_dict(row: Any, suppressed: bool = False) -> Dict[str, Any]:
        active_val = bool(row["active"]) if "active" in row.keys() else True
        opted_out_val = bool(row["opted_out"]) or suppressed
        return {
            "id": row["id"],
            "name": row["name"],
            "phone": reveal(row["phone"], "directory"),
            "station_id": row["station_id"],
            "village": row["village"],
            "language": row["language"],
            "role_title": row["role_title"],
            "opted_out": opted_out_val,
            "active": active_val,
            "suppressed": suppressed,
            "created_at": row["created_at"],
        }

    def _suppressed_tags(self, conn: Any) -> set[str]:
        rows = conn.execute("SELECT tag FROM consent_suppressions").fetchall()
        return {r["tag"] for r in rows}

    def is_phone_suppressed(self, raw_phone: str) -> bool:
        norm = self.normalize_phone(raw_phone)
        tag = _consent_tag_if_configured(norm)
        if not tag:
            return False
        db = self._active_db()
        with db.connect() as conn:
            row = conn.execute("SELECT 1 FROM consent_suppressions WHERE tag = ?", (tag,)).fetchone()
            return row is not None

    def list_subscribers(
        self,
        include_opted_out: bool = True,
        station_id: Optional[str] = None,
        language: Optional[str] = None,
        active: Optional[bool] = None,
        q: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            suppressed_tags = self._suppressed_tags(conn)
            clauses = []
            params: List[Any] = []
            if not include_opted_out:
                clauses.append("opted_out = 0")
            if station_id:
                clauses.append("station_id = ?")
                params.append(station_id.strip())
            if language:
                clauses.append("language = ?")
                params.append(language.strip().lower())
            if active is not None:
                clauses.append("active = ?")
                params.append(1 if active else 0)

            sql = "SELECT * FROM subscribers"
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY created_at DESC"
            rows = conn.execute(sql, tuple(params)).fetchall()

        items: List[Dict[str, Any]] = []
        search = q.strip().lower() if q else ""
        for r in rows:
            plain_phone = reveal(r["phone"], "directory")
            sup = False
            if suppressed_tags and plain_phone:
                try:
                    tag = _consent_tag_if_configured(self.normalize_phone(plain_phone))
                    sup = bool(tag and tag in suppressed_tags)
                except ValueError:
                    sup = False
            if not include_opted_out and sup:
                continue
            item = self._row_to_dict(r, suppressed=sup)
            if search:
                haystack = " ".join([
                    str(item.get("name", "")),
                    str(item.get("phone", "")),
                    str(item.get("village", "")),
                    str(item.get("station_id", "")),
                    str(item.get("role_title", "")),
                ]).lower()
                if search not in haystack:
                    continue
            items.append(item)
        return items

    def get_subscriber(self, sub_id: str) -> Optional[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM subscribers WHERE id = ?", (sub_id.strip(),)).fetchone()
            if not row:
                return None
            sup = self.is_phone_suppressed(reveal(row["phone"], "directory"))
            return self._row_to_dict(row, suppressed=sup)

    def add_subscriber(
        self,
        name: str,
        phone: str,
        station_id: str,
        village: str,
        language: str = "hi",
        role_title: str = "Field Officer / Test Contact",
        allow_update_existing: bool = False,
        active: bool = True,
    ) -> Dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Contact name cannot be blank")
        clean_lang = self._validate_language(language)
        norm_plain = self.normalize_phone(phone)
        suppressed = self.is_phone_suppressed(norm_plain)
        norm_phone = protect(norm_plain, "directory")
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
                    SET name = ?, station_id = ?, village = ?, language = ?, role_title = ?, active = ?
                    WHERE phone = ?
                    """,
                    (
                        clean_name,
                        station_id.strip(),
                        village.strip(),
                        clean_lang,
                        role_title.strip() or existing["role_title"],
                        1 if active else 0,
                        norm_phone,
                    ),
                )
                row = conn.execute("SELECT * FROM subscribers WHERE phone = ?", (norm_phone,)).fetchone()
                return self._row_to_dict(row, suppressed=suppressed)

            sub_id = f"SUB-{uuid.uuid4().hex[:8].upper()}"
            conn.execute(
                """
                INSERT INTO subscribers
                (id, name, phone, station_id, village, language, role_title, opted_out, active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    clean_name,
                    norm_phone,
                    station_id.strip(),
                    village.strip(),
                    clean_lang,
                    role_title.strip() or "Field Officer / Test Contact",
                    1 if suppressed else 0,
                    1 if active else 0,
                    now_utc,
                ),
            )
            row = conn.execute("SELECT * FROM subscribers WHERE id = ?", (sub_id,)).fetchone()

        logger.info("Added subscriber %s (%s) for %s", sub_id, village, station_id)
        return self._row_to_dict(row, suppressed=suppressed)

    def update_subscriber(self, sub_id: str, **updates: Any) -> Optional[Dict[str, Any]]:
        """Partial update preserving STOP suppression and preventing duplicate phones."""
        db = self._active_db()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM subscribers WHERE id = ?", (sub_id.strip(),)).fetchone()
            if not row:
                return None

            name = row["name"]
            if updates.get("name") is not None:
                clean = str(updates["name"]).strip()
                if not clean:
                    raise ValueError("Contact name cannot be blank")
                name = clean

            protected_phone = row["phone"]
            plain_phone = reveal(protected_phone, "directory")
            if updates.get("phone") is not None:
                plain_phone = self.normalize_phone(str(updates["phone"]))
                candidate = protect(plain_phone, "directory")
                conflict = conn.execute(
                    "SELECT id FROM subscribers WHERE phone = ? AND id != ?", (candidate, sub_id.strip())
                ).fetchone()
                if conflict:
                    raise ValueError("Duplicate phone number already registered")
                protected_phone = candidate

            station_id = str(updates["station_id"]).strip() if updates.get("station_id") is not None else row["station_id"]
            village = str(updates["village"]).strip() if updates.get("village") is not None else row["village"]
            language = self._validate_language(str(updates["language"])) if updates.get("language") is not None else row["language"]
            role_title = (
                str(updates["role_title"]).strip() or row["role_title"]
                if updates.get("role_title") is not None
                else row["role_title"]
            )
            active_flag = row["active"] if "active" in row.keys() else 1
            if updates.get("active") is not None:
                active_flag = 1 if bool(updates["active"]) else 0

            suppressed = self.is_phone_suppressed(plain_phone)
            opted_out_flag = 1 if (suppressed or bool(row["opted_out"])) else 0

            conn.execute(
                """
                UPDATE subscribers
                SET name = ?, phone = ?, station_id = ?, village = ?, language = ?, role_title = ?, active = ?, opted_out = ?
                WHERE id = ?
                """,
                (name, protected_phone, station_id, village, language, role_title, active_flag, opted_out_flag, sub_id.strip()),
            )
            updated = conn.execute("SELECT * FROM subscribers WHERE id = ?", (sub_id.strip(),)).fetchone()
            return self._row_to_dict(updated, suppressed=suppressed)

    def set_opt_out(self, sub_id: str, opted_out: bool) -> Optional[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM subscribers WHERE id = ?", (sub_id,)).fetchone()
            if not row:
                return None
            suppressed = self.is_phone_suppressed(reveal(row["phone"], "directory"))
            # STOP suppression cannot be cleared by directory opt-in toggle
            final_opt_out = True if suppressed else opted_out
            conn.execute(
                "UPDATE subscribers SET opted_out = ? WHERE id = ?",
                (1 if final_opt_out else 0, sub_id),
            )
            updated = conn.execute("SELECT * FROM subscribers WHERE id = ?", (sub_id,)).fetchone()
            return self._row_to_dict(updated, suppressed=suppressed)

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
        fields = ["id", "name", "phone", "station_id", "village", "language", "role_title", "opted_out", "active", "created_at"]
        writer = csv.DictWriter(buf, fieldnames=fields)
        writer.writeheader()
        for row in self.list_subscribers():
            safe_row = {
                k: self._csv_safe_cell(row.get(k), is_phone=(k == "phone"))
                for k in fields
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
