# JalSanket Model Card (v3): Last-Mile Flood Communication Layer

> [!IMPORTANT]
> **Positioning & Honesty in Hydrology:**
> - **Last-Mile Layer Only:** JalSanket is **not** a better flood forecast and does not compete with CWC, state water departments, IMD, or Google flood forecasts. It combines open and official signals, ties river corridors to villages, and delivers plain-language, human-approved community alerts.
> - **Modelled Reanalysis Inputs:** All discharge figures below use **Copernicus GloFAS v4 via Open-Meteo** (~5 km grid, non-null starting `1997-01-01`), not physical CWC gauge readings.
> - **Data Window & Protocol:** Backtested by strict **Walk-Forward (`2010–2026`)** against GloFAS reanalysis (`scikit-learn 1.7.2` production retrain `1997-01-01`–`2026-12-04`). Headline metrics live in [docs/CLAIMS.md](CLAIMS.md).

---

## 1. System Overview & Evaluation Protocol (`ml/config.py`)
- **Targets & Formulations Compared:** Direct log discharge $\ln(Q_{t+h} + 10^{-3})$ vs residual log change $\ln(Q_{t+h} + 10^{-3}) - \ln(Q_t + 10^{-3})$ at $h \in \{1, 2, 3\}$ days (`HistGradientBoostingRegressor` point + quantiles $\alpha \in \{0.1, 0.5, 0.9\}$).
- **Features (31 Causal Features $\le t$):** Original 21 discharge/rainfall lags, rolling windows, DOY harmonics + snapped upstream basin channel discharge (`ml/config.py`), multi-day rain sums (`rain_roll_5`, `rain_roll_30`), causal `api_decay`, ERA5 surface soil moisture (`soil_moisture_0_to_7cm`), and `is_monsoon` flag.
- **Baselines Next to Every Score:** Direct Persistence ($Q(t)$) and Ridge ARX linear regression on standardized causal features.
- **Selected Config (Chosen by Aggregate Walk-Forward 2010–2026 NSE):** `window=all_history`, `formulation=direct`.
- **Production Gumbel Thresholds (`1997-01-01` to `2026-12-04`):**
  *(Per-fold Walk-Forward evaluation fits Gumbel thresholds strictly on rows `< test_year-01-01`.)*

| Station | Snapped Lat, Lon | Watch (2-yr) | Warning (5-yr) | Danger (20-yr) | 24h Surge |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `22.925, 87.725` | `497.0 m³/s` | `772.0 m³/s` | `1,128.7 m³/s` | `+74.5 m³/s` |
| **Damodar near Udaynarayanpur** | `22.725, 87.875` | `1,372.1 m³/s` | `2,174.9 m³/s` | `3,216.2 m³/s` | `+205.8 m³/s` |
| **Kosi near Kursela** | `25.475, 87.275` | `49,303.8 m³/s` | `58,516.0 m³/s` | `71,095.7 m³/s` | `+7,395.6 m³/s` |
| **Gandak at Hajipur** | `25.625, 85.125` | `39,163.2 m³/s` | `47,231.1 m³/s` | `57,696.7 m³/s` | `+5,874.5 m³/s` |

---

## 2. Training-Window & Formulation Selection (Walk-Forward `2010–2026`)

| Formulation | Training Window | Mean WF NSE (ML) | Mean WF NSE (Persist) | Mean WF NSE (Ridge ARX) | Mean WF RMSE (m³/s) |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `direct` | `all_history` **(Winner)** | **0.9400** | 0.9059 | -102.0232 | 551.69 |
| `direct` | `last_20y` | **0.9399** | 0.9059 | -135.0505 | 550.51 |
| `direct` | `last_10y` | **0.9331** | 0.9059 | -511.9498 | 572.31 |
| `direct` | `all_recency_weighted` | **0.9391** | 0.9059 | -127.6010 | 550.47 |
| `residual` | `all_history` | **0.9380** | 0.9059 | 0.7456 | 453.68 |
| `residual` | `last_20y` | **0.9381** | 0.9059 | 0.6536 | 452.47 |
| `residual` | `last_10y` | **0.9360** | 0.9059 | -3.4148 | 465.63 |
| `residual` | `all_recency_weighted` | **0.9379** | 0.9059 | 0.7004 | 450.99 |

