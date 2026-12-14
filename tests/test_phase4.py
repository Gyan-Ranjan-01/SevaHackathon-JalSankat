import pytest
from cryptography.fernet import Fernet

from app.db import Database
from app.services.station_service import StationService
from app.services.subscriber_service import SubscriberService


def test_threshold_dual_control(tmp_path):
    db = Database(tmp_path / "control.db")
    service = StationService(db=db)
    args = ("darakeswar_arambagh", 10, 20, 30, 4)
    assert service.set_threshold_override(*args, "a", dual_control=True)["status"] == "awaiting_second_superadmin"
    assert service.get_station(args[0])["thresholds"]["watch"] != 10
    with pytest.raises(ValueError, match="second superadmin"):
        service.set_threshold_override(*args, "A", dual_control=True)
    with pytest.raises(ValueError, match="pending"):
        service.set_threshold_override(*args[:-1], 5, "b", dual_control=True)
    assert service.set_threshold_override(*args, "b", dual_control=True)["thresholds"]["watch"] == 10
    with db.connect() as conn:
        assert [r[0] for r in conn.execute("SELECT action FROM approval_audit_log ORDER BY id")] == ["PROPOSE", "APPLY"]


def test_directory_encryption_opt_out_and_lookup(tmp_path, monkeypatch):
    monkeypatch.setenv("JALSANKET_PHONE_KEY", Fernet.generate_key().decode())
    db = Database(tmp_path / "contacts.db")
    s = SubscriberService(db=db)
    data = ("test", "+919876543210", "station", "village")
    entry = s.add_subscriber(*data)
    with db.connect() as conn:
        assert conn.execute("SELECT phone FROM subscribers").fetchone()[0].startswith("siv1:")
    s.set_opt_out(entry["id"], True)
    s.add_subscriber(*data, allow_update_existing=True)
    assert not s.list_subscribers(False)
    assert s.list_subscribers()[0]["phone"] == data[1]
    with pytest.raises(ValueError, match="Duplicate"):
        s.add_subscriber(*data)


def test_backup_restore_and_retry(tmp_path):
    from app.services.outbox import SCHEMA, claim, enqueue, finish
    original = Database(tmp_path / "original.db")
    with original.connect() as c:
        c.execute(SCHEMA)
        enqueue(c, ["demo", "demo"])
        assert claim(c) == ("demo", 1)
        assert claim(c) is None
        finish(c, "demo", 1, None)
    restored = Database(original.backup_sqlite(tmp_path / "restored.db"))
    with restored.connect() as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        c.execute("UPDATE shadow_outbox SET due=0")
        assert claim(c) == ("demo", 2)
        finish(c, "demo", 2, "simulation receipt")
        assert claim(c) is None
        with pytest.raises(ValueError):
            finish(c, "demo", 2, None)


def test_production_disables_demo(monkeypatch):
    from app.services.auth_service import is_demo_mode
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("JALSANKET_DEMO_MODE", "true")
    assert not is_demo_mode()


def test_launcher_never_overrides_production(monkeypatch):
    from app import demo
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setattr(demo, "load_dotenv", lambda: None)
    with pytest.raises(RuntimeError, match="disabled"):
        demo.main()
