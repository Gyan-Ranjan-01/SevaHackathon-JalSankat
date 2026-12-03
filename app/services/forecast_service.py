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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
import joblib
import numpy as np
import pandas as pd

from app.services.open_meteo_client import OpenMeteoClient
from app.services.station_service import StationService
from ml.features import build_features_df, extract_features_at_date, FEATURE_COLUMNS, EPSILON

logger = logging.getLogger("jalsanket.forecast")


class ForecastService:
    def __init__(self, station_service: StationService, client: Optional[OpenMeteoClient] = None):
        self.station_service = station_service
        self.client = client or OpenMeteoClient()
        self._models_cache: Dict[str, Any] = {}
        self._metrics_cache: Optional[Dict[str, Any]] = None

    def _get_models(self, station_id: str) -> Any:
        if station_id not in self._models_cache:
            path = Path(f"models/{station_id}_models.joblib")
            if not path.exists():
                raise FileNotFoundError(f"Model file {path} not found.")
            self._models_cache[station_id] = joblib.load(path)
        return self._models_cache[station_id]

    def _get_metrics(self) -> Dict[str, Any]:
        if self._metrics_cache is None:
            path = Path("models/model_metrics.json")
            if path.exists():
                with open(path, "r", encoding="utf-8") as f:
                    self._metrics_cache = json.load(f)
            else:
                self._metrics_cache = {}
        return self._metrics_cache

    def determine_alert_level(
        self,
        glofas_medians: List[float],
        jalsanket_medians: List[float],
        current_discharge: float,
        prev_discharge: float,
        thresholds: Dict[str, Any]
    ) -> Dict[str, Any]:
        watch_th = thresholds.get("watch", 1000.0)
        warning_th = thresholds.get("warning", 2000.0)
        danger_th = thresholds.get("danger", 3000.0)
        rising_th = thresholds.get("rising_fast_24h", 150.0)
        
        # Max flow over next 3 days from either GloFAS or JalSanket
        next_3d_glofas = glofas_medians[:3] if len(glofas_medians) >= 3 else glofas_medians
        next_3d_jalsanket = jalsanket_medians[:3] if len(jalsanket_medians) >= 3 else jalsanket_medians
        all_candidate_flows = next_3d_glofas + next_3d_jalsanket
        peak_forecast = max(all_candidate_flows) if all_candidate_flows else current_discharge
        
        # 24h change
        delta_24h = current_discharge - prev_discharge
        is_rising_fast = delta_24h >= rising_th
        
        level = "NORMAL"
        expected_window = "No flood expected in next 72 hours"
        rationale_parts = []
        
        if peak_forecast >= danger_th:
            level = "DANGER"
            # find first crossing day
            for day_idx, q_val in enumerate(next_3d_jalsanket + next_3d_glofas):
                if q_val >= danger_th:
                    lead_h = (min(day_idx, 2) + 1) * 24
                    expected_window = f"Within {lead_h-24} to {lead_h} hours"
                    break
            rationale_parts.append(
                f"Peak projected discharge of {peak_forecast:.1f} m³/s exceeds the 20-year Danger threshold ({danger_th:.1f} m³/s)."
            )
        elif peak_forecast >= warning_th:
            level = "WARNING"
            for day_idx, q_val in enumerate(next_3d_jalsanket + next_3d_glofas):
                if q_val >= warning_th:
                    lead_h = (min(day_idx, 2) + 1) * 24
                    expected_window = f"Within {lead_h-24} to {lead_h} hours"
                    break
            rationale_parts.append(
                f"Peak projected discharge of {peak_forecast:.1f} m³/s exceeds the 5-year Warning threshold ({warning_th:.1f} m³/s)."
            )
        elif peak_forecast >= watch_th:
            level = "WATCH"
            for day_idx, q_val in enumerate(next_3d_jalsanket + next_3d_glofas):
                if q_val >= watch_th:
                    lead_h = (min(day_idx, 2) + 1) * 24
                    expected_window = f"Within {lead_h-24} to {lead_h} hours"
                    break
            rationale_parts.append(
                f"Peak projected discharge of {peak_forecast:.1f} m³/s exceeds the 2-year Watch threshold ({watch_th:.1f} m³/s)."
            )
        else:
            rationale_parts.append(
                f"Projected discharge peak ({peak_forecast:.1f} m³/s) remains comfortably below the 2-year Watch threshold ({watch_th:.1f} m³/s)."
            )
            
        if is_rising_fast:
            rationale_parts.append(f"Rapid surge detected: +{delta_24h:.1f} m³/s in 24 hours (threshold: +{rising_th:.1f} m³/s).")
            
        return {
            "level": level,
            "is_rising_fast": is_rising_fast,
            "peak_forecast_m3s": round(peak_forecast, 1),
            "delta_24h_m3s": round(delta_24h, 1),
            "expected_window": expected_window,
            "rationale": " ".join(rationale_parts)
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

        # Check 4 forecast tracks over the next 72 hours:
        # GloFAS median, GloFAS p75, JalSanket median, JalSanket p90
        g_med = max([float(x.get("median_m3s") or 0.0) for x in glofas_forecast[:3]], default=0.0)
        g_p75 = max([float(x.get("p75_m3s") or 0.0) for x in glofas_forecast[:3]], default=0.0)
        m_med = max([float(x.get("discharge_median_m3s", x.get("pred_median_m3s")) or 0.0) for x in jalsanket_forecast[:3]], default=0.0)
        m_p90 = max([float(x.get("p90_m3s") or 0.0) for x in jalsanket_forecast[:3]], default=0.0)

        tracks = [g_med, g_p75, m_med, m_p90]
        watch_agree = sum(1 for v in tracks if v >= watch_th)
        warning_agree = sum(1 for v in tracks if v >= warning_th)
        danger_agree = sum(1 for v in tracks if v >= danger_th)

        # Find projected peak date over next 3 days
        peak_date = None
        peak_val = -1.0
        for item in jalsanket_forecast[:3]:
            val = float(item.get("discharge_median_m3s", item.get("pred_median_m3s")) or 0.0)
            if val > peak_val:
                peak_val = val
                peak_date = item.get("date")
        for item in glofas_forecast[:3]:
            val = float(item.get("median_m3s") or 0.0)
            if val > peak_val:
                peak_val = val
                peak_date = item.get("date")

        level = alert_info.get("level", "NORMAL")
        if level == "DANGER":
            checklist = [
                "Immediate evacuation of low-lying wards to designated elevated shelters",
                "Prioritize elderly, children, pregnant women, and persons with disabilities",
                "Restrict all ferry/boat movement and barricade inundated approach roads",
                "Broadcast multilingual Danger SMS + Voice alerts; coordinate 112 response teams"
            ]
            recommended_sms_level = "danger"
        elif level == "WARNING":
            checklist = [
                "Move livestock, food grain, and critical documents to higher ground",
                "Pre-position rescue boats, tarpaulins, and emergency rations at block hubs",
                "Ready cyclone/flood shelters and verify backup generator fuel",
                "Dispatch Warning-level SMS notices in local languages (Bengali/Hindi/Bhojpuri/Maithili)"
            ]
            recommended_sms_level = "warning"
        elif level == "WATCH":
            checklist = [
                "Alert Gram Panchayat volunteers and embankment watchmen for 24h patrol",
                "Advise farmers near riverbanks to secure livestock and pump sets",
                "Verify public shelter keys and drinking water storage",
                "Prepare draft Watch SMS notices for vulnerable villages"
            ]
            recommended_sms_level = "watch"
        else:
            checklist = [
                "Maintain routine daily GloFAS & rainfall monitoring",
                "Verify field-officer contact numbers in the Operator Directory",
                "Run periodic Replay Hindcast drills before monsoon onset"
            ]
            recommended_sms_level = "watch"

        return {
            "ensemble_tracks_total": 4,
            "tracks_above_watch": watch_agree,
            "tracks_above_warning": warning_agree,
            "tracks_above_danger": danger_agree,
            "projected_peak_date": peak_date,
            "projected_peak_m3s": round(max(peak_val, 0.0), 1),
            "recommended_sms_level": recommended_sms_level,
            "preparedness_checklist": checklist,
        }

    def get_live_forecast(self, station_id: str) -> Dict[str, Any]:
        station = self.station_service.get_station(station_id)
        if not station:
            raise ValueError(f"Station {station_id} not found")
            
        lat = station["snapped_lat"]
        lon = station["snapped_lon"]
        thresholds = station.get("thresholds", {})
        
        # 1. Fetch live flood discharge
        flood_res = self.client.fetch_live_flood(lat, lon, past_days=30, forecast_days=7)
        flood_data = flood_res["data"].get("daily", {})
        
        # 2. Fetch live rainfall
        rain_res = self.client.fetch_live_rainfall(lat, lon, past_days=30, forecast_days=7)
        rain_data = rain_res["data"].get("daily", {})
        
        times = flood_data.get("time", [])
        discharges = flood_data.get("river_discharge", [])
        medians = flood_data.get("river_discharge_median", [])
        p25s = flood_data.get("river_discharge_p25", [])
        p75s = flood_data.get("river_discharge_p75", [])
        
        rain_times = rain_data.get("time", [])
        rain_vals = rain_data.get("precipitation_sum", [])
        rain_lookup = dict(zip(rain_times, rain_vals))
        
        if not times:
            raise ValueError("No daily discharge time-series available from Open-Meteo or cache")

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
            
        # Historical series: up to today_idx
        hist_series = []
        for i in range(today_idx + 1):
            t_str = times[i]
            q_val = discharges[i] if i < len(discharges) else None
            hist_series.append({
                "date": t_str,
                "discharge_m3s": round(float(q_val), 2) if q_val is not None else None,
                "rain_mm": round(float(rain_lookup.get(t_str, 0.0)), 1)
            })
            
        # GloFAS forecast series: 7 days after today
        glofas_forecast = []
        glofas_medians = []
        for i in range(today_idx + 1, min(today_idx + 8, len(times))):
            t_str = times[i]
            med = medians[i] if i < len(medians) and medians[i] is not None else (discharges[i] if i < len(discharges) else 0.0)
            p25 = p25s[i] if i < len(p25s) and p25s[i] is not None else med * 0.9
            p75 = p75s[i] if i < len(p75s) and p75s[i] is not None else med * 1.1
            glofas_medians.append(float(med) if med else 0.0)
            glofas_forecast.append({
                "date": t_str,
                "median_m3s": round(float(med), 2) if med is not None else None,
                "p25_m3s": round(float(p25), 2) if p25 is not None else None,
                "p75_m3s": round(float(p75), 2) if p75 is not None else None,
                "rain_forecast_mm": round(float(rain_lookup.get(t_str, 0.0)), 1)
            })
            
        # 3. JalSanket ML 1-3 day forecast
        # Build features from the recent 30-day history DataFrame
        df_recent = pd.DataFrame({
            "date": [h["date"] for h in hist_series],
            "river_discharge": [h["discharge_m3s"] if h["discharge_m3s"] is not None else 0.0 for h in hist_series],
            "precipitation_sum": [h["rain_mm"] for h in hist_series]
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
                
                target_date = (today_ts + pd.Timedelta(days=h)).strftime("%Y-%m-%d")
                jalsanket_medians.append(point_val)
                jalsanket_forecast.append({
                    "date": target_date,
                    "horizon": f"t+{h}d",
                    "discharge_median_m3s": round(point_val, 2),
                    "p10_m3s": round(q10_val, 2),
                    "p90_m3s": round(q90_val, 2)
                })
        except Exception as e:
            logger.warning(f"Could not compute ML inference for {station_id}: {e}")
            jalsanket_medians = glofas_medians[:3]
            
        # Current discharge
        curr_q = (hist_series[-1]["discharge_m3s"] or 0.0) if hist_series else 0.0
        prev_q = (
            hist_series[-2]["discharge_m3s"]
            if len(hist_series) > 1 and hist_series[-2]["discharge_m3s"] is not None
            else curr_q
        )
        
        # 4. Alert Level Calculation
        alert_info = self.determine_alert_level(
            glofas_medians=glofas_medians,
            jalsanket_medians=jalsanket_medians,
            current_discharge=curr_q,
            prev_discharge=prev_q,
            thresholds=thresholds
        )
        action_intel = self.compute_action_intelligence(
            alert_info=alert_info,
            glofas_forecast=glofas_forecast,
            jalsanket_forecast=jalsanket_forecast,
            thresholds=thresholds,
        )
        
        return {
            "mode": "live",
            "station": station,
            "current_time_utc": datetime.now(timezone.utc).isoformat(),
            "data_source_disclaimer": "Modelled discharge (GloFAS via Open-Meteo). Not physical CWC gauge observation.",
            "attribution": "Open-Meteo.com, Copernicus / GloFAS",
            "open_meteo_status": {
                "flood": flood_res["source"],
                "flood_cache_age_min": flood_res.get("cache_age_minutes"),
                "rain": rain_res["source"],
                "rain_cache_age_min": rain_res.get("cache_age_minutes"),
                "error": flood_res.get("error") or rain_res.get("error")
            },
            "alert": alert_info,
            "action_intelligence": action_intel,
            "thresholds": thresholds,
            "history_30d": hist_series,
            "glofas_7d_forecast": glofas_forecast,
            "jalsanket_ml_3d_forecast": jalsanket_forecast
        }

    def get_replay_forecast(self, station_id: str, asof_date: str) -> Dict[str, Any]:
        """
        Replay / Hindcast mode.
        Strict requirement: uses ONLY data <= asof_date to predict t+1, t+2, t+3.
        Then loads actual outcome to compare!
        """
        station = self.station_service.get_station(station_id)
        if not station:
            raise ValueError(f"Station {station_id} not found")
            
        csv_path = Path(f"data/raw/{station_id}_merged.csv")
        if not csv_path.exists():
            raise FileNotFoundError(f"Historical dataset missing for {station_id}")
            
        df_raw = pd.read_csv(csv_path)
        df_raw["date"] = pd.to_datetime(df_raw["date"])
        df_raw = df_raw.sort_values("date").reset_index(drop=True)
        
        asof_ts = pd.Timestamp(asof_date)
        if asof_ts < pd.Timestamp("2021-01-01") or asof_ts > pd.Timestamp("2025-12-25"):
            raise ValueError(f"As-of date must be within test period (2021-01-01 to 2025-12-25)")
            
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
            
            t_date = (asof_ts + pd.Timedelta(days=h)).strftime("%Y-%m-%d")
            ml_medians.append(point_val)
            ml_preds.append({
                "date": t_date,
                "horizon": f"t+{h}d",
                "pred_median_m3s": round(point_val, 2),
                "p10_m3s": round(q10_val, 2),
                "p90_m3s": round(q90_val, 2)
            })
            
        # Get past 14 days and actual future 7 days for the hydrograph
        win_start = asof_ts - pd.Timedelta(days=14)
        win_end = asof_ts + pd.Timedelta(days=7)
        df_window = df_raw[(df_raw["date"] >= win_start) & (df_raw["date"] <= win_end)].copy()
        
        # Merge actual with predictions
        pred_map = {p["date"]: p for p in ml_preds}
        persistence_val = float(df_past.iloc[-1]["river_discharge"])
        
        hydrograph = []
        for _, row in df_window.iterrows():
            d_str = row["date"].strftime("%Y-%m-%d")
            is_future = row["date"] > asof_ts
            is_asof = row["date"] == asof_ts
            pred_item = pred_map.get(d_str)
            
            hydrograph.append({
                "date": d_str,
                "is_asof_date": is_asof,
                "is_future": is_future,
                "actual_discharge_m3s": round(float(row["river_discharge"]), 2),
                "rain_mm": round(float(row["precipitation_sum"]), 1),
                "pred_median_m3s": pred_item["pred_median_m3s"] if pred_item else None,
                "p10_m3s": pred_item["p10_m3s"] if pred_item else None,
                "p90_m3s": pred_item["p90_m3s"] if pred_item else None,
                "persistence_m3s": round(persistence_val, 2) if is_future and (row["date"] - asof_ts).days <= 3 else None
            })
            
        # Alert calculation as-of date
        thresholds = station.get("thresholds", {})
        curr_q = float(df_past.iloc[-1]["river_discharge"])
        prev_q = float(df_past.iloc[-2]["river_discharge"]) if len(df_past) > 1 else curr_q
        alert_info = self.determine_alert_level(
            glofas_medians=ml_medians,
            jalsanket_medians=ml_medians,
            current_discharge=curr_q,
            prev_discharge=prev_q,
            thresholds=thresholds
        )
        action_intel = self.compute_action_intelligence(
            alert_info=alert_info,
            glofas_forecast=[],
            jalsanket_forecast=ml_preds,
            thresholds=thresholds,
        )
        
        # Top test peaks for 1-click exploration
        metrics_data = self._get_metrics()
        st_metrics = metrics_data.get(station_id, {})
        top_peaks = st_metrics.get("top_test_peaks", [])
        
        return {
            "mode": "replay",
            "label": "Hindcast (Historical Simulation)",
            "station": station,
            "asof_date": asof_date,
            "persistence_value_m3s": round(persistence_val, 2),
            "alert": alert_info,
            "action_intelligence": action_intel,
            "thresholds": thresholds,
            "hydrograph": hydrograph,
            "predictions_1_to_3d": ml_preds,
            "top_peaks": top_peaks,
            "note": "Forecast strictly computed using features derived from records up to the chosen as-of date."
        }
