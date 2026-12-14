<p align="center">
  <img src="docs/hero-banner.svg" width="100%" alt="JalSanket Animated Hero Banner">
</p>

<p align="center">
  <a href="https://jalsanket.vercel.app/"><img src="https://img.shields.io/badge/Live%20App-jalsanket.vercel.app-000000?style=for-the-badge&logo=vercel&logoColor=white" alt="Live App on Vercel"></a>
  <a href="https://jalsanket.onrender.com/healthz"><img src="https://img.shields.io/badge/API%20Status-Live%20on%20Render-46E3B7?style=for-the-badge&logo=render&logoColor=000000" alt="FastAPI Backend on Render"></a>
  <img src="https://img.shields.io/badge/Seva%20First%20Challenge-Disaster%20Management%20%26%20Safety-0B3D6E?style=for-the-badge" alt="Seva First Innovation Challenge">
  <img src="https://img.shields.io/badge/Lead%20Time-1--3%20Days%20Ahead-0284C7?style=for-the-badge" alt="1-3 days lead time">
  <img src="https://img.shields.io/badge/Data%20Leakage-0%20(Pytest%20Verified)-166534?style=for-the-badge" alt="Zero data leakage">
  <img src="https://img.shields.io/badge/Tests-Pytest%20%2B%20Playwright%20Verified-15803D?style=for-the-badge" alt="Automated Tests Verified">
  <img src="https://github.com/Soumadipta-Konar/jalsanket/actions/workflows/ci.yml/badge.svg?branch=v2" alt="CI Status">
  <img src="https://img.shields.io/badge/Languages-BN%20%7C%20HI%20%7C%20BHO%20%7C%20MAI%20%7C%20EN-6D28D9?style=for-the-badge" alt="5 alert languages">
  <img src="https://img.shields.io/badge/License-MIT-CA8A04?style=for-the-badge" alt="MIT License">
</p>

<h1 align="center">JalSanket (জলসংকেত / जलसंकेत)</h1>
<p align="center">
  <b>Last-Mile Flood Communication Layer for Bihar &amp; West Bengal Villages</b>
</p>
<p align="center">
  JalSanket is <b>not</b> a replacement for or improvement over official forecasts. CWC, state water departments, IMD, and Google already publish flood forecasts; JalSanket combines official and open signals, links checkpoints to villages, and helps authorized human operators prepare and send local-language, action-first messages.
</p>
<p align="center">
  <b>Live Deployment:</b> <a href="https://jalsanket.vercel.app/">https://jalsanket.vercel.app/</a> (Frontend on Vercel) &bull; <a href="https://jalsanket.onrender.com/healthz">https://jalsanket.onrender.com</a> (FastAPI Backend on Render) &bull; <a href="docs/CLAIMS.md">Headline Claims (`docs/CLAIMS.md`)</a>
</p>

## Demo Video (20s Walkthrough)

<video src="jalsanket.mp4" width="100%" controls playsinline></video>

