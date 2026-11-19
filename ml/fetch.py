"""
Data fetcher for JalSanket.
Pulls full historical record (1984-01-01 to 2025-12-31) for snapped stations:
1. Daily river discharge (GloFAS reanalysis via Open-Meteo Flood API)
2. Daily precipitation sum (ERA5 reanalysis via Open-Meteo Archive API)
Saves CSVs to data/raw/ and commits to repository.
"""

import json
import logging
import time
from pathlib import Path
from typing import Dict, Any, Optional
import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.fetch")

FLOOD_API_URL = "https://flood-api.open-meteo.com/v1/flood"
ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"

START_DATE = "1984-01-01"
END_DATE = "2025-12-31"


def fetch_with_retry(url: str, params: Dict[str, Any], max_retries: int = 5) -> Dict[str, Any]:
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, params=params, timeout=45)
            if resp.status_code == 429:
                wait_sec = 8 * (attempt + 1)
                logger.warning(f"Rate limited (429). Retrying in {wait_sec}s...")
                time.sleep(wait_sec)
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as e:
            if attempt == max_retries - 1:
                raise
            wait_sec = 5 * (attempt + 1)
            logger.warning(f"Error fetching {url}: {e}. Retrying in {wait_sec}s...")
            time.sleep(wait_sec)
    raise RuntimeError(f"Failed to fetch {url} after {max_retries} attempts")


def fetch_station_data(station: Dict[str, Any], output_dir: Path) -> Path:
    st_id = station["id"]
    lat = station["snapped_lat"]
    lon = station["snapped_lon"]
    
    logger.info(f"Fetching 1984-2025 data for {station['name']} at ({lat}, {lon})...")
    
    # 1. Fetch river discharge
    flood_params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "river_discharge",
        "start_date": START_DATE,
        "end_date": END_DATE
    }
    flood_json = fetch_with_retry(FLOOD_API_URL, flood_params)
    flood_daily = flood_json.get("daily", {})
    df_flood = pd.DataFrame({
        "date": flood_daily.get("time", []),
        "river_discharge": flood_daily.get("river_discharge", [])
    })
    
    time.sleep(2)  # Pause to avoid rate limit
    
    # 2. Fetch ERA5 rainfall
    rain_params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "precipitation_sum",
        "start_date": START_DATE,
        "end_date": END_DATE
    }
    rain_json = fetch_with_retry(ARCHIVE_API_URL, rain_params)
    rain_daily = rain_json.get("daily", {})
    df_rain = pd.DataFrame({
        "date": rain_daily.get("time", []),
        "precipitation_sum": rain_daily.get("precipitation_sum", [])
    })
    
    # 3. Merge on date
    df_merged = pd.merge(df_flood, df_rain, on="date", how="outer")
    df_merged["date"] = pd.to_datetime(df_merged["date"])
    df_merged = df_merged.sort_values("date").reset_index(drop=True)
    
    # Forward fill small missing gaps if any, fill remaining with 0
    df_merged["river_discharge"] = df_merged["river_discharge"].ffill().bfill().fillna(0.0)
    df_merged["precipitation_sum"] = df_merged["precipitation_sum"].fillna(0.0)
    
    # Save raw outputs
    merged_path = output_dir / f"{st_id}_merged.csv"
    df_merged.to_csv(merged_path, index=False)
    
    # Also save separate files as per specification
    df_flood.to_csv(output_dir / f"{st_id}_discharge.csv", index=False)
    df_rain.to_csv(output_dir / f"{st_id}_rain.csv", index=False)
    
    logger.info(
        f"Saved {len(df_merged)} rows to {merged_path} "
        f"(Discharge mean={df_merged['river_discharge'].mean():.2f}, "
        f"max={df_merged['river_discharge'].max():.2f}; "
        f"Rain max={df_merged['precipitation_sum'].max():.2f})"
    )
    return merged_path


def main():
    stations_file = Path("data/stations.json")
    if not stations_file.exists():
        raise FileNotFoundError("data/stations.json does not exist. Run ml/snap.py first.")
        
    with open(stations_file, "r", encoding="utf-8") as f:
        stations = json.load(f)
        
    raw_dir = Path("data/raw")
    raw_dir.mkdir(parents=True, exist_ok=True)
    
    for idx, st in enumerate(stations):
        if idx > 0:
            time.sleep(3)
        fetch_station_data(st, raw_dir)
        
    logger.info("Historical data download complete for all stations.")


if __name__ == "__main__":
    main()
