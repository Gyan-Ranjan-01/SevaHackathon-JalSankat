from datetime import datetime, timedelta

import pytest

from app.db import Database
from app.providers.mock_provider import MockProvider
from app.services.pilot import Event, Feedback, Pilot


def test_shadow_metrics_and_unlinked_feedback(tmp_path):
    db = Database(tmp_path / "pilot.db")
    pilot = Pilot(db)
    assert pilot.dashboard()["delivery_within_10_minutes"] is None
    m = MockProvider(db=db).send_alert("test", "message", "en", "st", "watch", "v", metadata={"draft_id": "fixture"})
    at = datetime.fromisoformat(m["timestamp"])
    receipt = Event(message_id=m["message_id"], kind="delivered", occurred=at)
    pilot.event(receipt)
    pilot.event(receipt)
    with pytest.raises(ValueError):
        pilot.event(Event(message_id=m["message_id"], kind="read", occurred=at - timedelta(seconds=1)))
    form = dict(group="comparison", language="en", action="none", understood=True, tolerates_false_alarm=False)
    with pytest.raises(ValueError):
        Feedback(**form, phone="not accepted")
    pilot.feedback(Feedback(**form))
    report = pilot.dashboard()
    assert report["sent"] == report["delivery_within_10_minutes"] == 1
    assert report["feedback"][0]["acted"] == 0
    assert report["feedback"][0]["comprehension"] == 1
