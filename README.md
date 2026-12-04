<p align="center">
  <img src="docs/hero-banner.svg" width="100%" alt="JalSanket Animated Hero Banner">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Seva%20First%20Challenge-Disaster%20Management%20%26%20Safety-0B3D6E?style=for-the-badge" alt="Seva First Innovation Challenge">
  <img src="https://img.shields.io/badge/Lead%20Time-1--3%20Days%20Ahead-0284C7?style=for-the-badge" alt="1-3 days lead time">
  <img src="https://img.shields.io/badge/Data%20Leakage-0%20(Pytest%20Verified)-166534?style=for-the-badge" alt="Zero data leakage">
  <img src="https://img.shields.io/badge/Tests-24%20Passed-15803D?style=for-the-badge" alt="24 tests passed">
  <img src="https://img.shields.io/badge/Languages-BN%20%7C%20HI%20%7C%20BHO%20%7C%20MAI%20%7C%20EN-6D28D9?style=for-the-badge" alt="5 alert languages">
  <img src="https://img.shields.io/badge/License-MIT-CA8A04?style=for-the-badge" alt="MIT License">
</p>

<h1 align="center">JalSanket (জলসংকেত / जलसंकेत)</h1>
<p align="center">
  <b>Community-First Flood Early Warning &amp; Multilingual Village Alert Prototype for Bihar &amp; West Bengal</b>
</p>

<p align="center">
  <img src="https://readme-typing-svg.demolab.com/?font=JetBrains+Mono&size=15&pause=1300&color=38BDF8&center=true&vCenter=true&width=880&lines=1-3+Day+River+Discharge+Forecasts+(t%2B1d%2C+t%2B2d%2C+t%2B3d)+for+Kosi%2C+Gandak%2C+Darakeswar+%26+Damodar;Strictly+Causal+ML+Features+(%E2%89%A4+t)+%2B+Pre-Test+Gumbel+Thresholds+(1984-2020);Monotonic+Non-Crossing+%5Bp10%2C+p90%5D+Uncertainty+Ribbons+%26+Persistence+Benchmarks;Everyday+3-Tab+UI+(EN%2FHI%2FBN)+%2B+UCS-2+Safe+Village+SMS+(%E2%89%A4134+chars)+in+5+Languages" alt="JalSanket Typing Highlights">
</p>

---

> [!IMPORTANT]
> **Prototype & Hydrology Honesty Disclosure:**
> - **Complementary Layer Only:** JalSanket does **not** replace **CWC**, **IMD**, **NDMA**, **SACHET**, **C-Flood**, or District Administration authorities. Always follow official advisories and emergency helpline **112**.
> - **Modelled Data, Not Physical Gauges:** All discharge values come from **Copernicus GloFAS v4 via Open-Meteo** (~0.05° / ~5 km grid). Backtests (`2021–2025`) evaluate against **GloFAS reanalysis**, never against CWC physical gauge readings.
> - **Simulated SMS & Pre-Pilot Stage:** SMS delivery uses **`MockProvider`** by default (`Twilio` and India DLT `MSG91` adapters are disabled stubs in `.env.example`). Alert templates remain marked `DRAFT - needs native-speaker review`, and a **3–4 village pilot is planned for the 2027 monsoon**.

---

## Table of Contents

