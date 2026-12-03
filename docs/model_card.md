# JalSanket Model Card: Flood Discharge Forecasting System

> [!IMPORTANT]
> **Model Attribution and Truth in Hydrology:**
> All river discharge figures in JalSanket are **modelled discharge (GloFAS via Open-Meteo)**, not in-situ gauge observations.
> Model backtests are performed strictly **against GloFAS reanalysis**, never against CWC physical gauges.
> Alert thresholds (Watch, Warning, Danger) are calculated via extreme-value theory (Gumbel distribution) on GloFAS annual maxima.

## 1. System Overview
- **Product**: Machine learning river discharge forecasting at 1, 2, and 3-day horizons for river basins in West Bengal and Bihar.
- **Target Variables**: Log-transformed river discharge $\ln(Q_{t+h} + 10^{-3})$ at horizons $h \in \{1, 2, 3\}$ days.
- **Model Architecture**: Direct multi-step `HistGradientBoostingRegressor` (scikit-learn) with squared-error loss for point predictions, and quantile loss ($\alpha \in \{0.1, 0.5, 0.9\}$) for uncertainty ribbons.
- **Baseline**: Direct Persistence model $\hat{Q}(t+h) = Q(t)$.
- **Data Integrity Guarantee**: Strict leak-free temporal splitting. Training features at day $t$ depend solely on data $\le t$.

## 2. Temporal Splitting Protocol
Temporal splits are used to prevent time-series data leakage:
- **Training Period**: 1984-01-01 to 2016-12-31 (~33 years, 12,053 daily records)
- **Validation Period (Hyperparameter Tuning)**: 2017-01-01 to 2020-12-31 (4 years, 1,461 daily records)
- **Out-of-Sample Test Period (Backtest)**: 2021-01-01 to 2025-12-31 (5 years, 1,826 daily records)

## 3. Station Performance Matrix (Test Period 2021-2025)

### 3A. All Days Performance

| Station | River | Basin | Horizon | NSE (ML) | NSE (Persistence) | RMSE (m³/s) | MAE (m³/s) | p10-p90 Coverage |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | Darakeswar | Rupnarayan-Darakeswar Basin | t+1d | **0.970** | 0.976 | 70.1 | 18.1 | 81.7% |
| **Darakeswar at Arambagh** | Darakeswar | Rupnarayan-Darakeswar Basin | t+2d | **0.942** | 0.928 | 96.5 | 29.4 | 76.5% |
| **Darakeswar at Arambagh** | Darakeswar | Rupnarayan-Darakeswar Basin | t+3d | **0.908** | 0.875 | 121.6 | 39.7 | 75.6% |
| **Damodar near Udaynarayanpur** | Damodar | Lower Damodar Basin | t+1d | **0.971** | 0.976 | 68.5 | 17.9 | 80.3% |
| **Damodar near Udaynarayanpur** | Damodar | Lower Damodar Basin | t+2d | **0.939** | 0.929 | 99.1 | 29.4 | 75.6% |
| **Damodar near Udaynarayanpur** | Damodar | Lower Damodar Basin | t+3d | **0.900** | 0.876 | 127.2 | 40.9 | 75.5% |
| **Kosi near Kursela** | Kosi | Kosi Basin | t+1d | **0.999** | 0.997 | 558.3 | 250.7 | 80.5% |
| **Kosi near Kursela** | Kosi | Kosi Basin | t+2d | **0.995** | 0.989 | 1096.7 | 488.6 | 83.6% |
| **Kosi near Kursela** | Kosi | Kosi Basin | t+3d | **0.989** | 0.977 | 1597.5 | 734.1 | 82.0% |
| **Gandak at Hajipur** | Gandak | Gandak Basin | t+1d | **0.998** | 0.996 | 567.1 | 214.3 | 81.0% |
| **Gandak at Hajipur** | Gandak | Gandak Basin | t+2d | **0.994** | 0.987 | 984.0 | 399.4 | 80.0% |
| **Gandak at Hajipur** | Gandak | Gandak Basin | t+3d | **0.986** | 0.974 | 1468.3 | 619.4 | 81.9% |

### 3B. Monsoon Season Only (June–October) & Flood Event Skill

