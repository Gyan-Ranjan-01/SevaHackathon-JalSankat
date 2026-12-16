"""End-to-end Playwright mobile (390x844) verification for JalSanket v2."""

import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager

import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import expect, sync_playwright


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextmanager
def run_local_server(tmp_path, demo=False):
    port = _find_free_port()
    env = os.environ.copy()
    env["JALSANKET_DB_PATH"] = str(tmp_path / "e2e.db")
    env["SUPERADMIN_WHITELIST_EMAILS"] = "super@jalsanket.local"
    env["ADMIN_WHITELIST_EMAILS"] = "admin@jalsanket.local"
    env["JALSANKET_DEMO_MODE"] = "true"
    env["DEMO_STATIC_OTP"] = "123456"
    env["TWILIO_ENABLED"] = "false"
    env["MSG91_ENABLED"] = "false"

    env["DEMO_PORT"] = str(port)
    env["TEMP"] = env["TMP"] = str(tmp_path)
    cmd = ["app.demo"] if demo else ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)]
    proc = subprocess.Popen(
        [sys.executable, "-m", *cmd],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # Wait briefly for health endpoint
        import requests

        url = f"http://127.0.0.1:{port}/healthz"
        for _ in range(100):
            try:
                if requests.get(url, timeout=1.0).status_code == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Local E2E server did not become healthy in time")
        yield f"http://127.0.0.1:{port}"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


@pytest.mark.parametrize("width", [390, 360])
def test_mobile_user_journeys_and_offline_fallback(tmp_path, width):
    with run_local_server(tmp_path, demo=width == 360) as base_url:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": width, "height": 844})
            page = context.new_page()
            if width == 360:
                session = context.new_cdp_session(page)
                session.send("Network.enable")
                session.send("Network.emulateNetworkConditions", {
                    "offline": False, "latency": 200, "downloadThroughput": 180000, "uploadThroughput": 80000,
                })
            external = []
            page.on("request", lambda req: external.append(req.url) if not req.url.startswith(base_url + "/") else None)
            console_errors = []
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

            page.goto(base_url + "/demo", wait_until="domcontentloaded")
            page.wait_for_selector(".station-pick-card", timeout=10000)

            # 0. Zero serious/critical axe WCAG accessibility violations on 390px mobile
            axe_res = Axe().run(page)
            serious_or_critical = [
                v for v in axe_res.response.get("violations", [])
                if v.get("impact") in ("serious", "critical")
            ]
            assert not serious_or_critical, f"Axe WCAG violations: {serious_or_critical}"

            # 1. Verify status view, Darakeswar lower-confidence note & no horizontal overflow on 390px phone
            expect(page.locator("#low-confidence-advisory")).to_be_visible(timeout=12000)
            expect(page.locator("#sources-side-by-side-panel h2")).to_have_text("River forecasts and official bulletins", timeout=8000)
            expect(page.locator("#live-feed-notice-text")).to_contain_text("Replay demo, data from", timeout=8000)
            expect(page.locator("#outlook-3day-grid")).to_contain_text("Replay day 1", timeout=8000)
            expect(page.locator("#mini-basin-strip svg")).to_be_visible(timeout=8000)
            expect(page.locator(".station-pick-card .mini-bar-strip").first).to_be_visible(timeout=8000)
            expect(page.locator("#recent-accuracy-panel")).to_be_visible(timeout=8000)
            expect(page.locator("#recent-accuracy-grid")).to_contain_text("m³/s", timeout=8000)
            expect(page.locator("#sources-side-grid")).to_contain_text("GloFAS historical reanalysis", timeout=8000)
            expect(page.locator("#btn-load-latest-snapshot")).to_be_visible(timeout=8000)
            page.click("#btn-load-latest-snapshot")
            expect(page.locator("#recent-accuracy-grid")).to_contain_text("2026-12-17", timeout=8000)
            expect(page.locator('#sources-side-grid a[href="https://wbiwd.gov.in/"]')).to_be_visible(timeout=8000)
            overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
            assert overflow is False, "Mobile viewport has horizontal overflow"

            # 1b. Quick Flood Replay preset & alert readout without opening accordions
            page.click('[data-preset-station="kosi_kursela"]')
            expect(page.locator("#quick-replay-alert")).to_be_visible(timeout=12000)
            page.click("#btn-exit-quick-replay")
            expect(page.locator("#btn-exit-quick-replay")).to_be_hidden(timeout=8000)
            page.click('[data-station-card="darakeswar_arambagh"]')
            expect(page.locator("#low-confidence-advisory")).to_be_visible(timeout=12000)

            # 2. Language switch to Hindi shows draft notice banner
            page.select_option("#ui-lang-select", "hi")
            expect(page.locator("#draft-ui-notice")).to_be_visible(timeout=8000)
            page.select_option("#ui-lang-select", "en")

            # 3. Learn tab loads & filters sourced cards
            page.click('[data-tab="learn-screen"]')
            expect(page.locator("#learn-cards-container article").first).to_be_visible(timeout=8000)
            assert page.locator("#learn-cards-container article").count() >= 5
            page.fill("#learn-search-input", "Kosi")
            assert page.locator("#learn-cards-container article").count() >= 1

            # 4. Replay mode loads historical peak on 2024-09-16 without future leakage
            page.click('[data-tab="status-screen"]')
            page.click("#map-graph-details summary")
            page.click("#btn-mode-replay")
            page.fill("#replay-date-picker", "2024-09-16")
            page.click("#btn-run-replay")
            expect(page.locator("#chart-main-title")).to_contain_text("2024-09-16", timeout=10000)

            expect(page.locator("#hydrograph-canvas")).to_have_attribute("role", "img")
            page.click("#map-details summary")
            expect(page.locator("#leaflet-map .map-river-label")).to_have_count(4, timeout=12000)
            expect(page.locator("#leaflet-map .leaflet-geography-pane path").first).to_be_attached(timeout=12000)
            expect(page.locator("#map-streets")).to_be_hidden()
            page.click("#btn-map-zoom-selected")
            expect(page.locator("#leaflet-map .leaflet-popup")).to_be_visible(timeout=8000)
            page.click("#btn-map-fit-all")

            # 5. Superadmin OTP sign-in, preview & simulated dispatch
            page.click("#btn-auth-modal")
            page.fill("#auth-email-input", "superadmin@jalsanket.local" if width == 360 else "super@jalsanket.local")
            page.click("#btn-request-otp")
            page.wait_for_selector("#auth-otp-input", state="visible", timeout=12000)
            page.fill("#auth-otp-input", "123456")
            page.click("#btn-verify-otp")
            expect(page.locator("#auth-user-status")).to_contain_text("superadmin", timeout=12000)

            page.click('[data-tab="composer-screen"]')
            expect(page.locator("#composer-rendered-body")).not_to_be_empty(timeout=8000)
            expect(page.locator("#composer-rendered-body")).not_to_contain_text("Loading alert message", timeout=8000)
            expect(page.locator("#noticeboard-card-text")).not_to_contain_text("Loading composed message", timeout=8000)
            page.click("#delivery-channel-details summary")
            page.click("#btn-send-simulated")
            page.wait_for_selector("#send-status-msg", state="visible", timeout=8000)
            assert "MOCK-" in page.locator("#send-status-msg").inner_text()
            page.click("#review-panel summary")
            expect(page.locator("#drill-outbox-summary")).to_contain_text("Outbox queue:", timeout=12000)
            page.fill("#drill-source", "Historical archive exercise")
            page.click("#drill-preview")
            expect(page.locator("#drill-texts p")).to_have_count(5, timeout=15000)
            page.click("#drill-save")
            expect(page.locator("#drill-drafts")).to_contain_text("PENDING_APPROVAL", timeout=12000)
            page.click("#pilot-panel summary")
            expect(page.locator("#pilot-results")).to_contain_text("Simulations only", timeout=12000)

            # Check zero unexpected console errors during all online journeys
            assert not external
            assert not console_errors, f"Unexpected online console errors: {console_errors}"

            # 6. Offline/network-failure fallback triggers network banner gracefully
            context.route("**/api/station/*/live", lambda route: route.abort())
            page.click('[data-tab="status-screen"]')
            page.click("#btn-mode-live")
            page.wait_for_selector("#network-fallback-banner", state="visible", timeout=8000)

            browser.close()
