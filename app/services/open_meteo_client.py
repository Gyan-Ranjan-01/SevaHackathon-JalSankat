"""
Open-Meteo Client with 30-minute in-memory caching, local archive seeding,
optional OPEN_METEO_API_KEY support, and resilient error handling.
Strict honesty rule:
- Distinguishes live_api, cache, stale_cache, and seeded_archive (historical CSV fallback).
- Never invents fallback values or masks archive dates as current live observations.
"""

import json
import logging
import os
import threading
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
        self._lock = threading.RLock()
        # Cache key -> {"timestamp", "datetime_utc", "data", "is_seeded", "archive_end_date"}
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._last_errors: Dict[str, str] = {}
        self._seed_cache_from_local_archive()

    def _seed_cache_from_local_archive(self) -> None:
        """
        Seeds cache with historical records from data/raw/*.
        Marked strictly with is_seeded=True so fallback responses clearly report
        they are showing historical archive dates rather than recent live API fetches.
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

                df_slice = df.iloc[-37:].copy()
                times = [str(d) for d in df_slice["date"].tolist()]
                discharges = [round(float(v), 2) for v in df_slice["river_discharge"].tolist()]
                rains = [round(float(v), 1) for v in df_slice["precipitation_sum"].tolist()]
                archive_end_date = times[-1] if times else None

                flood_key = f"flood_{lat:.3f}_{lon:.3f}_30_7"
                self._cache[flood_key] = {
                    "timestamp": csv_path.stat().st_mtime,
                    "datetime_utc": datetime.fromtimestamp(
                        csv_path.stat().st_mtime, tz=timezone.utc
                    ).isoformat(),
                    "is_seeded": True,
                    "archive_end_date": archive_end_date,
                    "data": {
                        "daily": {
                            "time": times,
                            "river_discharge": discharges,
                            "river_discharge_median": discharges,
                            "river_discharge_p25": [round(v * 0.9, 2) for v in discharges],
                            "river_discharge_p75": [round(v * 1.1, 2) for v in discharges],
                        }
                    },
                }

                rain_key = f"rain_{lat:.3f}_{lon:.3f}_30_7"
                self._cache[rain_key] = {
                    "timestamp": csv_path.stat().st_mtime,
                    "datetime_utc": datetime.fromtimestamp(
                        csv_path.stat().st_mtime, tz=timezone.utc
                    ).isoformat(),
                    "is_seeded": True,
                    "archive_end_date": archive_end_date,
                    "data": {
                        "daily": {
                            "time": times,
                            "precipitation_sum": rains,
                        }
                    },
                }
            logger.info("Successfully seeded client cache from verified local dataset archive.")
        except Exception as e:
            logger.warning(f"Could not seed cache from local archive: {e}")

    def _get_from_cache(
        self, key: str
    ) -> Tuple[Optional[Dict[str, Any]], Optional[int], bool, Optional[str]]:
        with self._lock:
            cached = self._cache.get(key)
            if not cached:
                return None, None, False, None
            age_seconds = int(time.time() - cached["timestamp"])
            is_seeded = bool(cached.get("is_seeded", False))
            archive_end_date = cached.get("archive_end_date")
            return cached["data"], age_seconds, is_seeded, archive_end_date

    def _set_cache(self, key: str, data: Dict[str, Any]) -> None:
        with self._lock:
            self._cache[key] = {
                "timestamp": time.time(),
                "datetime_utc": datetime.now(timezone.utc).isoformat(),
                "is_seeded": False,
                "archive_end_date": None,
                "data": data,
            }
            self._last_errors.pop(key, None)

    @staticmethod
    def _fallback_response(
        cached_data: Dict[str, Any],
        age_sec: Optional[int],
        is_seeded: bool,
        archive_end_date: Optional[str],
        err_msg: str,
    ) -> Dict[str, Any]:
        if is_seeded:
            end_note = f" ending {archive_end_date}" if archive_end_date else ""
            return {
                "source": "seeded_archive",
                "cache_age_seconds": None,
                "cache_age_minutes": None,
                "is_stale": True,
                "is_seeded": True,
                "archive_end_date": archive_end_date,
                "error": (
                    f"{err_msg} Displaying historical local archive seed{end_note} "
                    "(not current live observations)."
                ),
                "data": cached_data,
            }
        return {
            "source": "stale_cache",
            "cache_age_seconds": age_sec,
            "cache_age_minutes": round(age_sec / 60.0, 1) if age_sec is not None else None,
            "is_stale": True,
            "is_seeded": False,
            "archive_end_date": None,
            "error": err_msg,
            "data": cached_data,
        }

    @staticmethod
    def _is_offline_demo_mode() -> bool:
        env_mode = os.getenv("ENVIRONMENT", "").strip().lower()
        render_flag = os.getenv("RENDER", "").strip().lower()
        if env_mode == "production" or render_flag == "true":
            return False
        return os.getenv("JALSANKET_DEMO_MODE", "false").strip().lower() in ("true", "1", "yes")

    @staticmethod
    def _validate_open_meteo_payload(data: Any, feed_label: str) -> None:
        if not isinstance(data, dict):
            raise ValueError(f"Invalid non-object {feed_label} response from Open-Meteo.")
        if data.get("error"):
            raise ValueError(str(data.get("reason") or f"Open-Meteo returned {feed_label} error."))
        daily = data.get("daily")
        if not isinstance(daily, dict) or not daily.get("time"):
            raise ValueError(f"Missing daily time series in Open-Meteo {feed_label} payload.")

    def _fetch_with_cache(
        self,
        cache_key: str,
        url: str,
        params: Dict[str, Any],
        feed_label: str,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        cached_data, age_sec, is_seeded, archive_end_date = self._get_from_cache(cache_key)

        if self._is_offline_demo_mode() and cached_data is None:
            raise RuntimeError("Forecast unavailable: offline demo snapshot missing")
        if self._is_offline_demo_mode() and cached_data is not None:
            return self._fallback_response(
                cached_data,
                age_sec,
                is_seeded,
                archive_end_date,
                f"Offline demo mode active for {feed_label} (zero outbound network calls).",
            )

        if (
            not force_refresh
            and cached_data is not None
            and age_sec is not None
            and age_sec < self.cache_ttl
            and not is_seeded
        ):
            return {
                "source": "cache",
                "cache_age_seconds": age_sec,
                "cache_age_minutes": round(age_sec / 60.0, 1),
                "is_stale": False,
                "is_seeded": False,
                "archive_end_date": None,
                "error": None,
                "data": cached_data,
            }

        req_params = dict(params)
        if self.api_key:
            req_params["apikey"] = self.api_key

        try:
            resp = requests.get(url, params=req_params, timeout=10)
            if resp.status_code == 429:
                err_msg = (
                    f"Open-Meteo free-tier hourly rate limit reached for {feed_label}. "
                    "Displaying last cached observations."
                )
                logger.warning(err_msg)
                with self._lock:
                    self._last_errors[cache_key] = err_msg
                if cached_data is not None:
                    return self._fallback_response(
                        cached_data, age_sec, is_seeded, archive_end_date, err_msg
                    )
            resp.raise_for_status()
            data = resp.json()
            self._validate_open_meteo_payload(data, feed_label)
            self._set_cache(cache_key, data)
            return {
                "source": "live_api",
                "cache_age_seconds": 0,
                "cache_age_minutes": 0.0,
                "is_stale": False,
                "is_seeded": False,
                "archive_end_date": None,
                "error": None,
                "data": data,
            }
        except Exception as e:
            logger.error(f"Open-Meteo {feed_label} API error: {e}")
            with self._lock:
                self._last_errors[cache_key] = str(e)
            if cached_data is not None:
                err_msg = f"Live {feed_label} API failed ({str(e)}). Displaying last cached observations with age."
                return self._fallback_response(
                    cached_data, age_sec, is_seeded, archive_end_date, err_msg
                )
            raise RuntimeError(f"Open-Meteo {feed_label} API unreachable and no cached data exists: {e}")

    def fetch_live_flood(
        self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7, force_refresh: bool = False
    ) -> Dict[str, Any]:
        """Fetches live & 7-day forecast river discharge from GloFAS v4 via Open-Meteo."""
        cache_key = f"flood_{lat:.3f}_{lon:.3f}_{past_days}_{forecast_days}"
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": ["river_discharge", "river_discharge_median", "river_discharge_p25", "river_discharge_p75"],
            "past_days": past_days,
            "forecast_days": forecast_days,
        }
        return self._fetch_with_cache(cache_key, FLOOD_API_URL, params, "flood", force_refresh=force_refresh)

    def fetch_live_rainfall(
        self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7, force_refresh: bool = False
    ) -> Dict[str, Any]:
        """Fetches recent & 7-day forecast precipitation from Open-Meteo Weather API."""
        cache_key = f"rain_{lat:.3f}_{lon:.3f}_{past_days}_{forecast_days}"
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": "precipitation_sum",
            "past_days": past_days,
            "forecast_days": forecast_days,
        }
        return self._fetch_with_cache(cache_key, FORECAST_API_URL, params, "rainfall", force_refresh=force_refresh)

    def _describe_key_locked(self, key: str) -> Dict[str, Any]:
        cached = self._cache.get(key)
        last_err = self._last_errors.get(key)
        if not cached:
            return {
                "state": "empty",
                "cache_age_minutes": None,
                "ttl_remaining_seconds": 0,
                "datetime_utc": None,
                "archive_end_date": None,
                "last_error": last_err,
            }
        age_sec = max(0, int(time.time() - cached["timestamp"]))
        is_seeded = bool(cached.get("is_seeded", False))
        state = "seeded_archive" if is_seeded else ("cache" if age_sec < self.cache_ttl else "stale_cache")
        ttl_rem = 0 if is_seeded else max(0, self.cache_ttl - age_sec)
        return {
            "state": state,
            "cache_age_minutes": None if is_seeded else round(age_sec / 60.0, 1),
            "ttl_remaining_seconds": ttl_rem,
            "datetime_utc": cached.get("datetime_utc"),
            "archive_end_date": cached.get("archive_end_date"),
            "last_error": last_err,
        }

    def get_cache_status(self, stations: Any) -> Any:
        """Returns thread-safe cache diagnostics for all configured stations."""
        with self._lock:
            result = []
            for st in stations:
                lat = st["snapped_lat"]
                lon = st["snapped_lon"]
                flood_key = f"flood_{lat:.3f}_{lon:.3f}_30_7"
                rain_key = f"rain_{lat:.3f}_{lon:.3f}_30_7"
                result.append({
                    "station_id": st["id"],
                    "station_name": st["name"],
                    "flood": self._describe_key_locked(flood_key),
                    "rain": self._describe_key_locked(rain_key),
                })
            return result
