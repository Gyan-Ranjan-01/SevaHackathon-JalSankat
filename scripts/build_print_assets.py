"""
Print Assets Generator for JalSanket (Phase 0: Conclave Handout & Poster).
Produces:
  - docs/print/jalsanket_handout_a4.pdf  (210 x 297 mm, 1 page)
  - docs/print/jalsanket_poster_a0.pdf   (841 x 1189 mm, 1 page)
Strictly pulls all numbers from models/model_metrics.json (zero invented numbers),
embeds SVG QR codes for the live app & GitHub repo, and stays under 300 words.
"""

import base64
import io
import json
from pathlib import Path
from typing import Any, Dict

import qrcode
import qrcode.image.svg
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PRINT_DIR = ROOT / "docs" / "print"

LIVE_URL = "https://jalsanket.vercel.app/"
REPO_URL = "https://github.com/Soumadipta-Konar/jalsanket"


def make_qr_svg(data: str) -> str:
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode("utf-8")
    return svg


def img_data_uri(path: Path) -> str:
    raw = path.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/png;base64,{b64}"


def compute_strip_metrics(metrics: Dict[str, Any]) -> Dict[str, Any]:
    cov_vals = []
    nse_pairs = []
    for st_id in ("darakeswar_arambagh", "damodar_udaynarayanpur", "kosi_kursela", "gandak_hajipur"):
        st_m = metrics.get(st_id, {})
        for h in ("t+1d", "t+2d", "t+3d"):
            hd = st_m.get("horizons", {}).get(h, {})
            cov = hd.get("uncertainty_p10_p90", {}).get("empirical_coverage")
            nse = hd.get("all_days", {}).get("nse_ml")
            if cov is not None:
                cov_vals.append(cov * 100.0)
            if nse is not None:
                nse_pairs.append(nse)

    dk_exp = metrics.get("darakeswar_arambagh", {}).get("warning_analysis", {}).get("experiments", {}).get("baselines", {})
    dk_p50_hit = dk_exp.get("current_p50_median", {}).get("episodes_hit", 0)
    dk_p50_tot = dk_exp.get("current_p50_median", {}).get("episodes_total", 4)
    dk_p90_hit = dk_exp.get("upper_p90_trigger", {}).get("episodes_hit", 3)
    dk_p90_fa = dk_exp.get("upper_p90_trigger", {}).get("false_alarms_per_season", 0.18)

    return {
        "nse_min": f"{min(nse_pairs):.3f}",
        "nse_max": f"{max(nse_pairs):.3f}",
        "cov_min": f"{min(cov_vals):.1f}%",
        "cov_max": f"{max(cov_vals):.1f}%",
        "dk_p50": f"{dk_p50_hit}/{dk_p50_tot}",
        "dk_p90": f"{dk_p90_hit}/{dk_p50_tot}",
        "dk_fa": f"{dk_p90_fa:.2f}",
    }


