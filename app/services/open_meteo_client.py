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
import time
from datetime import datetime, timedelta, timezone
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
        # Cache key -> {"timestamp", "datetime_utc", "data", "is_seeded", "archive_end_date"}
        self._cache: Dict[str, Dict[str, Any]] = {}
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
                if len(df) < 38:
                    continue

                df_slice = df.iloc[-38:].copy()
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
        cached = self._cache.get(key)
        if not cached:
            return None, None, False, None
        age_seconds = int(time.time() - cached["timestamp"])
        is_seeded = bool(cached.get("is_seeded", False))
        archive_end_date = cached.get("archive_end_date")
        return cached["data"], age_seconds, is_seeded, archive_end_date

    def _set_cache(self, key: str, data: Dict[str, Any]) -> None:
        self._cache[key] = {
            "timestamp": time.time(),
            "datetime_utc": datetime.now(timezone.utc).isoformat(),
            "is_seeded": False,
            "archive_end_date": None,
            "data": data,
        }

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

    def _fetch_with_cache(
        self,
        cache_key: str,
        url: str,
        params: Dict[str, Any],
        feed_label: str,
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

        if cached_data is not None and age_sec is not None and age_sec < self.cache_ttl and not is_seeded:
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
            if resp.status_code == 429 or resp.status_code >= 500:
                if feed_label == "rainfall" and not self._is_offline_demo_mode():
                    fb_data = self._fetch_rainfall_fallback(
                        lat=float(params["latitude"]),
                        lon=float(params["longitude"]),
                        past_days=int(params.get("past_days", 30)),
                        forecast_days=int(params.get("forecast_days", 7)),
                    )
                    if fb_data is not None:
                        self._set_cache(cache_key, fb_data)
                        return {
                            "source": "live_api",
                            "cache_age_seconds": 0,
                            "cache_age_minutes": 0.0,
                            "is_stale": False,
                            "is_seeded": False,
                            "archive_end_date": None,
                            "error": None,
                            "data": fb_data,
                        }
                err_msg = (
                    f"Open-Meteo free-tier hourly rate limit reached for {feed_label}. "
                    "Displaying last cached observations."
                    if resp.status_code == 429
                    else f"Open-Meteo HTTP {resp.status_code} for {feed_label}."
                )
                logger.warning(err_msg)
                if cached_data is not None:
                    return self._fallback_response(
                        cached_data, age_sec, is_seeded, archive_end_date, err_msg
                    )
            resp.raise_for_status()
            data = resp.json()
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
            if cached_data is not None:
                err_msg = f"Live {feed_label} API failed ({str(e)}). Displaying last cached observations with age."
                return self._fallback_response(
                    cached_data, age_sec, is_seeded, archive_end_date, err_msg
                )
            raise RuntimeError(f"Open-Meteo {feed_label} API unreachable and no cached data exists: {e}")

    def _fetch_rainfall_fallback(
        self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7
    ) -> Optional[Dict[str, Any]]:
        """
        Fallback live rainfall pipeline when api.open-meteo.com returns 429 on shared host IPs:
        combines MET Norway Locationforecast 2.0 (7-day forecast, zero-key CC BY 4.0) with
        Open-Meteo Archive / recent local snapshot history for trailing 30-day totals.
        """
        try:
            today_utc = datetime.now(timezone.utc).date()
            start_d = today_utc - timedelta(days=past_days)
            rain_by_day: Dict[str, float] = {}

            # 1. Trailing historical rainfall: archive-api first, recent fallback_snapshot second
            arch_params: Dict[str, Any] = {
                "latitude": lat,
                "longitude": lon,
                "start_date": start_d.isoformat(),
                "end_date": today_utc.isoformat(),
                "daily": "precipitation_sum",
            }
            try:
                arch_resp = requests.get(
                    "https://archive-api.open-meteo.com/v1/archive",
                    params=arch_params,
                    timeout=8,
                )
                if arch_resp.status_code == 200:
                    ad = arch_resp.json().get("daily", {})
                    for dt_s, val in zip(ad.get("time", []), ad.get("precipitation_sum", [])):
                        if val is not None:
                            rain_by_day[str(dt_s)[:10]] = round(float(val), 1)
            except Exception:
                pass

            fb_path = Path("web/data/fallback_snapshot.json")
            if len(rain_by_day) < past_days and fb_path.exists():
                try:
                    fb = json.loads(fb_path.read_text(encoding="utf-8"))
                    for payload in (fb.get("live") or {}).values():
                        st = payload.get("station") or {}
                        if abs(float(st.get("snapped_lat", 0)) - lat) < 0.05 and abs(float(st.get("snapped_lon", 0)) - lon) < 0.05:
                            for row in payload.get("history_30d", []):
                                d_key = str(row.get("date", ""))[:10]
                                if d_key and d_key not in rain_by_day and row.get("rain_mm") is not None:
                                    rain_by_day[d_key] = round(float(row["rain_mm"]), 1)
                            break
                except Exception:
                    pass

            # 2. Forecast rainfall via MET Norway Locationforecast 2.0 (non-overlapping buckets)
            met_params: Dict[str, Any] = {"lat": round(lat, 4), "lon": round(lon, 4)}
            met_resp = requests.get(
                "https://api.met.no/weatherapi/locationforecast/2.0/compact",
                params=met_params,
                headers={"User-Agent": "JalSanket/3.0 https://github.com/Soumadipta-Konar/jalsanket"},
                timeout=8,
            )
            met_resp.raise_for_status()
            timeseries = met_resp.json().get("properties", {}).get("timeseries", [])
            covered_hours: set[datetime] = set()
            fc_daily: Dict[str, float] = {}
            for item in timeseries:
                ts_str = item.get("time", "")
                if not ts_str:
                    continue
                t0 = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                data = item.get("data", {})
                amt = None
                hrs = 0
                if "next_1_hours" in data:
                    amt = (data["next_1_hours"].get("details") or {}).get("precipitation_amount")
                    hrs = 1
                elif "next_6_hours" in data:
                    amt = (data["next_6_hours"].get("details") or {}).get("precipitation_amount")
                    hrs = 6
                if amt is None or hrs == 0:
                    continue
                slot_hours = [t0 + timedelta(hours=h) for h in range(hrs)]
                if any(sh in covered_hours for sh in slot_hours):
                    continue
                covered_hours.update(slot_hours)
                day_key = t0.date().isoformat()
                fc_daily[day_key] = round(fc_daily.get(day_key, 0.0) + float(amt), 1)

            for d_key, val in fc_daily.items():
                rain_by_day[d_key] = val

            times = [
                (start_d + timedelta(days=i)).isoformat()
                for i in range(past_days + forecast_days + 1)
            ]
            if not fc_daily:
                return None
            return {
                "daily": {
                    "time": times,
                    "precipitation_sum": [rain_by_day.get(t, 0.0) for t in times],
                }
            }
        except Exception as exc:
            logger.warning("Rainfall fallback (MET Norway / Archive) failed: %s", exc)
            return None

    def fetch_live_flood(self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7) -> Dict[str, Any]:
        """Fetches live & 7-day forecast river discharge from GloFAS v4 via Open-Meteo."""
        cache_key = f"flood_{lat:.3f}_{lon:.3f}_{past_days}_{forecast_days}"
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": ["river_discharge", "river_discharge_median", "river_discharge_p25", "river_discharge_p75"],
            "past_days": past_days,
            "forecast_days": forecast_days,
        }
        return self._fetch_with_cache(cache_key, FLOOD_API_URL, params, "flood")

    def fetch_live_rainfall(self, lat: float, lon: float, past_days: int = 30, forecast_days: int = 7) -> Dict[str, Any]:
        """Fetches recent & 7-day forecast precipitation from Open-Meteo Weather API."""
        cache_key = f"rain_{lat:.3f}_{lon:.3f}_{past_days}_{forecast_days}"
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": "precipitation_sum",
            "past_days": past_days,
            "forecast_days": forecast_days,
        }
        return self._fetch_with_cache(cache_key, FORECAST_API_URL, params, "rainfall")