*(Note: Direct Ridge linear extrapolation in raw log space produces extreme exponential spikes on outlier floods (`NSE < 0`), whereas residual Ridge remains stable (`0.65–0.75` NSE) and residual HGBR sharply reduces extreme-flood RMSE across large Himalayan basins while direct HGBR holds slightly higher aggregate mean NSE.)*

---

## 3. Primary Evaluation: Walk-Forward (`2010–2026`, 17 Years)

### 3A. All-Days Accuracy & Quantile Uncertainty (`crossing_violations = 0`)

| Station | Horizon | NSE (ML) | NSE (Persist) | NSE (Ridge) | RMSE (m³/s) | MAE (m³/s) | p10–p90 Cov. | Mean Width (m³/s) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `t+1d` | **0.9307** | 0.8892 | -155.8365 | 21.9 | 4.5 | 84.4% | 41.9 |
| **Darakeswar at Arambagh** | `t+2d` | **0.8052** | 0.7019 | -111.9960 | 36.7 | 8.3 | 81.3% | 43.6 |
| **Darakeswar at Arambagh** | `t+3d` | **0.7121** | 0.5657 | -62.3738 | 44.6 | 11.4 | 80.3% | 44.3 |
| **Damodar near Udaynarayanpur** | `t+1d` | **0.9850** | 0.9775 | -154.3189 | 40.5 | 10.9 | 84.5% | 173.9 |
| **Damodar near Udaynarayanpur** | `t+2d` | **0.9619** | 0.9312 | -374.3391 | 64.7 | 19.9 | 82.8% | 179.3 |
| **Damodar near Udaynarayanpur** | `t+3d` | **0.9247** | 0.8798 | -370.8460 | 90.9 | 30.2 | 81.3% | 183.7 |
| **Kosi near Kursela** | `t+1d` | **0.9983** | 0.9970 | 0.9167 | 629.9 | 223.1 | 84.5% | 8547.6 |
| **Kosi near Kursela** | `t+2d` | **0.9946** | 0.9890 | 0.8944 | 1115.3 | 452.6 | 82.4% | 7659.3 |
| **Kosi near Kursela** | `t+3d` | **0.9884** | 0.9779 | 0.8799 | 1638.9 | 697.2 | 80.6% | 7115.6 |
| **Gandak at Hajipur** | `t+1d` | **0.9974** | 0.9968 | 0.9203 | 631.5 | 194.0 | 86.2% | 6941.0 |
| **Gandak at Hajipur** | `t+2d` | **0.9939** | 0.9882 | 0.9136 | 962.3 | 360.3 | 83.6% | 6335.8 |
| **Gandak at Hajipur** | `t+3d` | **0.9881** | 0.9762 | 0.9068 | 1343.2 | 540.9 | 80.8% | 5872.8 |

### 3B. Monsoon Season (June–October) & Threshold Skill (Against Per-Fold Causal Gumbel)

| Station | Horizon | Jun–Oct ML NSE | Jun–Oct Persist NSE | Jun–Oct Ridge NSE | Jun–Oct RMSE | Jun–Oct Cov. | Watch POD/FAR/CSI | Warning POD/FAR/CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `t+1d` | **0.9068** | 0.8516 | -219.2924 | 33.0 | 83.8% | 0.68 / 0.05 / 0.66 | 0.00 / 0.00 / 0.00 |
| **Darakeswar at Arambagh** | `t+2d` | **0.7384** | 0.5990 | -158.0190 | 55.2 | 82.7% | 0.18 / 0.29 / 0.17 | 0.00 / 0.00 / 0.00 |
| **Darakeswar at Arambagh** | `t+3d` | **0.6112** | 0.4142 | -88.3525 | 67.3 | 82.1% | 0.00 / 0.00 / 0.00 | 0.00 / 0.00 / 0.00 |
| **Damodar near Udaynarayanpur** | `t+1d` | **0.9804** | 0.9710 | -210.9790 | 61.2 | 85.0% | 0.81 / 0.01 / 0.81 | 0.42 / 0.38 / 0.33 |
| **Damodar near Udaynarayanpur** | `t+2d` | **0.9502** | 0.9104 | -512.5175 | 97.4 | 84.9% | 0.73 / 0.07 / 0.69 | 0.17 / 0.00 / 0.17 |
| **Damodar near Udaynarayanpur** | `t+3d` | **0.9006** | 0.8425 | -508.9815 | 137.4 | 82.2% | 0.61 / 0.14 / 0.55 | 0.00 / 0.00 / 0.00 |
| **Kosi near Kursela** | `t+1d` | **0.9962** | 0.9933 | 0.8166 | 967.8 | 84.0% | 0.94 / 0.03 / 0.92 | 0.66 / 0.19 / 0.57 |
| **Kosi near Kursela** | `t+2d` | **0.9880** | 0.9757 | 0.7657 | 1713.5 | 81.7% | 0.84 / 0.07 / 0.79 | 0.27 / 0.20 / 0.26 |
| **Kosi near Kursela** | `t+3d` | **0.9740** | 0.9508 | 0.7323 | 2516.1 | 80.0% | 0.69 / 0.10 / 0.64 | 0.16 / 0.22 / 0.15 |
| **Gandak at Hajipur** | `t+1d` | **0.9946** | 0.9935 | 0.8406 | 971.9 | 85.3% | 0.96 / 0.03 / 0.93 | 0.67 / 0.23 / 0.56 |
| **Gandak at Hajipur** | `t+2d` | **0.9875** | 0.9761 | 0.8263 | 1480.4 | 82.9% | 0.91 / 0.08 / 0.84 | 0.42 / 0.21 / 0.38 |
| **Gandak at Hajipur** | `t+3d` | **0.9756** | 0.9516 | 0.8116 | 2066.4 | 78.9% | 0.79 / 0.10 / 0.73 | 0.20 / 0.31 / 0.18 |

