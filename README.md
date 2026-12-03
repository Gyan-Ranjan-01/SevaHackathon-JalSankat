<p align="center">
  <img src="docs/hero-banner.svg" width="100%" alt="JalSanket Flood Early Warning Hero Banner">
</p>

<p align="center">
  <a href="https://github.com/Soumadipta-Konar/jalsanket/actions/workflows/ci.yml"><img src="https://github.com/Soumadipta-Konar/jalsanket/actions/workflows/ci.yml/badge.svg" alt="CI/CD Pipeline"></a>
  <img src="https://img.shields.io/badge/lead%20time-1--3%20days%20ahead-0B3D6E" alt="lead time">
  <img src="https://img.shields.io/badge/data%20leakage-0%20(pytest%20verified)-166534" alt="zero data leakage">
  <img src="https://img.shields.io/badge/uncertainty-p10--p90%20calibrated-0B5CAD" alt="calibrated uncertainty">
  <img src="https://img.shields.io/badge/languages-BN%20%7C%20HI%20%7C%20BHO%20%7C%20MAI%20%7C%20EN-6C63C9" alt="5 languages">
  <img src="https://img.shields.io/badge/tests-20%20passed-166534" alt="20 tests passed">
  <img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT">
</p>

<h1 align="center">JalSanket (জলসংকেত / जलसंकेत): Flood Early Warning &amp; Multilingual Alert Portal</h1>
<p align="center"><i>A transparent, leak-free ML hydrological forecasting engine and UX4G/GIGW-inspired village alert system for West Bengal &amp; Bihar</i></p>

<p align="center">
  <img src="https://readme-typing-svg.demolab.com/?font=JetBrains+Mono&size=15&pause=1400&color=0B3D6E&center=true&vCenter=true&width=840&lines=Multi-horizon+point+%26+quantile+forecasts+(t%2B1d%2C+t%2B2d%2C+t%2B3d);Strict+temporal+isolation+%E2%80%94+verified+against+future+data+leakage;Gumbel+return+thresholds+(2-yr%2C+5-yr%2C+20-yr)+on+GloFAS+reanalysis;UCS-2+safe+village+SMS+%E2%89%A4134+chars+in+BN%2C+HI%2C+BHO%2C+MAI%2C+EN." alt="Typing SVG - JalSanket capabilities">
</p>

---

## Table of Contents

