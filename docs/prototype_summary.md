# JalSanket Prototype Summary

**Project:** JalSanket (জলসংকেত / जलसंकेत) — Basin-Scale ML Flood Early Warning System  
**Basins Covered:** Rupnarayan-Darakeswar (Hooghly, WB), Lower Damodar (Howrah, WB), Kosi (Katihar, Bihar), Gandak (Vaishali, Bihar)  
**Lead Time Window:** 1 to 3 days ahead  
**Attribution:** Open-Meteo.com, Copernicus / GloFAS  
**Emergency Hotline:** 112  

---

## 1. Executive Summary

JalSanket turns public river-discharge and ERA5 reanalysis rainfall data into village-level, multilingual flood alerts 1-3 days ahead for chronically flood-prone basins in West Bengal and Bihar.

### Core Principles
1. **Hydrological Truth & Honest Attribution:** Every discharge figure is explicitly labelled as **modelled discharge (GloFAS via Open-Meteo)**, not physical in-situ gauge observation. Backtest results are strictly against GloFAS reanalysis, never claimed against CWC physical gauges.
2. **Zero Data Leakage:** Features at day $t$ depend exclusively on observations $\le t$. Unit tests (`tests/test_leakage.py`) mathematically prove zero future leakage.
3. **Calibrated Uncertainty Bounds:** Rather than misleading single-point certainty, quantile gradient boosting provides $p_{10}$ and $p_{90}$ prediction ribbons achieving ~75-85% test coverage.
4. **Replay / Hindcast Mode:** Because live river discharge in November is at seasonal low flow, a complete historical hindcast engine allows one-click reproduction of the 3 largest flood peaks during the 2021-2025 out-of-sample test period.
5. **Multilingual Imperative Alerts:** 5-language action-first alerts (Bengali, Hindi, Bhojpuri, Maithili, English) designed for 2-segment UCS-2 SMS compliance ($\le 134$ characters) with Web Speech API audio synthesis.

---

## 2. Out-of-Sample Performance Matrix (Test Period 2021-2025)

Models were trained on **1984-2016**, config-selected on **2017-2020**, refit on **1984-2020** (alongside pre-test Gumbel thresholds fit on 1984-2020), and evaluated strictly out-of-sample on **2021-2025** (1,823 days).

| Station | River | Basin | Horizon | NSE (ML) | NSE (Persistence) | RMSE (m³/s) | MAE (m³/s) | p10-p90 Coverage | Mean Width (m³/s) | Watch CSI | Warning CSI |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | Darakeswar | Rupnarayan Basin (WB) | t+1d | **0.900** | 0.872 | 31.0 | 7.0 | 78.1% | 36.3 | 0.59 | 0.38 |
| **Darakeswar at Arambagh** | Darakeswar | Rupnarayan Basin (WB) | t+2d | **0.790** | 0.665 | 45.0 | 10.9 | 78.8% | 44.6 | 0.43 | 0.00 |
| **Darakeswar at Arambagh** | Darakeswar | Rupnarayan Basin (WB) | t+3d | **0.696** | 0.519 | 54.1 | 13.9 | 76.9% | 39.9 | 0.28 | 0.00 |
| **Damodar near Udaynarayanpur** | Damodar | Lower Damodar (WB) | t+1d | **0.971** | 0.976 | 69.0 | 18.1 | 79.0% | 171.9 | 0.94 | 0.65 |
| **Damodar near Udaynarayanpur** | Damodar | Lower Damodar (WB) | t+2d | **0.935** | 0.929 | 102.1 | 30.8 | 78.9% | 205.3 | 0.88 | 0.25 |
| **Damodar near Udaynarayanpur** | Damodar | Lower Damodar (WB) | t+3d | **0.899** | 0.876 | 127.8 | 41.2 | 76.4% | 194.7 | 0.85 | 0.03 |
| **Kosi near Kursela** | Kosi | Kosi Basin (Bihar) | t+1d | **0.999** | 0.997 | 572.1 | 254.7 | 83.7% | 4954.7 | 0.96 | 0.80 |
| **Kosi near Kursela** | Kosi | Kosi Basin (Bihar) | t+2d | **0.995** | 0.989 | 1103.1 | 493.2 | 84.7% | 9489.3 | 0.90 | 0.65 |
| **Kosi near Kursela** | Kosi | Kosi Basin (Bihar) | t+3d | **0.989** | 0.977 | 1601.2 | 741.9 | 82.8% | 7520.8 | 0.85 | 0.47 |
| **Gandak at Hajipur** | Gandak | Gandak Basin (Bihar) | t+1d | **0.998** | 0.996 | 532.9 | 212.7 | 84.0% | 3575.7 | 0.94 | 0.72 |
| **Gandak at Hajipur** | Gandak | Gandak Basin (Bihar) | t+2d | **0.994** | 0.987 | 973.5 | 400.9 | 81.2% | 4502.1 | 0.91 | 0.65 |
| **Gandak at Hajipur** | Gandak | Gandak Basin (Bihar) | t+3d | **0.986** | 0.974 | 1442.9 | 622.5 | 82.0% | 4902.8 | 0.86 | 0.43 |