### 3C. Flood Episode Evaluation (Event Runs `>= Fold Watch`)

| Station | Horizon | Episodes | Hit Episodes | Event Hit Rate | False Alarm Clusters | Mean Lead Days Before Peak |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `t+1d` | 11 | 9 | 81.8% | 1 | 1.11 |
| **Darakeswar at Arambagh** | `t+2d` | 11 | 5 | 45.5% | 2 | 1.2 |
| **Darakeswar at Arambagh** | `t+3d` | 11 | 0 | 0.0% | 0 | N/A |
| **Damodar near Udaynarayanpur** | `t+1d` | 16 | 12 | 75.0% | 0 | 3.83 |
| **Damodar near Udaynarayanpur** | `t+2d` | 16 | 13 | 81.2% | 3 | 4.38 |
| **Damodar near Udaynarayanpur** | `t+3d` | 16 | 14 | 87.5% | 10 | 3.86 |
| **Kosi near Kursela** | `t+1d` | 22 | 22 | 100.0% | 5 | 4.73 |
| **Kosi near Kursela** | `t+2d` | 22 | 21 | 95.5% | 12 | 5.62 |
| **Kosi near Kursela** | `t+3d` | 22 | 18 | 81.8% | 12 | 6.22 |
| **Gandak at Hajipur** | `t+1d` | 20 | 20 | 100.0% | 6 | 6.35 |
| **Gandak at Hajipur** | `t+2d` | 20 | 20 | 100.0% | 15 | 7.05 |
| **Gandak at Hajipur** | `t+3d` | 20 | 18 | 90.0% | 17 | 7.67 |

### 3D. Per-Year Weakest vs. Strongest Stability (`2010–2026`)
- **Darakeswar at Arambagh**: `t+1d` weakest year `2024` (NSE `0.853` vs Persist `0.800`), strongest `2012` (`0.987`); `t+3d` weakest `2013` (`0.432`).
- **Damodar near Udaynarayanpur**: `t+1d` weakest year `2024` (NSE `0.961` vs Persist `0.963`), strongest `2012` (`0.998`); `t+3d` weakest `2010` (`0.787`).
- **Kosi near Kursela**: `t+1d` weakest year `2011` (NSE `0.991` vs Persist `0.998`), strongest `2018` (`1.000`); `t+3d` weakest `2019` (`0.979`).
- **Gandak at Hajipur**: `t+1d` weakest year `2011` (NSE `0.989` vs Persist `0.998`), strongest `2018` (`1.000`); `t+3d` weakest `2011` (`0.977`).

---

## 4. Supplementary Evaluation: Leave-One-Year-Out (`1998–2026`, `±14d` Buffer)
*Supplementary only: non-held-out training pool includes years later than the held-out year.*

