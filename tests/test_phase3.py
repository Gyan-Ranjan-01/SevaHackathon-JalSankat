from dataclasses import replace

import pytest
from cryptography.fernet import Fernet

from app.db import Database
from app.services.alert_service import AlertService
from app.services.channels import Envelope, SandboxChannel, attempt
from app.services.consent import ConsentRegistry
from app.services.village_service import VillageRegistryService


def test_review_is_independent_and_exact(tmp_path):
    service = AlertService(db=Database(tmp_path / "reviews.db"))
    args = ("watch", "en", "Test for {village} at {river} in {window}. {emergency}")
    service.update_template(*args, "draft", "writer")
    with pytest.raises(ValueError):
        service.review(*args, "writer")
    with pytest.raises(ValueError):
        service.review("watch", "en", "different text", "reviewer")
    assert service.review(*args, "reviewer")["review_status"] == "native_reviewed"
    assert service.render("watch", "en", "A", "B", "24h")["review_status"] == "native_reviewed"


def test_sandbox_failure_order():
    sent = []

    def transport(provider, body):
        sent.append(provider)
        return "rejected" if provider != "ivr" else "accepted"

    channels = [SandboxChannel(p, transport) for p in ("whatsapp", "msg91", "twilio", "ivr")]
    item = Envelope("id", "sandbox", "hi", "text", "native_reviewed", ("a", "b"), True, "dlt", "wa")
    for invalid in [replace(item, consent=False), replace(item, approvals=("a", "A")), replace(item, review_status="draft")]:
        with pytest.raises(ValueError):
            attempt(invalid, channels)
    assert attempt(item, channels) == "accepted"
    assert sent == ["whatsapp", "msg91", "twilio", "ivr"]

    def ambiguous(*args):
        raise TimeoutError

    assert attempt(item, [SandboxChannel("msg91", ambiguous), *channels]) == "unknown"
    assert len(sent) == 4


def test_join_stop_and_encryption(tmp_path, monkeypatch):
    db = Database(tmp_path / "registry.db")
    monkeypatch.setenv("JALSANKET_PHONE_KEY", Fernet.generate_key().decode())
    registry = ConsentRegistry(db)
    header = "phone,command,language,lgd_code,station_id,consent\n"
    row = "+919876543210,JOIN,hi,123,station,Test consent"
    with pytest.raises(ValueError):
        registry.register("missed_call", header + row)
    VillageRegistryService(db).import_lgd_csv(
        "lgd_code,state,district,block,gram_panchayat,village,station_id\n123,s,d,b,g,v,station", {"station"}, "staff"
    )
    assert registry.register("panchayat", header + row) == 1
    with db.connect() as c:
        saved = c.execute("SELECT * FROM resident_consent").fetchone()
        assert b"9876543210" not in saved["phone"]
        assert registry.cipher.decrypt(saved["consent"]) == b"Test consent"
    registry.register("whatsapp", header + "+919876543210,STOP")
    with db.connect() as c:
        assert not c.execute("SELECT * FROM resident_consent").fetchall()
    assert registry.is_suppressed("+919876543210") is True

    # Durable STOP suppression persists across delete, re-add, and opt-out toggles in directory
    from app.services.subscriber_service import SubscriberService
    subs = SubscriberService(db=db)
    added = subs.add_subscriber("Resident", "+919876543210", "station", "v", "hi")
    assert added["opted_out"] is True and added["suppressed"] is True
    assert not subs.list_subscribers(include_opted_out=False)
    toggled = subs.set_opt_out(added["id"], False)
    assert toggled["opted_out"] is True and toggled["suppressed"] is True
    subs.delete_subscriber(added["id"])
    readded = subs.add_subscriber("Resident Again", "9876543210", "station", "v", "hi")
    assert readded["opted_out"] is True and readded["suppressed"] is True
