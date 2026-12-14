"""Phase 2 tests: LGD Village Registry CSV import, Exposure layers, OASIS CAP 1.2 XML parser, Policy Engine & Immutable Audit Log."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient


def test_lgd_village_registry_starter_and_csv_import(tmp_path):
    from app.db import Database
    from app.services.village_service import VillageRegistryService

    db = Database(tmp_path / "lgd.db")
    vs = VillageRegistryService(db=db)
    starter = vs.list_villages(station_id="darakeswar_arambagh")
    assert len(starter) >= 4
    assert starter[0]["link_type"] == "assigned"
    assert starter[0]["source_status"] == "starter_placeholder_awaiting_lgd_export"

    csv_payload = (
        "lgd_code,state,district,block,gram_panchayat,village,station_id,lat,lon\n"
        "325101,West Bengal,Hooghly,Arambagh,Tirol,Tirol Village,darakeswar_arambagh,22.88,87.78\n"
        "325102,West Bengal,Hooghly,Goghat-I,Kumarsa,Kumarsa Village,darakeswar_arambagh,22.90,87.69\n"
    )
    res = vs.import_lgd_csv(csv_payload, valid_stations={"darakeswar_arambagh"}, assigned_by="officer@jalsanket.local")
    assert res["imported"] == 2
    rows = vs.list_villages(station_id="darakeswar_arambagh")
    assert all(r["source_status"] == "official_lgd_csv" for r in rows)
    assert any(r["lgd_code"] == "325101" and r["assigned_by"] == "officer@jalsanket.local" for r in rows)


def test_cap_xml_normalization_and_xxe_defense(tmp_path):
    from app.db import Database
    from app.services.cap_service import CapService, parse_cap_xml

    cap_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
      <identifier>NDMA-SACHET-TEST-2026-001</identifier>
      <sender>sachet@ndma.gov.in</sender>
      <sent>2026-08-18T06:00:00+05:30</sent>
      <status>Actual</status>
      <msgType>Alert</msgType>
      <scope>Public</scope>
      <info>
        <category>Met</category>
        <event>River Flood Warning</event>
        <severity>Severe</severity>
        <expires>2026-08-19T06:00:00+05:30</expires>
        <web>https://sachet.ndma.gov.in/</web>
        <area><areaDesc>Katihar, Purnia, Bihar</areaDesc></area>
      </info>
    </alert>"""

    db = Database(tmp_path / "cap.db")
    cs = CapService(db=db)
    res = cs.ingest_xml(cap_xml)
    assert res["ingested"] == 1
    alerts = cs.list_alerts()
    assert alerts[0]["identifier"] == "NDMA-SACHET-TEST-2026-001"
    assert alerts[0]["severity"] == "Severe"
    assert "Katihar" in alerts[0]["area_desc"]

    xxe_xml = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><alert></alert>'
    with pytest.raises(ValueError, match="XXE"):
        parse_cap_xml(xxe_xml)


