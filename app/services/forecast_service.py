"""
Forecast Service: Orchestrates Live and Hindcast/Replay flood forecasts.
Enforces all core hydrological rules:
- Honest labels: "modelled discharge (GloFAS via Open-Meteo)"
- Replay mode uses data strictly <= asof_date
- Alert level derives from highest level implied by GloFAS median or JalSanket median over next 3 days
- Rationale and crossing window generation
"""

import concurrent.futures
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
import joblib
import numpy as np
import pandas as pd

from app.services.open_meteo_client import OpenMeteoClient
from app.services.station_service import StationService
from ml.config import MAX_FORECAST_AGE_HOURS, DATA_END_DATE, REPLAY_MIN_DATE, UPSTREAM_CELLS
from ml.features import (
    enforce_quantile_order,
    extract_features_at_date,
    EPSILON,
)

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

    def _predict_3d_from_features(
        self, station_id: str, feat_row: pd.DataFrame, current_q: float, base_date: pd.Timestamp, pred_key: str = "discharge_median_m3s"
    ) -> tuple[List[Dict[str, Any]], List[float]]:
        """Run 1..3d model predictions supporting both 'direct' and 'residual' formulations."""
        models = self._get_models(station_id)
        formulation = models.get("formulation", "direct")
        base_log = float(np.log(max(current_q, 0.0) + EPSILON))
        preds: List[Dict[str, Any]] = []
        medians: List[float] = []
        for h in [1, 2, 3]:
            h_models = models["horizons"][f"h{h}"]
            raw_pt = float(h_models["point"].predict(feat_row)[0])
            raw_10 = float(h_models["q10"].predict(feat_row)[0])
            raw_90 = float(h_models["q90"].predict(feat_row)[0])
            if formulation == "residual":
                log_point = float(np.clip(base_log + raw_pt, -10.0, 13.0))
                log_q10 = float(np.clip(base_log + raw_10, -10.0, 13.0))
                log_q90 = float(np.clip(base_log + raw_90, -10.0, 13.0))
            else:
                log_point = float(np.clip(raw_pt, -10.0, 13.0))
                log_q10 = float(np.clip(raw_10, -10.0, 13.0))
                log_q90 = float(np.clip(raw_90, -10.0, 13.0))

            point_val = float(np.maximum(0.0, np.exp(log_point) - EPSILON))
            q10_val = float(np.maximum(0.0, np.exp(log_q10) - EPSILON))
            q90_val = float(np.maximum(0.0, np.exp(log_q90) - EPSILON))
            q10_val, point_val, q90_val = enforce_quantile_order(q10_val, point_val, q90_val)

            t_date = (base_date + pd.Timedelta(days=h)).strftime("%Y-%m-%d")
            medians.append(point_val)
            preds.append({
                "date": t_date,
                "horizon": f"t+{h}d",
                pred_key: round(point_val, 2),
                "p10_m3s": round(q10_val, 2),
                "p90_m3s": round(q90_val, 2),
            })
        return preds, medians

    def _get_metrics(self) -> Dict[str, Any]:
        if self._metrics_cache is None:
            path = Path("models/model_metrics.json")
            if path.exists():
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    # Keep only station dictionaries for public /api/metrics compatibility
                    self._metrics_cache = {k: v for k, v in data.items() if isinstance(v, dict) and "horizons" in v}
            else:
                self._metrics_cache = {}
        return self._metrics_cache

    @staticmethod
    def _first_crossing_day(
        series_a: List[float], series_b: List[float], threshold: float
    ) -> int:
        """Returns earliest 0-based forecast day index (0=0-24h, 1=24-48h, 2=48-72h) >= threshold."""
        candidates = []
        for idx, val in enumerate(series_a[:3]):
            if val is not None and val >= threshold:
                candidates.append(idx)
                break
        for idx, val in enumerate(series_b[:3]):
            if val is not None and val >= threshold:
                candidates.append(idx)
                break
        return min(candidates) if candidates else 0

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
                "Coordinate immediately with District Administration / SDMA / 112 on any official evacuation orders",
                "Assist elderly, children, pregnant women, and persons with disabilities toward designated elevated shelters",
                "Advise communities against ferry/boat crossings and inundated low approach roads",
                "Send Danger-level community caution alerts in local languages and activate Panchayat/volunteer fallbacks"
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
            "tracks_note": "4 model/ensemble tracks (GloFAS median, GloFAS p75, JalSanket point, JalSanket p90)",
            "tracks_above_watch": watch_agree,
            "tracks_above_warning": warning_agree,
            "tracks_above_danger": danger_agree,
            "p90_warning_advisory": bool(m_p90 >= warning_th),
            "p90_peak_m3s": round(max(m_p90, 0.0), 1),
            "projected_peak_date": peak_date,
            "projected_peak_m3s": round(max(peak_val, 0.0), 1),
            "recommended_sms_level": recommended_sms_level,
            "preparedness_checklist": checklist,
        }

    def compute_probabilistic_and_confidence_advisory(
        self,
        station_id: str,
        df_window: pd.DataFrame,
        asof_ts: pd.Timestamp,
        thresholds: Dict[str, Any],
        action_intel: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Compute calibrated 1-3d exceedance probabilities & Darakeswar/flashy low-confidence notice."""
        models = self._get_models(station_id)
        wc = models.get("warning_classifier") or {}
        watch_prob = None
        warn_prob = None
        if wc:
            try:
                from ml.features import build_features_df
                from ml.warning_experiments import predict_calibrated_proba
                df_c = build_features_df(df_window[df_window["date"] <= asof_ts].copy(), include_targets=False)
                row_df = df_c[df_c["date"] == asof_ts]
                if row_df.empty:
                    row_df = df_c.iloc[[-1]]
                if not row_df.isna().any().any():
                    watch_th = float(wc.get("prod_watch_th", thresholds.get("watch", 1000.0)))
                    warn_th = float(wc.get("prod_warn_th", thresholds.get("warning", 2000.0)))
                    if wc.get("watch_clf") is not None:
                        watch_prob = round(float(predict_calibrated_proba(wc["watch_clf"], wc.get("watch_iso"), row_df, watch_th, warn_th)[0]), 3)
                    if wc.get("clf") is not None:
                        warn_prob = round(float(predict_calibrated_proba(wc["clf"], wc.get("iso"), row_df, watch_th, warn_th)[0]), 3)
            except Exception as exc:
                logger.debug("Classifier probability unavailable for %s: %s", station_id, exc)

        is_low_conf = station_id == "darakeswar_arambagh" or bool(wc.get("low_confidence_warning", False) and station_id == "darakeswar_arambagh")
        p90_warn = bool(action_intel.get("p90_warning_advisory"))
        note = None
        if is_low_conf:
            note = (
                "Lower confidence on Darakeswar sudden rises: median forecasts (p50) missed 4/4 historical Warning crests "
                "in 2010–2026 Walk-Forward checks due to fast steep-slope storm surges (p90 upper bound caught 3/4 at 0.18 false alarms/season). "
                "Follow CWC/IMD and District warnings during heavy rain even when status reads Safe/Watch."
            )
        elif p90_warn:
            note = (
                f"Upper quantile (p90={action_intel.get('p90_peak_m3s')} m³/s) crosses Warning threshold — "
                "early high-risk tail signal; monitor updates closely."
            )

        return {
            "low_confidence": is_low_conf,
            "p90_warning_advisory": p90_warn,
            "watch_probability_1_3d": watch_prob,
            "warning_probability_1_3d": warn_prob,
            "advisory_note": note,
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
        recent_rains = [float(h.get("rain_mm") or 0.0) for h in hist_series[-1:]]
        forecast_3d_rains = [float(g.get("rain_forecast_mm") or 0.0) for g in glofas_forecast[:3]]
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

    @staticmethod
    def _classify_series_level(values: List[float], thresholds: Dict[str, Any]) -> tuple[str, Optional[float]]:
        if not values:
            return "UNAVAILABLE", None
        peak = max(float(v) for v in values if v is not None)
        danger_th = float(thresholds.get("danger", 3000.0))
        warning_th = float(thresholds.get("warning", 2000.0))
        watch_th = float(thresholds.get("watch", 1000.0))
        if peak >= danger_th:
            return "DANGER", round(peak, 1)
        if peak >= warning_th:
            return "WARNING", round(peak, 1)
        if peak >= watch_th:
            return "WATCH", round(peak, 1)
        return "NORMAL", round(peak, 1)

    def compute_sources_comparison(
        self,
        station: Dict[str, Any],
        glofas_forecast: List[Dict[str, Any]],
        jalsanket_forecast: List[Dict[str, Any]],
        thresholds: Dict[str, Any],
        is_replay: bool = False,
    ) -> Dict[str, Any]:
        """Side-by-side labelled source comparison (JalSanket, GloFAS, official CWC/state bulletin links) with explicit disagreement notice."""
        js_vals = [
            float(x.get("discharge_median_m3s", x.get("pred_median_m3s")) or 0.0)
            for x in jalsanket_forecast[:3]
        ]
        js_p10s = [float(x.get("p10_m3s") or 0.0) for x in jalsanket_forecast[:3]]
        js_p90s = [float(x.get("p90_m3s") or 0.0) for x in jalsanket_forecast[:3]]
        gl_vals = [float(x.get("median_m3s") or 0.0) for x in glofas_forecast[:3]]

        js_level, js_peak = self._classify_series_level(js_vals, thresholds)
        gl_level, gl_peak = self._classify_series_level(gl_vals, thresholds)

        watch_th = float(thresholds.get("watch", 1000.0))
        disagree = False
        disagree_note = "JalSanket and raw GloFAS 1–3d outlooks agree on the current threshold tier."
        if js_level != "UNAVAILABLE" and gl_level != "UNAVAILABLE":
            if js_level != gl_level:
                disagree = True
                disagree_note = (
                    f"Sources disagree: JalSanket 1–3d outlook signals {js_level} ({js_peak} m³/s) "
                    f"while raw GloFAS 1–3d signals {gl_level} ({gl_peak} m³/s). "
                    "Inspect both curves and follow official CWC/IMD advisories."
                )
            elif js_peak is not None and gl_peak is not None and abs(js_peak - gl_peak) >= 0.25 * max(watch_th, 1.0):
                disagree = True
                disagree_note = (
                    f"Sources diverge in magnitude: JalSanket peak ({js_peak} m³/s) differs from raw GloFAS "
                    f"({gl_peak} m³/s). Check official CWC gauge bulletins."
                )
        elif is_replay:
            disagree_note = "Historical Replay mode: compares JalSanket causal hindcast against archived GloFAS reanalysis (no live forecast feed queried)."

        state = str(station.get("state", ""))
        state_dept = (
            "West Bengal Irrigation & Waterways Dept. (WB IWD)"
            if "Bengal" in state
            else "Bihar Water Resources Dept. (WRD) / FMISC"
        )
        return {
            "jalsanket": {
                "label": "JalSanket 1–3d Modelled Outlook",
                "level": js_level,
                "peak_m3s": js_peak,
                "p10_peak_m3s": round(max(js_p10s), 1) if js_p10s else None,
                "p90_peak_m3s": round(max(js_p90s), 1) if js_p90s else None,
                "data_kind": "Quantile ML (HGBR p10/p50/p90) on GloFAS + ERA5 inputs",
            },
            "glofas": {
                "label": "Copernicus GloFAS 1–3d Forecast",
                "level": gl_level,
                "peak_m3s": gl_peak,
                "data_kind": "Global ~5 km Copernicus GloFAS v4 ensemble median",
            },
            "official_bulletin": {
                "label": f"Official CWC & {state_dept}",
                "status_text": "Check the official portals for gauge heights and warnings. JalSanket does not automatically receive gauge readings.",
                "links": [
                    ({"name": "West Bengal Irrigation & Waterways", "url": "https://wbiwd.gov.in/"}
                     if "Bengal" in state else
                     {"name": "Bihar FMISC flood bulletins", "url": "https://www.fmiscwrdbihar.gov.in/fmis/Default.aspx"}),
                    {"name": "CWC Flood Forecasting Portal", "url": "https://ffs.india-water.gov.in/"},
                    {"name": "IMD Mausam Heavy Rain Alerts", "url": "https://mausam.imd.gov.in/"},
                    {"name": "NDMA SACHET Common Alerts", "url": "https://sachet.ndma.gov.in/"},
                ],
                "emergency_helpline": "112",
            },
            "sources_disagree": disagree,
            "comparison_note": disagree_note,
        }

    def get_live_forecast(self, station_id: str) -> Dict[str, Any]:
        station = self.station_service.get_station(station_id)
        if not station:
            raise ValueError(f"Station {station_id} not found")
            
        lat = station["snapped_lat"]
        lon = station["snapped_lon"]
        thresholds = station.get("thresholds", {})
        
        # 1 & 2 (+ optional upstream cell). Fetch live flood, rainfall & upstream in parallel
        up_cfg = UPSTREAM_CELLS.get(station_id)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            f_flood = pool.submit(self.client.fetch_live_flood, lat, lon, 30, 7)
            f_rain = pool.submit(self.client.fetch_live_rainfall, lat, lon, 30, 7)
            f_up = (
                pool.submit(self.client.fetch_live_flood, float(up_cfg["lat"]), float(up_cfg["lon"]), 30, 1)
                if up_cfg and not self.client._is_offline_demo_mode()
                else None
            )
            flood_res = f_flood.result()
            rain_res = f_rain.result()
            up_res = None
            if f_up is not None and not flood_res.get("is_seeded"):
                try:
                    up_res = f_up.result()
                except Exception:
                    up_res = None

        flood_data = flood_res["data"].get("daily", {})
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
            
        # Historical series: up to today_idx (avoid silently turning None into 0.0)
        raw_past_q = [discharges[i] if i < len(discharges) else None for i in range(today_idx + 1)]
        missing_q_days = sum(1 for v in raw_past_q if v is None)
        if raw_past_q and missing_q_days < len(raw_past_q):
            filled_q = pd.Series(raw_past_q, dtype="float64").ffill().bfill().tolist()
        else:
            filled_q = [None for _ in raw_past_q]

        hist_series = []
        for i in range(today_idx + 1):
            t_str = times[i]
            q_val = filled_q[i]
            r_val = rain_lookup.get(t_str)
            hist_series.append({
                "date": t_str,
                "discharge_m3s": round(float(q_val), 2) if q_val is not None else None,
                "rain_mm": round(float(r_val), 1) if r_val is not None else 0.0
            })
            
        # GloFAS forecast series: 7 days after today
        glofas_forecast = []
        glofas_medians = []
        for i in range(today_idx + 1, min(today_idx + 8, len(times))):
            t_str = times[i]
            med = medians[i] if i < len(medians) and medians[i] is not None else (discharges[i] if i < len(discharges) else None)
            if med is None:
                continue
            p25 = p25s[i] if i < len(p25s) and p25s[i] is not None else None
            p75 = p75s[i] if i < len(p75s) and p75s[i] is not None else None
            glofas_medians.append(float(med))
            r_fcst = rain_lookup.get(t_str)
            glofas_forecast.append({
                "date": t_str,
                "median_m3s": round(float(med), 2),
                "p25_m3s": round(float(p25), 2) if p25 is not None else None,
                "p75_m3s": round(float(p75), 2) if p75 is not None else None,
                "rain_forecast_mm": round(float(r_fcst), 1) if r_fcst is not None else 0.0
            })
            
        # 3. JalSanket ML 1-3 day forecast (uses strictly past <= today_ts lag features)
        valid_hist = [h for h in hist_series if h["discharge_m3s"] is not None]
        # Optional live upstream channel discharge (graceful fallback to target discharge)
        up_lookup: Dict[str, float] = {}
        if up_res is not None:
            up_daily = up_res.get("data", {}).get("daily", {})
            for ut, uq in zip(up_daily.get("time", []), up_daily.get("river_discharge", [])):
                if uq is not None:
                    up_lookup[ut] = float(uq)

        df_recent = pd.DataFrame({
            "date": [h["date"] for h in valid_hist],
            "river_discharge": [h["discharge_m3s"] for h in valid_hist],
            "upstream_discharge": [up_lookup.get(h["date"], h["discharge_m3s"]) for h in valid_hist],
            "precipitation_sum": [h["rain_mm"] for h in valid_hist]
        })

        jalsanket_forecast: List[Dict[str, Any]] = []
        jalsanket_medians: List[float] = []
        curr_q_for_ml = float(valid_hist[-1]["discharge_m3s"]) if valid_hist else 0.0
        try:
            today_ts = pd.Timestamp(times[today_idx])
            feat_row = extract_features_at_date(df_recent, today_ts)
            jalsanket_forecast, jalsanket_medians = self._predict_3d_from_features(
                station_id, feat_row, curr_q_for_ml, today_ts, pred_key="discharge_median_m3s"
            )
        except Exception as e:
            logger.warning(f"Could not compute ML inference for {station_id}: {e}")
            jalsanket_medians = glofas_medians[:3]

        yesterday_comparison = self._compute_yesterday_comparison(
            station_id=station_id,
            df_recent=df_recent,
            valid_hist=valid_hist,
            jalsanket_forecast=jalsanket_forecast,
            glofas_forecast=glofas_forecast,
        )
            
        # Current discharge
        curr_q = (valid_hist[-1]["discharge_m3s"] or 0.0) if valid_hist else 0.0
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
            thresholds=thresholds
        )
        action_intel = self.compute_action_intelligence(
            alert_info=alert_info,
            glofas_forecast=glofas_forecast,
            jalsanket_forecast=jalsanket_forecast,
            thresholds=thresholds,
        )
        conf_adv = self.compute_probabilistic_and_confidence_advisory(
            station_id=station_id,
            df_window=df_recent,
            asof_ts=pd.Timestamp(times[today_idx]),
            thresholds=thresholds,
            action_intel=action_intel,
        )
        rainfall_caveat = self.compute_rainfall_caveat(
            hist_series=hist_series,
            glofas_forecast=glofas_forecast,
            alert_level=alert_info["level"],
        )
        sources_comparison = self.compute_sources_comparison(
            station=station,
            glofas_forecast=glofas_forecast,
            jalsanket_forecast=jalsanket_forecast,
            thresholds=thresholds,
            is_replay=False,
        )

        is_seeded_archive = flood_res.get("source") == "seeded_archive"
        if is_seeded_archive:
            sources_comparison["glofas"].update(
                label="GloFAS historical reanalysis",
                data_kind="Archived modelled discharge for the days after the replay date.",
            )
            sources_comparison["jalsanket"]["label"] = "JalSanket historical model run"
        data_as_of = times[today_idx]
        limit = float(os.getenv("MAX_FORECAST_AGE_HOURS", str(MAX_FORECAST_AGE_HOURS)))
        is_live_data = bool(jalsanket_forecast) and data_as_of == datetime.now(timezone.utc).date().isoformat() and all(
            src.get("source") in ("live_api", "cache") and not src.get("is_stale") and not src.get("error")
            and 0 <= float(src.get("cache_age_seconds") or 0) < limit * 3600 for src in (rain_res, flood_res)
        )
        if not is_live_data:
            logger.warning("Forecast unavailable for %s. Historical display only, dated %s", station_id, data_as_of)
        feed_mode = "seeded_archive" if is_seeded_archive else ("live" if is_live_data else "stale_cache")
        disclaimer_text = (
            f"Historical local archive seed (data ending {flood_res.get('archive_end_date') or data_as_of}; NOT current live observations). "
            if is_seeded_archive
            else "Modelled discharge (GloFAS via Open-Meteo). Not physical CWC gauge observation."
        )
        
        return {
            "mode": "live",
            "feed_mode": feed_mode,
            "is_live_data": is_live_data,
            "forecast_status": "available" if is_live_data else "forecast unavailable",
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
                "error": flood_res.get("error") or rain_res.get("error")
            },
            "alert": alert_info,
            "confidence_advisory": conf_adv,
            "rainfall_caveat": rainfall_caveat,
            "sources_comparison": sources_comparison,
            "action_intelligence": action_intel,
            "thresholds": thresholds,
            "history_30d": hist_series,
            "glofas_7d_forecast": glofas_forecast,
            "jalsanket_ml_3d_forecast": jalsanket_forecast,
            "yesterday_comparison": yesterday_comparison,
        }

    def _compute_yesterday_comparison(
        self,
        station_id: str,
        df_recent: pd.DataFrame,
        valid_hist: List[Dict[str, Any]],
        jalsanket_forecast: List[Dict[str, Any]],
        glofas_forecast: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """
        Compute causal 1-day prediction issued as of yesterday (<= valid_hist[-2])
        versus today's actual GloFAS discharge (valid_hist[-1]), paired with
        today's t+1d forecast for tomorrow.
        """
        if len(valid_hist) < 16 or len(df_recent) < 16:
            return None
        try:
            yest_entry = valid_hist[-2]
            today_entry = valid_hist[-1]
            yest_date = str(yest_entry["date"])[:10]
            today_date = str(today_entry["date"])[:10]
            today_actual = float(today_entry["discharge_m3s"])
            yest_q = float(yest_entry["discharge_m3s"])

            df_yest = df_recent.iloc[:-1].copy()
            feat_yest = extract_features_at_date(df_yest, pd.Timestamp(yest_date))
            yest_preds, _ = self._predict_3d_from_features(
                station_id,
                feat_yest,
                yest_q,
                pd.Timestamp(yest_date),
                pred_key="discharge_median_m3s",
            )
            if not yest_preds:
                return None
            day1 = yest_preds[0]
            pred_q = float(day1["discharge_median_m3s"])
            p10_q = day1.get("p10_m3s")
            p90_q = day1.get("p90_m3s")
            err = round(pred_q - today_actual, 2)
            abs_pct = round(abs(err) / today_actual * 100.0, 1) if today_actual > 0 else None
            within_band = (
                bool(float(p10_q) <= today_actual <= float(p90_q))
                if (p10_q is not None and p90_q is not None)
                else None
            )

            tmr_js = jalsanket_forecast[0] if jalsanket_forecast else None
            tmr_gl = glofas_forecast[0] if glofas_forecast else None
            tomorrow_obj = None
            if tmr_js:
                tomorrow_obj = {
                    "date": tmr_js["date"],
                    "discharge_median_m3s": tmr_js["discharge_median_m3s"],
                    "p10_m3s": tmr_js.get("p10_m3s"),
                    "p90_m3s": tmr_js.get("p90_m3s"),
                    "glofas_median_m3s": tmr_gl.get("median_m3s") if tmr_gl else None,
                }

            return {
                "yesterday_date": yest_date,
                "target_date": today_date,
                "yesterday_predicted_m3s": round(pred_q, 2),
                "yesterday_p10_m3s": round(float(p10_q), 2) if p10_q is not None else None,
                "yesterday_p90_m3s": round(float(p90_q), 2) if p90_q is not None else None,
                "today_actual_m3s": round(today_actual, 2),
                "error_m3s": err,
                "abs_error_pct": abs_pct,
                "within_p10_p90": within_band,
                "actual_source": "GloFAS v4 modelled discharge",
                "tomorrow_forecast": tomorrow_obj,
            }
        except Exception as exc:
            logger.debug("Skipping yesterday_comparison for %s: %s", station_id, exc)
            return None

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
        min_replay_ts = pd.Timestamp(REPLAY_MIN_DATE)
        max_replay_ts = min(pd.Timestamp(DATA_END_DATE) - pd.Timedelta(days=3), df_raw["date"].max() - pd.Timedelta(days=3))
        if asof_ts < min_replay_ts or asof_ts > max_replay_ts:
            raise ValueError(
                f"As-of date must be within evaluation test period ({min_replay_ts.date()} to {max_replay_ts.date()})"
            )

        # Strictly truncate history up to asof_ts
        df_past = df_raw[df_raw["date"] <= asof_ts].copy()
        curr_q_replay = float(df_past.iloc[-1]["river_discharge"])

        # Inference features strictly on past data
        feat_row = extract_features_at_date(df_past, asof_ts)
        ml_preds, ml_medians = self._predict_3d_from_features(
            station_id, feat_row, curr_q_replay, asof_ts, pred_key="pred_median_m3s"
        )
            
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
        conf_adv = self.compute_probabilistic_and_confidence_advisory(
            station_id=station_id,
            df_window=df_past,
            asof_ts=asof_ts,
            thresholds=thresholds,
            action_intel=action_intel,
        )
        sources_comparison = self.compute_sources_comparison(
            station=station,
            glofas_forecast=[],
            jalsanket_forecast=ml_preds,
            thresholds=thresholds,
            is_replay=True,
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
            "confidence_advisory": conf_adv,
            "sources_comparison": sources_comparison,
            "action_intelligence": action_intel,
            "thresholds": thresholds,
            "hydrograph": hydrograph,
            "predictions_1_to_3d": ml_preds,
            "top_peaks": top_peaks,
            "note": "Forecast strictly computed using features derived from records up to the chosen as-of date."
        }
