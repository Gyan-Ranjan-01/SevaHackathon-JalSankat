# Data Sources, Terms & Production Cutover (`docs/DATA_SOURCES.md`)

JalSanket never fabricates hydrological measurements and keeps external data licensing explicit.

| Source | Usage | Licence / Terms | Status in v3 |
|---|---|---|---|
| **Copernicus GloFAS v4 (via Open-Meteo Flood API)** | Prototype river discharge historical reanalysis & 7-day preview | Open-Meteo public tier is **non-commercial only** (max call limits apply); underlying GloFAS data is **CC-BY-4.0** (Copernicus EMS) | Active fallback & prototype source |
| **Copernicus EWDS / CDS Direct Connector** (`app/services/copernicus_client.py`) | Production direct GloFAS/ERA5 retrieval independent of Open-Meteo free tier | **Copernicus / CEMS Data Policy (CC-BY-4.0)** with institutional `CDSAPI_KEY` | Ready behind `COPERNICUS_EWDS_ENABLED=true` |
| **Open-Meteo Weather API / ERA5** | Basin rainfall & forecast precipitation context | Open-Meteo non-commercial / API-key commercial tier; ERA5 under C3S CC-BY-4.0 | Active fallback (`OPEN_METEO_API_KEY` supported) |
| **Official CWC / Bihar FMISC / WB I&W** | Physical river stage gauge heights, danger levels & bulletins | Government public bulletins; automated gauge linkage requires MOU / authorized feed | Manual CSV importer + reference links (`/api/gauges` archive only) |
| **NDMA SACHET CAP 1.2** | Common Alerting Protocol official warnings | Public disaster alert feed | Parser active + ingestion behind `CAP_INGEST_ENABLED=false` |
| **Natural Earth 1:10m** | Offline regional river & coastline base geometry | Public domain (`web/data/regional-map.json`) | Bundled for offline-first map fallback |

## Attribution & Dead-Man's Switch

1. **Stale / Missing Data:** If forecast or rainfall feeds fail or exceed `MAX_FORECAST_AGE_HOURS` (default `36h`), `/api/station/{id}/live` marks `forecast_status: "forecast unavailable"`, `/api/status` marks `data_fresh: false`, UI shows grey status, and non-dry dispatch is blocked (`HTTP 409`).
2. **Production Migration Rule:** Before live field pilots or institutional deployment, provision `CDSAPI_KEY` + `COPERNICUS_EWDS_ENABLED=true` or a licensed Open-Meteo commercial key via `OPEN_METEO_API_KEY`.
