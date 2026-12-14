"""Shadow-pilot event recording. No recipient identifiers or free-text replies."""
from datetime import datetime, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.db import Database


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: str = Field(pattern=r"^MOCK-[0-9A-F]{8}$")
    kind: Literal["sent", "delivered", "read", "answered", "reply", "outcome", "false_alarm"]
    occurred: AwareDatetime


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["en", "bn", "hi", "bho", "mai"]
    understood: bool
    action: Literal["none", "checked_bulletin", "contacted_staff", "shared", "other"]
    tolerates_false_alarm: bool
    group: Literal["shadow", "comparison"]


class Pilot:
    def __init__(self, db: Database):
        self.db = db

    def event(self, event: Event) -> None:
        at = event.occurred.astimezone(timezone.utc)
        if at > datetime.now(timezone.utc):
            raise ValueError("Future event")
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            message = conn.execute("SELECT timestamp FROM alerts_log WHERE message_id=?", (event.message_id,)).fetchone()
            if not message or at < datetime.fromisoformat(message[0]):
                raise ValueError("Missing simulation or event predates message")
            if event.kind != "sent" and not conn.execute(
                "SELECT 1 FROM pilot_events WHERE message_id=? AND kind='sent' AND occurred<=?",
                (event.message_id, at.isoformat()),
            ).fetchone():
                raise ValueError("Record send first")
            conn.execute("INSERT OR IGNORE INTO pilot_events VALUES (?,?,?)", (event.message_id, event.kind, at.isoformat()))

    def feedback(self, form: Feedback) -> None:
        with self.db.connect() as conn:
            conn.execute("INSERT INTO pilot_feedback VALUES (?,?,?,?,?)",
                         (form.language, form.understood, form.action, form.tolerates_false_alarm, form.group))

    def dashboard(self) -> dict:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM pilot_events").fetchall()
            groups = conn.execute("""
                SELECT cohort, COUNT(*) responses, AVG(understood) comprehension,
                       AVG(action != 'none') acted, AVG(tolerates) false_alarm_tolerance
                FROM pilot_feedback GROUP BY cohort
            """).fetchall()
        events: dict[str, dict[str, datetime]] = {}
        for row in rows:
            events.setdefault(row["message_id"], {})[row["kind"]] = datetime.fromisoformat(row["occurred"])
        sends = [item for item in events.values() if "sent" in item]
        timely = sum("delivered" in x and (x["delivered"] - x["sent"]).total_seconds() <= 600 for x in sends)
        leads = [(x["outcome"] - x["sent"]).total_seconds() / 60 for x in sends if "outcome" in x]
        return {
            "mode": "shadow simulations only", "sent": len(sends),
            "delivery_within_10_minutes": timely / len(sends) if sends else None,
            "mean_lead_minutes": sum(leads) / len(leads) if leads else None,
            "matched_outcomes": len(leads),
            "events": {k: sum(k in x for x in sends) for k in ("read", "answered", "reply", "false_alarm")},
            "feedback": [dict(g) for g in groups],
        }
