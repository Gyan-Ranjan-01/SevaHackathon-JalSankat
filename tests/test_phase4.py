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


def test_plaintext_phone_migration_and_reveal(tmp_path, monkeypatch):
    from app.phones import reveal
    from app.providers.mock_provider import MockProvider

    monkeypatch.delenv("JALSANKET_PHONE_KEY", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("RENDER", raising=False)
    db_path = tmp_path / "legacy_plain.db"
    db = Database(db_path)
    s = SubscriberService(db=db)
    s.add_subscriber("Officer A", "+919876500001", "darakeswar_arambagh", "Arambagh")
    MockProvider(db=db).send_alert("+919876500002", "Test", "en", "darakeswar_arambagh", "watch", "Arambagh")

    with db.connect() as c:
        assert not c.execute("SELECT phone FROM subscribers").fetchone()[0].startswith("siv1:")
        assert not c.execute("SELECT recipient FROM alerts_log").fetchone()[0].startswith("siv1:")

    monkeypatch.setenv("JALSANKET_PHONE_KEY", Fernet.generate_key().decode())
    counts = db.migrate_plaintext_phones()
    assert counts["subscribers_encrypted"] == 1
    assert counts["alerts_log_encrypted"] == 1
    with db.connect() as c:
        raw_sub = c.execute("SELECT phone FROM subscribers").fetchone()[0]
        raw_log = c.execute("SELECT recipient FROM alerts_log").fetchone()[0]
    assert raw_sub.startswith("siv1:") and reveal(raw_sub, "directory") == "+919876500001"
    assert raw_log.startswith("siv1:") and reveal(raw_log, "log") == "+919876500002"


def test_outbox_dispatch_and_worker(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main_mod
    from app.sender import process_pending
    from app.services.outbox import enqueue
    from app.services.policy_service import PolicyService

    isolated_db = Database(tmp_path / "api_outbox.db")
    monkeypatch.setattr(main_mod, "db", isolated_db)
    monkeypatch.setattr(main_mod, "policy_service", PolicyService(db=isolated_db))
    monkeypatch.setattr(main_mod.mock_provider, "_db", isolated_db)

    main_mod.auth_service.reset_rate_limits()
    monkeypatch.setenv("ADMIN_WHITELIST_EMAILS", "admin@jalsanket.local")
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "superadmin@jalsanket.local")

    texts = dict.fromkeys(("en", "bn", "hi", "bho", "mai"), "Flood watch notice")
    draft = main_mod.policy_service.create_draft(
        station_id="kosi_kursela",
        village="Kursela-OutboxTest",
        river="Kosi",
        level="watch",
        window_str="24-48 hrs",
        rendered_by_lang=texts,
        previews_viewed=list(texts.keys()),
        created_by="admin@jalsanket.local",
        actor_role="admin",
    )
    main_mod.policy_service.approve_draft(draft["draft_id"], "admin@jalsanket.local", "admin")

    admin_tok = main_mod.auth_service.create_session_token("admin@jalsanket.local", role="admin")
    super_tok = main_mod.auth_service.create_session_token("superadmin@jalsanket.local", role="superadmin")
    client = TestClient(main_mod.app)

    r_forbidden = client.post(
        f"/api/alerts/drafts/{draft['draft_id']}/dispatch",
        json={"recipient": "+919876543210", "language": "en", "dry_run": True},
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert r_forbidden.status_code == 403

    r_ok = client.post(
        f"/api/alerts/drafts/{draft['draft_id']}/dispatch",
        json={"recipient": "+919876543210", "language": "en", "dry_run": False, "provider": "mock"},
        headers={"Authorization": f"Bearer {super_tok}"},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["outbox_status"] == "simulated"
    assert body["outbox_key"] == f"draft:{draft['draft_id']}:en"

    out_summary = client.get("/api/outbox", headers={"Authorization": f"Bearer {admin_tok}"})
    assert out_summary.status_code == 200
    assert out_summary.json()["counts"]["simulated"] >= 1

    # Also test decoupled worker pass cleanly on isolated DB
    w_db = Database(tmp_path / "worker.db")
    wps = PolicyService(w_db)
    wd = wps.create_draft("kosi_kursela", "Kursela-W", "Kosi", "watch", "24-48 hrs", texts, list(texts), "a@j.local", "admin")
    wps.approve_draft(wd["draft_id"], "a@j.local", "admin")
    with w_db.connect() as c:
        enqueue(c, [f"draft:{wd['draft_id']}:hi"])
    stats = process_pending(w_db, limit=10)
    assert stats["simulated"] == 1
    assert client.get("/api/status").json()["copernicus_connector"]["licence"].startswith("CC-BY-4.0")
