"""
Station coordinate snapping module.
Snaps approximate gauge/station coordinates to the nearest GloFAS river channel cell
by sampling a 5x5 grid (0.05 deg spacing) and selecting the cell with highest mean historical discharge.
"""

import json
import logging
import time
from pathlib import Path
from typing import Dict, List, Any
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.snap")

CANDIDATE_STATIONS = [
    {
        "id": "darakeswar_arambagh",
        "name": "Darakeswar at Arambagh",
        "river": "Darakeswar",
        "basin": "Rupnarayan-Darakeswar Basin",
        "district": "Hooghly",
        "state": "West Bengal",
        "approx_lat": 22.98,
        "approx_lon": 87.72,
        "grid_radius": 1,
        "villages": ["Arambagh", "Goghat", "Khanakul", "Pursurah"],
        "min_expected_mean_q": 20.0,
        "channel_note": "Snapped upstream of the Mundeswari-Damodar confluence so Darakeswar discharge remains distinct from Lower Damodar."
    },
    {
        "id": "damodar_udaynarayanpur",
        "name": "Damodar near Udaynarayanpur",
        "river": "Damodar",
        "basin": "Lower Damodar Basin",
        "district": "Howrah",
        "state": "West Bengal",
        "approx_lat": 22.65,
        "approx_lon": 87.95,
        "grid_radius": 2,
        "villages": ["Udaynarayanpur", "Amta"],
        "min_expected_mean_q": 30.0,
        "channel_note": "Lower Damodar / Mundeswari reach; heavily influenced by DVC reservoir gate releases (Maithon, Panchet, Durgapur)."
    },
    {
        "id": "kosi_kursela",
        "name": "Kosi near Kursela",
        "river": "Kosi",
        "basin": "Kosi Basin",
        "district": "Katihar",
        "state": "Bihar",
        "approx_lat": 25.50,
        "approx_lon": 87.20,
        "grid_radius": 2,
        "villages": ["Kursela", "Baltara"],
        "min_expected_mean_q": 500.0,
        "channel_note": "Snapped to Kosi main stem near Kursela; global ~5 km grids do not resolve local embankment breaches."
    },
    {
        "id": "gandak_hajipur",
        "name": "Gandak at Hajipur",
        "river": "Gandak",
        "basin": "Gandak Basin",
        "district": "Vaishali",
        "state": "Bihar",
        "approx_lat": 25.69,
        "approx_lon": 85.21,
        "grid_radius": 2,
        "villages": ["Hajipur", "Sonepur"],
        "min_expected_mean_q": 400.0,
        "channel_note": "Snapped to Gandak main stem near Hajipur/Sonepur."
    }
]

FLOOD_API_URL = "https://flood-api.open-meteo.com/v1/flood"


def snap_station(station: Dict[str, Any], grid_radius: int = 2, step: float = 0.05) -> Dict[str, Any]:
    """
    Search a (2*grid_radius + 1) x (2*grid_radius + 1) grid around approx coords.
    Returns the cell with the highest mean discharge.
    """
    grid_radius = int(station.get("grid_radius", grid_radius))
    c_lat = station["approx_lat"]
    c_lon = station["approx_lon"]
    
    cells = []
    for di in range(-grid_radius, grid_radius + 1):
        for dj in range(-grid_radius, grid_radius + 1):
            lat = round(c_lat + di * step, 4)
            lon = round(c_lon + dj * step, 4)
            cells.append((lat, lon))
            
    logger.info(f"Snapping {station['name']}: evaluating {len(cells)} grid cells around ({c_lat}, {c_lon})...")
    
    candidates = []
    # Sample monsoon season 2023 for channel detection
    for lat, lon in cells:
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": "river_discharge",
            "start_date": "2023-07-01",
            "end_date": "2023-09-30"
        }
        
        # Retry with backoff if rate limited
        for attempt in range(4):
            try:
                resp = requests.get(FLOOD_API_URL, params=params, timeout=15)
                if resp.status_code == 429:
                    time.sleep(3 * (attempt + 1))
                    continue
                resp.raise_for_status()
                data = resp.json()
                glofas_lat = round(data.get("latitude", lat), 4)
                glofas_lon = round(data.get("longitude", lon), 4)
                vals = [v for v in data.get("daily", {}).get("river_discharge", []) if v is not None]
                mean_q = sum(vals) / len(vals) if vals else 0.0
                max_q = max(vals) if vals else 0.0
                candidates.append({
                    "queried_lat": lat,
                    "queried_lon": lon,
                    "glofas_lat": glofas_lat,
                    "glofas_lon": glofas_lon,
                    "valid_days": len(vals),
                    "mean_discharge": round(mean_q, 2),
                    "max_discharge": round(max_q, 2)
                })
                break
            except Exception as e:
                if attempt == 3:
                    logger.warning(f"Error querying ({lat}, {lon}): {e}")
                time.sleep(1)
        time.sleep(0.06)
        
    if not candidates:
        raise RuntimeError(f"No valid responses for station {station['id']}")
        
    candidates.sort(key=lambda x: x["mean_discharge"], reverse=True)
    best = candidates[0]
    
    flagged = False
    flag_reason = None
    if best["mean_discharge"] < station["min_expected_mean_q"]:
        flagged = True
        flag_reason = (
            f"Mean discharge ({best['mean_discharge']} m³/s) is lower than expected "
            f"({station['min_expected_mean_q']} m³/s) for river {station['river']}."
        )
        logger.warning(f"FLAGGED station {station['id']}: {flag_reason}")
    else:
        logger.info(
            f"Successfully snapped {station['id']} -> ({best['glofas_lat']}, {best['glofas_lon']}) "
            f"with mean Q={best['mean_discharge']} m³/s, max Q={best['max_discharge']} m³/s"
        )
        
    result = {
        "id": station["id"],
        "name": station["name"],
        "river": station["river"],
        "basin": station["basin"],
        "district": station["district"],
        "state": station["state"],
        "approx_lat": station["approx_lat"],
        "approx_lon": station["approx_lon"],
        "snapped_lat": best["glofas_lat"],
        "snapped_lon": best["glofas_lon"],
        "queried_lat": best["queried_lat"],
        "queried_lon": best["queried_lon"],
        "grid_search_mean_q": best["mean_discharge"],
        "grid_search_max_q": best["max_discharge"],
        "flagged": flagged,
        "flag_reason": flag_reason,
        "channel_note": station.get("channel_note"),
        "villages": station["villages"]
    }
    return result


def main():
    output_path = Path("data/stations.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    snapped_stations = []
    for idx, station in enumerate(CANDIDATE_STATIONS):
        if idx > 0:
            time.sleep(2)
        try:
            res = snap_station(station)
            snapped_stations.append(res)
        except Exception as e:
            logger.error(f"Failed to snap station {station['id']}: {e}")
            raise
            
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(snapped_stations, f, indent=2, ensure_ascii=False)
        
    logger.info(f"Wrote {len(snapped_stations)} snapped stations to {output_path}")


if __name__ == "__main__":
    main()
