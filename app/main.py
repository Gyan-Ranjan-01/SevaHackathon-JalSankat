"""
JalSanket FastAPI Application.
Serves high-precision hydrological flood forecasts, replay hindcasts,
multilingual alert authoring, and control-room web application.
"""

import json
import logging
import os
from pathlib import Path
from typing import Dict, Any, Optional

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from app.schemas import AlertPreviewRequest, AlertSendRequest, HealthResponse
from app.services.station_service import StationService
from app.services.forecast_service import ForecastService
from app.services.open_meteo_client import OpenMeteoClient
from app.services.alert_service import AlertService
from app.providers.mock_provider import MockProvider
from app.providers.twilio_provider import TwilioProvider
from app.providers.msg91_provider import MSG91Provider

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.api")

app = FastAPI(
    title="JalSanket Flood Early Warning System",
    description="Operational ML and Hydrological Flood Alert Prototype for West Bengal & Bihar",
    version="1.0.0"
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize Services
station_service = StationService()
open_meteo_client = OpenMeteoClient()
forecast_service = ForecastService(station_service=station_service, client=open_meteo_client)
alert_service = AlertService()

# Alert Providers
mock_provider = MockProvider()
twilio_provider = TwilioProvider()
msg91_provider = MSG91Provider()


@app.get("/healthz", response_model=HealthResponse)
def health_check():
    stations = station_service.list_stations()
    models_ready = all(Path(f"models/{st['id']}_models.joblib").exists() for st in stations)
    return {
        "status": "healthy",
        "service": "JalSanket Early Warning API",
        "version": "1.0.0",
        "stations_loaded": len(stations),
        "models_ready": models_ready
    }


@app.get("/api/stations")
def get_stations():
    stations = station_service.list_stations()
    return {
        "count": len(stations),
        "attribution": "Open-Meteo.com, Copernicus / GloFAS",
        "disclaimer": "Modelled discharge (GloFAS via Open-Meteo). Not physical gauge observations.",
        "stations": stations
    }


@app.get("/api/station/{station_id}/live")
def get_station_live(station_id: str):
    try:
        data = forecast_service.get_live_forecast(station_id)
        return data
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.error(f"Live forecast failed for {station_id}: {e}")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@app.get("/api/station/{station_id}/replay")
def get_station_replay(
    station_id: str,
    asof: str = Query(..., description="As-of date (YYYY-MM-DD) between 2021-01-01 and 2025-12-25")
):
    try:
        data = forecast_service.get_replay_forecast(station_id, asof)
        return data
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.error(f"Replay forecast failed for {station_id} on {asof}: {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/api/metrics")
def get_metrics():
    metrics_path = Path("models/model_metrics.json")
    if not metrics_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="model_metrics.json not yet generated")
    with open(metrics_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data


@app.post("/api/alerts/preview")
def preview_alert(req: AlertPreviewRequest):
    try:
        result = alert_service.render(
            level=req.level,
            lang=req.language,
            village=req.village,
            river=req.river,
            window=req.window or "24-48 hrs",
            emergency=req.emergency or "112"
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/alerts/send")
def send_alert(req: AlertSendRequest):
    try:
        rendered = alert_service.render(
            level=req.level,
            lang=req.language,
            village=req.village,
            river=req.river,
            window=req.window or "24-48 hrs",
            emergency="112"
        )
        
        provider_name = (req.provider or "mock").lower()
        if provider_name == "twilio":
            provider = twilio_provider
        elif provider_name == "msg91":
            provider = msg91_provider
        else:
            provider = mock_provider
            
        delivery_res = provider.send_alert(
            recipient=req.recipient,
            message=rendered["rendered_text"],
            language=req.language,
            station_id=req.station_id,
            level=req.level,
            village=req.village,
            metadata={
                "segment_info": rendered["segment_info"],
                "voice": rendered["voice"]
            }
        )
        return delivery_res
    except Exception as e:
        logger.error(f"Failed to send alert: {e}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/alerts/log")
def get_alerts_log(limit: int = Query(50, ge=1, le=200)):
    logs = mock_provider.get_logs(limit=limit)
    return {
        "count": len(logs),
        "limit": limit,
        "logs": logs
    }


# Static Frontend Mounting
web_dir = Path("web")
if web_dir.exists():
    app.mount("/static", StaticFiles(directory="web"), name="static")

    @app.get("/")
    def index():
        return FileResponse(web_dir / "index.html")