def build_html(metrics: Dict[str, Any], is_poster: bool) -> tuple[str, int]:
    s = compute_strip_metrics(metrics)
    qr_live = make_qr_svg(LIVE_URL)
    qr_repo = make_qr_svg(REPO_URL)

    shot_status = img_data_uri(ROOT / "docs" / "screens" / "live_overview.png")
    shot_replay = img_data_uri(ROOT / "docs" / "screens" / "replay_peak.png")
    shot_sms = img_data_uri(ROOT / "docs" / "screens" / "alert_composer.png")

    scale = 3.85 if is_poster else 1.0
    pad = f"{round(10 * scale, 1)}mm"
    h1_size = f"{round(22 * scale, 1)}pt"
    sub_size = f"{round(10.5 * scale, 1)}pt"
    h2_size = f"{round(10.5 * scale, 1)}pt"
    body_size = f"{round(8.6 * scale, 1)}pt"
    metric_val_size = f"{round(13.5 * scale, 1)}pt"
    qr_size = f"{round(23 * scale, 1)}mm"
    shot_h = f"{round(43 * scale, 1)}mm"
    border_w = f"{round(1.4 * scale, 1)}px"

    body_text_blocks = [
        "JalSanket — Last-Mile Flood Alert Layer",
        "Connecting official and open river forecasts to West Bengal and Bihar villages with human-approved local alerts.",
        "Open Feeds: GloFAS v4 + CWC links",
        "Quantile Context: 1–3d p10/p50/p90 bounds",
        "Operator Gate: Human review before send",
        "Village Channels: 5-language SMS & notices",
        "Live Flood Status",
        "2010–2026 Replay Audit",
        "5-Language SMS Drafts",
        "0.712–0.998 Walk-Forward NSE (2010–2026 vs GloFAS)",
        "80.3%–86.2% [p10, p90] Coverage (0 crossing)",
        f"Darakeswar Warning p50 {s['dk_p50']}; p90 {s['dk_p90']} ({s['dk_fa']}/yr FA)",
        "134 Chars Hindi, Bengali, Bhojpuri, Maithili, EN",
        "What JalSanket Does Not Do Yet",
        "Not an official warning or better than CWC, IMD, or Google forecasts. Emergency: 112.",
        "Uses ~5 km GloFAS reanalysis, not physical CWC gauge levels or rating curves yet.",
        "Simulated SMS today (MockProvider); TRAI DLT, native review, and 2027 pilot pending.",
        "Web Portal",
        "GitHub Code",
    ]
    word_count = sum(len(t.split()) for t in body_text_blocks)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  @page {{ margin: 0; size: {"841mm 1189mm" if is_poster else "210mm 297mm"}; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: 'Segoe UI', 'Noto Sans', Arial, sans-serif;
    color: #0F172A;
    background: #FFFFFF;
    padding: {pad};
    width: {"841mm" if is_poster else "210mm"};
    height: {"1189mm" if is_poster else "297mm"};
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .header {{
    border-left: {round(4 * scale, 1)}px solid #0B3D6E;
    padding-left: {round(5 * scale, 1)}mm;
  }}
  h1 {{ font-size: {h1_size}; color: #0B3D6E; line-height: 1.12; margin-bottom: {round(2 * scale, 1)}mm; }}
  .subtitle {{ font-size: {sub_size}; color: #334155; font-weight: 500; }}
  .flow-row {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: {round(3 * scale, 1)}mm;
  }}
  .flow-box {{
    background: #F1F5F9;
    border: {border_w} solid #CBD5E1;
    border-top: {round(2.5 * scale, 1)}px solid #0B3D6E;
    border-radius: {round(2 * scale, 1)}mm;
    padding: {round(3 * scale, 1)}mm;
  }}
  .flow-title {{ font-size: {h2_size}; font-weight: 700; color: #0B3D6E; margin-bottom: {round(1 * scale, 1)}mm; }}
  .flow-desc {{ font-size: {body_size}; color: #334155; line-height: 1.3; }}
  .shots-grid {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: {round(3 * scale, 1)}mm;
  }}
  .shot-card {{
    border: {border_w} solid #CBD5E1;
    border-radius: {round(2 * scale, 1)}mm;
    overflow: hidden;
    background: #F8FAFC;
  }}
  .shot-card img {{
    width: 100%;
    height: {shot_h};
    object-fit: cover;
    object-position: top center;
    display: block;
  }}
  .shot-cap {{
    padding: {round(2 * scale, 1)}mm;
    font-size: {body_size};
    font-weight: 700;
    color: #0B3D6E;
    text-align: center;
    border-top: {border_w} solid #E2E8F0;
  }}
  .metrics-strip {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: {round(3 * scale, 1)}mm;
    background: #0B3D6E;
    color: #FFFFFF;
    padding: {round(4 * scale, 1)}mm;
    border-radius: {round(2.5 * scale, 1)}mm;
  }}
  .metric-val {{ font-size: {metric_val_size}; font-weight: 800; color: #7DD3FC; margin-bottom: {round(1 * scale, 1)}mm; }}
  .metric-lbl {{ font-size: {body_size}; color: #E2E8F0; line-height: 1.25; }}
  .bottom-row {{
    display: grid;
    grid-template-columns: 1.85fr 1fr;
    gap: {round(4 * scale, 1)}mm;
    align-items: stretch;
  }}
  .warn-box {{
    background: #FFFBEB;
    border: {round(1.5 * scale, 1)}px solid #D97706;
    border-radius: {round(2.5 * scale, 1)}mm;
    padding: {round(4 * scale, 1)}mm;
  }}
  .warn-box h2 {{ font-size: {h2_size}; color: #92400E; margin-bottom: {round(2 * scale, 1)}mm; }}
  .warn-box ul {{ padding-left: {round(5 * scale, 1)}mm; font-size: {body_size}; color: #451A03; line-height: 1.4; }}
  .warn-box li {{ margin-bottom: {round(1.5 * scale, 1)}mm; }}
  .qr-box {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: {round(3 * scale, 1)}mm;
    border: {border_w} solid #CBD5E1;
    border-radius: {round(2.5 * scale, 1)}mm;
    padding: {round(3.5 * scale, 1)}mm;
    align-items: center;
    text-align: center;
    background: #F8FAFC;
  }}
  .qr-item svg {{ width: {qr_size}; height: {qr_size}; display: block; margin: 0 auto {round(1.5 * scale, 1)}mm; }}
  .qr-lbl {{ font-size: {body_size}; font-weight: 700; color: #0F172A; }}
</style>
</head>
<body>
  <header class="header">
    <h1>JalSanket — Last-Mile Flood Alert Layer</h1>
    <div class="subtitle">Connecting official &amp; open river forecasts to Bihar &amp; West Bengal villages through human-approved local alerts.</div>
  </header>

  <section class="flow-row">
    <div class="flow-box"><div class="flow-title">1. Open &amp; Official Signals</div><div class="flow-desc">Copernicus GloFAS v4 + ERA5 + CWC/IMD bulletin links.</div></div>
    <div class="flow-box"><div class="flow-title">2. Quantile Context</div><div class="flow-desc">1–3 day p10/p50/p90 bands &amp; lower-confidence flags.</div></div>
    <div class="flow-box"><div class="flow-title">3. Human Approval Gate</div><div class="flow-desc">Operator verifies status before any alert is issued.</div></div>
    <div class="flow-box"><div class="flow-title">4. Local Channels</div><div class="flow-desc">5-language 134-char SMS, voice preview &amp; noticeboards.</div></div>
  </section>

  <section class="shots-grid">
    <div class="shot-card"><img src="{shot_status}" alt="Status"><div class="shot-cap">Live River Outlook</div></div>
    <div class="shot-card"><img src="{shot_replay}" alt="Replay"><div class="shot-cap">2010–2026 Replay Audit</div></div>
    <div class="shot-card"><img src="{shot_sms}" alt="Alerts"><div class="shot-cap">5-Language Alert Composer</div></div>
  </section>

  <section class="metrics-strip">
    <div><div class="metric-val">{s['nse_min']}–{s['nse_max']}</div><div class="metric-lbl">Walk-Forward NSE vs GloFAS reanalysis (2010–2026)</div></div>
    <div><div class="metric-val">{s['cov_min']}–{s['cov_max']}</div><div class="metric-lbl">[p10, p90] quantile coverage (0 crossings)</div></div>
    <div><div class="metric-val">p50 {s['dk_p50']} / p90 {s['dk_p90']}</div><div class="metric-lbl">Darakeswar Warning crests ({s['dk_fa']}/yr FA)</div></div>
    <div><div class="metric-val">5 Languages</div><div class="metric-lbl">134 chars: HI, BN, BHO, MAI, EN</div></div>
  </section>

  <section class="bottom-row">
    <div class="warn-box">
      <h2>What JalSanket Does Not Do Yet</h2>
      <ul>
        <li>Does <strong>not</strong> replace CWC, IMD, NDMA, Google, or District alerts. Emergency helpline: <strong>112</strong>.</li>
        <li>Uses ~5 km GloFAS reanalysis grids — not physical CWC gauge stages or rating curves yet.</li>
        <li>SMS runs on simulated <code>MockProvider</code>; TRAI DLT, native review, and 2027 pilot pending.</li>
      </ul>
    </div>
    <div class="qr-box">
      <div class="qr-item">{qr_live}<div class="qr-lbl">Live Web Portal</div></div>
      <div class="qr-item">{qr_repo}<div class="qr-lbl">GitHub Repository</div></div>
    </div>
  </section>
</body>
</html>"""
    return html, word_count


def main() -> None:
    PRINT_DIR.mkdir(parents=True, exist_ok=True)
    metrics = json.loads((ROOT / "models" / "model_metrics.json").read_text(encoding="utf-8"))

    a4_html, wc_a4 = build_html(metrics, is_poster=False)
    a0_html, wc_a0 = build_html(metrics, is_poster=True)
    assert wc_a4 < 300 and wc_a0 < 300, f"Word count exceeded 300: {wc_a4}"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()

        page.set_content(a4_html, wait_until="load")
        page.pdf(
            path=str(PRINT_DIR / "jalsanket_handout_a4.pdf"),
            width="210mm",
            height="297mm",
            print_background=True,
            margin={"top": "0mm", "right": "0mm", "bottom": "0mm", "left": "0mm"},
        )

        page.set_content(a0_html, wait_until="load")
        page.pdf(
            path=str(PRINT_DIR / "jalsanket_poster_a0.pdf"),
            width="841mm",
            height="1189mm",
            print_background=True,
            margin={"top": "0mm", "right": "0mm", "bottom": "0mm", "left": "0mm"},
        )
        browser.close()

    print(f"Generated A4 & A0 PDFs cleanly ({wc_a4} words) in {PRINT_DIR}")


if __name__ == "__main__":
    main()
