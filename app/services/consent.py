"""Staff-assisted registrations and sandbox inbound events, independent of the test directory."""
import csv
import hashlib
import hmac
import io
import os
from datetime import datetime, timezone

from cryptography.fernet import Fernet

from app.db import Database
from app.services.subscriber_service import SubscriberService


class ConsentRegistry:
    def __init__(self, db: Database):
        self.db = db
        key = os.environ.get("JALSANKET_PHONE_KEY")
        if not key:
            raise ValueError("Configure JALSANKET_PHONE_KEY before registration")
        self.cipher = Fernet(key.encode())
        self.index_key = hmac.digest(key.encode(), b"consent lookup", hashlib.sha256)

    def register(self, source: str, text: str) -> int:
        if source not in ("whatsapp", "missed_call", "panchayat"):
            raise ValueError("Unsupported source")
        reader = csv.DictReader(io.StringIO(text))
        count = 0
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            for row in reader:
                phone = SubscriberService.normalize_phone(row.get("phone") or "")
                tag = hmac.digest(self.index_key, phone.encode(), "sha256").hex()
                now = datetime.now(timezone.utc).isoformat()
                command = (row.get("command") or "").strip().upper()
                if command == "STOP":
                    con.execute("DELETE FROM resident_consent WHERE tag=?", (tag,))
                    count += 1
                    continue
                language = row.get("language")
                consent = (row.get("consent") or "").strip()
                if command != "JOIN" or not consent or language not in ("hi", "en", "bn", "mai", "bho"):
                    raise ValueError("Explicit JOIN, consent text and supported language required")
                village = con.execute(
                    "SELECT id FROM lgd_villages WHERE lgd_code=? AND station_id=? AND source_status='official_lgd_csv'",
                    (row.get("lgd_code"), row.get("station_id")),
                ).fetchone()
                if not village:
                    raise ValueError("Choose an imported village and assigned station")
                con.execute(
                    "INSERT OR REPLACE INTO resident_consent(tag, phone, village_id, language, source, consent, recorded_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (tag, self.cipher.encrypt(phone.encode()), village["id"], language, source,
                     self.cipher.encrypt(consent.encode()), now),
                )
                count += 1
            if not count:
                raise ValueError("No commands")
        return count