> **[Watch / Download JalSanket Demo Video (`jalsanket.mp4`)](https://github.com/Soumadipta-Konar/jalsanket/blob/main/jalsanket.mp4)** — 20-second walkthrough covering the 4 river basins, historical flood replay mode, and 2-segment multilingual village SMS.

<p align="center">
  <img src="https://readme-typing-svg.demolab.com/?font=JetBrains+Mono&size=15&pause=1300&color=38BDF8&center=true&vCenter=true&width=880&lines=1-3+Day+River+Discharge+Forecasts+(t%2B1d%2C+t%2B2d%2C+t%2B3d)+for+Kosi%2C+Gandak%2C+Darakeswar+%26+Damodar;31+Causal+Features+(%E2%89%A4+t)+%2B+Walk-Forward+(2010-2026)+%2B+LOYO+CV;Monotonic+Non-Crossing+%5Bp10%2C+p90%5D+Uncertainty+Ribbons+%26+Persistence+%2B+Ridge+Baselines;4-Tab+PWA+UI+(EN%2FHI%2FBN)+%2B+UCS-2+Safe+Village+SMS+(%E2%89%A4134+chars)+in+5+Languages" alt="JalSanket Typing Highlights">
</p>

---

> [!IMPORTANT]
> **Last-Mile Layer & Honest Disclosure (See [docs/CLAIMS.md](docs/CLAIMS.md)):**
> - **Not a Forecast Competitor:** JalSanket does **not** replace or outperform **CWC**, **state water departments**, **IMD**, **NDMA SACHET**, **C-Flood**, **Google Flood Hub**, or District Administration authorities. Every public alert send requires an authorized human operator. Always follow official advisories and emergency helpline **112**.
> - **Modelled Data, Not Physical Gauges:** Hydrological values come from **Copernicus GloFAS v4 via Open-Meteo** (~0.05° / ~5 km grid; non-null records start `1997-01-01`). Walk-Forward (`2010–2026`) backtests evaluate against **GloFAS reanalysis**, never physical CWC gauge levels.
> - **Known Warning-Level Weakness & Pre-Pilot Limits:** Median predictions (`p50`) missed `4/4` historical Warning crests on Darakeswar (`p90` caught `3/4` at `0.18` FA/season). SMS uses **`MockProvider`** by default (`Twilio` and India DLT `MSG91` adapters stay disabled until TRAI DLT approval); alert templates remain marked `DRAFT - needs native-speaker review`, with no active field pilot yet.

---

## Table of Contents

- [1. Problem & Community Value](#-1-problem--community-value)
- [2. Animated System Architecture](#-2-animated-system-architecture)
- [3. System, ML & User Flowcharts (Mermaid)](#-3-system-ml--user-flowcharts)
- [4. Monitored River Checkpoints & Production Gumbel Thresholds](#-4-monitored-river-checkpoints--production-gumbel-thresholds)
- [5. Walk-Forward Evaluation Matrix (2010–2026)](#-5-walk-forward-evaluation-matrix-20102026)
- [6. Everyday User Portal & Multilingual Alerts](#-6-everyday-user-portal--multilingual-alerts)
- [7. Known Limitations & 2027 Pilot Roadmap](#-7-known-limitations--2027-pilot-roadmap)
- [8. Local Setup &amp; Reproducibility](#-8-local-setup--reproducibility)
- [9. API Reference & Verification Suite](#-9-api-reference--verification-suite)

---

## 1. Problem & Community Value

Rural communities along the **Kosi and Gandak in Bihar** and the **Darakeswar and Damodar in West Bengal** often suffer preventable losses of livestock, stored grain, and household documents when flood warnings arrive too late or only in technical English/official bulletins.

| Challenge on the Ground | How JalSanket Addresses It |
| :--- | :--- |
| **Short Reaction Window** | Forecasts river discharge **1 to 3 days ahead** (`t+1d`, `t+2d`, `t+3d`) so families have time to move cattle, grain, elderly members, and documents. |
| **False Certainty from Single Numbers** | Outputs monotonic **`[p10, p90]` uncertainty bounds** (`p10 <= point <= p90`) alongside Watch / Warning / Danger levels. |
| **Language & Feature-Phone Barriers** | Drafts plain, community-advisory alerts in **Bengali, Hindi, Bhojpuri, Maithili, and English** strictly under **$\le 134$ characters (2 UCS-2 SMS segments)** plus browser voice preview. |
| **Dry-Season Testing & Offline Resilience** | Provides a lightweight **4-tab PWA portal** (`Flood Status`, `Village Alerts`, `Learn & Guides`, `Accuracy & Info`) with offline/cached fallback snapshots, **3-day plain-language outlook cards**, and **2010–2026 Replay Hindcast Mode**. |

---

## 2. Animated System Architecture

<p align="center">
  <img src="docs/architecture-flow.svg" width="100%" alt="JalSanket End-to-End Animated Architecture">
</p>

---

## 3. System, ML & User Flowcharts

### 3A. End-to-End Technical Architecture

```mermaid
flowchart LR
    subgraph Feeds["1. Public Hydro & Weather Feeds (No Paid Keys)"]
        A1["Open-Meteo Flood API<br/>GloFAS v4 (~5 km Grid)"]
        A2["Open-Meteo Weather / ERA5<br/>Daily Precipitation"]
    end

    subgraph ML["2. Offline Training & Calibration (ml/)"]
        B1["ml/snap.py<br/>5x5 River Channel Snap"]
        B2["ml/fetch.py<br/>1997-2026 Daily CSVs"]
        B3["ml/thresholds.py<br/>Gumbel Thresholds (1997-2026)"]
        B4["ml/features.py<br/>31 Causal Features (<= t)"]
        B5["ml/train.py<br/>HGBR Point + q10/q50/q90 + Ridge"]
        B6["ml/evaluate.py<br/>Walk-Forward (2010-2026) & LOYO"]
        B1 --> B2 --> B3
        B2 --> B4 --> B5 --> B6
    end

    subgraph API["3. FastAPI Operational Backend (app/)"]
        C1["OpenMeteoClient<br/>30m Cache + Archive Fallback"]
        C2["ForecastService<br/>Live / Replay + Rain Caveat"]
        C3["SnapshotService<br/>Prospective Comparison Log"]
        C4["AuthService<br/>Email Whitelist + 6-Digit OTP"]
        C5["AlertService<br/>5-Lang Templates + UCS-2 Counter"]
        C1 --> C2
        C2 --> C3
    end

    subgraph UI["4. Accessible Portal & Delivery"]
        D1["3-Tab Web Portal (web/)<br/>EN / HI / BN + Leaflet + Chart.js"]
        D2["MockProvider (Default)<br/>Twilio / MSG91 Stubs"]
    end

    A1 --> B1
    A2 --> B2
    A1 --> C1
    A2 --> C1
    B5 --> C2
    B3 --> C2
    C2 --> D1
    C4 --> C5
    C5 --> D1
    C5 --> D2
```

### 3B. Forecast, Risk Classification & Caveat Decision Pipeline

```mermaid
flowchart TD
    S["Request: GET /api/station/{id}/live"] --> F{"Open-Meteo Reachable<br/>or Valid 30m Cache?"}
    F -- "Yes" --> L["is_live_data = true<br/>Build 21 Causal Features (<= today)"]
    F -- "429 / Timeout + Live Cache" --> SC["source = stale_cache<br/>Show Cache Age Banner"]
    F -- "Offline on Startup" --> SA["source = seeded_archive<br/>Warn: 2025 Archive (Not Live)"]

    L --> INF["Predict t+1d, t+2d, t+3d<br/>Enforce p10 <= point <= p90"]
    SC --> INF
    SA --> INF

    INF --> COMP["Take Max Projected Flow Over 72h<br/>(JalSanket Point vs GloFAS Median)"]
    COMP --> TIER{"Compare vs Pre-Test<br/>Gumbel Thresholds"}
    TIER -- "< 2-yr" --> N["NORMAL (Safe)"]
    TIER -- ">= 2-yr" --> W["WATCH (24h/48h/72h Window)"]
    TIER -- ">= 5-yr" --> WA["WARNING (Move Vulnerable & Cattle)"]
    TIER -- ">= 20-yr" --> D["DANGER (Coordinate High Shelter + 112)"]

    INF --> RAIN{"Max 24h Rain >= 50mm<br/>or 72h >= 100mm?"}
    RAIN -- "Yes & NORMAL" --> RC["Auto-Open Flash-Flood Caveat Banner"]
    RAIN -- "No" --> RC2["Keep Caveat Collapsed in Dropdown"]

    L --> SNAP["Record Deduplicated Daily Snapshot<br/>data/forecast_snapshots.json"]
```

### 3C. Everyday User & Operator Journey

```mermaid
sequenceDiagram
    actor Resident as Citizen / Reviewer
    actor Operator as Authorized Operator
    participant UI as 3-Tab Web Portal
    participant API as FastAPI Backend

    Resident->>UI: Select Language (EN / HI / BN) & Pick River Card
    UI->>API: GET /api/station/{id}/live
    API-->>UI: Status, 3-Day Outlook, Rain Caveat & Map Update
    Resident->>UI: Optionally open Map / Past Flood Replay / Alert Message
    UI->>API: POST /api/alerts/preview (EN / BN / HI / BHO / MAI)
    API-->>UI: Localized Draft SMS (<=134 chars) + Voice Metadata
    Operator->>UI: Open Operator Tools & Request OTP
    UI->>API: POST /api/auth/request-otp & verify-otp
    API-->>UI: Signed HTTP-only Session Cookie
    Operator->>UI: Send Simulated Alert (or Two-Step Confirm Live SMS)
    UI->>API: POST /api/alerts/send
    API-->>UI: Logged in data/alerts_log.json
```

---

## 4. Monitored River Checkpoints & Production Gumbel Thresholds

Stations were snapped to active **GloFAS v4** river channel cells via `ml/snap.py` (with `darakeswar_arambagh` anchored upstream of the Mundeswari–Damodar confluence so Darakeswar and Lower Damodar maintain distinct hydrographs). Gumbel return-period thresholds below are fit on real non-null GloFAS v4 records (**`1997-01-01` to `2026-12-04`**, 30 years):

| Station ID | River | District, State | Snapped Coords | Watch (2-Yr) | Warning (5-Yr) | Danger (20-Yr) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `darakeswar_arambagh` | Darakeswar | Hooghly, West Bengal | `22.925°N, 87.725°E` | `497.0 m³/s` | `772.0 m³/s` | `1,128.7 m³/s` |
| `damodar_udaynarayanpur` | Damodar | Howrah, West Bengal | `22.725°N, 87.875°E` | `1,372.1 m³/s` | `2,174.9 m³/s` | `3,216.2 m³/s` |
| `kosi_kursela` | Kosi | Katihar, Bihar | `25.475°N, 87.275°E` | `49,303.8 m³/s` | `58,516.0 m³/s` | `71,095.7 m³/s` |
| `gandak_hajipur` | Gandak | Vaishali, Bihar | `25.625°N, 85.125°E` | `39,163.2 m³/s` | `47,231.1 m³/s` | `57,696.7 m³/s` |

---

## 5. Walk-Forward Evaluation Matrix (`2010–2026`)

Evaluated across **17 Walk-Forward test years (`2010–2026`)** against **GloFAS v4 reanalysis** (`all_history` window, `direct` formulation, per-fold causal Gumbel thresholds). Full per-year breakdowns, LOYO (`1998–2026`), Warning diagnostics/trade-offs (`p90` vs `p50` vs weighted vs classifier), and the `2021–2025` Legacy Split appendix live in [docs/model_card.md](docs/model_card.md):

| Station | Horizon | NSE (ML / Persist / Ridge) | Jun–Oct NSE (ML / Persist) | RMSE (m³/s) | p10–p90 Cov. (All / Monsoon) | Mean Width (m³/s) | Watch CSI | Warning CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `t+1d` | **0.9307** / 0.8892 / -155.8365 | **0.9068** / 0.8516 | 21.9 | 84.4% / 83.8% | 41.9 | 0.66 | 0.00 |
| **Darakeswar at Arambagh** | `t+2d` | **0.8052** / 0.7019 / -111.9960 | **0.7384** / 0.5990 | 36.7 | 81.3% / 82.7% | 43.6 | 0.17 | 0.00 |
| **Darakeswar at Arambagh** | `t+3d` | **0.7121** / 0.5657 / -62.3738 | **0.6112** / 0.4142 | 44.6 | 80.3% / 82.1% | 44.3 | 0.00 | 0.00 |
| **Damodar near Udaynarayanpur** | `t+1d` | **0.9850** / 0.9775 / -154.3189 | **0.9804** / 0.9710 | 40.5 | 84.5% / 85.0% | 173.9 | 0.81 | 0.33 |
| **Damodar near Udaynarayanpur** | `t+2d` | **0.9619** / 0.9312 / -374.3391 | **0.9502** / 0.9104 | 64.7 | 82.8% / 84.9% | 179.3 | 0.69 | 0.17 |
| **Damodar near Udaynarayanpur** | `t+3d` | **0.9247** / 0.8798 / -370.8460 | **0.9006** / 0.8425 | 90.9 | 81.3% / 82.2% | 183.7 | 0.55 | 0.00 |
| **Kosi near Kursela** | `t+1d` | **0.9983** / 0.9970 / 0.9167 | **0.9962** / 0.9933 | 629.9 | 84.5% / 84.0% | 8547.6 | 0.92 | 0.57 |
| **Kosi near Kursela** | `t+2d` | **0.9946** / 0.9890 / 0.8944 | **0.9880** / 0.9757 | 1115.3 | 82.4% / 81.7% | 7659.3 | 0.79 | 0.26 |
| **Kosi near Kursela** | `t+3d` | **0.9884** / 0.9779 / 0.8799 | **0.9740** / 0.9508 | 1638.9 | 80.6% / 80.0% | 7115.6 | 0.64 | 0.15 |
| **Gandak at Hajipur** | `t+1d` | **0.9974** / 0.9968 / 0.9203 | **0.9946** / 0.9935 | 631.5 | 86.2% / 85.3% | 6941.0 | 0.93 | 0.56 |
| **Gandak at Hajipur** | `t+2d` | **0.9939** / 0.9882 / 0.9136 | **0.9875** / 0.9761 | 962.3 | 83.6% / 82.9% | 6335.8 | 0.84 | 0.38 |
| **Gandak at Hajipur** | `t+3d` | **0.9881** / 0.9762 / 0.9068 | **0.9756** / 0.9516 | 1343.2 | 80.8% / 78.9% | 5872.8 | 0.73 | 0.18 |

- **Honest Walk-Forward Check:** With `31` causal features (including snapped upstream channel flow and ERA5 soil moisture), `t+1d..t+3d` ML beats Persistence across **12/12** station-horizon pairs in aggregate `2010–2026` Walk-Forward NSE and achieves `80.3%–86.2%` `[p10, p90]` coverage with `0` quantile crossing violations. However, `Warning`-level CSI drops sharply at `t+2d`–`t+3d` on flashy/dam-regulated Bengal rivers (`0.00` on `Darakeswar` and `t+3d` `Damodar`). See full year-by-year breakdowns, LOYO (`1998–2026`), and the Legacy Split (`2021–2025`) appendix in [docs/model_card.md](docs/model_card.md).
- **Peak Flood Hindcast Plots:**

````carousel
![Kosi near Kursela Peak Backtest](docs/screens/peak_hydrographs_kosi_kursela.png)
<!-- slide -->
![Gandak at Hajipur Peak Backtest](docs/screens/peak_hydrographs_gandak_hajipur.png)
<!-- slide -->
![Darakeswar at Arambagh Peak Backtest](docs/screens/peak_hydrographs_darakeswar_arambagh.png)
<!-- slide -->
![Damodar near Udaynarayanpur Peak Backtest](docs/screens/peak_hydrographs_damodar_udaynarayanpur.png)
````

---

## 6. Everyday User Portal & Multilingual Alerts

- **Simple 4-Tab Mobile PWA UX (`web/`):**
  1. **Flood Status:** Clickable river/area cards + saved **My Village / Area** picker + **Share Status** & printable **Panchayat Notice**, with **3-day outlook cards** and lazy-loaded **River Map**, **2010–2026 Replay Mode**, and **Technical Details**.
  2. **Village Alerts (SMS & Voice):** 5-language SMS builder (**Bengali, Hindi, Bhojpuri, Maithili, English**, `<= 134` UCS-2 chars), voice preview, two-role OTP sign-in (`admin` compose vs `superadmin` dispatch/directory/template editor/CSV import-export), dry-run guard, and audit log.
  3. **Learn & Guides (`web/js/learn_data.js`):** Searchable plain-language cards in `EN`/`HI`/`BN` with direct links to public CWC, IMD, NDMA/SACHET, and Open-Meteo documentation plus helpline `112`.
  4. **Accuracy & Info:** Plain-English scope, Walk-Forward metrics matrix, daily forecast snapshot log, and 2027 pilot roadmap.
- **Full Dynamic Localization (`EN` / `HI` / `BN`):** Switching the top-bar language translates UI labels, river/village names, status explanations, tips, 3-day cards, chart legends, and map popups.

---

## 7. Known Limitations & 2027 Pilot Roadmap

1. **Grid Resolution (~5 km) & Flash Floods:** GloFAS v4 cannot resolve sudden embankment breaches, localized convective flash floods, or unannounced dam gate releases (such as DVC releases on the Damodar).
2. **No Physical CWC Gauges Integrated Yet:** Thresholds are model-relative Gumbel return levels; independent validation against physical CWC gauges is part of the proposed pilot.
3. **No Historical Operational GloFAS Archive:** Open-Meteo historical data provides GloFAS reanalysis rather than archived past operational forecasts; `SnapshotService` logs live issuances prospectively (`/api/forecasts/snapshots`) for fair future comparisons.
4. **Simulated SMS & Draft Templates:** Live commercial Indian SMS requires **TRAI DLT** registration (`MSG91` / gateway). All 15 templates carry `DRAFT - needs native-speaker review`.
5. **Proposed 2027 Monsoon Pilot (3–4 Villages):** Field-verify local shelters, cut-off roads, native-speaker phrasing, SMS comprehension, fallback channels (panchayat/loudspeakers), and cost per village with community partners.

---

## 8. Local Setup &amp; Reproducibility

### v3 operating limits

Use the [phase report](docs/V3_CHANGES.md), [operator notes](docs/OPERATIONS_V3.md) and [pilot protocol](docs/PILOT_METRICS.md).
The web app blocks public delivery even when provider credentials exist. Live CAP feeds are disabled.
The local demo binds to loopback, skips legacy contact imports and discards exercise records on exit.
It refuses production settings. Offline mode shows station coordinates and a local discharge graph.

### Run Offline District Demo (`make demo`)
```bash
# Starts /demo completely offline from cached snapshot + replay CSVs (no external HTTP or SMTP needed)
make demo
# Or on Windows without make:
python -m app.demo
```

### Run Locally (Development Server)
```powershell
git clone https://github.com/Soumadipta-Konar/jalsanket.git
cd jalsanket
python -m pip install -r requirements.txt
Copy-Item .env.example .env

# Start FastAPI + Web Portal on http://localhost:8000
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### Reproduce ML Pipeline & Tests
```powershell
python -m ml.fetch        # Fetch 1997-latest GloFAS + ERA5 + upstream cell CSVs
python -m ml.thresholds   # Calibrate 1997-2026 Gumbel thresholds
python -m ml.evaluate     # Rule 4 Walk-Forward (2010-2026), LOYO & production retrain
python -m ml.generate_reports # Regenerate docs/model_card.md, docs/prototype_summary.md, README tables
python -m app.refresh_snapshots # Update SQLite snapshots + web/data/fallback_snapshot.json
python -m pytest -v
```

### Run via Docker
```powershell
docker build -t jalsanket:latest .
docker run -d -p 8000:8000 --env-file .env --name jalsanket-app jalsanket:latest
```

### Production Deployment (Vercel + Render)
- **Live Web Portal (Vercel Edge CDN):** [`https://jalsanket.vercel.app/`](https://jalsanket.vercel.app/) — serves `web/` statically and proxies `/api/*` and `/healthz` same-origin via [`vercel.json`](vercel.json).
- **Live ML Backend (Render Web Service):** [`https://jalsanket.onrender.com`](https://jalsanket.onrender.com/healthz) — runs FastAPI + `scikit-learn` quantile models via [`render.yaml`](render.yaml). *(Free-tier instances sleep after inactivity, so the first request after idle may take ~30–50s to warm up.)*

---

## 9. API Reference & Verification Suite

| Method | Endpoint | Auth | Description |
| :--- | :--- | :---: | :--- |
| `GET` | `/healthz` | Public | Liveness & loaded model status |
| `GET` | `/api/stations` | Public | Monitored river checkpoints, coordinates & pre-test thresholds |
| `GET` | `/api/station/{id}/live` | Public | Live/cached GloFAS + Weather feed, 3d ML forecast & rain caveat |
| `GET` | `/api/station/{id}/replay?asof=YYYY-MM-DD` | Public | Strict `<= asof` historical hindcast (`2010–2026`) & top peaks |
| `GET` | `/api/config` & `/api/status` | Public | Replay bounds, freshness status, DB schema version & daily SMS counts |
| `GET` | `/api/forecasts/snapshots` | Public | Deduplicated prospective daily snapshot log (JalSanket vs GloFAS) |
| `GET` | `/api/metrics` & `/api/metrics/summary` | Public | Walk-Forward & LOYO metrics + Legacy `2021–2025` summary |
| `GET` | `/api/providers/status` | Public | Readiness status for Mock, Twilio & MSG91 channels |
| `POST` | `/api/alerts/preview` | Public | Render 5-language alert & count GSM-7 / UCS-2 segments |
| `POST` | `/api/auth/request-otp` / `verify-otp` / `logout` | Public | Email-whitelist 6-digit OTP operator authentication (`admin` / `superadmin`) |
| `POST` | `/api/alerts/send` & `/api/alerts/broadcast` | Superadmin | Dispatch/dry-run alert (`mock` default; `DAILY_SMS_CAP` & freshness guarded) |
| `GET` / `POST` / `DELETE` | `/api/subscribers` (`/import`, `/export`, `/opt-out`) | Superadmin | Persistent SQLite field directory & CSV sync |
| `PUT` | `/api/templates` & `/api/stations/{id}/thresholds` | Superadmin | Manage multilingual template review status & station overrides |
| `GET` | `/api/alerts/log` & `/api/alerts/verification` | Public* | Dispatch audit ledger (phone numbers masked for public viewers) |

**Automated Verification (`tests/` + GitHub Actions CI):**
- [tests/test_leakage.py](tests/test_leakage.py): Random-$t$ feature truncation, future-perturbation invariance, and Walk-Forward / LOYO `±14d` boundary checks.
- [tests/test_thresholds.py](tests/test_thresholds.py): Monotonicity, authentic non-synthetic `1997–2026` calibration, and distinct WB station checks (`corr < 0.90`).
- [tests/test_templates.py](tests/test_templates.py): 5-language rendering across all configured villages, `DRAFT` tags, localized windows, and `<= 2` UCS-2 segment compliance.
- [tests/test_models.py](tests/test_models.py): Production bundle `scikit-learn 1.7.2` unpickle check (zero `InconsistentVersionWarning`) & smoke inference.
- [tests/test_security.py](tests/test_security.py): Production fail-closed `AUTH_SECRET_KEY`, OTP rate limiting (`429`), CSRF double-submit enforcement (`403`), and security headers.
- [tests/test_api.py](tests/test_api.py) & [tests/test_auth_and_sms.py](tests/test_auth_and_sms.py): Endpoint contracts, two-role RBAC (`admin` vs `superadmin`), dry-run/cap guards, CSV import/export, webhooks, and mocked Twilio dispatch.
- [tests/test_e2e_mobile.py](tests/test_e2e_mobile.py): Playwright `390x844` headless Chromium user journeys (status, Hindi/Draft banner, Learn search, 2024 replay, OTP send, offline fallback).

---

<p align="center">
  <b>Data Attribution:</b> <a href="https://open-meteo.com">Open-Meteo.com</a> (Copernicus Emergency Management Service <b>GloFAS v4</b> &amp; <b>ERA5 / ECMWF</b>) • <b>National Emergency Helpline:</b> 112 • <b>License:</b> <a href="LICENSE">MIT</a>
</p>
