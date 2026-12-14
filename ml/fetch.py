"""
Data fetcher for JalSanket (v2).
Pulls full historical record (1984-01-01 to DATA_END_DATE) from Open-Meteo for each station:
1. Target checkpoint daily river discharge (GloFAS v4 reanalysis via Open-Meteo Flood API)
2. Upstream channel cell daily river discharge (GloFAS v4 via Open-Meteo Flood API)
3. Daily precipitation sum and surface soil moisture (ERA5 via Open-Meteo Archive API)
"""

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict

import pandas as pd
import requests

from ml.config import DATA_END_DATE, DATA_START_DATE, UPSTREAM_CELLS

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.fetch")

FLOOD_API_URL = "https://flood-api.open-meteo.com/v1/flood"
ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"


def fetch_with_retry(url: str, params: Dict[str, Any], max_retries: int = 5) -> Dict[str, Any]:
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, params=params, timeout=60)
            if resp.status_code == 429:
                wait_sec = 8 * (attempt + 1)
                logger.warning("Rate limited (429). Retrying in %ss...", wait_sec)
                time.sleep(wait_sec)
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as e:
            if attempt == max_retries - 1:
                raise
            wait_sec = 5 * (attempt + 1)
            logger.warning("Error fetching %s: %s. Retrying in %ss...", url, e, wait_sec)
            time.sleep(wait_sec)
    raise RuntimeError(f"Failed to fetch {url} after {max_retries} attempts")


def fetch_station_data(station: Dict[str, Any], output_dir: Path) -> Path:
    st_id = station["id"]
    lat = station["snapped_lat"]
    lon = station["snapped_lon"]
    up_cfg = UPSTREAM_CELLS[st_id]

    logger.info("Fetching %s to %s data for %s...", DATA_START_DATE, DATA_END_DATE, station["name"])

    # 1. Target checkpoint river discharge
    flood_json = fetch_with_retry(
        FLOOD_API_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "daily": "river_discharge",
            "start_date": DATA_START_DATE,
            "end_date": DATA_END_DATE,
        },
    )
    flood_daily = flood_json.get("daily", {})
    df_flood = pd.DataFrame(
        {
            "date": flood_daily.get("time", []),
            "river_discharge": flood_daily.get("river_discharge", []),
        }
    )

    time.sleep(1.5)

    # 2. Upstream channel river discharge
    up_json = fetch_with_retry(
        FLOOD_API_URL,
        {
            "latitude": up_cfg["lat"],
            "longitude": up_cfg["lon"],
            "daily": "river_discharge",
            "start_date": DATA_START_DATE,
            "end_date": DATA_END_DATE,
        },
    )
    up_daily = up_json.get("daily", {})
    df_up = pd.DataFrame(
        {
            "date": up_daily.get("time", []),
            "upstream_discharge": up_daily.get("river_discharge", []),
        }
    )

    time.sleep(1.5)

    # 3. ERA5 rainfall & soil moisture
    rain_json = fetch_with_retry(
        ARCHIVE_API_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "daily": "precipitation_sum,soil_moisture_0_to_7cm_mean",
            "start_date": DATA_START_DATE,
            "end_date": DATA_END_DATE,
        },
    )
    rain_daily = rain_json.get("daily", {})
    df_rain = pd.DataFrame(
        {
            "date": rain_daily.get("time", []),
            "precipitation_sum": rain_daily.get("precipitation_sum", []),
            "soil_moisture_0_to_7cm": rain_daily.get("soil_moisture_0_to_7cm_mean", []),
        }
    )

    # Merge strictly by calendar date
    df_merged = df_flood.merge(df_up, on="date", how="outer").merge(df_rain, on="date", how="outer")
    df_merged["date"] = pd.to_datetime(df_merged["date"])
    df_merged = df_merged.sort_values("date").reset_index(drop=True)

    # Drop any trailing rows where target river_discharge hasn't published yet
    df_merged = df_merged.dropna(subset=["river_discharge"]).reset_index(drop=True)
    df_merged["upstream_discharge"] = (
        df_merged["upstream_discharge"].ffill().bfill().fillna(df_merged["river_discharge"])
    )
    df_merged["precipitation_sum"] = df_merged["precipitation_sum"].fillna(0.0)
    df_merged["soil_moisture_0_to_7cm"] = (
        df_merged["soil_moisture_0_to_7cm"].ffill().bfill().fillna(0.25)
    )

    merged_path = output_dir / f"{st_id}_merged.csv"
    df_merged.to_csv(merged_path, index=False)
    df_flood.to_csv(output_dir / f"{st_id}_discharge.csv", index=False)
    df_rain.to_csv(output_dir / f"{st_id}_rain.csv", index=False)

    logger.info(
        "Saved %d rows (%s to %s) to %s | Q mean=%.2f, max=%.2f | UpQ mean=%.2f",
        len(df_merged),
        df_merged["date"].min().date(),
        df_merged["date"].max().date(),
        merged_path,
        df_merged["river_discharge"].mean(),
        df_merged["river_discharge"].max(),
        df_merged["upstream_discharge"].mean(),
    )
    return merged_path


def main() -> None:
    stations_file = Path("data/stations.json")
    if not stations_file.exists():
        raise FileNotFoundError("data/stations.json does not exist. Run ml/snap.py first.")
    stations = json.loads(stations_file.read_text(encoding="utf-8"))
    raw_dir = Path("data/raw")
    raw_dir.mkdir(parents=True, exist_ok=True)
    for idx, st in enumerate(stations):
        if idx > 0:
            time.sleep(2.0)
        fetch_station_data(st, raw_dir)
    logger.info("Historical data download complete for all stations.")


if __name__ == "__main__":
    main()
