"""
Decoupled Shadow Outbox Sender Worker (`python -m app.sender --once`).
Separates asynchronous queued simulation delivery from the web API process.
References draft IDs inside SQLite (`draft:<draft_id>:<lang>`); stores no recipient PII in the queue.
"""

import argparse
import json
import logging
from typing import Dict

from app.db import Database, get_default_db
from app.providers.mock_provider import MockProvider
from app.services import outbox

logger = logging.getLogger("jalsanket.sender")


def process_pending(db: Database, limit: int = 50) -> Dict[str, int]:
    """Claim and process due entries in shadow_outbox via MockProvider."""
    provider = MockProvider(db=db)
    stats = {"processed": 0, "simulated": 0, "failed": 0}
    for _ in range(limit):
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            claimed = outbox.claim(conn)
            if not claimed:
                break
            key, attempt = claimed

        stats["processed"] += 1
        receipt = None
        try:
            parts = key.split(":", 2)
            if len(parts) == 3 and parts[0] == "draft":
                _, draft_id, lang = parts
                with db.connect() as conn:
                    row = conn.execute("SELECT * FROM alert_drafts WHERE draft_id = ?", (draft_id,)).fetchone()
                if row and row["status"] in ("APPROVED", "DISPATCHED"):
                    texts = json.loads(row["rendered_by_lang_json"] or "{}")
                    msg_text = texts.get(lang)
                    if msg_text:
                        delivery = provider.send_alert(
                            recipient=f"queue-sim-{draft_id}",
                            message=msg_text,
                            language=lang,
                            station_id=row["station_id"],
                            level=row["level"],
                            village=row["village"],
                            dry_run=False,
                            metadata={"draft_id": draft_id, "outbox_key": key, "dispatched_by": "outbox_worker"},
                        )
                        receipt = delivery.get("message_id")
        except Exception as exc:
            logger.warning("Outbox worker delivery failed for %s: %s", key, exc)

        with db.connect() as conn:
            outbox.finish(conn, key, attempt, receipt)
        if receipt:
            stats["simulated"] += 1
        else:
            stats["failed"] += 1

    return stats


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="JalSanket decoupled shadow outbox sender worker")
    parser.add_argument("--once", action="store_true", help="Process available queue items once and exit")
    parser.add_argument("--limit", type=int, default=50, help="Maximum items to process per pass")
    args = parser.parse_args()
    db = get_default_db()
    stats = process_pending(db, limit=args.limit)
    logger.info("Outbox worker finished pass: %s", stats)


if __name__ == "__main__":
    main()
