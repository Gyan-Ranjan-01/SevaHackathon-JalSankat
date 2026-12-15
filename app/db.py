"""
SQLite Persistence Layer for JalSanket.
Manages versioned schema migrations, persistent storage for subscribers, alert audit logs,
forecast snapshots, template versions, threshold overrides, and auth rate limits.
Never pre-populates fake subscribers. Includes CLI export and backup commands.
"""

import argparse
import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

from app.phones import protect

logger = logging.getLogger("jalsanket.db")

DEFAULT_DB_PATH = os.getenv("JALSANKET_DB_PATH", "data/jalsanket.db")

MIGRATIONS: List[tuple[int, List[str]]] = [
    (
        1,
        [
            """
            CREATE TABLE IF NOT EXISTS subscribers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                phone TEXT NOT NULL UNIQUE,
                station_id TEXT NOT NULL,
                village TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'hi',
                role_title TEXT NOT NULL DEFAULT 'Field Officer / Test Contact',
                opted_out INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS alerts_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id TEXT NOT NULL UNIQUE,
                provider TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                recipient TEXT NOT NULL,
                village TEXT NOT NULL,
                station_id TEXT NOT NULL,
                level TEXT NOT NULL,
                language TEXT NOT NULL,
                message TEXT NOT NULL,
                char_count INTEGER NOT NULL,
                segments INTEGER NOT NULL,
                encoding TEXT NOT NULL,
                status TEXT NOT NULL,
                dry_run INTEGER NOT NULL DEFAULT 0,
                dispatched_by TEXT,
                delivery_status TEXT,
                external_sid TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS forecast_snapshots (
                snapshot_id TEXT PRIMARY KEY,
                station_id TEXT NOT NULL,
                station_name TEXT,
                issue_date TEXT NOT NULL,
                recorded_at_utc TEXT NOT NULL,
                feed_source TEXT,
                alert_level TEXT,
                jalsanket_3d_json TEXT NOT NULL,
                glofas_3d_json TEXT NOT NULL,
                observed_cwc_gauge_m3s REAL
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_snapshots_station_date
            ON forecast_snapshots(station_id, issue_date DESC)
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_alerts_station_ts
            ON alerts_log(station_id, timestamp DESC)
            """,
        ],
    ),
    (
        2,
        [
            """
            CREATE TABLE IF NOT EXISTS template_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                language TEXT NOT NULL,
                status_banner TEXT NOT NULL,
                body_template TEXT NOT NULL,
                voice_template TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'draft',
                edited_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS threshold_overrides (
                station_id TEXT PRIMARY KEY,
                watch REAL NOT NULL,
                warning REAL NOT NULL,
                danger REAL NOT NULL,
                rising_fast_24h REAL NOT NULL,
                note TEXT,
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS rate_limits (
                bucket_key TEXT PRIMARY KEY,
                hits_json TEXT NOT NULL
            )
            """,
        ],
    ),
    (
        3,
        [
            """
            CREATE TABLE IF NOT EXISTS observed_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                station_id TEXT NOT NULL,
                date TEXT NOT NULL,
                discharge_m3s REAL,
                stage_m REAL,
                original_value REAL,
                original_unit TEXT,
                quality_flag TEXT NOT NULL DEFAULT 'good',
                source TEXT NOT NULL,
                imported_at TEXT NOT NULL,
                UNIQUE(station_id, date, source)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_observed_station_date
            ON observed_readings(station_id, date DESC)
            """,
            """
            CREATE TABLE IF NOT EXISTS prospective_scores (
                score_id TEXT PRIMARY KEY,
                snapshot_id TEXT NOT NULL,
                station_id TEXT NOT NULL,
                issue_date TEXT NOT NULL,
                target_date TEXT NOT NULL,
                horizon_days INTEGER NOT NULL,
                baseline_source TEXT NOT NULL,
                predicted_m3s REAL NOT NULL,
                p90_m3s REAL,
                actual_m3s REAL NOT NULL,
                actual_source TEXT NOT NULL,
                predicted_exceed_watch INTEGER NOT NULL,
                predicted_exceed_warn INTEGER NOT NULL,
                actual_exceed_watch INTEGER NOT NULL,
                actual_exceed_warn INTEGER NOT NULL,
                abs_error_m3s REAL NOT NULL,
                scored_at_utc TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_prospective_station
            ON prospective_scores(station_id, baseline_source, issue_date DESC)
            """,
            """
            CREATE TABLE IF NOT EXISTS official_thresholds_curves (
                station_id TEXT PRIMARY KEY,
                active_mode TEXT NOT NULL DEFAULT 'model_relative',
                cwc_warning_m REAL,
                cwc_danger_m REAL,
                rating_curve_json TEXT,
                curve_source TEXT,
                verified_by TEXT,
                verified_at TEXT
            )
            """,
        ],
    ),
    (
        4,
        [
            """
            CREATE TABLE IF NOT EXISTS lgd_villages (
                id TEXT PRIMARY KEY,
                lgd_code TEXT NOT NULL,
                state TEXT NOT NULL,
                district TEXT NOT NULL,
                block TEXT NOT NULL,
                gram_panchayat TEXT NOT NULL,
                village TEXT NOT NULL,
                lat REAL,
                lon REAL,
                station_id TEXT NOT NULL,
                link_type TEXT NOT NULL DEFAULT 'assigned',
                assigned_by TEXT NOT NULL,
                assigned_at TEXT NOT NULL,
                source_status TEXT NOT NULL DEFAULT 'starter_placeholder_awaiting_lgd_export'
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS cap_alerts (
                identifier TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                sent_utc TEXT NOT NULL,
                expires_utc TEXT,
                event TEXT NOT NULL,
                severity TEXT NOT NULL,
                area_desc TEXT NOT NULL,
                link TEXT,
                ingested_utc TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS alert_policies (
                version INTEGER PRIMARY KEY AUTOINCREMENT,
                policy_json TEXT NOT NULL,
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                note TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS alert_drafts (
                draft_id TEXT PRIMARY KEY,
                station_id TEXT NOT NULL,
                village TEXT NOT NULL,
                river TEXT NOT NULL,
                level TEXT NOT NULL,
                window_str TEXT NOT NULL,
                rendered_by_lang_json TEXT NOT NULL,
                previews_viewed_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                approvals_required INTEGER NOT NULL DEFAULT 1,
                approvers_json TEXT NOT NULL DEFAULT '[]',
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                escalated INTEGER NOT NULL DEFAULT 0,
                dedupe_key TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS approval_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp_utc TEXT NOT NULL,
                draft_id TEXT NOT NULL,
                actor_email TEXT NOT NULL,
                actor_role TEXT NOT NULL,
                action TEXT NOT NULL,
                reason TEXT,
                sources_snapshot_json TEXT NOT NULL DEFAULT '{}'
            )
            """,
            """
            CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
            BEFORE UPDATE ON approval_audit_log
            BEGIN
                SELECT RAISE(ABORT, 'approval_audit_log rows are immutable');
            END
            """,
            """
            CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
            BEFORE DELETE ON approval_audit_log
            BEGIN
                SELECT RAISE(ABORT, 'approval_audit_log rows cannot be deleted');
            END
            """,
        ],
    ),
    (5, [
        """CREATE TABLE resident_consent (
            tag TEXT PRIMARY KEY, phone BLOB NOT NULL, village_id TEXT NOT NULL REFERENCES lgd_villages(id),
            language TEXT NOT NULL, source TEXT NOT NULL, consent BLOB NOT NULL, recorded_at TEXT NOT NULL
        )""",
    ]),
    (6, [
        """CREATE TABLE threshold_proposals (
            station TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
            proposer TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (station, kind)
        )""",
    ]),
    (7, [
        """CREATE TABLE pilot_events (
            message_id TEXT NOT NULL, kind TEXT NOT NULL, occurred TEXT NOT NULL, PRIMARY KEY(message_id,kind)
        )""",
        """CREATE TABLE pilot_feedback (
            language TEXT NOT NULL, understood INTEGER NOT NULL, action TEXT NOT NULL,
            tolerates INTEGER NOT NULL, cohort TEXT NOT NULL
        )""",
    ]),
    (8, [
        """CREATE TABLE IF NOT EXISTS shadow_outbox (
            message_key TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0, receipt TEXT
        ) WITHOUT ROWID""",
    ]),
    (9, [
        """CREATE TABLE IF NOT EXISTS revoked_sessions (
            jti TEXT PRIMARY KEY,
            expires_at INTEGER NOT NULL,
            revoked_at_utc TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS consent_suppressions (
            tag TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            suppressed_at_utc TEXT NOT NULL
        )""",
    ]),
]


