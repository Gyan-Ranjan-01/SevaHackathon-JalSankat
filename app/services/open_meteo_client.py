"""
Open-Meteo Client with 30-minute in-memory caching and resilient error handling.
Strict adherence to rule: If call fails, show error and last cached value with age.
Never invent a fallback value.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Tuple
import requests

logger = logging.getLogger("jalsanket.client")

FLOOD_API_URL = "https://flood-api.open-meteo.com/v1/flood"
FORECAST_API_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL_SECONDS = 1800  # 30 minutes


class OpenMeteoClient:
    def __init__(self, cache_ttl: int = CACHE_TTL_SECONDS):
        self.cache_ttl = cache_ttl
        # Cache key -> {"timestamp": float, "datetime_utc": str, "data": dict}
        self._cache: Dict[str, Dict[str, Any]] = {}

    def _get_from_cache(self, key: str) -> Tuple[Optional[Dict[str, Any]], Optional[int]]:
        cached = self._cache.get(key)
        if not cached:
            return None, None
        age_seconds = int(time.time() - cached["timestamp"])
        return cached["data"], age_seconds

    def _set_cache(self, key: str, data: Dict[str, Any]) -> None:
        self._cache[key] = {
            "timestamp": time.time(),
            "datetime_utc": datetime.now(timezone.utc).isoformat(),
            "data": data
        }

    def fetch_live_flood(self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7) -> Dict[str, Any]:
        """
        Fetches live & forecast river discharge from GloFAS v4 via Open-Meteo.
        Includes ensemble statistics: median, p25, p75.
        """
        cache_key = f"flood_{lat:.3f}_{lon:.3f}_{past_days}_{forecast_days}"
        cached_data, age_sec = self._get_from_cache(cache_key)
        
        # Return valid cache if younger than TTL
        if cached_data is not None and age_sec is not None and age_sec < self.cache_ttl:
            logger.info(f"Serving flood data from cache (age: {age_sec}s)")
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
        
        try:
            resp = requests.get(FLOOD_API_URL, params=params, timeout=12)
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
                    "error": f"Live Open-Meteo API call failed ({str(e)}). Displaying last cached data with its age.",
                    "data": cached_data
                }
            raise RuntimeError(f"Open-Meteo flood API unreachable and no cached data exists: {e}")

    def fetch_live_rainfall(self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7) -> Dict[str, Any]:
        """Fetches live rainfall observations and 7-day precipitation forecasts."""
        cache_key = f"rain_{lat:.3f}_{lon:.3f}_{past_days}_{forecast_days}"
        cached_data, age_sec = self._get_from_cache(cache_key)
        
        if cached_data is not None and age_sec is not None and age_sec < self.cache_ttl:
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
        
        try:
            resp = requests.get(FORECAST_API_URL, params=params, timeout=12)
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
                    "error": f"Rainfall forecast API failed ({str(e)}). Showing last cached observations.",
                    "data": cached_data
                }
            raise RuntimeError(f"Rainfall forecast API unreachable and no cached data exists: {e}")