### Persistence Baseline Analysis
- **At 1-Day Lead Time (t+1d):** Channel inertia makes persistence ($Q_{t+1} \approx Q_t$) strong on Lower Damodar (`0.976` persistence vs `0.971` ML NSE), while ML improves on the flashier Darakeswar (`0.900` vs `0.872`) and slightly edges Kosi (`0.999` vs `0.997`) and Gandak (`0.998` vs `0.996`).
- **At 2-Day and 3-Day Lead Times (t+2d, t+3d):** The ML gradient boosting model beats the persistence baseline across all 4 stations (8/8 station-horizon pairs).
- **Uncertainty Calibration:** Enforcing monotonic bounds ($p_{10} \le \hat{y} \le p_{90}$) yields zero crossing violations and empirical coverage of **76.4% to 84.7%** (and **75.2% to 82.1%** during June–October monsoon months).

---

## 3. Prototype UI Captures

### 3.1 Live Control Room Overview
Interactive Leaflet basin map with snapped river coordinates and live status badges across West Bengal and Bihar:

![Live Overview](screens/live_overview.png)

---

### 3.2 Replay Mode (Hindcast of Test Period Peak)
Hindcast view computing predictions strictly using data up to the selected date, displaying JalSanket ML forecast ribbon, GloFAS ensemble median, and actual post-event outcome:

![Replay Peak Hindcast](screens/replay_peak.png)

---

### 3.3 Multilingual Alert Composer & UCS-2 Segment Meter
Multi-lingual action-first alert authoring with real-time UCS-2 SMS segment counting (strictly $\le 134$ characters), browser Web Speech API voice preview, and simulated audit log:

![Alert Composer](screens/alert_composer.png)

---

### 3.4 Multi-Year Backtest Peak Hydrographs
Historical backtest hydrographs across the 3 largest flood peaks during the 2021-2025 out-of-sample period:

![Damodar Hydrograph](screens/peak_hydrographs_damodar_udaynarayanpur.png)
![Darakeswar Hydrograph](screens/peak_hydrographs_darakeswar_arambagh.png)
![Kosi Hydrograph](screens/peak_hydrographs_kosi_kursela.png)
![Gandak Hydrograph](screens/peak_hydrographs_gandak_hajipur.png)

---

## 4. Known Limitations & Technical Realities

1. **GloFAS Grid Resolution (~5 km):** GloFAS v4 operates at ~0.05° spatial resolution. Localized embankment breach dynamics and intra-village micro-topography cannot be resolved by global hydrologic models.
2. **Dam Gate Regulations:** Discharges on the Damodar are artificially regulated by Damodar Valley Corporation (DVC) reservoirs (Maithon, Panchet, Durgapur Barrage). Unannounced gate releases can cause a rapid hydrograph jump that cannot be anticipated purely by rainfall routing.
3. **Absence of Real-time CWC Gauge Telemetry:** Central Water Commission gauge telemetry is currently unintegrated. Thresholds are model-relative Gumbel return levels.
4. **TRAI DLT SMS Regulation:** Commercial SMS broadcast in India strictly mandates registration under TRAI's Distributed Ledger Technology (DLT) framework. Real carrier delivery is stubbed for Phase 2.

---

## 5. What Was Simplified or Deferred

1. **Sentinel-1 SAR Radar Flood Extent Inundation Mapping:** Deferred to Phase 2. Presented on an honest "Roadmap" card rather than fabricating fake synthetic inundation layers on the map.
2. **Audio Voice Synthesis for Bhojpuri and Maithili:** Browsers do not provide native `bho-IN` or `mai-IN` SpeechSynthesis voices. In accordance with specifications, they gracefully fall back to `hi-IN` with an explicit on-screen advisory banner.
3. **SMS Delivery Providers:** Twilio and MSG91 adapters are provided as clean stubs behind environment variables; default execution uses `MockProvider` to maintain an in-memory and persistent JSON audit trail.