- [Overview](#overview)
- [Why This Approach](#why-this-approach)
- [Architecture](#architecture)
- [Module Deep-Dive](#module-deep-dive)
- [Forecasting & Uncertainty Model](#forecasting--uncertainty-model)
- [Monitored Basins & Performance Matrix](#monitored-basins--performance-matrix)
- [UI & Accessibility Walkthrough](#ui--accessibility-walkthrough)
- [Safety, RBAC & Verification](#safety-rbac--verification)
- [Setup & Execution](#setup--execution)
- [API Specification](#api-specification)
- [Key Innovations](#key-innovations)
- [Tech Stack](#tech-stack)
- [License & Attribution](#license--attribution)

---

## Overview

**JalSanket** turns public Copernicus **GloFAS v4** river discharge and **ERA5 / ECMWF** precipitation data (via Open-Meteo, requiring zero paid weather API keys) into village-level, multilingual flood alerts **1 to 3 days ahead** across chronically flood-prone river basins in **West Bengal and Bihar**.

| Specification | Current System Behaviour | Verification / Standard |
|---|---|---|
| **Forecast Horizons** | `t+1d`, `t+2d`, `t+3d` point + `[p10, p90]` quantile bounds | Out-of-sample backtest (`2021–2025`, 1,823 days) |
| **Temporal Splits** | Train `1984–2016` • Val `2017–2020` • Test `2021–2025` | Zero future leakage (`tests/test_leakage.py`) |
| **Model Attribution** | Modelled discharge (**GloFAS via Open-Meteo**) | Never claimed as in-situ CWC gauge telemetry |
| **Thresholds** | Gumbel annual-maxima (`2-yr` Watch, `5-yr` Warning, `20-yr` Danger) | Monotonicity proven (`tests/test_thresholds.py`) |
| **Alert Formats** | Bengali, Hindi, Bhojpuri, Maithili, English + Web Speech audio | UCS-2 `<= 2` segments (`<= 134` chars, `tests/test_templates.py`) |
| **Portal UI** | Sober UX4G / GIGW-inspired light & dark themes, responsive to `360px` | Tested in Chromium with `0` horizontal overflow |

> **Prototype Disclaimer:** Prototype for demonstration. Not an official government warning. Always follow **IMD**, **CWC**, and **State Disaster Management Authority** advisories. National Emergency Helpline: **112**.

---

## Why This Approach

Three real-world bottlenecks in flood early warning motivated JalSanket's architecture:

1. **Global Hydrological Grids Aren't Village-Ready:** Raw global runoff grids often miss narrow river channels unless coordinates are snapped to the main stem, and dry-season inspections (e.g., post-monsoon) make live dashboards look deceptively flat without a deterministic historical hindcast replay mode.
2. **Single-Point Flood Numbers Mislead Operators:** Extreme discharge peaks carry heavy tail uncertainty. Communicating only a deterministic point curve hides dispersion across lead days—whereas calibrated `[p10, p90]` intervals alongside persistence baselines show operators when uncertainty widens.
3. **Last-Mile Language & Carrier Barriers:** English bulletins do not protect rural households, and careless Unicode SMS templates easily spill across 3–4 paid segments or lack an operator safety check before triggering live carrier APIs.

**The JalSanket Solution:** Snap basin stations onto GloFAS river channel cells (`ml/snap.py`), train leak-free `HistGradientBoostingRegressor` point and quantile ensembles against 40+ years of daily hydrological history (`ml/train.py`), verify against persistence baselines (`ml/evaluate.py`), and surface everything inside an accessible control portal with RBAC OTP authentication and verified 2-segment multilingual SMS rendering.

---

## Architecture

JalSanket separates offline hydrological training/evaluation from the live FastAPI operational runtime and browser portal:

```mermaid
flowchart TD
    A[Open-Meteo GloFAS v4 & ERA5] -->|5x5 River Channel Snap| B[ml/fetch.py & ml/snap.py]
    B -->|Daily CSV Archive 1984-2025| C[ml/features.py - 21 Leak-Free Features]
    B -->|Annual Maxima Gumbel Fit| D[ml/thresholds.py]
    C -->|Train 1984-2016 / Val 2017-2020| E[ml/train.py - HGBR Point & q=0.1,0.5,0.9]
    E --> F[models/*.joblib]
    F -->|Backtest 2021-2025 vs Persistence| G[ml/evaluate.py & docs/model_card.md]

    H[Live Open-Meteo Client + Stale Cache Fallback] --> I[app/services/forecast_service.py]
    F --> I
    D --> I
    I -->|Live Forecast / Hindcast Replay / Consensus| J[app/main.py - FastAPI]

    K[Email Whitelist + 6-Digit OTP] --> L[app/services/auth_service.py]
    L --> J
    M[app/services/alert_service.py - UCS-2 Counter & Templates] --> J
    J --> N[Mock / Twilio / MSG91 Adapters]
    J --> O[web/ - UX4G & GIGW Portal Light/Dark]
```

---

## Module Deep-Dive

| Directory / File | Role | Key Responsibilities |
|---|---|---|
| `ml/snap.py`, `ml/fetch.py` | Data Acquisition | 5x5 grid river-channel snapping; pulls 1984–2025 GloFAS discharge and ERA5 precipitation CSVs |
| `ml/features.py` | Feature Engineering | Builds 21 strictly causal features at day $t$: discharge lags (`0,1,2,3,5,7,14`), rolling means, rates of rise, rainfall lags/rolls, cyclic `sin_doy`/`cos_doy` |
| `ml/thresholds.py` | Return-Period Fitting | Fits Gumbel extreme-value distributions to annual maxima for Watch (`2-yr`), Warning (`5-yr`), and Danger (`20-yr`) thresholds |
| `ml/train.py`, `ml/evaluate.py` | ML Pipeline | Trains log-space `HistGradientBoostingRegressor` squared-error & quantile models (`0.1, 0.5, 0.9`); generates `docs/model_card.md` and `metrics.json` |
| `app/services/open_meteo_client.py` | Resilient Ingestion | 30-minute in-memory cache with automatic local CSV / stale-cache fallback on rate limits or network loss |
| `app/services/forecast_service.py` | Inference & Replay | Executes live `t+1..t+3` forecasts, leak-free `replay?asof=YYYY-MM-DD` hindcasts, and GloFAS ensemble consensus intelligence |
| `app/services/auth_service.py` | Operator RBAC | Email-whitelist authorization (`ADMIN_WHITELIST_EMAILS`), 6-digit OTP generation, HMAC-signed HTTP-only session cookies |
| `app/services/alert_service.py` | Alert Engine | Renders 5-language templates (`app/alerts/templates.json`), computes exact GSM-7 / UCS-2 segments, and records dispatch audit logs |
| `app/services/subscriber_service.py` | Field Directory | Manages E.164 verified station field-officer directory (`data/subscribers.json`) for operator broadcast |
| `app/providers/` | Delivery Adapters | `mock_provider.py` (simulated zero-cost log), `twilio_provider.py` (Twilio REST), `msg91_provider.py` (MSG91 Flow API) |
| `web/` | Control Room UI | Accessible UX4G/GIGW-inspired portal (`index.html`, `css/styles.css`, `js/app.js`) with Leaflet maps and Chart.js bands |

---

## Forecasting & Uncertainty Model

1. **Log-Space Target Transformation:** All models predict $\log(Q(t+h) + \epsilon)$ and invert cleanly via $\max(0, \exp(\hat{y}) - \epsilon)$ so flood discharge predictions remain physically non-negative across extreme spikes.
2. **Quantile Prediction Intervals:** Separate `HistGradientBoostingRegressor(loss="quantile")` models at quantiles `0.1`, `0.5`, and `0.9` produce calibrated `[p10, p90]` uncertainty ribbons rather than synthetic fixed percentage bands.
3. **Persistence Benchmarking:** Every station and horizon (`t+1d`, `t+2d`, `t+3d`) is explicitly scored against the naive persistence baseline $\hat{Q}(t+h) = Q(t)$ across all days and monsoon months (`Jun–Oct`) using NSE, RMSE, MAE, POD, FAR, and CSI.
4. **Ensemble Consensus & Action Intelligence:** Tracks how many GloFAS ensemble members exceed Watch, Warning, and Danger thresholds over the upcoming window and maps peak crest timing to an actionable Panchayat/Block preparedness checklist.

---

## Monitored Basins & Performance Matrix

### Monitored River Stations (GloFAS v4 Snapped Coordinates)

| Station ID | River | Basin | District, State | Snapped Coordinates | Watch (2-Yr) | Warning (5-Yr) | Danger (20-Yr) |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `darakeswar_arambagh` | Darakeswar | Rupnarayan Basin | Hooghly, WB | 22.775°N, 87.875°E | 906.5 m³/s | 1,750.6 m³/s | 2,845.7 m³/s |
| `damodar_udaynarayanpur` | Damodar | Lower Damodar | Howrah, WB | 22.725°N, 87.875°E | 903.9 m³/s | 1,744.5 m³/s | 2,834.9 m³/s |
| `kosi_kursela` | Kosi | Kosi Basin | Katihar, Bihar | 25.475°N, 87.275°E | 39,227.8 m³/s | 57,285.1 m³/s | 90,635.3 m³/s |
| `gandak_hajipur` | Gandak | Gandak Basin | Vaishali, Bihar | 25.625°N, 85.125°E | 30,102.9 m³/s | 46,018.2 m³/s | 72,920.5 m³/s |

### Out-of-Sample Backtest Matrix (Test Period: 2021–2025, 1,823 Days vs GloFAS Reanalysis)

| Station | Horizon | NSE (ML / Persist) | Jun–Oct NSE (ML / Persist) | RMSE (m³/s) | p10-p90 Cov. | Watch CSI | Warning CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `t+1d` | **0.970** / 0.976 | **0.960** / 0.968 | 70.1 | 81.7% | 0.91 | 0.48 |
| **Darakeswar at Arambagh** | `t+2d` | **0.942** / 0.928 | **0.924** / 0.906 | 96.5 | 76.5% | 0.86 | 0.21 |
| **Darakeswar at Arambagh** | `t+3d` | **0.908** / 0.875 | **0.878** / 0.834 | 121.6 | 75.6% | 0.79 | 0.00 |
| **Damodar near Udaynarayanpur** | `t+1d` | **0.971** / 0.976 | **0.962** / 0.968 | 68.5 | 80.3% | 0.93 | 0.48 |
| **Damodar near Udaynarayanpur** | `t+2d` | **0.939** / 0.929 | **0.920** / 0.907 | 99.1 | 75.6% | 0.85 | 0.16 |
| **Damodar near Udaynarayanpur** | `t+3d` | **0.900** / 0.876 | **0.867** / 0.835 | 127.2 | 75.5% | 0.76 | 0.00 |
| **Kosi near Kursela** | `t+1d` | **0.999** / 0.997 | **0.997** / 0.992 | 558.3 | 80.5% | 0.93 | 0.75 |
| **Kosi near Kursela** | `t+2d` | **0.995** / 0.989 | **0.990** / 0.980 | 1,096.7 | 83.6% | 0.90 | 0.38 |
| **Kosi near Kursela** | `t+3d` | **0.989** / 0.977 | **0.979** / 0.961 | 1,597.5 | 82.0% | 0.89 | 0.27 |
| **Gandak at Hajipur** | `t+1d` | **0.998** / 0.996 | **0.995** / 0.992 | 567.1 | 81.0% | 0.96 | 0.68 |
| **Gandak at Hajipur** | `t+2d` | **0.994** / 0.987 | **0.987** / 0.977 | 984.0 | 80.0% | 0.91 | 0.63 |
| **Gandak at Hajipur** | `t+3d` | **0.986** / 0.974 | **0.971** / 0.955 | 1,468.3 | 81.9% | 0.86 | 0.56 |

*Full limitations and honest persistence comparison are documented in [docs/model_card.md](docs/model_card.md).*

---

## UI & Accessibility Walkthrough

The web console follows **UX4G** and **GIGW** accessibility principles—plain surfaces, `WCAG 2.1 AA` contrast, `A- / A / A+` font sizing, optional **Light / Dark** themes, skip links, visible focus rings, `Noto Sans` / `Noto Sans Bengali` / `Noto Sans Devanagari` typography, text labels alongside every severity colour, and responsive layouts down to `360px`.

### 1. Basin Overview & Snapped River Stations
Shows highest active severity, station thresholds, and an interactive Leaflet map with OpenStreetMap / ESRI Dark Canvas basemaps.

![JalSanket Overview Screen](docs/screens/live_overview.png)

### 2. Hydrographs, Quantile Ribbons & Historical Hindcast Replay
Inspect 30-day observed history, `t+1..t+3` ML uncertainty bands, or switch into **Replay Hindcast** mode with 1-click historical peak triggers (strictly using data $\le \text{asof\_date}$).

![JalSanket Hindcast Hydrograph](docs/screens/replay_peak.png)

### 3. Multilingual Alert Composer & Live Dispatch Guardrails
Two-column compose + preview workflow with GSM-7/UCS-2 segment counters (`<= 134` chars), Voice Preview (`bn-IN`/`hi-IN`), Channel Status table, and mandatory dispatch confirmation before triggering live SMS.

![JalSanket Alert Composer](docs/screens/alert_composer.png)

### 4. Responsive Mobile Layout (`360px`)
Full single-column adaptation with zero horizontal overflow on narrow mobile screens.

![JalSanket Mobile 360px View](docs/screens/mobile_360px.png)

---

## Safety, RBAC & Verification

- **Operator Authentication:** Public viewers can explore basins, hydrographs, metrics, and alert previews freely. Sending or broadcasting alerts and managing the subscriber directory requires email verification against `ADMIN_WHITELIST_EMAILS` with a 6-digit OTP (`app/services/auth_service.py`).
- **Two-Step Live SMS Confirmation:** Whenever a live carrier channel (`Twilio` or `MSG91`) is selected, the UI displays an explicit warning and requires confirming severity, channel, recipient count, and exact message before dispatch.
- **Automated Test Suite (20 Tests):**
  - `tests/test_leakage.py`: Random-$t$ feature isolation and future perturbation invariance proofs.
  - `tests/test_thresholds.py`: Gumbel monotonicity (`Watch < Warning < Danger`) validation.
  - `tests/test_templates.py`: 5-language template rendering and strict `<= 2` segment UCS-2 budget validation.
  - `tests/test_api.py`: FastAPI endpoint contracts, invalid station/date handling, and Open-Meteo unreachable stale-cache fallback.
  - `tests/test_auth_and_sms.py`: Email-whitelist RBAC checks, subscriber CRUD, broadcast logic, and mocked Twilio HTTP integration.

---

## Setup & Execution

### 1. Clone & Install
```powershell
git clone https://github.com/Soumadipta-Konar/jalsanket.git
cd jalsanket
pip install -r requirements.txt
```

### 2. Configure Environment (`.env`)
Copy `.env.example` to `.env` and fill in optional credentials (works out of the box in **Mock / Simulated** mode with zero API keys):
```powershell
Copy-Item .env.example .env
# Optional: configure ADMIN_WHITELIST_EMAILS, SECRET_KEY, SMTP_*, TWILIO_*, or MSG91_*
```

### 3. Launch the Control-Room Portal
```powershell
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
# Open http://localhost:8000 (or http://127.0.0.1:8000)
```

### 4. Reproduce ML Training, Backtest & Verification
```powershell
# Re-train multi-horizon point & quantile models (Train 1984-2016, Val 2017-2020)
python -m ml.train

# Re-evaluate out-of-sample test period (2021-2025) & regenerate Model Card
python -m ml.evaluate

# Run complete unit & integration suite
python -m pytest tests/ -v
```

### 5. Docker & Render Deployment
```powershell
# Docker build & run
docker build -t jalsanket:latest .
docker run -d -p 8000:8000 --env-file .env --name jalsanket-app jalsanket:latest

# Or deploy directly on Render via render.yaml (healthcheck: /healthz)
```

---

## API Specification

| Method | Endpoint | Auth | Description |
| :--- | :--- | :---: | :--- |
| `GET` | `/healthz` | Public | Liveness health check (`ok`) |
| `GET` | `/api/stations` | Public | List monitored stations, snapped coordinates, and return thresholds |
| `GET` | `/api/station/{station_id}/live` | Public | 30d history, GloFAS 7d forecast, ML 3d forecast, alert & consensus intelligence |
| `GET` | `/api/station/{station_id}/replay?asof=YYYY-MM-DD` | Public | Leak-free historical hindcast strictly up to `asof` plus top peaks |
| `GET` | `/api/metrics` | Public | Full backtest metrics (`NSE`, `RMSE`, `MAE`, `p10-p90` coverage, `POD`/`FAR`/`CSI`) |
| `GET` | `/api/providers/status` | Public | Readiness status for Mock, Twilio, and MSG91 channels |
| `POST` | `/api/alerts/preview` | Public | Render template, compute GSM-7/UCS-2 segments, return voice metadata |
| `POST` | `/api/auth/request-otp` | Public | Issue 6-digit OTP to whitelisted operator email |
| `POST` | `/api/auth/verify-otp` | Public | Verify OTP and set signed session cookie |
| `GET` | `/api/auth/me` | Public | Inspect current session (`public` vs `operator`) |
| `POST` | `/api/auth/logout` | Public | Clear session cookie |
| `POST` | `/api/alerts/send` | Operator | Dispatch single village alert (Mock / Twilio / MSG91) & audit log |
| `GET` | `/api/alerts/log` | Public* | View recent alert audit log (masked recipients for public viewers) |
| `GET` / `POST` / `DELETE` | `/api/subscribers` | Operator | Manage field-officer phone directory by station |
| `POST` | `/api/alerts/broadcast` | Operator | Broadcast station alert to all registered directory officers |

---

## Key Innovations

1. **River-Snapped Global Hydrology:** 5x5 channel snapping (`ml/snap.py`) aligns coarse grid runoff cells onto actual West Bengal & Bihar river stems with zero paid API keys.
2. **Audit-Proven Zero Leakage:** Temporal boundary enforcement in `ml/features.py` verified via randomized future-perturbation testing in `tests/test_leakage.py`.
3. **Ensemble Consensus + Action Window:** Combines calibrated ML `[p10, p90]` ribbons with GloFAS ensemble track consensus so disaster responders see timing confidence before acting.
4. **Honest Government-Style Accessibility:** UX4G/GIGW-inspired typography, bilingual Bengali/Devanagari rendering, non-colour-dependent severity tags, dark/light themes, and two-step live SMS confirmation.

---

## Tech Stack

| Category | Components |
| :--- | :--- |
| **Backend & API** | Python 3.11+, FastAPI, Uvicorn, Pydantic, python-dotenv |
| **ML & Hydrology** | `scikit-learn` (`HistGradientBoostingRegressor`), `pandas`, `numpy`, `scipy`, `joblib` |
| **Data & Ingestion** | Open-Meteo Flood API (Copernicus GloFAS v4), Open-Meteo Weather API (ERA5), `requests` |
| **Frontend & Mapping** | Vanilla JS, Chart.js 4.4, Leaflet 1.9, UX4G/GIGW-inspired CSS tokens, Web Speech API |
| **Alerts & Testing** | Twilio REST API, MSG91 Flow API, `pytest`, `httpx`, `flake8`, GitHub Actions CI, Docker |

---

## License & Attribution

- **Hydrological & Weather Feeds:** [Open-Meteo.com](https://open-meteo.com) (Copernicus Emergency Management Service **GloFAS v4** & **ERA5 / ECMWF**).
- **National Emergency Assistance:** **112**.
- **License:** Distributed under the [MIT License](LICENSE).