| Station | Horizon | LOYO NSE (ML) | LOYO NSE (Persist) | LOYO NSE (Ridge) | LOYO RMSE (m³/s) | p10–p90 Cov. | Watch / Warn CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `t+1d` | **0.9206** | 0.8781 | -132.9467 | 22.6 | 85.9% | 0.56 / 0.00 |
| **Darakeswar at Arambagh** | `t+2d` | **0.7935** | 0.6777 | -73.0326 | 36.4 | 84.0% | 0.14 / 0.00 |
| **Darakeswar at Arambagh** | `t+3d` | **0.6871** | 0.5204 | -37.1122 | 44.8 | 81.9% | 0.00 / 0.00 |
| **Damodar near Udaynarayanpur** | `t+1d` | **0.9689** | 0.9646 | -145.0672 | 58.4 | 85.4% | 0.80 / 0.23 |
| **Damodar near Udaynarayanpur** | `t+2d` | **0.9390** | 0.8964 | -562.3240 | 81.8 | 83.3% | 0.61 / 0.00 |
| **Damodar near Udaynarayanpur** | `t+3d` | **0.8976** | 0.8282 | -571.5814 | 105.9 | 81.9% | 0.44 / 0.00 |
| **Kosi near Kursela** | `t+1d` | **0.9989** | 0.9968 | 0.9341 | 467.4 | 85.0% | 0.87 / 0.51 |
| **Kosi near Kursela** | `t+2d` | **0.9956** | 0.9884 | 0.9187 | 954.1 | 83.9% | 0.71 / 0.32 |
| **Kosi near Kursela** | `t+3d` | **0.9897** | 0.9768 | 0.9067 | 1453.9 | 81.8% | 0.60 / 0.14 |
| **Gandak at Hajipur** | `t+1d` | **0.9987** | 0.9966 | 0.9169 | 404.0 | 85.4% | 0.91 / 0.61 |
| **Gandak at Hajipur** | `t+2d` | **0.9958** | 0.9876 | 0.9081 | 734.1 | 84.3% | 0.83 / 0.31 |
| **Gandak at Hajipur** | `t+3d` | **0.9905** | 0.9750 | 0.8980 | 1110.2 | 82.3% | 0.73 / 0.18 |

---

## 5. Warning-Level Event Diagnostics & Detection Methods (Walk-Forward `2010–2026`)

### 5A. Root-Cause Diagnosis of Missed Darakeswar Warning Peaks
In Walk-Forward `2010–2026` evaluation, median regression (`p50`) missed **4/4** `Warning` (`>= 5-yr`) episodes on **Darakeswar at Arambagh** (`docs/screens/warning_diag_darakeswar_arambagh.png`), while catching `4/4` on Damodar, `6/6` on Kosi, and `6/6` on Gandak within the episode issue window:

| Station | Peak Date | Peak Flow (m³/s) | Fold Warn (m³/s) | 24h Jump (m³/s) | Rise-Window Rain | Max `p50` / `p90` Pred | `p50` / `p90` Caught? | Primary Diagnosis |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Darakeswar at Arambagh** | `2011-06-18` | 917.3 | 780.6 | +443.0 (1.93x) | 209.3 mm | 596.0 / **788.5** | No / Yes | `median_damping_below_5yr_threshold` |
| **Darakeswar at Arambagh** | `2013-10-26` | 860.0 | 786.1 | +332.5 (1.63x) | 211.2 mm | 633.9 / **783.2** | No / No | `median_damping_below_5yr_threshold` |
| **Darakeswar at Arambagh** | `2021-09-22` | 786.0 | 752.8 | +238.8 (1.44x) | 127.0 mm | 679.5 / **811.9** | No / Yes | `median_damping_below_5yr_threshold` |
| **Darakeswar at Arambagh** | `2024-09-17` | 1311.2 | 737.7 | +208.1 (3.02x) | 185.1 mm | 641.2 / **754.4** | No / Yes | `sudden_multi_fold_surge_or_unseen_future_rain` |

