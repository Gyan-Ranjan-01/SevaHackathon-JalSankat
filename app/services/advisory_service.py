"""
Station Advisory & Manual Flood Level Override Service for JalSanket.
SQLite-backed store for active operator advisories and lifecycle history
(issued, superseded, cleared, expired). Separates public-safe allowlisted
advisory fields from internal operator identity and audit metadata.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db import Database

logger = logging.getLogger("jalsanket.advisories")

PUBLIC_ADVISORY_FIELDS = (
    "station_id",
    "override_level",
    "headline",
    "message",
    "source_reference",
    "issued_at_utc",
    "expires_at_utc",
    "active",
)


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
    """SQLite-backed store for active operator advisories and lifecycle history."""

    _DEFAULT_FILE_PATH = Path("data/advisories.json")

    def __init__(self, file_path: str = "data/advisories.json", max_history: int = 200, db: Optional[Database] = None):
        self.file_path = Path(file_path)
        self.max_history = max_history
        self._db = db
        self._db_by_path: Dict[str, Database] = {}
        if db is None and self.file_path == self._DEFAULT_FILE_PATH:
            default_db = Database()
            default_db.migrate_legacy_json(advisories_json=self.file_path)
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
    def to_public(adv: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Strict allowlisted public projection (strips issued_by and internal fields)."""
        if not adv:
            return None
        return {k: adv.get(k) for k in PUBLIC_ADVISORY_FIELDS}

    def _prune_expired(self, conn: Any) -> None:
        now = datetime.now(timezone.utc)
        rows = conn.execute("SELECT * FROM operator_advisories").fetchall()
        now_iso = now.isoformat()
        for r in rows:
            exp_dt = _parse_iso(r["expires_at_utc"])
            if exp_dt is not None and exp_dt <= now:
                conn.execute("DELETE FROM operator_advisories WHERE station_id = ?", (r["station_id"],))
                conn.execute(
                    """
                    INSERT INTO advisory_history
                    (station_id, action, override_level, headline, message, source_reference, actor_email, timestamp_utc, expires_at_utc, reason)
                    VALUES (?, 'expired', ?, ?, ?, ?, ?, ?, ?, 'auto-expired')
                    """,
                    (
                        r["station_id"],
                        r["override_level"],
                        r["headline"],
                        r["message"],
                        r["source_reference"],
                        r["issued_by"],
                        now_iso,
                        r["expires_at_utc"],
                    ),
                )

    @staticmethod
    def _row_to_dict(r: Any) -> Dict[str, Any]:
        return {
            "station_id": r["station_id"],
            "override_level": r["override_level"],
            "headline": r["headline"],
            "message": r["message"],
            "source_reference": r["source_reference"],
            "issued_by": r["issued_by"],
            "issued_at_utc": r["issued_at_utc"],
            "expires_at_utc": r["expires_at_utc"],
            "active": True,
        }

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
        db = self._active_db()
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        expires_iso = (now + timedelta(hours=expires_in_hours)).isoformat()
        clean_level = override_level.upper() if override_level else None
        clean_headline = headline.strip()
        clean_message = message.strip()
        clean_ref = source_reference.strip() if source_reference else None

        with db.connect() as conn:
            self._prune_expired(conn)
            prev = conn.execute(
                "SELECT * FROM operator_advisories WHERE station_id = ?", (station_id,)
            ).fetchone()
            if prev:
                conn.execute(
                    """
                    INSERT INTO advisory_history
                    (station_id, action, override_level, headline, message, source_reference, actor_email, timestamp_utc, expires_at_utc, reason)
                    VALUES (?, 'superseded', ?, ?, ?, ?, ?, ?, ?, 'replaced by newer advisory')
                    """,
                    (
                        prev["station_id"],
                        prev["override_level"],
                        prev["headline"],
                        prev["message"],
                        prev["source_reference"],
                        issued_by,
                        now_iso,
                        prev["expires_at_utc"],
                    ),
                )

            conn.execute(
                """
                INSERT OR REPLACE INTO operator_advisories
                (station_id, override_level, headline, message, source_reference, issued_by, issued_at_utc, expires_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    station_id,
                    clean_level,
                    clean_headline,
                    clean_message,
                    clean_ref,
                    issued_by,
                    now_iso,
                    expires_iso,
                ),
            )
            conn.execute(
                """
                INSERT INTO advisory_history
                (station_id, action, override_level, headline, message, source_reference, actor_email, timestamp_utc, expires_at_utc, reason)
                VALUES (?, 'issued', ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    station_id,
                    clean_level,
                    clean_headline,
                    clean_message,
                    clean_ref,
                    issued_by,
                    now_iso,
                    expires_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM operator_advisories WHERE station_id = ?", (station_id,)
            ).fetchone()

        logger.info("Issued operator advisory for %s (override=%s)", station_id, clean_level)
        res = self._row_to_dict(row)
        res["advisory_id"] = f"ADV-{uuid.uuid4().hex[:8].upper()}"
        return res

    def clear_advisory(self, station_id: str, cleared_by: str, reason: Optional[str] = None) -> Optional[Dict[str, Any]]:
        db = self._active_db()
        now_iso = datetime.now(timezone.utc).isoformat()
        with db.connect() as conn:
            self._prune_expired(conn)
            prev = conn.execute(
                "SELECT * FROM operator_advisories WHERE station_id = ?", (station_id,)
            ).fetchone()
            if not prev:
                return None
            conn.execute("DELETE FROM operator_advisories WHERE station_id = ?", (station_id,))
            conn.execute(
                """
                INSERT INTO advisory_history
                (station_id, action, override_level, headline, message, source_reference, actor_email, timestamp_utc, expires_at_utc, reason)
                VALUES (?, 'cleared', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    prev["station_id"],
                    prev["override_level"],
                    prev["headline"],
                    prev["message"],
                    prev["source_reference"],
                    cleared_by,
                    now_iso,
                    prev["expires_at_utc"],
                    reason or "cleared by operator",
                ),
            )
        out = self._row_to_dict(prev)
        out["active"] = False
        out["event"] = "cleared"
        out["ended_at_utc"] = now_iso
        out["ended_by"] = cleared_by
        return out

    def get_effective_advisory(self, station_id: str, public: bool = False) -> Optional[Dict[str, Any]]:
        """Precedence: active station-specific override > active 'all' basin-wide override."""
        db = self._active_db()
        with db.connect() as conn:
            self._prune_expired(conn)
            row = conn.execute(
                "SELECT * FROM operator_advisories WHERE station_id = ?", (station_id,)
            ).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT * FROM operator_advisories WHERE station_id = 'all'"
                ).fetchone()
        if not row:
            return None
        adv = self._row_to_dict(row)
        return self.to_public(adv) if public else adv

    def list_active_advisories(self, public: bool = False) -> List[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            self._prune_expired(conn)
            rows = conn.execute(
                "SELECT * FROM operator_advisories ORDER BY issued_at_utc DESC"
            ).fetchall()
        items = [self._row_to_dict(r) for r in rows]
        return [self.to_public(i) for i in items if i] if public else items

    def get_history(self, limit: int = 50, station_id: Optional[str] = None) -> List[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            self._prune_expired(conn)
            if station_id:
                rows = conn.execute(
                    "SELECT * FROM advisory_history WHERE station_id = ? ORDER BY id DESC LIMIT ?",
                    (station_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM advisory_history ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def get_stats(self) -> Dict[str, Any]:
        db = self._active_db()
        with db.connect() as conn:
            self._prune_expired(conn)
            active_rows = conn.execute("SELECT station_id FROM operator_advisories").fetchall()
            hist_cnt = conn.execute("SELECT COUNT(*) FROM advisory_history").fetchone()[0]
        return {
            "active_count": len(active_rows),
            "active_station_ids": [r["station_id"] for r in active_rows],
            "history_count": int(hist_cnt),
        }
