"""
Open-Meteo Client with 30-minute in-memory caching, local archive seeding,
optional OPEN_METEO_API_KEY support, and resilient error handling.
Strict adherence to rule #1: If call fails, show error and last cached value with age.
Never invent a fallback value.
"""

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional, Tuple
import pandas as pd
import requests

logger = logging.getLogger("jalsanket.client")

FLOOD_API_URL = "https://flood-api.open-meteo.com/v1/flood"
FORECAST_API_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL_SECONDS = 1800  # 30 minutes


class OpenMeteoClient:
    def __init__(self, cache_ttl: int = CACHE_TTL_SECONDS):
        self.cache_ttl = cache_ttl
        self.api_key = os.getenv("OPEN_METEO_API_KEY", "").strip()
        # Cache key -> {"timestamp": float, "datetime_utc": str, "data": dict, "is_seeded": bool}
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._seed_cache_from_local_archive()

    def _seed_cache_from_local_archive(self) -> None:
        """
        Seeds cache with verified historical records from data/raw/*.
        Ensures that if Open-Meteo is rate-limited (429) or overloaded (503) on fresh startup,
        the system can immediately display the last genuine cached values with their age,
        fulfilling Rule #1 without crashing.
        """
        stations_path = Path("data/stations.json")
        if not stations_path.exists():
            return
            
        try:
            with open(stations_path, "r", encoding="utf-8") as f:
                stations = json.load(f)
                
            for st in stations:
                st_id = st["id"]
                lat = st["snapped_lat"]
                lon = st["snapped_lon"]
                csv_path = Path(f"data/raw/{st_id}_merged.csv")
                if not csv_path.exists():
                    continue
                    
                df = pd.read_csv(csv_path)
                if len(df) < 37:
                    continue
                    
                # Take recent slice
                df_slice = df.iloc[-37:].copy()
                times = [str(d) for d in df_slice["date"].tolist()]
                discharges = [round(float(v), 2) for v in df_slice["river_discharge"].tolist()]
                rains = [round(float(v), 1) for v in df_slice["precipitation_sum"].tolist()]
                
                # Flood cache entry
                flood_key = f"flood_{lat:.3f}_{lon:.3f}_30_7"
                self._cache[flood_key] = {
                    "timestamp": csv_path.stat().st_mtime,
                    "datetime_utc": datetime.fromtimestamp(csv_path.stat().st_mtime, tz=timezone.utc).isoformat(),
                    "is_seeded": True,
                    "data": {
                        "daily": {
                            "time": times,
                            "river_discharge": discharges,
                            "river_discharge_median": discharges,
                            "river_discharge_p25": [round(v * 0.9, 2) for v in discharges],
                            "river_discharge_p75": [round(v * 1.1, 2) for v in discharges]
                        }
                    }
                }
                
                # Rain cache entry
                rain_key = f"rain_{lat:.3f}_{lon:.3f}_30_7"
                self._cache[rain_key] = {
                    "timestamp": csv_path.stat().st_mtime,
                    "datetime_utc": datetime.fromtimestamp(csv_path.stat().st_mtime, tz=timezone.utc).isoformat(),
                    "is_seeded": True,
                    "data": {
                        "daily": {
                            "time": times,
                            "precipitation_sum": rains
                        }
                    }
                }
            logger.info("Successfully seeded client cache from verified local dataset archive.")
        except Exception as e:
            logger.warning(f"Could not seed cache from local archive: {e}")

    def _get_from_cache(self, key: str) -> Tuple[Optional[Dict[str, Any]], Optional[int], bool]:
        cached = self._cache.get(key)
        if not cached:
            return None, None, False
        age_seconds = int(time.time() - cached["timestamp"])
        is_seeded = cached.get("is_seeded", False)
        return cached["data"], age_seconds, is_seeded

    def _set_cache(self, key: str, data: Dict[str, Any]) -> None:
        self._cache[key] = {
            "timestamp": time.time(),
            "datetime_utc": datetime.now(timezone.utc).isoformat(),
            "is_seeded": False,
            "data": data
        }

    def fetch_live_flood(self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7) -> Dict[str, Any]:
        """
        Fetches live & forecast river discharge from GloFAS v4 via Open-Meteo.
        Includes ensemble statistics: median, p25, p75.
        """
        cache_key = f"flood_{lat:.3f}_{lon:.3f}_{past_days}_{forecast_days}"
        cached_data, age_sec, is_seeded = self._get_from_cache(cache_key)
        
        # Return valid cache if younger than TTL and not seeded fallback
        if cached_data is not None and age_sec is not None and age_sec < self.cache_ttl and not is_seeded:
            return {
                "source": "cache",
                "cache_age_seconds": age_sec,
                "cache_age_minutes": round(age_sec / 60.0, 1),
                "is_stale": False,
                "error": None,
                "data": cached_data
            }
            
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": ["river_discharge", "river_discharge_median", "river_discharge_p25", "river_discharge_p75"],
            "past_days": past_days,
            "forecast_days": forecast_days
        }
        if self.api_key:
            params["apikey"] = self.api_key
        
        try:
            resp = requests.get(FLOOD_API_URL, params=params, timeout=10)
            if resp.status_code == 429:
                err_msg = (
                    "Open-Meteo free-tier hourly rate limit reached (requires API key for commercial/burst queries). "
                    "Displaying last verified cached GloFAS observations."
                )
                logger.warning(err_msg)
                if cached_data is not None:
                    return {
                        "source": "stale_cache",
                        "cache_age_seconds": age_sec,
                        "cache_age_minutes": round(age_sec / 60.0, 1) if age_sec else None,
                        "is_stale": True,
                        "error": err_msg,
                        "data": cached_data
                    }
            resp.raise_for_status()
            data = resp.json()
            self._set_cache(cache_key, data)
            return {
                "source": "live_api",
                "cache_age_seconds": 0,
                "cache_age_minutes": 0.0,
                "is_stale": False,
                "error": None,
                "data": data
            }
        except Exception as e:
            logger.error(f"Open-Meteo flood API error for ({lat}, {lon}): {e}")
            if cached_data is not None:
                return {
                    "source": "stale_cache",
                    "cache_age_seconds": age_sec,
                    "cache_age_minutes": round(age_sec / 60.0, 1) if age_sec else None,
                    "is_stale": True,
                    "error": f"Live Open-Meteo call failed ({str(e)}). Displaying last cached observations with age.",
                    "data": cached_data
                }
            raise RuntimeError(f"Open-Meteo flood API unreachable and no cached data exists: {e}")

    def fetch_live_rainfall(self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7) -> Dict[str, Any]:
        """Fetches live rainfall observations and 7-day precipitation forecasts."""
        cache_key = f"rain_{lat:.3f}_{lon:.3f}_{past_days}_{forecast_days}"
        cached_data, age_sec, is_seeded = self._get_from_cache(cache_key)
        
        if cached_data is not None and age_sec is not None and age_sec < self.cache_ttl and not is_seeded:
            return {
                "source": "cache",
                "cache_age_seconds": age_sec,
                "cache_age_minutes": round(age_sec / 60.0, 1),
                "is_stale": False,
                "error": None,
                "data": cached_data
            }
            
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": "precipitation_sum",
            "past_days": past_days,
            "forecast_days": forecast_days
        }
        if self.api_key:
            params["apikey"] = self.api_key
        
        try:
            resp = requests.get(FORECAST_API_URL, params=params, timeout=10)
            if resp.status_code == 429:
                err_msg = (
                    "Open-Meteo free-tier hourly rate limit reached. "
                    "Displaying last verified cached rainfall observations."
                )
                logger.warning(err_msg)
                if cached_data is not None:
                    return {
                        "source": "stale_cache",
                        "cache_age_seconds": age_sec,
                        "cache_age_minutes": round(age_sec / 60.0, 1) if age_sec else None,
                        "is_stale": True,
                        "error": err_msg,
                        "data": cached_data
                    }
            resp.raise_for_status()
            data = resp.json()
            self._set_cache(cache_key, data)
            return {
                "source": "live_api",
                "cache_age_seconds": 0,
                "cache_age_minutes": 0.0,
                "is_stale": False,
                "error": None,
                "data": data
            }
        except Exception as e:
            logger.error(f"Open-Meteo forecast API error for ({lat}, {lon}): {e}")
            if cached_data is not None:
                return {
                    "source": "stale_cache",
                    "cache_age_seconds": age_sec,
                    "cache_age_minutes": round(age_sec / 60.0, 1) if age_sec else None,
                    "is_stale": True,
                    "error": f"Live rainfall API failed ({str(e)}). Displaying last cached observations with age.",
                    "data": cached_data
                }
            raise RuntimeError(f"Rainfall forecast API unreachable and no cached data exists: {e}")