- [1. Problem & Community Value](#-1-problem--community-value)
- [2. Animated System Architecture](#-2-animated-system-architecture)
- [3. System, ML & User Flowcharts (Mermaid)](#-3-system-ml--user-flowcharts)
- [4. Monitored River Checkpoints & Pre-Test Thresholds](#-4-monitored-river-checkpoints--pre-test-thresholds)
- [5. Out-of-Sample Backtest Matrix (2021–2025)](#-5-out-of-sample-backtest-matrix-20212025)
- [6. Everyday User Portal & Multilingual Alerts](#-6-everyday-user-portal--multilingual-alerts)
- [7. Known Limitations & 2027 Pilot Roadmap](#-7-known-limitations--2027-pilot-roadmap)
- [8. Local Setup, Reproducibility & Render Deployment](#-8-local-setup-reproducibility--render-deployment)
- [9. API Reference & Verification Suite](#-9-api-reference--verification-suite)

---

## 1. Problem & Community Value

Rural communities along the **Kosi and Gandak in Bihar** and the **Darakeswar and Damodar in West Bengal** often suffer preventable losses of livestock, stored grain, and household documents when flood warnings arrive too late or only in technical English/official bulletins.

| Challenge on the Ground | How JalSanket Addresses It |
| :--- | :--- |
| **Short Reaction Window** | Forecasts river discharge **1 to 3 days ahead** (`t+1d`, `t+2d`, `t+3d`) so families have time to move cattle, grain, elderly members, and documents. |
| **False Certainty from Single Numbers** | Outputs monotonic **`[p10, p90]` uncertainty bounds** (`p10 <= point <= p90`) alongside Watch / Warning / Danger levels. |
| **Language & Feature-Phone Barriers** | Drafts plain, community-advisory alerts in **Bengali, Hindi, Bhojpuri, Maithili, and English** strictly under **$\le 134$ characters (2 UCS-2 SMS segments)** plus browser voice preview. |
| **Dry-Season Testing & Overwhelming Dashboards** | Provides a simple **3-tab portal** (`Flood Status`, `Village Alerts`, `Accuracy & Info`) with collapsed technical dropdowns, **3-day plain-language outlook cards**, and **2021–2025 Replay Hindcast Mode**. |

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
        B2["ml/fetch.py<br/>1984-2025 Daily CSVs"]
        B3["ml/thresholds.py<br/>Pre-Test Gumbel (1984-2020)"]
        B4["ml/features.py<br/>21 Causal Features (<= t)"]
        B5["ml/train.py<br/>HGBR Point + q10/q50/q90"]
        B6["ml/evaluate.py<br/>2021-2025 Backtest + Model Card"]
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

## 4. Monitored River Checkpoints & Pre-Test Thresholds

Stations were snapped to active **GloFAS v4** river channel cells via `ml/snap.py` (with `darakeswar_arambagh` anchored upstream of the Mundeswari–Damodar confluence so Darakeswar and Lower Damodar maintain distinct hydrographs, correlation `0.7712`). Gumbel return-period thresholds are calibrated strictly on **pre-test years (`1984–2020`, 37 annual maxima)** to prevent test leakage:

| Station ID | River | District, State | Snapped Coords | Watch (2-Yr) | Warning (5-Yr) | Danger (20-Yr) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `darakeswar_arambagh` | Darakeswar | Hooghly, WB | `22.925°N, 87.725°E` | `284.1 m³/s` | `572.0 m³/s` | `945.4 m³/s` |
| `damodar_udaynarayanpur` | Damodar | Howrah, WB | `22.725°N, 87.875°E` | `829.0 m³/s` | `1,625.3 m³/s` | `2,658.3 m³/s` |
| `kosi_kursela` | Kosi | Katihar, Bihar | `25.475°N, 87.275°E` | `34,792.8 m³/s` | `54,672.1 m³/s` | `87,518.1 m³/s` |
| `gandak_hajipur` | Gandak | Vaishali, Bihar | `25.625°N, 85.125°E` | `28,628.5 m³/s` | `43,753.4 m³/s` | `70,145.2 m³/s` |

---

## 5. Out-of-Sample Backtest Matrix (2021–2025)

Evaluated strictly out-of-sample across **1,823 test days (`2021–2025`)** against **GloFAS v4 reanalysis** after config selection on `2017–2020` and pre-test fitting on `1984–2020`:

| Station | Horizon | NSE (ML / Persist) | Jun–Oct NSE (ML / Persist) | RMSE (m³/s) | p10–p90 Cov. (All / Monsoon) | Mean Width (m³/s) | Watch CSI | Warning CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `t+1d` | **0.900** / 0.872 | **0.864** / 0.825 | 31.0 | 78.1% / 75.2% | 36.3 | 0.59 | 0.38 |
| **Darakeswar at Arambagh** | `t+2d` | **0.790** / 0.665 | **0.714** / 0.540 | 45.0 | 78.8% / 76.2% | 44.6 | 0.43 | 0.00 |
| **Darakeswar at Arambagh** | `t+3d` | **0.696** / 0.519 | **0.582** / 0.337 | 54.1 | 76.9% / 76.1% | 39.9 | 0.28 | 0.00 |
| **Damodar near Udaynarayanpur** | `t+1d` | **0.971** / 0.976 | **0.961** / 0.968 | 69.0 | 79.0% / 79.2% | 171.9 | 0.94 | 0.65 |
| **Damodar near Udaynarayanpur** | `t+2d` | **0.935** / 0.929 | **0.915** / 0.907 | 102.1 | 78.9% / 80.7% | 205.3 | 0.88 | 0.25 |
| **Damodar near Udaynarayanpur** | `t+3d` | **0.899** / 0.876 | **0.865** / 0.835 | 127.8 | 76.4% / 78.0% | 194.7 | 0.85 | 0.03 |
| **Kosi near Kursela** | `t+1d` | **0.999** / 0.997 | **0.996** / 0.992 | 572.1 | 83.7% / 80.5% | 4,954.7 | 0.96 | 0.80 |
| **Kosi near Kursela** | `t+2d` | **0.995** / 0.989 | **0.986** / 0.971 | 1,103.1 | 84.7% / 80.1% | 9,489.3 | 0.90 | 0.65 |
| **Kosi near Kursela** | `t+3d` | **0.989** / 0.977 | **0.971** / 0.942 | 1,601.2 | 82.8% / 78.4% | 7,520.8 | 0.85 | 0.47 |
| **Gandak at Hajipur** | `t+1d` | **0.998** / 0.996 | **0.996** / 0.992 | 532.9 | 84.0% / 82.1% | 3,575.7 | 0.94 | 0.72 |
| **Gandak at Hajipur** | `t+2d` | **0.994** / 0.987 | **0.985** / 0.971 | 973.5 | 81.2% / 79.6% | 4,502.1 | 0.91 | 0.65 |
| **Gandak at Hajipur** | `t+3d` | **0.986** / 0.974 | **0.968** / 0.942 | 1,442.9 | 82.0% / 79.7% | 4,902.8 | 0.86 | 0.43 |

- **Honest Persistence Check:** At `t+1d`, persistence remains slightly stronger on DVC-regulated `Damodar near Udaynarayanpur` (`0.976` vs `0.971` NSE), while ML beats persistence across **8/8** station-horizon pairs at `t+2d` and `t+3d`. All intervals have `0` quantile crossing violations (`docs/model_card.md`).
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

- **Simple 3-Tab UX (`web/`):**
  1. **Flood Status:** Clickable river/area cards → plain-language status answer + 3 everyday action tips + 3-day outlook cards (`Tomorrow`, `Day 2`, `Day 3`), with interactive **River Map (Legend + Permanent Labels + Zoom)**, **Flow Graph & 2021–2025 Replay**, and **Technical Details** tucked inside collapsible dropdowns.
  2. **Village Alerts (SMS & Voice):** 5-language SMS builder (**Bengali, Hindi, Bhojpuri, Maithili, English**), localized river/village/window placeholders (`<= 134` UCS-2 chars), browser SpeechSynthesis voice preview (`hi-IN` fallback for Bhojpuri/Maithili), plus collapsed operator tools (OTP login, gateway status, phone directory, audit log, and printable **2027 Pilot Field Sheet**).
  3. **Accuracy & Info:** Plain-English project scope + collapsed backtest matrix, prospective live comparison snapshot log (`/api/forecasts/snapshots`), and 2027 pilot roadmap.
- **Full Dynamic Localization (`EN` / `HI` / `BN`):** Switching the top-bar language translates UI labels, river/village names, status explanations, tips, 3-day cards, chart legends, and map popups.

---

## 7. Known Limitations & 2027 Pilot Roadmap

1. **Grid Resolution (~5 km) & Flash Floods:** GloFAS v4 cannot resolve sudden embankment breaches, localized convective flash floods, or unannounced dam gate releases (such as DVC releases on the Damodar).
2. **No Physical CWC Gauges Integrated Yet:** Thresholds are model-relative Gumbel return levels; independent validation against physical CWC gauges is part of the proposed pilot.
3. **No Historical Operational GloFAS Archive:** Open-Meteo historical data provides GloFAS reanalysis rather than archived past operational forecasts; `SnapshotService` logs live issuances prospectively (`/api/forecasts/snapshots`) for fair future comparisons.
4. **Simulated SMS & Draft Templates:** Live commercial Indian SMS requires **TRAI DLT** registration (`MSG91` / gateway). All 15 templates carry `DRAFT - needs native-speaker review`.
5. **Proposed 2027 Monsoon Pilot (3–4 Villages):** Field-verify local shelters, cut-off roads, native-speaker phrasing, SMS comprehension, fallback channels (panchayat/loudspeakers), and cost per village with community partners.

---

## 8. Local Setup, Reproducibility & Render Deployment

### Run Locally
```powershell
git clone https://github.com/Gyan-Ranjan-01/SevaHackathon-JalSankat.git
cd SevaHackathon-JalSankat
python -m pip install -r requirements.txt
Copy-Item .env.example .env

# Start FastAPI + Web Portal on http://localhost:8000
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### Reproduce ML Pipeline & Tests
```powershell
python -m ml.thresholds   # Pre-test 1984-2020 Gumbel calibration
python -m ml.train        # Validation selection + 1984-2020 pre-test fit
python -m ml.evaluate     # 2021-2025 out-of-sample metrics & docs/model_card.md
python -m ml.plot_peaks   # Regenerate peak hydrographs
python -m pytest tests/ -v
```

### Deploy on Render (Using `render.yaml`)
1. Push this repository to your GitHub account.
2. In **Render Dashboard** → **New +** → **Blueprint** (or **Web Service**), connect your GitHub repository.
3. Render automatically detects [render.yaml](render.yaml):
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check:** `/healthz`
   - **Default Env:** `ALERT_PROVIDER=mock`, `TWILIO_ENABLED=false`, `MSG91_ENABLED=false` (set `ADMIN_WHITELIST_EMAILS` and a strong `AUTH_SECRET_KEY` in Render Environment if enabling operator login).

---

## 9. API Reference & Verification Suite

| Method | Endpoint | Auth | Description |
| :--- | :--- | :---: | :--- |
| `GET` | `/healthz` | Public | Liveness & loaded model status |
| `GET` | `/api/stations` | Public | Monitored river checkpoints, coordinates & pre-test thresholds |
| `GET` | `/api/station/{id}/live` | Public | Live/cached GloFAS + Weather feed, 3d ML forecast & rain caveat |
| `GET` | `/api/station/{id}/replay?asof=YYYY-MM-DD` | Public | Strict `<= asof` historical hindcast (`2021–2025`) & top peaks |
| `GET` | `/api/forecasts/snapshots` | Public | Deduplicated prospective daily snapshot log (JalSanket vs GloFAS) |
| `GET` | `/api/metrics` | Public | Full backtest metrics (`NSE`, `RMSE`, `MAE`, coverage, width, `CSI`) |
| `GET` | `/api/providers/status` | Public | Readiness status for Mock, Twilio & MSG91 channels |
| `POST` | `/api/alerts/preview` | Public | Render 5-language alert & count GSM-7 / UCS-2 segments |
| `POST` | `/api/auth/request-otp` / `verify-otp` / `logout` | Public | Email-whitelist 6-digit OTP operator authentication |
| `POST` | `/api/alerts/send` & `/api/alerts/broadcast` | Operator | Dispatch alert (`mock` default; two-step confirmation for live SMS) |
| `GET` / `POST` / `DELETE` | `/api/subscribers` | Operator | Manage field-officer test phone directory |
| `GET` | `/api/alerts/log` | Public* | Dispatch audit log (phone numbers masked for public viewers) |

**Automated Verification (`24/24` Pytest Tests Passing):**
- [tests/test_leakage.py](tests/test_leakage.py): Random-$t$ feature truncation & future-perturbation invariance proofs.
- [tests/test_thresholds.py](tests/test_thresholds.py): Monotonicity, pre-test `1984–2020` calibration, and distinct WB station checks (`corr < 0.90`).
- [tests/test_templates.py](tests/test_templates.py): 5-language rendering across all configured villages, `DRAFT` tags, localized windows, and `<= 2` UCS-2 segment compliance.
- [tests/test_api.py](tests/test_api.py): Endpoint contracts, `stale_cache` vs `seeded_archive` fallbacks, Day-1 crossing window, rain caveats, interval metrics, and snapshot deduplication.
- [tests/test_auth_and_sms.py](tests/test_auth_and_sms.py): Email whitelist RBAC, OTP security, subscriber CRUD, and mocked Twilio HTTP dispatch.

---

<p align="center">
  <b>Data Attribution:</b> <a href="https://open-meteo.com">Open-Meteo.com</a> (Copernicus Emergency Management Service <b>GloFAS v4</b> &amp; <b>ERA5 / ECMWF</b>) • <b>National Emergency Helpline:</b> 112 • <b>License:</b> <a href="LICENSE">MIT</a>
</p>
