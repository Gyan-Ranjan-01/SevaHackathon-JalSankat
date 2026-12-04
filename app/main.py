"""
JalSanket FastAPI Application.
Serves high-precision hydrological flood forecasts, replay hindcasts,
email-whitelisted operator authentication, real/simulated SMS dispatch,
and control-room web application.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

# Load .env before initializing services so env vars are visible everywhere
load_dotenv()

from app.providers.mock_provider import MockProvider
from app.providers.msg91_provider import MSG91Provider
from app.providers.twilio_provider import TwilioProvider
from app.schemas import (
    AlertBroadcastRequest,
    AlertPreviewRequest,
    AlertSendRequest,
    AuthOTPRequest,
    AuthOTPVerifyRequest,
    HealthResponse,
    SubscriberCreateRequest,
)
from app.services.alert_service import AlertService
from app.services.auth_service import AuthService, SESSION_TTL_SECONDS
from app.services.forecast_service import ForecastService
from app.services.open_meteo_client import OpenMeteoClient
from app.services.snapshot_service import SnapshotService
from app.services.station_service import StationService
from app.services.subscriber_service import SubscriberService

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.api")

app = FastAPI(
    title="JalSanket Flood Early Warning System",
    description="Operational ML and Hydrological Flood Alert Prototype for West Bengal & Bihar",
    version="1.1.0",
)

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
auth_service = AuthService()
subscriber_service = SubscriberService()
snapshot_service = SnapshotService()

# Alert Providers
mock_provider = MockProvider()
twilio_provider = TwilioProvider()
msg91_provider = MSG91Provider()


def _extract_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.cookies.get("jalsanket_session")


def get_current_user(request: Request) -> Dict[str, Any]:
    token = _extract_token(request)
    session = auth_service.verify_token(token)
    if session:
        return {"authenticated": True, "email": session["email"], "role": session["role"]}
    return {"authenticated": False, "email": None, "role": "public"}


def require_admin(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    if not user.get("authenticated") or user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Operator authentication required. Sign in with a whitelisted email.",
        )
    return user


def _resolve_provider(provider_override: Optional[str]):
    provider_name = (provider_override or os.getenv("ALERT_PROVIDER", "mock")).strip().lower()
    if provider_name == "twilio":
        return "twilio", twilio_provider
    if provider_name == "msg91":
        return "msg91", msg91_provider
    return "mock", mock_provider


# ==============================================================================
# HEALTH & PUBLIC HYDROLOGICAL ENDPOINTS
# ==============================================================================
@app.get("/healthz", response_model=HealthResponse)
def health_check():
    stations = station_service.list_stations()
    models_ready = all(Path(f"models/{st['id']}_models.joblib").exists() for st in stations)
    return {
        "status": "healthy",
        "service": "JalSanket Early Warning API",
        "version": "1.1.0",
        "stations_loaded": len(stations),
        "models_ready": models_ready,
    }


@app.get("/api/stations")
def get_stations():
    stations = station_service.list_stations()
    return {
        "count": len(stations),
        "attribution": "Open-Meteo.com, Copernicus / GloFAS",
        "disclaimer": "Modelled discharge (GloFAS via Open-Meteo). Not physical gauge observations.",
        "stations": stations,
    }


@app.get("/api/station/{station_id}/live")
def get_station_live(station_id: str):
    try:
        res = forecast_service.get_live_forecast(station_id)
        if res.get("is_live_data"):
            snapshot_service.record_snapshot(res)
        return res
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        logger.error(f"Live forecast failed for {station_id}: {e}")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@app.get("/api/forecasts/snapshots")
def get_forecast_snapshots(
    station_id: Optional[str] = Query(None, description="Optional station ID filter"),
    limit: int = Query(30, ge=1, le=200),
):
    items = snapshot_service.list_snapshots(station_id=station_id, limit=limit)
    return {
        "count": len(items),
        "note": "Prospective daily snapshots logging JalSanket vs GloFAS operational forecasts for future verification.",
        "snapshots": items,
    }


@app.get("/api/station/{station_id}/replay")
def get_station_replay(
    station_id: str,
    asof: str = Query(..., description="As-of date (YYYY-MM-DD) between 2021-01-01 and 2025-12-25"),
):
    try:
        return forecast_service.get_replay_forecast(station_id, asof)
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
        return json.load(f)


# ==============================================================================
# OPERATOR AUTHENTICATION (Email Whitelist + OTP)
# ==============================================================================
@app.post("/api/auth/request-otp")
def auth_request_otp(req: AuthOTPRequest):
    try:
        return auth_service.request_otp(req.email)
    except PermissionError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.post("/api/auth/verify-otp")
def auth_verify_otp(req: AuthOTPVerifyRequest, response: Response):
    try:
        res = auth_service.verify_otp(req.email, req.otp)
        response.set_cookie(
            key="jalsanket_session",
            value=res["token"],
            httponly=True,
            samesite="lax",
            max_age=SESSION_TTL_SECONDS,
        )
        return res
    except PermissionError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/auth/me")
def auth_me(user: Dict[str, Any] = Depends(get_current_user)):
    return user


@app.post("/api/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie("jalsanket_session")
    return {"authenticated": False, "role": "public"}


# ==============================================================================
# ALERTS, SMS PROVIDERS & ADMIN BROADCASTS
# ==============================================================================
@app.get("/api/providers/status")
def get_providers_status():
    return {
        "default_provider": os.getenv("ALERT_PROVIDER", "mock").lower(),
        "providers": {
            "mock": {"provider": "mock", "enabled": True, "configured": True, "ready": True},
            "twilio": twilio_provider.get_status(),
            "msg91": msg91_provider.get_status(),
        },
    }


@app.post("/api/alerts/preview")
def preview_alert(req: AlertPreviewRequest):
    try:
        return alert_service.render(
            level=req.level,
            lang=req.language,
            village=req.village,
            river=req.river,
            window=req.window or "24-48 hrs",
            emergency=req.emergency or "112",
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/alerts/send")
def send_alert(req: AlertSendRequest, admin: Dict[str, Any] = Depends(require_admin)):
    try:
        rendered = alert_service.render(
            level=req.level,
            lang=req.language,
            village=req.village,
            river=req.river,
            window=req.window or "24-48 hrs",
            emergency="112",
        )

        provider_key, provider = _resolve_provider(req.provider)
        delivery_res = provider.send_alert(
            recipient=req.recipient,
            message=rendered["rendered_text"],
            language=req.language,
            station_id=req.station_id,
            level=req.level,
            village=req.village,
            metadata={
                "segment_info": rendered["segment_info"],
                "voice": rendered["voice"],
                "dispatched_by": admin["email"],
            },
        )
        if provider_key != "mock" and delivery_res.get("success"):
            mock_provider.record_delivery(delivery_res)
        return delivery_res
    except Exception as e:
        logger.error(f"Failed to send alert: {e}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/alerts/log")
def get_alerts_log(
    limit: int = Query(50, ge=1, le=200),
    user: Dict[str, Any] = Depends(get_current_user),
):
    is_admin = user.get("authenticated") and user.get("role") == "admin"
    logs = mock_provider.get_logs(limit=limit, mask_recipients=not is_admin)
    return {
        "count": len(logs),
        "limit": limit,
        "role": user.get("role", "public"),
        "logs": logs,
    }


@app.get("/api/subscribers")
def list_subscribers(_admin: Dict[str, Any] = Depends(require_admin)):
    subs = subscriber_service.list_subscribers()
    return {"count": len(subs), "subscribers": subs}


@app.post("/api/subscribers")
def add_subscriber(req: SubscriberCreateRequest, _admin: Dict[str, Any] = Depends(require_admin)):
    station = station_service.get_station(req.station_id)
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {req.station_id}")
    try:
        created = subscriber_service.add_subscriber(
            name=req.name,
            phone=req.phone,
            station_id=req.station_id,
            village=req.village,
            language=req.language,
            role_title=req.role_title or "Test Phone / Field Officer",
        )
        return created
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.delete("/api/subscribers/{sub_id}")
def remove_subscriber(sub_id: str, _admin: Dict[str, Any] = Depends(require_admin)):
    deleted = subscriber_service.delete_subscriber(sub_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Subscriber {sub_id} not found")
    return {"deleted": True, "id": sub_id}


@app.post("/api/alerts/broadcast")
def broadcast_station_alerts(req: AlertBroadcastRequest, admin: Dict[str, Any] = Depends(require_admin)):
    station = station_service.get_station(req.station_id)
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {req.station_id}")

    subs = [s for s in subscriber_service.list_subscribers() if s.get("station_id") == req.station_id]
    if not subs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No subscribers registered for this station. Add your test phone in the Operator Directory first.",
        )

    provider_key, provider = _resolve_provider(req.provider)
    results = []
    for sub in subs:
        rendered = alert_service.render(
            level=req.level,
            lang=sub.get("language", "hi"),
            village=sub.get("village", station["villages"][0]),
            river=station["river"],
            window=req.window or "24-48 hrs",
            emergency="112",
        )
        res = provider.send_alert(
            recipient=sub["phone"],
            message=rendered["rendered_text"],
            language=sub.get("language", "hi"),
            station_id=req.station_id,
            level=req.level,
            village=sub.get("village", station["villages"][0]),
            metadata={
                "subscriber_id": sub["id"],
                "subscriber_name": sub["name"],
                "dispatched_by": admin["email"],
                "broadcast": True,
            },
        )
        if provider_key != "mock" and res.get("success"):
            mock_provider.record_delivery(res)
        results.append(res)

    succeeded = sum(1 for r in results if r.get("success"))
    return {
        "station_id": req.station_id,
        "provider": provider_key,
        "total_targeted": len(subs),
        "succeeded": succeeded,
        "failed": len(subs) - succeeded,
        "results": results,
    }


# Static Frontend Mounting
web_dir = Path("web")
if web_dir.exists():
    app.mount("/static", StaticFiles(directory="web"), name="static")

    @app.get("/")
    def index():
        return FileResponse(web_dir / "index.html")
