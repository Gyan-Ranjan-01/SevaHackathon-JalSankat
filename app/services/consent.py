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
        try:
            self.cipher = Fernet(key.encode())
        except Exception as exc:
            raise ValueError("Invalid JALSANKET_PHONE_KEY format") from exc
        self.index_key = hmac.digest(key.encode(), b"consent lookup", hashlib.sha256)

    def _tag(self, raw_phone: str) -> str:
        phone = SubscriberService.normalize_phone(raw_phone)
        return hmac.digest(self.index_key, phone.encode(), "sha256").hex()

    def is_suppressed(self, raw_phone: str) -> bool:
        tag = self._tag(raw_phone)
        with self.db.connect() as con:
            row = con.execute("SELECT 1 FROM consent_suppressions WHERE tag=?", (tag,)).fetchone()
            return row is not None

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
                    con.execute(
                        "INSERT OR REPLACE INTO consent_suppressions(tag, source, suppressed_at_utc) VALUES (?,?,?)",
                        (tag, source, now),
                    )
                    # Propagate STOP to subscriber directory if present
                    from app.phones import protect
                    protected = protect(phone, "directory")
                    con.execute("UPDATE subscribers SET opted_out=1 WHERE phone=?", (protected,))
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
                con.execute("DELETE FROM consent_suppressions WHERE tag=?", (tag,))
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
