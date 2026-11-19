# JalSanket (জলসংকেত / जलसंकेत)
### Basin-Scale Machine Learning Flood Early Warning System for West Bengal & Bihar

[![CI/CD Pipeline](https://github.com/jalsanket/jalsanket/actions/workflows/ci.yml/badge.svg)](https://github.com/jalsanket/jalsanket/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688.svg)](https://fastapi.tiangolo.com)
[![Scikit-Learn](https://img.shields.io/badge/scikit--learn-1.4+-F7931E.svg)](https://scikit-learn.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

> **Product in one line:**  
> JalSanket turns public river-discharge and rainfall data into village-level, multilingual flood alerts **1 to 3 days ahead** for chronically vulnerable basins across West Bengal and Bihar.

---

## ⚡ 2-Command Quickstart: Reproduce Training & Evaluation

To reproduce the complete machine learning training and evaluation from scratch:

```bash
# Command 1: Train all multi-horizon point & quantile models (Train 1984-2016, Val 2017-2020)
python -m ml.train

# Command 2: Evaluate out-of-sample backtest (2021-2025), calculate NSE/CSI vs Persistence, generate Model Card
python -m ml.evaluate
```

To run the local control-room application:
```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
# Open http://localhost:8000 in your browser
```

---

## 🌊 Hydrological Truth & Non-Negotiable Standards

1. **Model Attribution:** Every river discharge value on screen is **modelled discharge (GloFAS via Open-Meteo)**, not in-situ physical gauge observation. Backtest results are strictly against GloFAS reanalysis, never claimed against CWC physical gauges.
2. **Zero Data Leakage:** Features at day $t$ depend solely on records up to $t$. Unit test `tests/test_leakage.py` mathematically proves that future rainfall or discharge modifications have zero impact on features at $t$.
3. **Calibrated Uncertainty:** Extreme flood forecasting demands honesty. JalSanket produces calibrated $[p_{10}, p_{90}]$ prediction ribbons achieving ~75-85% test coverage instead of false single-point certainty.
4. **Emergency Standards:** Prototype uses only national emergency number **112**.
5. **Mandatory Footers:** Every interface and dispatch carries the disclaimer:  
   *"Prototype for demonstration. Not an official warning. Follow IMD, CWC and State Disaster Management Authority advisories."*

---

## 🗺️ Monitored Basins & Gauging Stations

Coordinates are automatically snapped to the nearest GloFAS v4 river channel cell via a 5x5 grid search:

| Station ID | River | Basin | District, State | Snapped Coordinates | Watch (2-Yr) | Warning (5-Yr) | Danger (20-Yr) |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `darakeswar_arambagh` | Darakeswar | Rupnarayan Basin | Hooghly, WB | 22.775°N, 87.875°E | 906.5 m³/s | 1,750.6 m³/s | 2,845.7 m³/s |
| `damodar_udaynarayanpur` | Damodar | Lower Damodar | Howrah, WB | 22.725°N, 87.875°E | 903.9 m³/s | 1,744.5 m³/s | 2,834.9 m³/s |
| `kosi_kursela` | Kosi | Kosi Basin | Katihar, Bihar | 25.475°N, 87.275°E | 39,227.8 m³/s | 57,285.1 m³/s | 90,635.3 m³/s |
| `gandak_hajipur` | Gandak | Gandak Basin | Vaishali, Bihar | 25.625°N, 85.125°E | 30,102.9 m³/s | 46,018.2 m³/s | 72,920.5 m³/s |

---

## 📊 Model Performance Matrix (Out-of-Sample Test Period: 2021-2025)

Models evaluated against GloFAS reanalysis across 1,823 test days:

| Station | River | Horizon | NSE (ML) | NSE (Persistence) | RMSE (m³/s) | p10-p90 Coverage | Watch CSI | Warning CSI |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | Darakeswar | t+1d | **0.970** | 0.976 | 70.1 | 81.7% | 0.91 | 0.48 |
| **Darakeswar at Arambagh** | Darakeswar | t+2d | **0.942** | 0.928 | 96.5 | 76.5% | 0.86 | 0.21 |
| **Darakeswar at Arambagh** | Darakeswar | t+3d | **0.908** | 0.875 | 121.6 | 75.6% | 0.79 | 0.00 |
| **Damodar near Udaynarayanpur** | Damodar | t+1d | **0.971** | 0.976 | 68.5 | 80.3% | 0.93 | 0.48 |
| **Damodar near Udaynarayanpur** | Damodar | t+2d | **0.939** | 0.929 | 99.1 | 75.6% | 0.85 | 0.16 |
| **Damodar near Udaynarayanpur** | Damodar | t+3d | **0.900** | 0.876 | 127.2 | 75.5% | 0.76 | 0.00 |
| **Kosi near Kursela** | Kosi | t+1d | **0.999** | 0.997 | 558.3 | 80.5% | 0.93 | 0.75 |
| **Kosi near Kursela** | Kosi | t+2d | **0.995** | 0.989 | 1096.7 | 83.6% | 0.90 | 0.38 |
| **Kosi near Kursela** | Kosi | t+3d | **0.989** | 0.977 | 1597.5 | 82.0% | 0.89 | 0.27 |
| **Gandak at Hajipur** | Gandak | t+1d | **0.998** | 0.996 | 567.1 | 81.0% | 0.96 | 0.68 |
| **Gandak at Hajipur** | Gandak | t+2d | **0.994** | 0.987 | 984.0 | 80.0% | 0.91 | 0.63 |
| **Gandak at Hajipur** | Gandak | t+3d | **0.986** | 0.974 | 1468.3 | 81.9% | 0.86 | 0.56 |

*Full documentation, limitations, and persistence comparison available in [docs/model_card.md](docs/model_card.md).*

---

## ⏪ Replay Mode (Hindcast)

Because rivers are at dry-season baseflow in November, JalSanket includes an interactive **Hindcast Engine**:
- Allows selecting any historical "as-of" date during the 2021-2025 test window.
- Recomputes features and runs model inference using data strictly $\le \text{asof\_date}$.
- One-click launch buttons for the 3 largest historical flood peaks per station (e.g., September 2021 Damodar flood).

---

## 📢 Multilingual Alert Composer & SMS Segment Counting

- **Languages:** Bengali (বাংলা), Hindi (हिन्दी), Bhojpuri (भोजपुरी), Maithili (मैथिली), English.
- **UCS-2 Segment Budget:** Standard Unicode SMS (UCS-2) allows 70 characters for 1 segment and 67 characters/segment concatenated. All templates are tested to fit strictly within $\le 2$ segments ($\le 134$ characters).
- **Web Speech Audio Synthesizer:** Browser SpeechSynthesis preview in `bn-IN` and `hi-IN` (Bhojpuri and Maithili fall back to `hi-IN` with visible advisory note).
- **Audit Log:** Every simulated alert is logged with UUID, timestamp, character count, and segment count.

---

## 🧪 Comprehensive Test Suite

Run all unit, integration, and fault-injection tests with:

```bash
python -m pytest tests/ -v
```

Test coverage includes:
- `tests/test_leakage.py`: Bitwise invariance verification against future data perturbation.
- `tests/test_thresholds.py`: Gumbel return-level monotonicity ($2\text{yr} < 5\text{yr} < 20\text{yr}$) and finiteness.
- `tests/test_templates.py`: Multi-language rendering and 2-segment UCS-2 budget verification.
- `tests/test_api.py`: FastAPI endpoint smoke tests, 404/400 handling, and Open-Meteo failure fallback.

---

## 🐳 Docker & Cloud Deployment

### Docker Container
```bash
# Build Docker image
docker build -t jalsanket:latest .

# Run container
docker run -d -p 8000:8000 --name jalsanket-app jalsanket:latest

# Check health
curl http://localhost:8000/healthz
```

### Render Blueprint
Deploy directly using `render.yaml`:
```bash
# Automatically recognized by Render web services with healthcheck at /healthz
```

---

## 📡 API Specification

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/healthz` | Health check endpoint for container orchestrators |
| `GET` | `/api/stations` | List operational stations, coordinates, and return thresholds |
| `GET` | `/api/station/{id}/live` | 30d history, GloFAS 7d forecast, JalSanket 3d ML forecast, alert status |
| `GET` | `/api/station/{id}/replay?asof=YYYY-MM-DD` | Historical hindcast using strictly data $\le \text{asof}$ |
| `GET` | `/api/metrics` | Model performance matrix, NSE, CSI, and test peak records |
| `POST` | `/api/alerts/preview` | Render template, calculate UCS-2 segments, voice metadata |
| `POST` | `/api/alerts/send` | Dispatch alert via configured provider (Mock/Twilio/MSG91) |
| `GET` | `/api/alerts/log` | Retrieve simulated alert audit log |

---

## ⚖️ License & Attribution
- Open-Meteo Flood API: [Open-Meteo.com](https://open-meteo.com)
- Copernicus Emergency Management Service: GloFAS v4
- National Emergency Assistance: **112**
- License: MIT License