- **Why Darakeswar Missed Under `p50`:** Darakeswar drains steep Chota Nagpur lateritic slopes into the flat Arambagh/Hooghly floodplain ([CWC](https://cwc.gov.in/)). Multi-day storms (`127–211 mm` over the rise window) produce sudden `+208` to `+443 m³/s` 24-hour jumps largely invisible before storm rainfall begins (`t+2d..t+3d`). Even after rising starts (`434–547 m³/s`), tree-leaf median averaging (`p50`) damps peaks to `596–680 m³/s` (`10–24%` below the `738–786 m³/s` Warning line), whereas the upper quantile **`p90` (`754–812 m³/s`) catches 3/4** (`2011-06-18`, `2021-09-22`, `2024-09-17`), missing only `2013-10-26` by `2.9 m³/s`.
- **Why Damodar 3-Day CSI Drops Despite Reservoir Catchment:** Lower Damodar flows at Udaynarayanpur are regulated by Maithon, Panchet, and Durgapur Barrage operations ([DVC](https://www.dvc.gov.in/) / [CWC](https://cwc.gov.in/)). Unannounced gate releases cannot be inferred from daily catchment rainfall 2–3 days ahead.

### 5B. Walk-Forward Comparison Across Warning Detection Strategies (`17 Monsoon Seasons`)

| Station | Detection Method | Episode Hit Rate | False Alarms / Season | Mean Lead (d) | Daily 3d CSI |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | Median (`p50 >= Warn`) | 0/4 (0.0%) | 0.00 | N/A | 0.000 |
| **Darakeswar at Arambagh** | Upper Quantile (`p90 >= Warn`) | 3/4 (75.0%) | 0.18 | 1.33 | 0.188 |
| **Darakeswar at Arambagh** | High-Flow Weighted `p50` | 0/4 (0.0%) | 0.00 | N/A | 0.000 |
| **Darakeswar at Arambagh** | Calibrated Clf (`p >= 0.15`) | 2/4 (50.0%) | 0.41 | 1.0 | 0.069 |
| **Damodar near Udaynarayanpur** | Median (`p50 >= Warn`) | 4/4 (100.0%) | 0.18 | 1.5 | 0.217 |
| **Damodar near Udaynarayanpur** | Upper Quantile (`p90 >= Warn`) | 4/4 (100.0%) | 0.47 | 1.75 | 0.324 |
| **Damodar near Udaynarayanpur** | High-Flow Weighted `p50` | 4/4 (100.0%) | 0.18 | 1.5 | 0.360 |
| **Damodar near Udaynarayanpur** | Calibrated Clf (`p >= 0.20`) | 3/4 (75.0%) | 0.71 | 1.67 | 0.113 |
| **Kosi near Kursela** | Median (`p50 >= Warn`) | 6/6 (100.0%) | 0.18 | 2.67 | 0.460 |
| **Kosi near Kursela** | Upper Quantile (`p90 >= Warn`) | 6/6 (100.0%) | 0.24 | 3.17 | 0.612 |
| **Kosi near Kursela** | High-Flow Weighted `p50` | 6/6 (100.0%) | 0.18 | 2.67 | 0.508 |
| **Kosi near Kursela** | Calibrated Clf (`p >= 0.15`) | 4/6 (66.7%) | 1.24 | 4.0 | 0.199 |
| **Gandak at Hajipur** | Median (`p50 >= Warn`) | 6/6 (100.0%) | 0.29 | 3.5 | 0.513 |
| **Gandak at Hajipur** | Upper Quantile (`p90 >= Warn`) | 6/6 (100.0%) | 0.82 | 4.5 | 0.482 |
| **Gandak at Hajipur** | High-Flow Weighted `p50` | 6/6 (100.0%) | 0.24 | 3.83 | 0.506 |
| **Gandak at Hajipur** | Calibrated Clf (`p >= 0.40`) | 3/6 (50.0%) | 0.35 | 1.33 | 0.102 |

### 5C. Calibrated Classifier Probability Threshold Trade-Off Table (`2010–2026` Walk-Forward)
*Operating points selected strictly by pooled Walk-Forward `Episode F1` subject to `<= 1.5` false alarms/season (never tuned on 2026 alone).*

| Station | Prob Threshold | Hit Rate (Episodes) | False Alarms / Season | Mean Lead (d) | Daily 3d CSI |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `0.05` | 75.0% (3/4) | 3.00 | 1.67 | 0.035 |
| **Darakeswar at Arambagh** | `0.10` | 75.0% (3/4) | 1.53 | 1.67 | 0.060 |
| **Darakeswar at Arambagh** | `0.15` **(WF Pick)** | 50.0% (2/4) | 0.41 | 1.0 | 0.069 |
| **Darakeswar at Arambagh** | `0.20` | 25.0% (1/4) | 0.24 | 1.0 | 0.050 |
| **Darakeswar at Arambagh** | `0.30` | 25.0% (1/4) | 0.12 | 1.0 | 0.059 |
| **Darakeswar at Arambagh** | `0.40` | 0.0% (0/4) | 0.00 | N/A | 0.000 |
| **Darakeswar at Arambagh** | `0.50` | 0.0% (0/4) | 0.00 | N/A | 0.000 |
| **Damodar near Udaynarayanpur** | `0.05` | 100.0% (4/4) | 1.65 | 2.5 | 0.081 |
| **Damodar near Udaynarayanpur** | `0.10` | 100.0% (4/4) | 1.65 | 2.0 | 0.081 |
| **Damodar near Udaynarayanpur** | `0.15` | 75.0% (3/4) | 1.65 | 1.67 | 0.067 |
| **Damodar near Udaynarayanpur** | `0.20` **(WF Pick)** | 75.0% (3/4) | 0.71 | 1.67 | 0.113 |
| **Damodar near Udaynarayanpur** | `0.30` | 75.0% (3/4) | 0.71 | 1.67 | 0.113 |
| **Damodar near Udaynarayanpur** | `0.40` | 75.0% (3/4) | 0.82 | 1.67 | 0.118 |
| **Damodar near Udaynarayanpur** | `0.50` | 75.0% (3/4) | 0.82 | 1.67 | 0.118 |
| **Kosi near Kursela** | `0.05` | 83.3% (5/6) | 3.12 | 4.4 | 0.142 |
| **Kosi near Kursela** | `0.10` | 83.3% (5/6) | 1.65 | 4.4 | 0.202 |
| **Kosi near Kursela** | `0.15` **(WF Pick)** | 66.7% (4/6) | 1.24 | 4.0 | 0.199 |
| **Kosi near Kursela** | `0.20` | 33.3% (2/6) | 1.06 | 7.0 | 0.215 |
| **Kosi near Kursela** | `0.30` | 33.3% (2/6) | 0.59 | 6.5 | 0.317 |
| **Kosi near Kursela** | `0.40` | 33.3% (2/6) | 0.47 | 6.5 | 0.293 |
| **Kosi near Kursela** | `0.50` | 33.3% (2/6) | 0.47 | 6.5 | 0.301 |
| **Gandak at Hajipur** | `0.05` | 83.3% (5/6) | 1.94 | 5.4 | 0.166 |
| **Gandak at Hajipur** | `0.10` | 83.3% (5/6) | 1.53 | 5.2 | 0.177 |
| **Gandak at Hajipur** | `0.15` | 83.3% (5/6) | 1.29 | 5.2 | 0.215 |
| **Gandak at Hajipur** | `0.20` | 83.3% (5/6) | 1.12 | 4.0 | 0.169 |
| **Gandak at Hajipur** | `0.30` | 50.0% (3/6) | 0.76 | 1.33 | 0.094 |
| **Gandak at Hajipur** | `0.40` **(WF Pick)** | 50.0% (3/6) | 0.35 | 1.33 | 0.102 |
| **Gandak at Hajipur** | `0.50` | 33.3% (2/6) | 0.18 | 1.0 | 0.071 |

- **Honest Scientific Finding:** Because `>= 5-yr` Warning events occur on `< 0.5%` of days, collapsing flow magnitudes into binary `0/1` classifier labels discards magnitude trend information near the threshold and loses to quantile/weighted regression at tolerable false-alarm budgets. **`p90` upper-bound triggering** improves Darakeswar episode detection from **0/4 (0%) to 3/4 (75%)** at **0.18 false alarms/season** (`3` false-alarm clusters over 17 seasons) and improves Kosi `3d CSI` from **0.460 to 0.612** (`0.24 FA/yr`). **High-flow sample weighting** lifts Damodar `3d CSI` (`0.217 -> 0.360`) and trims Gandak false alarms (`0.29 -> 0.24 FA/yr`).
- **Mandatory Darakeswar Lower-Confidence Disclosure:** Because Darakeswar multi-day Warning skill remains low-confidence (`p50` `0/4`; `p90` daily `3d CSI = 0.188`, `2013-10-26` still missed), the UI explicitly displays a **Lower-Confidence Notice** on Darakeswar advising users to follow [CWC](https://cwc.gov.in/) / [IMD](https://mausam.imd.gov.in/) notices during monsoon downpours.

### 5D. Phase 1 Calibrated Exceedance Reliability & Pooled Regional Comparison (`docs/screens/reliability_warning.png`)
Evaluated strictly across the same 17 Walk-Forward folds (`ml/exceedance.py`), comparing per-station isotonic Watch/Warning exceedance calibration against a single pooled regional `HistGradientBoostingClassifier` with categorical `station_idx` embedding:

| Station | Watch Brier | Warning Brier | Regional Pick (`thr`) | Regional Warn Episodes (FA/yr) | Regional 3d CSI |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Darakeswar at Arambagh** | `0.00584` | `0.00217` | `0.30` | 2/4 (0.06/yr FA) | `0.062` |
| **Damodar near Udaynarayanpur** | `0.00723` | `0.00560` | `0.40` | 3/4 (0.00/yr FA) | `0.200` |
| **Kosi near Kursela** | `0.01142` | `0.00745` | `0.40` | 3/6 (0.18/yr FA) | `0.258` |
| **Gandak at Hajipur** | `0.01042` | `0.01142` | `0.40` | 5/6 (0.12/yr FA) | `0.254` |

- **Honest Result:** Neither the pooled regional classifier (`2/4` Darakeswar, `3/4` Damodar, `3/6` Kosi, `5/6` Gandak) nor per-station calibrated binary classifiers beat the quantile **`p90`** trigger at acceptable false-alarm rates, so `p90` + honest lower-confidence banners remain the primary operational warning signal.

---

## 6. Honest Assessment & Limitations
1. **Persistence at 1-Day Lead:** On `Damodar near Udaynarayanpur` (regulated by Maithon/Panchet/Durgapur [DVC](https://www.dvc.gov.in/) barrages), `t+1d` channel inertia makes persistence close (`0.985` vs `0.978` NSE), and gate openings remain unobservable from rainfall alone.
2. **Dam Regimes Predate 1984:** Major barrages on Damodar (1955–1959), Kosi (1963), and Gandak (1969) predate GloFAS v4's `1997–2026` record.
3. **No Physical Gauge Telemetry Yet:** Official [CWC Flood Forecasting](https://ffs.india-water.gov.in/) comparison remains scheduled for the 2027 validation phase.

---

## Appendix A: Previous Method (Legacy Split `1984–2016 / 2017–2020 / 2021–2025`)
*Preserved verbatim from v1 (`models/model_metrics.json` prior to Rule 4 re-architecture; note v1 included constant backfilled `1984–1996` pre-GloFAS rows).*

| Station | Horizon | Legacy ML NSE | Legacy Persist NSE | Legacy RMSE (m³/s) | Legacy Cov. | Watch / Warn CSI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Darakeswar at Arambagh | `t+1d` | 0.900 | 0.872 | 31.0 | 78.7% | 0.60 / 0.50 |
| Darakeswar at Arambagh | `t+2d` | 0.791 | 0.665 | 44.8 | 77.5% | 0.40 / 0.00 |
| Darakeswar at Arambagh | `t+3d` | 0.696 | 0.519 | 54.1 | 75.5% | 0.32 / 0.00 |
| Damodar near Udaynarayanpur | `t+1d` | 0.971 | 0.976 | 68.5 | 81.6% | 0.94 / 0.64 |
| Damodar near Udaynarayanpur | `t+2d` | 0.939 | 0.929 | 99.1 | 77.7% | 0.90 / 0.30 |
| Damodar near Udaynarayanpur | `t+3d` | 0.900 | 0.876 | 127.2 | 77.7% | 0.85 / 0.05 |
| Kosi near Kursela | `t+1d` | 0.999 | 0.997 | 563.1 | 83.3% | 0.97 / 0.79 |
| Kosi near Kursela | `t+2d` | 0.995 | 0.989 | 1104.8 | 84.2% | 0.90 / 0.62 |
| Kosi near Kursela | `t+3d` | 0.989 | 0.977 | 1602.7 | 82.8% | 0.84 / 0.48 |
| Gandak at Hajipur | `t+1d` | 0.998 | 0.996 | 532.0 | 83.5% | 0.94 / 0.72 |
| Gandak at Hajipur | `t+2d` | 0.994 | 0.987 | 970.2 | 81.3% | 0.92 / 0.65 |
| Gandak at Hajipur | `t+3d` | 0.986 | 0.974 | 1461.3 | 82.8% | 0.85 / 0.43 |