| Station | Horizon | Jun–Oct NSE (ML) | Jun–Oct NSE (Persist) | Jun–Oct RMSE | Jun–Oct MAE | Watch POD / FAR / CSI | Warning POD / FAR / CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | t+1d | **0.960** | 0.968 | 107.2 | 39.8 | 0.93 / 0.02 / 0.91 | 0.59 / 0.28 / 0.48 |
| **Darakeswar at Arambagh** | t+2d | **0.924** | 0.906 | 147.2 | 63.8 | 0.89 / 0.04 / 0.86 | 0.23 / 0.29 / 0.21 |
| **Darakeswar at Arambagh** | t+3d | **0.878** | 0.834 | 186.0 | 86.8 | 0.82 / 0.04 / 0.79 | 0.00 / 1.00 / 0.00 |
| **Damodar near Udaynarayanpur** | t+1d | **0.962** | 0.968 | 104.8 | 39.2 | 0.94 / 0.01 / 0.93 | 0.55 / 0.20 / 0.48 |
| **Damodar near Udaynarayanpur** | t+2d | **0.920** | 0.907 | 151.3 | 64.1 | 0.88 / 0.04 / 0.85 | 0.18 / 0.43 / 0.16 |
| **Damodar near Udaynarayanpur** | t+3d | **0.867** | 0.835 | 194.7 | 89.5 | 0.79 / 0.05 / 0.76 | 0.00 / 0.00 / 0.00 |
| **Kosi near Kursela** | t+1d | **0.997** | 0.992 | 851.2 | 537.9 | 0.95 / 0.03 / 0.93 | 1.00 / 0.25 / 0.75 |
| **Kosi near Kursela** | t+2d | **0.987** | 0.971 | 1668.8 | 1051.5 | 0.94 / 0.05 / 0.90 | 0.50 / 0.40 / 0.38 |
| **Kosi near Kursela** | t+3d | **0.971** | 0.942 | 2432.7 | 1584.4 | 0.92 / 0.04 / 0.89 | 0.33 / 0.43 / 0.27 |
| **Gandak at Hajipur** | t+1d | **0.995** | 0.992 | 871.2 | 475.5 | 0.98 / 0.02 / 0.96 | 1.00 / 0.32 / 0.68 |
| **Gandak at Hajipur** | t+2d | **0.985** | 0.971 | 1509.4 | 890.0 | 0.95 / 0.04 / 0.91 | 0.92 / 0.33 / 0.63 |
| **Gandak at Hajipur** | t+3d | **0.967** | 0.942 | 2255.7 | 1382.6 | 0.92 / 0.06 / 0.86 | 0.77 / 0.33 / 0.56 |

## 4. Honest Assessment: Model vs Persistence Baseline
In river hydrology, persistence ($Q_{t+h} = Q_t$) is a notoriously strong baseline for short 1-day lead times due to catchment storage and channel routing inertia.

- **1-Day Lead Time (t+1d)**: On Darakeswar at Arambagh (`0.970` vs `0.976` persistence NSE) and Damodar near Udaynarayanpur (`0.971` vs `0.976`), the ML point model **does not beat** persistence on overall NSE during steady baseflow/recession periods, while slightly edging persistence on Kosi (`0.999` vs `0.997`) and Gandak (`0.998` vs `0.996`).
- **2-Day and 3-Day Lead Times (t+2d, t+3d)**: The ML gradient boosting model consistently outperforms the persistence baseline across **all 4 stations** as channel memory decays and cumulative upstream ERA5 rainfall drives hydrological response.
- **Calibrated Uncertainty Bounds**: Quantile regression at $p_{10}$ and $p_{90}$ achieves 75.5%–83.6% empirical coverage across the test period, providing emergency planners with an honest confidence envelope rather than false single-point precision.

## 5. Known Limitations & Roadmap
1. **GloFAS Spatial Resolution**: GloFAS v4 operates at ~0.05° (~5 km) grid resolution. Localized embankment breaches and micro-topography are not resolved.
2. **Dam Operations / Human Regulation**: Discharges from DVC dams (Maithon, Panchet) on the Damodar are artificially regulated. Without real-time dam release telemetry, unannounced dam releases cause model prediction lag.
3. **Absence of Real-time CWC Gauges**: Public CWC telemetry is currently unintegrated. Thresholds are model-relative Gumbel return levels.
4. **Roadmap**: Sentinel-1 Synthetic Aperture Radar (SAR) flood extent inundation mapping is planned for Phase 2.