class Database:
    """Thread-safe SQLite database wrapper with schema migrations and export."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        if os.getenv("JALSANKET_PHONE_KEY"):
            self.migrate_plaintext_phones()

    @contextmanager
    def connect(self) -> Generator[sqlite3.Connection, None, None]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
            applied = {
                row["version"]
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            for version, statements in MIGRATIONS:
                if version in applied:
                    continue
                for stmt in statements:
                    conn.execute(stmt)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, datetime.now(timezone.utc).isoformat()),
                )

    def migrate_legacy_json(
        self,
        subscribers_json: Optional[Path] = None,
        alerts_json: Optional[Path] = None,
        snapshots_json: Optional[Path] = None,
    ) -> Dict[str, int]:
        """One-time non-destructive import from legacy runtime JSON files if DB tables are empty."""
        imported = {"subscribers": 0, "alerts_log": 0, "forecast_snapshots": 0}
        if os.getenv("JALSANKET_ISOLATED_DEMO") == "1":
            return imported
        with self.connect() as conn:
            if subscribers_json and subscribers_json.exists():
                cnt = conn.execute("SELECT COUNT(*) FROM subscribers").fetchone()[0]
                if cnt == 0:
                    try:
                        rows = json.loads(subscribers_json.read_text(encoding="utf-8"))
                        if isinstance(rows, list):
                            for r in rows:
                                conn.execute(
                                    """
                                    INSERT OR IGNORE INTO subscribers
                                    (id, name, phone, station_id, village, language, role_title, opted_out, created_at)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                                    """,
                                    (
                                        r.get("id"),
                                        r.get("name", "Operator Contact"),
                                        protect(r.get("phone", ""), "directory"),
                                        r.get("station_id"),
                                        r.get("village"),
                                        r.get("language", "hi"),
                                        r.get("role_title", "Field Officer / Test Contact"),
                                        1 if r.get("opted_out") else 0,
                                        r.get("created_at", datetime.now(timezone.utc).isoformat()),
                                    ),
                                )
                                imported["subscribers"] += 1
                    except Exception as exc:
                        logger.warning("Legacy subscribers import skipped: %s", exc)

            if alerts_json and alerts_json.exists():
                cnt = conn.execute("SELECT COUNT(*) FROM alerts_log").fetchone()[0]
                if cnt == 0:
                    try:
                        rows = json.loads(alerts_json.read_text(encoding="utf-8"))
                        if isinstance(rows, list):
                            for r in reversed(rows):
                                meta = r.get("metadata") or {}
                                conn.execute(
                                    """
                                    INSERT OR IGNORE INTO alerts_log
                                    (message_id, provider, timestamp, recipient, village, station_id, level,
                                     language, message, char_count, segments, encoding, status, dry_run,
                                     dispatched_by, delivery_status, external_sid, metadata_json)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                    """,
                                    (
                                        r.get("message_id"),
                                        r.get("provider", "MockProvider (Simulated)"),
                                        r.get("timestamp", datetime.now(timezone.utc).isoformat()),
                                        protect(r.get("recipient", ""), "log"),
                                        r.get("village", ""),
                                        r.get("station_id", ""),
                                        r.get("level", ""),
                                        r.get("language", "en"),
                                        r.get("message", ""),
                                        int(r.get("char_count", 0)),
                                        int(r.get("segments", 1)),
                                        r.get("encoding", "UCS-2"),
                                        r.get("status", "DELIVERED_SIMULATED"),
                                        1 if r.get("dry_run") else 0,
                                        meta.get("dispatched_by"),
                                        r.get("delivery_status", r.get("status")),
                                        r.get("sid") or r.get("external_sid"),
                                        json.dumps(meta, ensure_ascii=False),
                                    ),
                                )
                                imported["alerts_log"] += 1
                    except Exception as exc:
                        logger.warning("Legacy alerts import skipped: %s", exc)

            if snapshots_json and snapshots_json.exists():
                cnt = conn.execute("SELECT COUNT(*) FROM forecast_snapshots").fetchone()[0]
                if cnt == 0:
                    try:
                        rows = json.loads(snapshots_json.read_text(encoding="utf-8"))
                        if isinstance(rows, list):
                            for r in rows:
                                conn.execute(
                                    """
                                    INSERT OR IGNORE INTO forecast_snapshots
                                    (snapshot_id, station_id, station_name, issue_date, recorded_at_utc,
                                     feed_source, alert_level, jalsanket_3d_json, glofas_3d_json, observed_cwc_gauge_m3s)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                    """,
                                    (
                                        r.get("snapshot_id"),
                                        r.get("station_id"),
                                        r.get("station_name"),
                                        r.get("issue_date"),
                                        r.get("recorded_at_utc", datetime.now(timezone.utc).isoformat()),
                                        r.get("feed_source"),
                                        r.get("alert_level"),
                                        json.dumps(r.get("jalsanket_3d", []), ensure_ascii=False),
                                        json.dumps(r.get("glofas_3d", []), ensure_ascii=False),
                                        r.get("observed_cwc_gauge_m3s"),
                                    ),
                                )
                                imported["forecast_snapshots"] += 1
                    except Exception as exc:
                        logger.warning("Legacy snapshots import skipped: %s", exc)

        return imported

    def get_schema_version(self) -> int:
        try:
            with self.connect() as conn:
                row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
                return int(row[0]) if row else 0
        except Exception:
            return 0

    def health_check(self) -> bool:
        try:
            with self.connect() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    def migrate_plaintext_phones(self) -> Dict[str, int]:
        """Encrypt any unencrypted legacy phone rows once JALSANKET_PHONE_KEY is configured."""
        from app.phones import has_phone_key

        counts = {"subscribers_encrypted": 0, "alerts_log_encrypted": 0}
        if not has_phone_key():
            return counts
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            sub_rows = conn.execute(
                "SELECT id, phone FROM subscribers WHERE phone != '' AND phone NOT LIKE 'siv1:%'"
            ).fetchall()
            for r in sub_rows:
                enc = protect(r["phone"], "directory")
                conflict = conn.execute(
                    "SELECT id FROM subscribers WHERE phone = ? AND id != ?",
                    (enc, r["id"]),
                ).fetchone()
                if not conflict:
                    conn.execute("UPDATE subscribers SET phone = ? WHERE id = ?", (enc, r["id"]))
                    counts["subscribers_encrypted"] += 1

            log_rows = conn.execute(
                "SELECT id, recipient FROM alerts_log WHERE recipient != '' AND recipient NOT LIKE 'siv1:%'"
            ).fetchall()
            for r in log_rows:
                enc = protect(r["recipient"], "log")
                conn.execute("UPDATE alerts_log SET recipient = ? WHERE id = ?", (enc, r["id"]))
                counts["alerts_log_encrypted"] += 1
        return counts

    def export_all(self, out_path: Path) -> Path:
        """Export all database tables cleanly as JSON for backup/audit."""
        tables = [
            "schema_migrations",
            "subscribers",
            "alerts_log",
            "forecast_snapshots",
            "template_versions",
            "threshold_overrides",
            "observed_readings",
            "prospective_scores",
            "official_thresholds_curves",
            "lgd_villages",
            "cap_alerts",
            "alert_policies",
            "alert_drafts",
            "approval_audit_log",
            "resident_consent",
            "threshold_proposals",
            "pilot_events",
            "pilot_feedback",
            "shadow_outbox",
            "revoked_sessions",
            "consent_suppressions",
        ]
        payload: Dict[str, Any] = {
            "exported_at_utc": datetime.now(timezone.utc).isoformat(),
            "db_path": str(self.db_path),
            "tables": {},
        }
        with self.connect() as conn:
            for tbl in tables:
                rows = [dict(r) for r in conn.execute(f"SELECT * FROM {tbl}").fetchall()]
                if tbl == "resident_consent":
                    for row in rows:
                        for field in ("phone", "consent"):
                            row[field] = row[field].decode("ascii")
                payload["tables"][tbl] = rows
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return out_path

    def backup_sqlite(self, out_path: Path) -> Path:
        """Create a consistent SQLite file backup copy."""
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self.db_path)) as src, sqlite3.connect(str(out_path)) as dst:
            src.backup(dst)
        return out_path


def get_default_db() -> Database:
    return Database(os.getenv("JALSANKET_DB_PATH", DEFAULT_DB_PATH))


def main() -> None:
    parser = argparse.ArgumentParser(description="JalSanket SQLite backup and export utility")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_exp = sub.add_parser("export", help="Export all tables to JSON")
    p_exp.add_argument("--out", default="data/jalsanket_export.json")
    p_bak = sub.add_parser("backup", help="Create binary SQLite backup copy")
    p_bak.add_argument("--out", default="data/jalsanket_backup.db")
    sub.add_parser("encrypt-phones", help="Encrypt any existing plaintext phone rows when JALSANKET_PHONE_KEY is set")
    args = parser.parse_args()
    db = get_default_db()
    if args.cmd == "export":
        res = db.export_all(Path(args.out))
        print(f"Exported SQLite data to {res}")
    elif args.cmd == "backup":
        res = db.backup_sqlite(Path(args.out))
        print(f"Backed up SQLite database to {res}")
    elif args.cmd == "encrypt-phones":
        counts = db.migrate_plaintext_phones()
        print(f"Encrypted legacy plaintext phone rows: {counts}")


if __name__ == "__main__":
    main()