def test_policy_engine_all_rules_and_immutable_audit_log(tmp_path):
    from app.db import Database
    from app.services.policy_service import PolicyService

    db = Database(tmp_path / "policy.db")
    ps = PolicyService(db=db)
    rendered = {lc: f"Test message in {lc}" for lc in ("en", "bn", "hi", "bho", "mai")}

    # Rule 1: Mandatory preview in all required languages
    with pytest.raises(ValueError, match="Mandatory preview missing"):
        ps.create_draft(
            station_id="kosi_kursela", village="Kursela", river="Kosi", level="warning",
            window_str="24-48 hrs", rendered_by_lang=rendered, previews_viewed=["en", "hi"],
            created_by="admin@jalsanket.local", actor_role="admin",
        )

    # Create WARNING draft (requires 2 distinct approvers)
    t0 = datetime(2026, 8, 18, 10, 0, tzinfo=timezone.utc)
    draft = ps.create_draft(
        station_id="kosi_kursela", village="Kursela", river="Kosi", level="warning",
        window_str="24-48 hrs", rendered_by_lang=rendered, previews_viewed=list(rendered.keys()),
        created_by="admin1@jalsanket.local", actor_role="admin", now_override=t0,
    )
    assert draft["approvals_required"] == 2
    assert draft["status"] == "PENDING_APPROVAL"

    # Rule 2: Cooldown / deduplication blocks second draft for same village+level inside window
    with pytest.raises(ValueError, match="Cooldown / deduplication"):
        ps.create_draft(
            station_id="kosi_kursela", village="Kursela", river="Kosi", level="warning",
            window_str="24-48 hrs", rendered_by_lang=rendered, previews_viewed=list(rendered.keys()),
            created_by="admin2@jalsanket.local", actor_role="admin", now_override=t0 + timedelta(minutes=15),
        )

    # Rule 3: Cannot dispatch before APPROVED
    with pytest.raises(ValueError, match="Human-in-the-loop"):
        ps.mark_dispatched(draft["draft_id"], "super@jalsanket.local", "superadmin", "test")

    # Rule 4: Creator cannot self-approve, and same approver cannot approve twice
    with pytest.raises(ValueError, match="Dual-control violation"):
        ps.approve_draft(draft["draft_id"], "admin1@jalsanket.local", "admin", now_override=t0 + timedelta(minutes=4))
    ps.approve_draft(draft["draft_id"], "admin2@jalsanket.local", "admin", now_override=t0 + timedelta(minutes=5))
    with pytest.raises(ValueError, match="Distinct operator required"):
        ps.approve_draft(draft["draft_id"], "admin2@jalsanket.local", "admin", now_override=t0 + timedelta(minutes=6))

    # Escalation check after escalation_minutes (default 60)
    maint = ps.run_maintenance(now_override=t0 + timedelta(minutes=75))
    assert maint["escalated"] == 1
    assert ps.get_draft(draft["draft_id"])["escalated"] is True

    # Second distinct approver flips status to APPROVED
    approved = ps.approve_draft(draft["draft_id"], "super@jalsanket.local", "superadmin", now_override=t0 + timedelta(minutes=80))
    assert approved["status"] == "APPROVED"

    dispatched = ps.mark_dispatched(draft["draft_id"], "super@jalsanket.local", "superadmin", "Dispatched test", now_override=t0 + timedelta(minutes=81))
    assert dispatched["status"] == "DISPATCHED"

    # Rule 5: Auto-expire stale unapproved drafts
    d2 = ps.create_draft(
        station_id="gandak_hajipur", village="Hajipur", river="Gandak", level="watch",
        window_str="24-48 hrs", rendered_by_lang=rendered, previews_viewed=list(rendered.keys()),
        created_by="admin1@jalsanket.local", actor_role="admin", now_override=t0,
    )
    maint2 = ps.run_maintenance(now_override=t0 + timedelta(hours=20))
    assert maint2["expired"] == 1
    assert ps.get_draft(d2["draft_id"])["status"] == "EXPIRED"

    # Rule 6: Audit log rows are immutable at SQLite trigger level
    logs = ps.list_audit_log()
    assert len(logs) >= 4
    with db.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("UPDATE approval_audit_log SET action = 'TAMPERED' WHERE id = ?", (logs[0]["id"],))
        with pytest.raises(sqlite3.IntegrityError, match="cannot be deleted"):
            conn.execute("DELETE FROM approval_audit_log WHERE id = ?", (logs[0]["id"],))


def test_exposure_and_lgd_endpoints():
    from app.main import app

    client = TestClient(app)
    r_v = client.get("/api/villages")
    assert r_v.status_code == 200
    assert r_v.json()["count"] >= 10
    assert "assigned" in r_v.json()["link_disclosure"]

    r_exp = client.get("/api/exposure/layers")
    assert r_exp.status_code == 200
    assert "does not predict future inundation" in r_exp.json()["disclaimer"].lower()


def test_atomic_dispatch_expiry_cap_and_preview(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from app.db import Database
    from app.services.policy_service import PolicyService
    ps = PolicyService(Database(tmp_path / "approval.db"))
    t = datetime.now(timezone.utc)
    texts = dict.fromkeys(("en", "bn", "hi", "bho", "mai"), "fixture")
    for bad in ({"approvers_required": {"watch": 0}}, {"require_all_lang_previews": False}, {"dispatch_roles": ["visitor"]}):
        with pytest.raises(ValueError):
            ps.update_policy(bad, "lead")

    def approved(village):
        row = ps.create_draft("st", village, "river", "watch", "1 day", texts, list(texts),
                              "operator", "admin", {"ref": "fixture"}, now_override=t)
        ps.approve_draft(row["draft_id"], "lead", "admin", now_override=t)
        return row["draft_id"]

    first, second = approved("A"), approved("B")

    def send(key):
        try:
            return ps.mark_dispatched(key, "lead", "superadmin", "simulation", now_override=t)["status"]
        except ValueError:
            return "blocked"

    with pytest.raises(ValueError, match="expired"):
        ps.mark_dispatched(first, "lead", "superadmin", "late", now_override=t + timedelta(hours=12))
    with pytest.raises(ValueError, match="Role"):
        ps.mark_dispatched(first, "operator", "admin", "blocked", now_override=t)
    assert ps.mark_dispatched(first, "lead", "superadmin", "test", t, True)["status"] == "APPROVED"
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send, [first, first])) == ["DISPATCHED", "blocked"]
    with pytest.raises(ValueError, match="cooldown"):
        ps.create_draft("st", "A", "river", "danger", "1 day", texts, list(texts), "lead", "admin", now_override=t)
    ps.update_policy({"daily_cap": 1}, "lead")
    assert send(second) == "blocked"
    assert "fixture" in ps.export_audit_csv()


def test_bad_lgd_rows_preserve_registry(tmp_path):
    from app.db import Database
    from app.services.village_service import VillageRegistryService
    vs = VillageRegistryService(Database(tmp_path / "locations.db"))
    before = vs.list_villages()
    vs.import_lgd_csv("lgd_code,state,district,block,gram_panchayat,village,station_id\ninvalid,s,d,b,g,v,x", {"x"}, "test")
    assert before == vs.list_villages()
