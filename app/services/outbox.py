"""Local shadow queue. Keys reference simulations only. No network or recipient data."""
import sqlite3
import time
from typing import Any, Dict, Iterable

SCHEMA = """CREATE TABLE IF NOT EXISTS shadow_outbox (
    message_key TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0, receipt TEXT
) WITHOUT ROWID"""


def enqueue(conn: sqlite3.Connection, keys: Iterable[str]) -> None:
    conn.executemany("INSERT INTO shadow_outbox(message_key) VALUES (?) ON CONFLICT DO NOTHING", ((k,) for k in keys))


def claim(conn: sqlite3.Connection) -> tuple[str, int] | None:
    now = int(time.time())
    conn.execute("UPDATE shadow_outbox SET status='failed' WHERE status='leased' AND attempts>=3 AND due<=?", (now,))
    row = conn.execute(
        """UPDATE shadow_outbox SET attempts=attempts+1, status='leased', due=?
           WHERE message_key=(SELECT message_key FROM shadow_outbox
           WHERE status IN ('pending','leased') AND due<=? AND attempts<3 ORDER BY due LIMIT 1)
           RETURNING message_key, attempts""",
        (now + 120, now),
    ).fetchone()
    return (row[0], row[1]) if row else None


def claim_key(conn: sqlite3.Connection, message_key: str) -> tuple[str, int] | None:
    now = int(time.time())
    row = conn.execute(
        """UPDATE shadow_outbox SET attempts=attempts+1, status='leased', due=?
           WHERE message_key=? AND status IN ('pending','leased') AND due<=? AND attempts<3
           RETURNING message_key, attempts""",
        (now + 120, message_key, now),
    ).fetchone()
    return (row[0], row[1]) if row else None


def finish(conn: sqlite3.Connection, key: str, attempt: int, receipt: str | None) -> None:
    status = "simulated" if receipt else ("failed" if attempt >= 3 else "pending")
    changed = conn.execute(
        """UPDATE shadow_outbox SET status=?, receipt=?, due=?
           WHERE message_key=? AND status='leased' AND attempts=?""",
        (status, receipt, int(time.time()) + 30 * attempt, key, attempt),
    )
    if not changed.rowcount:
        raise ValueError("Lease expired or already completed")


def get_summary(conn: sqlite3.Connection, limit: int = 20) -> Dict[str, Any]:
    rows = conn.execute("SELECT status, COUNT(*) AS cnt FROM shadow_outbox GROUP BY status").fetchall()
    counts = {"pending": 0, "leased": 0, "simulated": 0, "failed": 0}
    for r in rows:
        counts[str(r[0])] = int(r[1])
    recent = [
        {"message_key": r[0], "status": r[1], "attempts": int(r[2]), "due": int(r[3]), "receipt": r[4]}
        for r in conn.execute(
            "SELECT message_key, status, attempts, due, receipt FROM shadow_outbox ORDER BY due DESC LIMIT ?",
            (limit,),
        ).fetchall()
    ]
    return {"counts": counts, "total": sum(counts.values()), "recent": recent}
