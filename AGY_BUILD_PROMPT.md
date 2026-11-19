# JalSanket: same-day prototype build brief (for Antigravity)

## Your role
Act as a senior ML and hydrology engineer working for a state disaster-management head. Build and deploy a working prototype of JalSanket today. Priority order: correctness and honesty, then working end to end, then polish. No fabricated data, no fabricated metrics, no vague "AI" claims.

## Product in one line
JalSanket turns public river-discharge and rainfall data into village-level, multilingual flood alerts 1-3 days ahead for flood-prone basins in West Bengal and Bihar.

## Non-negotiable rules
1. Every number on screen comes from a live API call or from `model_metrics.json` produced by the training script. If a call fails, show the error and the last cached value with its age. Never invent a fallback value.
2. GloFAS discharge is modelled, not gauge-observed. Label it "modelled discharge (GloFAS via Open-Meteo)" everywhere. Backtest results are "against GloFAS reanalysis", never "against CWC gauges".
3. Features at time t use data up to t only. No future rainfall in training features. Add a unit test that proves it.
4. SMS and voice are simulated by default. Every page footer says: "Prototype for demonstration. Not an official warning. Follow IMD, CWC and State Disaster Management Authority advisories."
5. Do not invent helpline numbers, official thresholds or village exposure. Use only 112 (national emergency). Any other number comes from a config file marked TODO.
6. Report model skill relative to a persistence baseline, even if the model does not beat it. Say so plainly in the Model Card.

## Data sources (no API key, non-commercial use)
- Flood: `https://flood-api.open-meteo.com/v1/flood` with `latitude`, `longitude`, `daily=river_discharge`.
  - History: `start_date`/`end_date` (data from 1984-01-01). These cannot be combined with `past_days` or `forecast_days`.
  - Live: `past_days=60&forecast_days=7` (forecast_days max is 210).
  - Ensemble stats `river_discharge_mean, _median, _max, _min, _p25, _p75` exist for forecasts only, not history.
  - GloFAS v4, about 0.05 degree (~5 km), daily, m3/s. The nearest cell returns the largest river within ~5 km, so coordinates must be snapped (below).
- Rainfall: `https://api.open-meteo.com/v1/forecast` (daily=precipitation_sum, past_days, forecast_days) and `https://archive-api.open-meteo.com/v1/archive` (ERA5, daily=precipitation_sum). Confirm parameter names in the Open-Meteo docs before coding.
- Pull the training history once, store as CSV or parquet in `/data`, commit it. Cache live calls for 30 minutes. Respect fair-use limits.
- Footer attribution: Open-Meteo.com, Copernicus / GloFAS.

## Stations (coordinates approximate, auto-snap)
1. Darakeswar at Arambagh, Hooghly, WB: ~22.88, 87.78
2. Damodar near Udaynarayanpur, Howrah, WB: ~22.65, 87.95
3. Kosi near Kursela, Bihar: ~25.50, 87.20
4. Gandak at Hajipur, Bihar: ~25.69, 85.21

Snap method: sample a 5x5 grid at 0.05 degree spacing around each coordinate, pick the cell with the highest mean 1984-2025 discharge, and write the chosen coordinates to `stations.json`. Plot the snapped points on the map and flag any station whose mean discharge looks too small to be the intended river. Do not trust the approximate coordinates.

## Alert levels (engineered, per station)
Fit a Gumbel (or GEV) distribution to annual maximum discharge 1984-2025. Compute 2-year, 5-year and 20-year return-period discharges.
- Watch: >= 2-year
- Warning: >= 5-year
- Danger: >= 20-year
- Also a "rising fast" flag from the 24-hour change.

Document this in the Model Card as model-relative thresholds to be replaced by CWC danger levels once gauge data access is obtained.

## ML pipeline (Python, scikit-learn, optionally LightGBM)
- Targets: log(discharge) at t+1, t+2, t+3 days. One direct model per horizon.
- Features: discharge lags 0,1,2,3,5,7,14; rolling means 3/7/14; 1-day and 3-day change; ERA5 rainfall at the snapped point (lags 0-3, rolling sums 3/7/14); sin/cos of day of year.
- Models: (a) persistence baseline, (b) gradient-boosting point model, (c) quantile gradient boosting at 0.1, 0.5, 0.9 for uncertainty bands.
- Split by time, never random: train 1984-2016, validation 2017-2020 (tuning), test 2021-2025.
- Metrics per station and horizon, for all days and for June-October only: NSE, RMSE, MAE. Event metrics at the Watch and Warning thresholds: POD, FAR, CSI. Coverage of the 10-90 band.
- Outputs: `model_metrics.json`, `docs/model_card.md`, plots of predicted vs actual for the 3 largest test-period peaks per station, small joblib model files committed to the repo.

