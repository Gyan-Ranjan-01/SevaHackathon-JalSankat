"""Phase 0 verification tests: Demo offline safety, CLAIMS sync, Sources side-by-side, UI hygiene, Print assets."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


def test_public_ui_has_no_to_verify_strings():
    for path in Path("web").rglob("*"):
        if path.is_file() and path.suffix in {".html", ".js", ".css"}:
            txt = path.read_text(encoding="utf-8", errors="ignore")
            assert "[TO VERIFY]" not in txt, f"Found [TO VERIFY] in public UI file {path}"


def test_demo_mode_offline_no_external_calls_and_fixed_otp(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("JALSANKET_DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_STATIC_OTP", "123456")
    monkeypatch.setenv("SUPERADMIN_WHITELIST_EMAILS", "superadmin@jalsanket.local")
    monkeypatch.delenv("SMTP_HOST", raising=False)

    from app.main import app, auth_service

    auth_service.reset_rate_limits()
    client = TestClient(app)

    # /demo route renders clean UI HTML
    r_demo = client.get("/demo")
    assert r_demo.status_code == 200
    assert "JalSanket" in r_demo.text

    # /api/config exposes demo_otp_hint ONLY in demo mode
    cfg = client.get("/api/config").json()
    assert cfg["demo_mode"] is True
    assert cfg["demo_otp_hint"] == "123456"

    # Zero outbound requests.get calls allowed in demo mode
    with patch("requests.get", side_effect=AssertionError("External HTTP call must never happen in demo mode")):
        live = client.get("/api/station/darakeswar_arambagh/live")
        assert live.status_code == 200
        payload = live.json()
        assert "sources_comparison" in payload
        sc = payload["sources_comparison"]
        assert "historical reanalysis" in sc["glofas"]["label"]
        assert all(item["p25_m3s"] is None and item["p75_m3s"] is None for item in payload["glofas_7d_forecast"])
        assert "jalsanket" in sc and "glofas" in sc and "official_bulletin" in sc

    # Fixed demo OTP returned on screen without SMTP
    otp_res = client.post("/api/auth/request-otp", json={"email": "superadmin@jalsanket.local"})
    assert otp_res.status_code == 200
    assert otp_res.json().get("demo_otp") == "123456"

    ver_res = client.post("/api/auth/verify-otp", json={"email": "superadmin@jalsanket.local", "otp": "123456"})
    assert ver_res.status_code == 200
    assert ver_res.json().get("role") == "superadmin"


def test_demo_otp_disabled_in_production(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("JALSANKET_DEMO_MODE", "true")
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    from app.services.auth_service import is_demo_mode

    assert is_demo_mode() is False


def test_sources_disagreement_detected():
    from app.main import forecast_service, station_service

    st = station_service.get_station("kosi_kursela")
    assert st is not None
    cmp_res = forecast_service.compute_sources_comparison(
        station=st,
        glofas_forecast=[{"median_m3s": 25000.0}],
        jalsanket_forecast=[{"discharge_median_m3s": 60000.0, "p10_m3s": 50000.0, "p90_m3s": 65000.0}],
        thresholds=st["thresholds"],
    )
    assert cmp_res["sources_disagree"] is True
    assert "disagree" in cmp_res["comparison_note"].lower()
    assert cmp_res["jalsanket"]["level"] == "WARNING"
    assert cmp_res["glofas"]["level"] == "NORMAL"


def test_claims_endpoint_matches_docs_claims_md():
    from app.main import app

    client = TestClient(app)
    res = client.get("/api/claims")
    assert res.status_code == 200
    data = res.json()
    assert len(data["rows"]) == 12
    claims_md = Path("docs/CLAIMS.md").read_text(encoding="utf-8")
    assert "last-mile flood communication layer" in claims_md.lower()
    for row in data["rows"]:
        prefix = f"| **{row['station_name']}** | `{row['horizon']}` |"
        matches = [line for line in claims_md.splitlines() if line.startswith(prefix)]
        assert len(matches) == 1
        cols = [x.strip(" `") for x in matches[0].strip("|").split("|")]
        assert cols[2:4] == [f"{row['nse_ml']:.4f}", f"{row['nse_persistence']:.4f}"]
        assert cols[5] == f"{row['p10_p90_coverage'] * 100:.1f}%"
        assert cols[6] == f"{row['warning_hits']} / {row['warning_misses']} / {row['warning_false_alarms']}"
    for rec in data["warning_episodes"]:
        total = rec["p50_episodes_total"]
        line = next(x for x in claims_md.splitlines() if x.startswith(f"| **{rec['station_name']}** | ") and "/yr FA" in x)
        assert f"{rec['p50_episodes_hit']}/{total} (" in line.split("|")[2]
        assert f"{rec['p90_episodes_hit']}/{total} ({rec['p90_false_alarms_per_season']:.2f}/yr FA)" in line.split("|")[3]


def test_print_assets_exist_and_single_page():
    import json
    import re
    from scripts.build_print_assets import build_html

    a4 = Path("docs/print/jalsanket_handout_a4.pdf")
    a0 = Path("docs/print/jalsanket_poster_a0.pdf")
    assert a4.exists() and a4.stat().st_size > 10_000
    assert a0.exists() and a0.stat().st_size > 10_000

    for path, expected_w, expected_h in ((a4, 595.0, 842.0), (a0, 2384.0, 3370.0)):
        boxes = re.findall(rb"/MediaBox\s*\[\s*([0-9.\s]+)\]", path.read_bytes())
        assert len(boxes) == 1, f"{path} expected single page, found {len(boxes)}"
        _, _, w, h = [float(x) for x in boxes[0].split()]
        assert abs(w - expected_w) <= 5.0 and abs(h - expected_h) <= 5.0, f"{path} dimensions {(w, h)}"

    metrics = json.loads(Path("models/model_metrics.json").read_text(encoding="utf-8"))
    for is_poster in (False, True):
        _, words = build_html(metrics, is_poster=is_poster)
        assert words < 300, f"Print word count {words} exceeds 300 words"
