"""
Direct Copernicus EWDS / CDS GloFAS Data Connector (Phase 4).
Keeps COPERNICUS_EWDS_ENABLED=false by default until an institutional CDS/EWDS account & key
are provisioned. Uses Copernicus Early Warning Data Store (EWDS) v2 API structure and safely
falls back to local cached Open-Meteo / archived data when unconfigured.
Licence: Copernicus Emergency Management Service / GloFAS data under CC-BY-4.0 (attribution required).
"""

import logging
import os
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger("jalsanket.copernicus")

EWDS_API_URL = os.getenv("COPERNICUS_EWDS_URL", "https://ewds.climate.copernicus.eu/api/retrieve/v1")


class CopernicusClient:
    """Optional direct Copernicus GloFAS connector behind explicit feature flag."""

    def __init__(self) -> None:
        self.enabled = os.getenv("COPERNICUS_EWDS_ENABLED", "false").strip().lower() == "true"
        self.api_key = os.getenv("CDSAPI_KEY", "").strip()
        self.api_url = EWDS_API_URL

    def is_configured(self) -> bool:
        return self.enabled and bool(self.api_key)

    def get_status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "configured": self.is_configured(),
            "api_url": self.api_url,
            "licence": "CC-BY-4.0 (Copernicus EMS / GloFAS)",
            "mode": "direct_ewds" if self.is_configured() else "disabled_fallback_to_open_meteo",
        }

    def request_glofas_subset(
        self,
        lat: float,
        lon: float,
        dataset: str = "cems-glofas-forecast",
        system_version: str = "operational",
        variable: str = "river_discharge_in_the_last_24_hours",
        timeout_s: int = 15,
    ) -> Optional[Dict[str, Any]]:
        """Submit a bounded GloFAS retrieval request to EWDS when explicitly enabled."""
        if os.getenv("JALSANKET_DEMO_MODE", "false").strip().lower() == "true":
            raise RuntimeError("Direct Copernicus requests are disabled in offline demo mode.")
        if not self.is_configured():
            return None

        payload = {
            "inputs": {
                "system_version": [system_version],
                "hydrological_model": ["lisflood"],
                "product_type": ["control_forecast", "ensemble_perturbed_forecasts"],
                "variable": [variable],
                "area": [lat + 0.1, lon - 0.1, lat - 0.1, lon + 0.1],
            },
            "dataset": dataset,
        }
        headers = {"PRIVATE-TOKEN": self.api_key, "Content-Type": "application/json"}
        resp = requests.post(f"{self.api_url}/processes/{dataset}/execute", json=payload, headers=headers, timeout=timeout_s)
        resp.raise_for_status()
        return resp.json()
