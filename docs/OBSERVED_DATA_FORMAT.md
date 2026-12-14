# Observed Gauge & Discharge CSV Format (`data/observed/*.csv`)

JalSanket never fabricates or interpolates large missing gaps in physical river observations. Place official CSV exports from the **Central Water Commission (CWC)**, **Bihar WRD**, or **West Bengal I&WD** in `data/observed/` or upload via `POST /api/observed/import`.

## Supported CSV Columns
| Column | Required | Description | Allowed Values |
| :--- | :---: | :--- | :--- |
| `date` | Yes | Observation date | `YYYY-MM-DD` |
| `station_id` | Yes | JalSanket station mapping | `darakeswar_arambagh`, `damodar_udaynarayanpur`, `kosi_kursela`, `gandak_hajipur` |
| `discharge_val` | One of Q/stage | Observed river discharge | numeric |
| `discharge_unit` | No | Discharge unit | `m3s` / `cumec` (default), `cusec` / `cfs` (`* 0.0283168466`) |
| `stage_val` | One of Q/stage | Observed water level / gauge height | numeric |
| `stage_unit` | No | Stage unit | `m` (default), `cm` (`* 0.01`), `ft` (`* 0.3048`) |
| `quality_flag` | No | Agency QC status | `good`, `provisional`, `verified` kept; `missing`/`suspect` skipped |
| `source` | No | Bulletin / ledger citation | e.g. `CWC Daily Hydrograph Export` |