## Replay mode (essential)
It is November, so rivers are low and live alerts will mostly not fire. The demo must not depend on a live flood.
- "As-of date" selector limited to the test years, with the 3 largest peaks per station auto-detected and offered as one-click events.
- Recompute the forecast using only data up to the chosen date, then show what actually happened afterwards.
- Label clearly as "Hindcast". Live mode is the default view.

## Live forecast view per station
1. Last 30 days of modelled discharge.
2. GloFAS 7-day forecast: ensemble median with p25-p75 band.
3. JalSanket 1-3 day ML forecast with p10-p90 band.
4. 7-day rainfall forecast bars.
5. Return-period threshold lines.
6. Alert level = highest level implied by the GloFAS median or the JalSanket median over the next 3 days, plus a "Why this level" explanation and the expected crossing window.

## Alerts and languages
- Templates: 3 levels x Bengali, Hindi, Bhojpuri, Maithili (+ English). Placeholders: `{village}`, `{river}`, `{level}`, `{window}`, `{actions}`, `{emergency}`.
- Mark every template and especially Bhojpuri and Maithili as "DRAFT - needs native-speaker review" in the UI and in the templates file.
- Messages are short, imperative, action-first: move livestock, documents and valuables up; move elderly people and children first; go to the designated shelter; do not walk or drive through floodwater; call 112.
- Show an SMS segment counter. Bengali and Devanagari are Unicode (UCS-2): 70 characters for one segment, 67 per segment when concatenated. Keep alerts to 2 segments or fewer.
- Delivery uses an `AlertProvider` interface. `MockProvider` is the default and writes to the alert log. Add Twilio/MSG91 adapter stubs behind environment variables, disabled. Note in the README that real SMS in India needs DLT registration (Phase 2).
- Voice preview with the browser SpeechSynthesis API (bn-IN, hi-IN). Bhojpuri and Maithili fall back to hi-IN with a visible note.
- Alert composer: choose station, choose village from a config demo list (Arambagh, Goghat, Khanakul, Pursurah; Udaynarayanpur, Amta; Kursela, Baltara; Hajipur, Sonepur), preview, "Send (simulated)". Do not claim these villages are verified as flooded or exposed.

## App
- FastAPI backend plus a static frontend (Vite or vanilla, Leaflet map, Chart.js or uPlot). One Docker container.
- Endpoints: `GET /api/stations`, `GET /api/station/{id}/live`, `GET /api/station/{id}/replay?asof=YYYY-MM-DD`, `GET /api/metrics`, `POST /api/alerts/preview`, `GET /api/alerts/log`, `GET /healthz`.
- Screens: Overview (map and station cards), Station detail, Alert composer, Model Card (metrics, method, limitations), About and data sources.
- Design: control-room clarity, mobile-first, under 300 KB gzipped JS for 3G users. Alert levels use colour plus icon plus text, never colour alone. Noto Sans Bengali and Devanagari fonts. UI language switcher EN / Bengali / Hindi. Use the frontend-design skill for a distinctive look, not a template.
- Not today: Sentinel-1 flood mapping. Show a "Roadmap" card only. No fake map layers.

## Repo layout
```
/data              raw history CSVs, stations.json
/ml                fetch.py, features.py, train.py, evaluate.py, thresholds.py
/models            joblib files, model_metrics.json
/app               main.py, services, alerts/templates.json, providers/
/web               frontend
/tests             leakage test, threshold test, template length test, API smoke tests
/docs              model_card.md, prototype_summary.md, screens/
Dockerfile, render.yaml, README.md
```

## Tests and acceptance
- Leakage test: for random t, features use only data <= t.
- Threshold test: return levels are monotonic (2yr < 5yr < 20yr) and finite for all stations.
- Template test: every template renders in all languages and fits in 2 UCS-2 segments.
- API smoke tests for every endpoint, including the failure path when Open-Meteo is unreachable.
- Frontend works on a 360 px wide screen. Lighthouse performance and accessibility above 85.
- README lets a stranger reproduce training with two commands.

## Deploy
Use a Render blueprint (`render.yaml`) or Google Cloud Run with the Dockerfile. Add `/healthz` as the health check. Verify the public URL with curl and confirm live data loads. If account access or credentials are missing, stop and print the exact steps for the user instead of faking a deployment.

## Time-box (assume about 4 hours)
- 0:00-0:30: fetch data, snap stations, plot sanity check.
- 0:30-1:30: features, models, backtest, thresholds, metrics.
- 1:30-2:30: API, live view, replay mode.
- 2:30-3:15: alert templates, composer, simulated delivery.
- 3:15-3:45: Model Card, tests, deploy.
- 3:45-4:00: screenshots and summary.

If behind, cut in this order: voice preview, UI languages, quantile bands, 4th station. Never cut: honest labels, replay mode, metrics, the persistence comparison.

## Final output
1. Deployed URL and repo.
2. `docs/prototype_summary.md` with the real metrics table, limitations and three screenshots in `docs/screens`: live overview, a replay peak, and the alert composer. The team will build prototype.pdf from it.
3. A plain list of anything that did not work or was simplified.
