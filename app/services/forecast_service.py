"""
Forecast Service: Orchestrates Live and Hindcast/Replay flood forecasts.
Enforces all core hydrological rules:
- Honest labels: "modelled discharge (GloFAS via Open-Meteo)"
- Replay mode uses data strictly <= asof_date
- Alert level derives from highest level implied by GloFAS median or JalSanket median over next 3 days
- Rationale and crossing window generation
"""

import json
import logging
import math
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import joblib
import numpy as np
import pandas as pd

from app.services.open_meteo_client import OpenMeteoClient
from app.services.station_service import StationService
from ml.features import (
    enforce_quantile_order,
    extract_features_at_date,
    EPSILON,
)

logger = logging.getLogger("jalsanket.forecast")

ASOF_DATE_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class StationNotFoundError(ValueError):
    """Raised when a requested station ID does not exist in stations.json."""


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


class ForecastService:
    def __init__(self, station_service: StationService, client: Optional[OpenMeteoClient] = None):
        self.station_service = station_service
        self.client = client or OpenMeteoClient()
        self._lock = threading.RLock()
        self._models_cache: Dict[str, Any] = {}
        self._metrics_cache: Optional[Dict[str, Any]] = None
        self._replay_df_cache: Dict[str, pd.DataFrame] = {}

    def _get_models(self, station_id: str) -> Any:
        with self._lock:
            if station_id not in self._models_cache:
                path = Path(f"models/{station_id}_models.joblib")
                if not path.exists():
                    raise FileNotFoundError(f"Model file {path} not found.")
                self._models_cache[station_id] = joblib.load(path)
            return self._models_cache[station_id]

    def _get_metrics(self) -> Dict[str, Any]:
        with self._lock:
            if self._metrics_cache is None:
                path = Path("models/model_metrics.json")
                if path.exists():
                    with open(path, "r", encoding="utf-8") as f:
                        self._metrics_cache = json.load(f)
                else:
                    self._metrics_cache = {}
            return self._metrics_cache

    def _get_replay_df(self, station_id: str) -> pd.DataFrame:
        with self._lock:
            if station_id not in self._replay_df_cache:
                csv_path = Path(f"data/raw/{station_id}_merged.csv")
                if not csv_path.exists():
                    raise FileNotFoundError(f"Historical dataset missing for {station_id}")
                df_raw = pd.read_csv(csv_path)
                df_raw["date"] = pd.to_datetime(df_raw["date"])
                df_raw = df_raw.sort_values("date").reset_index(drop=True)
                self._replay_df_cache[station_id] = df_raw
            return self._replay_df_cache[station_id]

    @staticmethod
    def _first_crossing_day(
        series_a: List[Optional[float]], series_b: List[Optional[float]], threshold: float
    ) -> int:
        """Returns earliest 0-based forecast day index (0=0-24h, 1=24-48h, 2=48-72h) >= threshold."""
        candidates = []
        for idx, val in enumerate(series_a[:3]):
            fval = _safe_float(val)
            if fval is not None and fval >= threshold:
                candidates.append(idx)
                break
        for idx, val in enumerate(series_b[:3]):
            fval = _safe_float(val)
            if fval is not None and fval >= threshold:
                candidates.append(idx)
                break
        return min(candidates) if candidates else 0

    def determine_alert_level(
        self,
        glofas_medians: List[Optional[float]],
        jalsanket_medians: List[Optional[float]],
        current_discharge: float,
        prev_discharge: float,
        thresholds: Dict[str, Any],
    ) -> Dict[str, Any]:
        watch_th = float(thresholds.get("watch", 1000.0))
        warning_th = float(thresholds.get("warning", 2000.0))
        danger_th = float(thresholds.get("danger", 3000.0))
        rising_th = float(thresholds.get("rising_fast_24h", 150.0))

        # Max flow over next 3 days from either GloFAS or JalSanket (ignoring None/NaN)
        next_3d_glofas = [v for v in (_safe_float(x) for x in glofas_medians[:3]) if v is not None]
        next_3d_jalsanket = [v for v in (_safe_float(x) for x in jalsanket_medians[:3]) if v is not None]
        all_candidate_flows = next_3d_glofas + next_3d_jalsanket
        curr_q = _safe_float(current_discharge) or 0.0
        prev_q = _safe_float(prev_discharge)
        if prev_q is None:
            prev_q = curr_q

        peak_forecast = max(all_candidate_flows) if all_candidate_flows else curr_q

        # 24h change
        delta_24h = curr_q - prev_q
        is_rising_fast = delta_24h >= rising_th

        level = "NORMAL"
        expected_window = "No flood expected in next 72 hours"
        rationale_parts = []

        if peak_forecast >= danger_th:
            level = "DANGER"
            earliest_day = self._first_crossing_day(next_3d_jalsanket, next_3d_glofas, danger_th)
            lead_h = (earliest_day + 1) * 24
            expected_window = f"Within {lead_h-24} to {lead_h} hours"
            rationale_parts.append(
                f"Peak projected discharge of {peak_forecast:.1f} m³/s exceeds the 20-year model Danger threshold ({danger_th:.1f} m³/s)."
            )
        elif peak_forecast >= warning_th:
            level = "WARNING"
            earliest_day = self._first_crossing_day(next_3d_jalsanket, next_3d_glofas, warning_th)
            lead_h = (earliest_day + 1) * 24
            expected_window = f"Within {lead_h-24} to {lead_h} hours"
            rationale_parts.append(
                f"Peak projected discharge of {peak_forecast:.1f} m³/s exceeds the 5-year model Warning threshold ({warning_th:.1f} m³/s)."
            )
        elif peak_forecast >= watch_th:
            level = "WATCH"
            earliest_day = self._first_crossing_day(next_3d_jalsanket, next_3d_glofas, watch_th)
            lead_h = (earliest_day + 1) * 24
            expected_window = f"Within {lead_h-24} to {lead_h} hours"
            rationale_parts.append(
                f"Peak projected discharge of {peak_forecast:.1f} m³/s exceeds the 2-year model Watch threshold ({watch_th:.1f} m³/s)."
            )
        else:
            rationale_parts.append(
                f"Projected discharge peak ({peak_forecast:.1f} m³/s) remains below the 2-year model Watch threshold ({watch_th:.1f} m³/s)."
            )

        if is_rising_fast:
            rationale_parts.append(
                f"Rapid surge detected: +{delta_24h:.1f} m³/s in 24 hours (threshold: +{rising_th:.1f} m³/s)."
            )

        return {
            "level": level,
            "is_rising_fast": is_rising_fast,
            "peak_forecast_m3s": round(peak_forecast, 1),
            "delta_24h_m3s": round(delta_24h, 1),
            "expected_window": expected_window,
            "rationale": " ".join(rationale_parts),
        }

    def compute_action_intelligence(
        self,
        alert_info: Dict[str, Any],
        glofas_forecast: List[Dict[str, Any]],
        jalsanket_forecast: List[Dict[str, Any]],
        thresholds: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Builds operational lead-time intelligence & ensemble consensus from real model tracks.
        Helps local authorities convert river discharge forecasts into concrete evacuation windows.
        """
        watch_th = float(thresholds.get("watch", 1000.0))
        warning_th = float(thresholds.get("warning", 2000.0))
        danger_th = float(thresholds.get("danger", 3000.0))

        g_med = max([_safe_float(x.get("median_m3s")) or 0.0 for x in glofas_forecast[:3]], default=0.0)
        g_p75 = max([_safe_float(x.get("p75_m3s")) or 0.0 for x in glofas_forecast[:3]], default=0.0)
        m_med = max(
            [_safe_float(x.get("discharge_median_m3s", x.get("pred_median_m3s"))) or 0.0 for x in jalsanket_forecast[:3]],
            default=0.0,
        )
        m_p90 = max([_safe_float(x.get("p90_m3s")) or 0.0 for x in jalsanket_forecast[:3]], default=0.0)

        tracks = [g_med, g_p75, m_med, m_p90]
        watch_agree = sum(1 for v in tracks if v >= watch_th)
        warning_agree = sum(1 for v in tracks if v >= warning_th)
        danger_agree = sum(1 for v in tracks if v >= danger_th)

        peak_date = None
        peak_val = -1.0
        for item in jalsanket_forecast[:3]:
            val = _safe_float(item.get("discharge_median_m3s", item.get("pred_median_m3s"))) or 0.0
            if val > peak_val:
                peak_val = val
                peak_date = item.get("date")
        for item in glofas_forecast[:3]:
            val = _safe_float(item.get("median_m3s")) or 0.0
            if val > peak_val:
                peak_val = val
                peak_date = item.get("date")

        level = alert_info.get("level", "NORMAL")
        if level == "DANGER":
            checklist = [
                "Coordinate immediately with District Administration / SDMA / 112 on any official evacuation orders",
                "Assist elderly, children, pregnant women, and persons with disabilities toward designated elevated shelters",
                "Advise communities against ferry/boat crossings and inundated low approach roads",
                "Send Danger-level community caution alerts in local languages and activate Panchayat/volunteer fallbacks",
            ]
            recommended_sms_level = "danger"
        elif level == "WARNING":
            checklist = [
                "Move livestock, food grain, and critical documents to higher ground",
                "Pre-position rescue boats, tarpaulins, and emergency rations at block hubs",
                "Ready cyclone/flood shelters and verify backup generator fuel",
                "Dispatch Warning-level SMS notices in local languages (Bengali/Hindi/Bhojpuri/Maithili)",
            ]
            recommended_sms_level = "warning"
        elif level == "WATCH":
            checklist = [
                "Alert Gram Panchayat volunteers and embankment watchmen for 24h patrol",
                "Advise farmers near riverbanks to secure livestock and pump sets",
                "Verify public shelter keys and drinking water storage",
                "Prepare draft Watch SMS notices for vulnerable villages",
            ]
            recommended_sms_level = "watch"
        else:
            checklist = [
                "Maintain routine daily GloFAS & rainfall monitoring",
                "Verify field-officer contact numbers in the Operator Directory",
                "Run periodic Replay Hindcast drills before monsoon onset",
            ]
            recommended_sms_level = "watch"

        return {
            "ensemble_tracks_total": 4,
            "tracks_note": "4 model/ensemble tracks (GloFAS median, GloFAS p75, JalSanket point, JalSanket p90)",
            "tracks_above_watch": watch_agree,
            "tracks_above_warning": warning_agree,
            "tracks_above_danger": danger_agree,
            "projected_peak_date": peak_date,
            "projected_peak_m3s": round(max(peak_val, 0.0), 1),
            "recommended_sms_level": recommended_sms_level,
            "preparedness_checklist": checklist,
        }

    @staticmethod
    def compute_rainfall_caveat(
        hist_series: List[Dict[str, Any]],
        glofas_forecast: List[Dict[str, Any]],
        alert_level: str,
    ) -> Dict[str, Any]:
        """
        Surfaces supplementary heavy-rainfall context and explicit flash-flood caveats.
        Does NOT claim to predict localized flash floods.
        """
        recent_rains = [_safe_float(h.get("rain_mm")) or 0.0 for h in hist_series[-1:]]
        forecast_3d_rains = [_safe_float(g.get("rain_forecast_mm")) or 0.0 for g in glofas_forecast[:3]]
        window_rains = recent_rains + forecast_3d_rains
        max_24h = max(window_rains) if window_rains else 0.0
        cum_72h = sum(forecast_3d_rains)
        elevated = (max_24h >= 50.0) or (cum_72h >= 100.0)

        if elevated and alert_level == "NORMAL":
            note = (
                f"Heavy rainfall signal ({max_24h:.1f} mm/day peak, {cum_72h:.1f} mm/72h forecast) "
                "while ~5 km GloFAS river discharge stays below 2-yr Watch. Global river grids cannot "
                "guarantee detection of localized flash flooding or drainage overflow; follow IMD nowcasts & local advisories."
            )
        else:
            note = (
                "Global ~5 km GloFAS discharge cannot guarantee detection of localized rapid-onset rainfall, "
                "embankment breaches, or unannounced dam gate releases. Always verify IMD & CWC advisories."
            )

        return {
            "elevated_local_rain": elevated,
            "max_24h_rain_mm": round(max_24h, 1),
            "cum_72h_rain_mm": round(cum_72h, 1),
            "caveat_note": note,
        }

    def get_live_forecast(self, station_id: str, force_refresh: bool = False) -> Dict[str, Any]:
        station = self.station_service.get_station(station_id)
        if not station:
            raise StationNotFoundError(f"Station {station_id} not found")

        lat = station["snapped_lat"]
        lon = station["snapped_lon"]
        thresholds = station.get("thresholds", {})

        # 1. Fetch live flood discharge
        flood_res = self.client.fetch_live_flood(
            lat, lon, past_days=30, forecast_days=7, force_refresh=force_refresh
        )
        flood_data = (flood_res.get("data") or {}).get("daily", {})

        # 2. Fetch live rainfall
        rain_res = self.client.fetch_live_rainfall(
            lat, lon, past_days=30, forecast_days=7, force_refresh=force_refresh
        )
        rain_data = (rain_res.get("data") or {}).get("daily", {})

        times = flood_data.get("time", [])
        discharges = flood_data.get("river_discharge", [])
        medians = flood_data.get("river_discharge_median", [])
        p25s = flood_data.get("river_discharge_p25", [])
        p75s = flood_data.get("river_discharge_p75", [])

        rain_times = rain_data.get("time", [])
        rain_vals = rain_data.get("precipitation_sum", [])
        rain_lookup = dict(zip(rain_times, rain_vals))

        if not times:
            raise RuntimeError("No daily discharge time-series available from Open-Meteo or cache")

        # Find today's index in the returned times
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        today_idx = None
        for idx, t in enumerate(times):
            if t == today_str:
                today_idx = idx
                break
        if today_idx is None:
            if len(times) > 8:
                today_idx = min(30, len(times) - 8)
            else:
                today_idx = len(times) - 1

        # Historical series: up to today_idx (avoid silently turning None into 0.0)
        raw_past_q = [_safe_float(discharges[i]) if i < len(discharges) else None for i in range(today_idx + 1)]
        missing_q_days = sum(1 for v in raw_past_q if v is None)
        if raw_past_q and missing_q_days < len(raw_past_q):
            filled_q = [
                _safe_float(v)
                for v in pd.Series(raw_past_q, dtype="float64").ffill().bfill().tolist()
            ]
        else:
            filled_q = [None for _ in raw_past_q]

        hist_series = []
        for i in range(today_idx + 1):
            t_str = times[i]
            q_val = filled_q[i]
            r_val = _safe_float(rain_lookup.get(t_str))
            hist_series.append({
                "date": t_str,
                "discharge_m3s": round(q_val, 2) if q_val is not None else None,
                "rain_mm": round(r_val, 1) if r_val is not None else 0.0,
            })

        # GloFAS forecast series: 7 days after today
        glofas_forecast = []
        glofas_medians = []
        for i in range(today_idx + 1, min(today_idx + 8, len(times))):
            t_str = times[i]
            med = _safe_float(medians[i]) if i < len(medians) else None
            if med is None and i < len(discharges):
                med = _safe_float(discharges[i])
            if med is None:
                continue
            p25 = _safe_float(p25s[i]) if i < len(p25s) else None
            p75 = _safe_float(p75s[i]) if i < len(p75s) else None
            if p25 is None:
                p25 = med * 0.9
            if p75 is None:
                p75 = med * 1.1
            glofas_medians.append(med)
            r_fcst = _safe_float(rain_lookup.get(t_str))
            glofas_forecast.append({
                "date": t_str,
                "median_m3s": round(med, 2),
                "p25_m3s": round(p25, 2),
                "p75_m3s": round(p75, 2),
                "rain_forecast_mm": round(r_fcst, 1) if r_fcst is not None else 0.0,
            })

        # 3. JalSanket ML 1-3 day forecast (uses strictly past <= today_ts lag features)
        valid_hist = [h for h in hist_series if h["discharge_m3s"] is not None]
        df_recent = pd.DataFrame({
            "date": [h["date"] for h in valid_hist],
            "river_discharge": [h["discharge_m3s"] for h in valid_hist],
            "precipitation_sum": [h["rain_mm"] for h in valid_hist],
        })

        jalsanket_forecast = []
        jalsanket_medians = []
        try:
            today_ts = pd.Timestamp(times[today_idx])
            feat_row = extract_features_at_date(df_recent, today_ts)
            models = self._get_models(station_id)

            for h in [1, 2, 3]:
                h_models = models["horizons"][f"h{h}"]
                log_point = h_models["point"].predict(feat_row)[0]
                log_q10 = h_models["q10"].predict(feat_row)[0]
                log_q90 = h_models["q90"].predict(feat_row)[0]

                point_val = float(np.maximum(0.0, np.exp(log_point) - EPSILON))
                q10_val = float(np.maximum(0.0, np.exp(log_q10) - EPSILON))
                q90_val = float(np.maximum(0.0, np.exp(log_q90) - EPSILON))
                q10_val, point_val, q90_val = enforce_quantile_order(q10_val, point_val, q90_val)

                target_date = (today_ts + pd.Timedelta(days=h)).strftime("%Y-%m-%d")
                jalsanket_medians.append(point_val)
                jalsanket_forecast.append({
                    "date": target_date,
                    "horizon": f"t+{h}d",
                    "discharge_median_m3s": round(point_val, 2),
                    "p10_m3s": round(q10_val, 2),
                    "p90_m3s": round(q90_val, 2),
                })
        except Exception as e:
            logger.warning(f"Could not compute ML inference for {station_id}: {e}")
            jalsanket_medians = glofas_medians[:3]

        curr_q = valid_hist[-1]["discharge_m3s"] if valid_hist and valid_hist[-1]["discharge_m3s"] is not None else 0.0
        prev_q = (
            valid_hist[-2]["discharge_m3s"]
            if len(valid_hist) > 1 and valid_hist[-2]["discharge_m3s"] is not None
            else curr_q
        )

        # 4. Alert Level Calculation
        alert_info = self.determine_alert_level(
            glofas_medians=glofas_medians,
            jalsanket_medians=jalsanket_medians,
            current_discharge=curr_q,
            prev_discharge=prev_q,
            thresholds=thresholds,
        )
        action_intel = self.compute_action_intelligence(
            alert_info=alert_info,
            glofas_forecast=glofas_forecast,
            jalsanket_forecast=jalsanket_forecast,
            thresholds=thresholds,
        )
        rainfall_caveat = self.compute_rainfall_caveat(
            hist_series=hist_series,
            glofas_forecast=glofas_forecast,
            alert_level=alert_info["level"],
        )

        is_seeded_archive = flood_res.get("source") == "seeded_archive"
        is_live_data = flood_res.get("source") in ("live_api", "cache", "stale_cache")
        data_as_of = times[today_idx]
        feed_mode = "seeded_archive" if is_seeded_archive else ("stale_cache" if flood_res.get("is_stale") else "live")
        disclaimer_text = (
            f"Historical local archive seed (data ending {flood_res.get('archive_end_date') or data_as_of}; NOT current live observations). "
            if is_seeded_archive
            else "Modelled discharge (GloFAS via Open-Meteo). Not physical CWC gauge observation."
        )

        combined_errors = [e for e in (flood_res.get("error"), rain_res.get("error")) if e]

        return {
            "mode": "live",
            "feed_mode": feed_mode,
            "is_live_data": is_live_data,
            "data_as_of": data_as_of,
            "station": station,
            "current_time_utc": datetime.now(timezone.utc).isoformat(),
            "data_source_disclaimer": disclaimer_text,
            "attribution": "Open-Meteo.com, Copernicus / GloFAS",
            "open_meteo_status": {
                "flood": flood_res["source"],
                "flood_cache_age_min": flood_res.get("cache_age_minutes"),
                "is_seeded_archive": is_seeded_archive,
                "archive_end_date": flood_res.get("archive_end_date"),
                "missing_discharge_days": missing_q_days,
                "rain": rain_res["source"],
                "rain_cache_age_min": rain_res.get("cache_age_minutes"),
                "rain_is_seeded": rain_res.get("source") == "seeded_archive",
                "error": " | ".join(combined_errors) if combined_errors else None,
            },
            "alert": alert_info,
            "rainfall_caveat": rainfall_caveat,
            "action_intelligence": action_intel,
            "thresholds": thresholds,
            "history_30d": hist_series,
            "glofas_7d_forecast": glofas_forecast,
            "jalsanket_ml_3d_forecast": jalsanket_forecast,
        }

    def get_replay_forecast(self, station_id: str, asof_date: str) -> Dict[str, Any]:
        """
        Replay / Hindcast mode.
        Strict requirement: uses ONLY data <= asof_date to predict t+1, t+2, t+3.
        Then loads actual outcome to compare!
        """
        station = self.station_service.get_station(station_id)
        if not station:
            raise StationNotFoundError(f"Station {station_id} not found")

        clean_asof = asof_date.strip()
        if not ASOF_DATE_REGEX.match(clean_asof):
            raise ValueError("Invalid as-of date format. Expected YYYY-MM-DD.")
        try:
            datetime.strptime(clean_asof, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("Invalid calendar date for as-of parameter.") from exc

        asof_ts = pd.Timestamp(clean_asof)
        if asof_ts < pd.Timestamp("2021-01-01") or asof_ts > pd.Timestamp("2025-12-25"):
            raise ValueError("As-of date must be within test period (2021-01-01 to 2025-12-25)")

        df_raw = self._get_replay_df(station_id)

        # Strictly truncate history up to asof_ts
        df_past = df_raw[df_raw["date"] <= asof_ts].copy()

        # Inference features strictly on past data
        feat_row = extract_features_at_date(df_past, asof_ts)
        models = self._get_models(station_id)

        # Generate 1-3 day predictions
        ml_preds = []
        ml_medians = []
        for h in [1, 2, 3]:
            h_models = models["horizons"][f"h{h}"]
            log_point = h_models["point"].predict(feat_row)[0]
            log_q10 = h_models["q10"].predict(feat_row)[0]
            log_q90 = h_models["q90"].predict(feat_row)[0]

            point_val = float(np.maximum(0.0, np.exp(log_point) - EPSILON))
            q10_val = float(np.maximum(0.0, np.exp(log_q10) - EPSILON))
            q90_val = float(np.maximum(0.0, np.exp(log_q90) - EPSILON))
            q10_val, point_val, q90_val = enforce_quantile_order(q10_val, point_val, q90_val)

            t_date = (asof_ts + pd.Timedelta(days=h)).strftime("%Y-%m-%d")
            ml_medians.append(point_val)
            ml_preds.append({
                "date": t_date,
                "horizon": f"t+{h}d",
                "pred_median_m3s": round(point_val, 2),
                "p10_m3s": round(q10_val, 2),
                "p90_m3s": round(q90_val, 2),
            })

        # Get past 14 days and actual future 7 days for the hydrograph
        win_start = asof_ts - pd.Timedelta(days=14)
        win_end = asof_ts + pd.Timedelta(days=7)
        df_window = df_raw[(df_raw["date"] >= win_start) & (df_raw["date"] <= win_end)].copy()

        pred_map = {p["date"]: p for p in ml_preds}
        persistence_val = _safe_float(df_past.iloc[-1]["river_discharge"]) or 0.0

        hydrograph = []
        for _, row in df_window.iterrows():
            d_str = row["date"].strftime("%Y-%m-%d")
            is_future = bool(row["date"] > asof_ts)
            is_asof = bool(row["date"] == asof_ts)
            pred_item = pred_map.get(d_str)
            actual_q = _safe_float(row["river_discharge"])
            rain_v = _safe_float(row["precipitation_sum"])

            hydrograph.append({
                "date": d_str,
                "is_asof_date": is_asof,
                "is_future": is_future,
                "actual_discharge_m3s": round(actual_q, 2) if actual_q is not None else None,
                "rain_mm": round(rain_v, 1) if rain_v is not None else 0.0,
                "pred_median_m3s": pred_item["pred_median_m3s"] if pred_item else None,
                "p10_m3s": pred_item["p10_m3s"] if pred_item else None,
                "p90_m3s": pred_item["p90_m3s"] if pred_item else None,
                "persistence_m3s": round(persistence_val, 2) if is_future and (row["date"] - asof_ts).days <= 3 else None,
            })

        thresholds = station.get("thresholds", {})
        curr_q = _safe_float(df_past.iloc[-1]["river_discharge"]) or 0.0
        prev_q = (_safe_float(df_past.iloc[-2]["river_discharge"]) if len(df_past) > 1 else None)
        if prev_q is None:
            prev_q = curr_q
        alert_info = self.determine_alert_level(
            glofas_medians=ml_medians,
            jalsanket_medians=ml_medians,
            current_discharge=curr_q,
            prev_discharge=prev_q,
            thresholds=thresholds,
        )
        action_intel = self.compute_action_intelligence(
            alert_info=alert_info,
            glofas_forecast=[],
            jalsanket_forecast=ml_preds,
            thresholds=thresholds,
        )

        metrics_data = self._get_metrics()
        st_metrics = metrics_data.get(station_id, {})
        top_peaks = st_metrics.get("top_test_peaks", [])

        return {
            "mode": "replay",
            "label": "Hindcast (Historical Simulation)",
            "station": station,
            "asof_date": clean_asof,
            "persistence_value_m3s": round(persistence_val, 2),
            "alert": alert_info,
            "action_intelligence": action_intel,
            "thresholds": thresholds,
            "hydrograph": hydrograph,
            "predictions_1_to_3d": ml_preds,
            "top_peaks": top_peaks,
            "note": "Forecast strictly computed using features derived from records up to the chosen as-of date.",
        }
