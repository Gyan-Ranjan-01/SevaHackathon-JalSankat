"""
Mock Alert Provider & Persistent SQLite Audit Logger.
Writes simulated (and recorded external) alert deliveries to SQLite alerts_log table.
Default provider for demonstrations and offline testing.
"""

import csv
import io
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db import Database
from app.phones import protect, reveal
from app.providers.base import AlertProvider

logger = logging.getLogger("jalsanket.providers.mock")


def mask_phone(recipient: str) -> str:
    """Mask phone digits for public audit log view."""
    if not recipient or len(recipient) <= 4:
        return "****"
    return f"{recipient[:3]}****{recipient[-2:]}"


class MockProvider(AlertProvider):
    """Simulated provider that persists sent alerts to SQLite (with test-path isolation)."""

    _DEFAULT_LOG_PATH = Path("data/alerts_log.json")

    def __init__(self, log_path: str = "data/alerts_log.json", db: Optional[Database] = None):
        self.log_path = Path(log_path)
        self._db = db
        self._db_by_path: Dict[str, Database] = {}
        self._memory_log: List[Dict[str, Any]] = []
        if db is None and self.log_path == self._DEFAULT_LOG_PATH:
            default_db = Database()
            default_db.migrate_legacy_json(alerts_json=self.log_path)
            self._db = default_db

    def _active_db(self) -> Database:
        if self.log_path != self._DEFAULT_LOG_PATH:
            key = str(self.log_path.resolve())
            if key not in self._db_by_path:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                self._db_by_path[key] = Database(self.log_path.with_suffix(".db"))
            return self._db_by_path[key]
        if self._db is None:
            self._db = Database()
        return self._db

    def get_status(self) -> Dict[str, Any]:
        """Return readiness metadata for GET /api/providers/status."""
        return {
            "provider": "mock",
            "ready": True,
            "mode": "simulated",
            "dry_run_supported": True,
        }

    def record_delivery(self, record: Dict[str, Any]) -> None:
        """Append any provider delivery record to the persistent SQLite audit log."""
        self._memory_log.insert(0, record)
        db = self._active_db()
        meta = record.get("metadata") or {}
        with db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO alerts_log
                (message_id, provider, timestamp, recipient, village, station_id, level,
                 language, message, char_count, segments, encoding, status, dry_run,
                 dispatched_by, delivery_status, external_sid, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.get("message_id"),
                    record.get("provider", "MockProvider (Simulated)"),
                    record.get("timestamp", datetime.now(timezone.utc).isoformat()),
                    protect(record.get("recipient", ""), "log"),
                    record.get("village", ""),
                    record.get("station_id", ""),
                    record.get("level", ""),
                    record.get("language", "en"),
                    record.get("message", ""),
                    int(record.get("char_count", 0)),
                    int(record.get("segments", 1)),
                    record.get("encoding", "UCS-2"),
                    record.get("status", "DELIVERED_SIMULATED"),
                    1 if record.get("dry_run") else 0,
                    meta.get("dispatched_by"),
                    record.get("delivery_status", record.get("status", "DELIVERED_SIMULATED")),
                    record.get("sid") or record.get("external_sid"),
                    json.dumps(meta, ensure_ascii=False),
                ),
            )

            if meta.get("draft_id") and not record.get("dry_run") and str(record.get("message_id")).startswith("MOCK-"):
                conn.execute("INSERT INTO pilot_events VALUES (?, 'sent', ?)", (record["message_id"], record["timestamp"]))

    def update_delivery_status(self, message_or_sid: str, delivery_status: str) -> bool:
        """Update delivery callback status from Twilio / MSG91 webhooks."""
        db = self._active_db()
        with db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE alerts_log
                SET delivery_status = ?
                WHERE message_id = ? OR external_sid = ?
                """,
                (delivery_status.strip().upper(), message_or_sid, message_or_sid),
            )
            return cur.rowcount > 0

    def count_sends_today(self, exclude_dry_run: bool = True) -> int:
        """Count non-dry-run alert dispatches recorded on current UTC date for daily cap."""
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        db = self._active_db()
        with db.connect() as conn:
            if exclude_dry_run:
                row = conn.execute(
                    "SELECT COUNT(*) FROM alerts_log WHERE timestamp LIKE ? AND dry_run = 0",
                    (f"{today_prefix}%",),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) FROM alerts_log WHERE timestamp LIKE ?",
                    (f"{today_prefix}%",),
                ).fetchone()
            return int(row[0]) if row else 0

    def send_alert(
        self,
        recipient: str,
        message: str,
        language: str,
        station_id: str,
        level: str,
        village: str,
        metadata: Optional[Dict[str, Any]] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        msg_id = f"{'DRYRUN' if dry_run else 'MOCK'}-{uuid.uuid4().hex[:8].upper()}"
        ts = datetime.now(timezone.utc).isoformat()

        from app.services.alert_service import compute_sms_segments
        segment_info = compute_sms_segments(message)
        status_str = "DRY_RUN_VALIDATED" if dry_run else "DELIVERED_SIMULATED"

        record = {
            "success": True,
            "message_id": msg_id,
            "provider": "MockProvider (Dry Run)" if dry_run else "MockProvider (Simulated)",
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
            "status": status_str,
            "delivery_status": status_str,
            "dry_run": dry_run,
            "metadata": metadata or {},
        }

        self.record_delivery(record)
        logger.info("Simulated alert [%s] (%s) for %s", msg_id, status_str, village)
        return record

    def get_logs(self, limit: int = 50, mask_recipients: bool = False) -> List[Dict[str, Any]]:
        db = self._active_db()
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM alerts_log ORDER BY timestamp DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()

        results: List[Dict[str, Any]] = []
        for r in rows:
            try:
                meta = json.loads(r["metadata_json"] or "{}")
            except Exception:
                meta = {}
            rec = reveal(r["recipient"], "log")
            entry = {
                "success": True,
                "message_id": r["message_id"],
                "provider": r["provider"],
                "timestamp": r["timestamp"],
                "recipient": mask_phone(rec) if mask_recipients else rec,
                "village": r["village"],
                "station_id": r["station_id"],
                "level": r["level"],
                "language": r["language"],
                "message": r["message"],
                "char_count": r["char_count"],
                "segments": r["segments"],
                "encoding": r["encoding"],
                "status": r["status"],
                "delivery_status": r["delivery_status"],
                "external_sid": r["external_sid"],
                "dry_run": bool(r["dry_run"]),
                "dispatched_by": r["dispatched_by"],
                "metadata": meta,
            }
            if mask_recipients:
                for field in ("metadata", "dispatched_by", "external_sid"):
                    entry.pop(field, None)
            results.append(entry)
        return results

    def query_logs(
        self,
        limit: int = 50,
        mask_recipients: bool = False,
        station_id: Optional[str] = None,
        level: Optional[str] = None,
        status_filter: Optional[str] = None,
        provider: Optional[str] = None,
        q: Optional[str] = None,
    ) -> tuple[List[Dict[str, Any]], int]:
        """Filter delivery logs before pagination, enforcing strict public PII allowlist."""
        all_rows = self.get_logs(limit=2000, mask_recipients=mask_recipients)
        filtered: List[Dict[str, Any]] = []
        st_f = station_id.strip() if station_id else None
        lvl_f = level.strip().upper() if level else None
        stat_f = status_filter.strip().upper() if status_filter else None
        prov_f = provider.strip().lower() if provider else None
        q_f = q.strip().lower() if q else None

        for entry in all_rows:
            if st_f and entry.get("station_id") != st_f:
                continue
            if lvl_f and str(entry.get("level", "")).upper() != lvl_f:
                continue
            if stat_f and str(entry.get("status", "")).upper() != stat_f:
                continue
            if prov_f and prov_f not in str(entry.get("provider", "")).lower():
                continue
            if q_f:
                fields = [
                    str(entry.get("message_id", "")),
                    str(entry.get("village", "")),
                    str(entry.get("station_id", "")),
                    str(entry.get("message", "")),
                    str(entry.get("provider", "")),
                ]
                if not mask_recipients:
                    fields.append(str(entry.get("recipient", "")))
                if not any(q_f in f.lower() for f in fields):
                    continue
            filtered.append(entry)
        return filtered[:limit], len(filtered)

    @staticmethod
    def _csv_safe(val: Any, is_phone: bool = False) -> str:
        text = "" if val is None else str(val)
        if is_phone and re.fullmatch(r"\+[0-9]{8,15}", text.strip()):
            return text
        if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
            return f"'{text}"
        return text

    def export_logs_csv(
        self,
        station_id: Optional[str] = None,
        level: Optional[str] = None,
        status_filter: Optional[str] = None,
        provider: Optional[str] = None,
        q: Optional[str] = None,
    ) -> str:
        items, _ = self.query_logs(
            limit=2000,
            mask_recipients=False,
            station_id=station_id,
            level=level,
            status_filter=status_filter,
            provider=provider,
            q=q,
        )
        cols = [
            "message_id", "timestamp", "provider", "station_id", "village",
            "level", "language", "recipient", "status", "segments", "encoding",
            "dispatched_by", "message",
        ]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=cols)
        writer.writeheader()
        for item in items:
            writer.writerow({
                c: self._csv_safe(item.get(c), is_phone=(c == "recipient"))
                for c in cols
            })
        return "\ufeff" + buf.getvalue()

    def clear_logs(self, scope: str = "simulated") -> Dict[str, Any]:
        """Delete simulated delivery logs (or all delivery logs if scope='all') without touching governance audit."""
        if scope not in ("simulated", "all"):
            raise ValueError("scope must be 'simulated' or 'all'")
        db = self._active_db()
        with db.connect() as conn:
            if scope == "simulated":
                cur = conn.execute(
                    """
                    DELETE FROM alerts_log
                    WHERE dry_run = 1
                       OR status IN ('DELIVERED_SIMULATED', 'DRY_RUN_SIMULATED')
                       OR provider LIKE 'MockProvider%'
                    """
                )
            else:
                cur = conn.execute("DELETE FROM alerts_log")
            remaining = conn.execute("SELECT COUNT(*) FROM alerts_log").fetchone()[0]
        return {"cleared": int(cur.rowcount or 0), "remaining": int(remaining), "scope": scope}

    def get_stats(self) -> Dict[str, Any]:
        db = self._active_db()
        with db.connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM alerts_log").fetchone()[0]
            simulated = conn.execute(
                """
                SELECT COUNT(*) FROM alerts_log
                WHERE dry_run = 1
                   OR status IN ('DELIVERED_SIMULATED', 'DRY_RUN_SIMULATED')
                   OR provider LIKE 'MockProvider%'
                """
            ).fetchone()[0]
            failed = conn.execute(
                "SELECT COUNT(*) FROM alerts_log WHERE status LIKE 'FAILED%' OR status LIKE '%ERROR%'"
            ).fetchone()[0]
        return {
            "total": int(total),
            "simulated": int(simulated),
            "live": max(0, int(total) - int(simulated) - int(failed)),
            "failed": int(failed),
        }
