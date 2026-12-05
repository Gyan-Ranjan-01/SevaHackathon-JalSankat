"""
JalSanket FastAPI Application.
Serves high-precision hydrological flood forecasts, replay hindcasts,
email-whitelisted operator authentication, real/simulated SMS dispatch,
operator advisories/overrides, telemetry diagnostics, and control-room web portal.
"""

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from dotenv import load_dotenv
from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# Load .env before initializing services so env vars are visible everywhere
load_dotenv()

from app.providers.mock_provider import MockProvider
from app.providers.msg91_provider import MSG91Provider
from app.providers.twilio_provider import TwilioProvider
from app.schemas import (
    AdvisoryUpsertRequest,
    AlertBroadcastRequest,
    AlertPreviewRequest,
    AlertSendRequest,
    AuthOTPRequest,
    AuthOTPVerifyRequest,
    FeedRefreshRequest,
    HealthResponse,
    MultiBroadcastRequest,
    SnapshotVerifyRequest,
    SubscriberCreateRequest,
    SubscriberUpdateRequest,
)
from app.services.advisory_service import AdvisoryService
from app.services.alert_service import AlertService
from app.services.auth_service import AuthService, SESSION_TTL_SECONDS
from app.services.forecast_service import ForecastService, StationNotFoundError
from app.services.open_meteo_client import OpenMeteoClient
from app.services.snapshot_service import SnapshotService
from app.services.station_service import StationService
from app.services.subscriber_service import SubscriberService

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.api")

SEVERITY_RANK = {"NORMAL": 0, "WATCH": 1, "WARNING": 2, "DANGER": 3}
DEFAULT_CORS_ORIGINS = ["http://localhost:8000", "http://127.0.0.1:8000", "http://localhost:3000"]


def _get_cors_origins() -> List[str]:
    raw = os.getenv("CORS_ORIGINS", "").strip()
    if not raw:
        return DEFAULT_CORS_ORIGINS
    parsed = [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]
    return parsed or DEFAULT_CORS_ORIGINS


def _should_use_secure_cookie(request: Request) -> bool:
    env_flag = os.getenv("COOKIE_SECURE", "").strip().lower()
    if env_flag in ("true", "1", "yes"):
        return True
    if env_flag in ("false", "0", "no"):
        return False
    forwarded = request.headers.get("x-forwarded-proto", "").lower()
    return request.url.scheme == "https" or forwarded == "https"


app = FastAPI(
    title="JalSanket Flood Early Warning System",
    description="Operational ML and Hydrological Flood Alert Prototype for West Bengal & Bihar",
    version="1.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_get_cors_origins(),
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
advisory_service = AdvisoryService()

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
        exp = session.get("exp")
        remaining = max(0, int(float(exp) - time.time())) if exp is not None else None
        return {
            "authenticated": True,
            "email": session["email"],
            "role": session["role"],
            "expires_at": exp,
            "expires_in_seconds": remaining,
        }
    return {"authenticated": False, "email": None, "role": "public"}


def require_admin(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    if not user.get("authenticated") or user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Operator authentication required. Sign in with a whitelisted email.",
        )
    return user


def _resolve_provider(provider_override: Optional[str]):
    if provider_override is not None and provider_override.strip():
        provider_name = provider_override.strip().lower()
        if provider_name not in ("mock", "twilio", "msg91"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown SMS provider '{provider_override}'. Valid: mock, twilio, msg91.",
            )
    else:
        env_prov = os.getenv("ALERT_PROVIDER", "mock").strip().lower()
        provider_name = env_prov if env_prov in ("mock", "twilio", "msg91") else "mock"

    if provider_name == "twilio":
        return "twilio", twilio_provider
    if provider_name == "msg91":
        return "msg91", msg91_provider
    return "mock", mock_provider


def _enrich_live_forecast(res: Dict[str, Any]) -> Dict[str, Any]:
    station_id = res.get("station", {}).get("id", "")
    adv = advisory_service.get_effective_advisory(station_id)
    res["operator_override"] = adv
    model_level = res.get("alert", {}).get("level", "NORMAL")
    res["effective_level"] = adv["override_level"] if adv and adv.get("override_level") else model_level
    return res


def _record_external_delivery(provider_key: str, delivery_res: Dict[str, Any]) -> None:
    if provider_key == "mock":
        return
    if delivery_res.get("success") or delivery_res.get("status") in ("DELIVERY_FAILED", "NETWORK_ERROR"):
        mock_provider.record_delivery(delivery_res)


def _dispatch_rendered_alert(
    *,
    provider_key: str,
    provider: Any,
    recipient: str,
    station_id: str,
    village: str,
    river: str,
    level: str,
    language: str,
    window: str,
    emergency: str,
    metadata: Dict[str, Any],
) -> Dict[str, Any]:
    rendered = alert_service.render(
        level=level,
        lang=language,
        village=village,
        river=river,
        window=window,
        emergency=emergency,
    )
    merged_meta = {
        "segment_info": rendered["segment_info"],
        "voice": rendered["voice"],
        **metadata,
    }
    res = provider.send_alert(
        recipient=recipient,
        message=rendered["rendered_text"],
        language=language,
        station_id=station_id,
        level=level,
        village=village,
        metadata=merged_meta,
    )
    _record_external_delivery(provider_key, res)
    return res


def _file_telemetry(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"path": str(path), "exists": False, "size_bytes": 0, "modified_utc": None}
    stat = path.stat()
    return {
        "path": str(path),
        "exists": True,
        "size_bytes": stat.st_size,
        "modified_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
    }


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
        "version": "1.2.0",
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
        return _enrich_live_forecast(res)
    except StationNotFoundError as e:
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
    except StationNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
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


@app.get("/api/advisories")
def get_active_advisories():
    items = advisory_service.list_active_advisories()
    return {
        "count": len(items),
        "advisories": items,
    }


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
def auth_verify_otp(req: AuthOTPVerifyRequest, request: Request, response: Response):
    try:
        res = auth_service.verify_otp(req.email, req.otp)
        response.set_cookie(
            key="jalsanket_session",
            value=res["token"],
            httponly=True,
            samesite="lax",
            secure=_should_use_secure_cookie(request),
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
def auth_logout(request: Request, response: Response):
    token = _extract_token(request)
    revoked = auth_service.revoke_token(token)
    response.delete_cookie("jalsanket_session")
    return {"authenticated": False, "role": "public", "revoked": revoked}


# ==============================================================================
# ALERTS, SMS PROVIDERS & OPERATOR DIRECTORY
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
    station = station_service.get_station(req.station_id)
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {req.station_id}")

    provider_key, provider = _resolve_provider(req.provider)

    # Resolve subscriber ID or normalize recipient phone
    recipient_phone = req.recipient
    extra_meta: Dict[str, Any] = {"dispatched_by": admin["email"]}
    sub_lookup_key = req.recipient.strip()
    sub = subscriber_service.get_subscriber(sub_lookup_key) or subscriber_service.get_subscriber(
        sub_lookup_key.upper()
    )
    if sub:
        recipient_phone = sub["phone"]
        extra_meta["subscriber_id"] = sub["id"]
        extra_meta["subscriber_name"] = sub["name"]
    elif sub_lookup_key.upper().startswith("SUB-"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Subscriber {req.recipient} not found")
    else:
        try:
            recipient_phone = SubscriberService.normalize_phone(req.recipient)
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    try:
        return _dispatch_rendered_alert(
            provider_key=provider_key,
            provider=provider,
            recipient=recipient_phone,
            station_id=req.station_id,
            village=req.village,
            river=req.river,
            level=req.level,
            language=req.language,
            window=req.window or "24-48 hrs",
            emergency=req.emergency or "112",
            metadata=extra_meta,
        )
    except Exception as e:
        logger.error(f"Failed to send alert: {e}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/alerts/log")
def get_alerts_log(
    limit: int = Query(50, ge=1, le=200),
    station_id: Optional[str] = Query(None, description="Optional station ID filter"),
    level: Optional[str] = Query(None, description="Optional alert level filter (watch/warning/danger)"),
    status_filter: Optional[str] = Query(None, alias="status", description="Optional delivery status filter"),
    provider: Optional[str] = Query(None, description="Optional provider substring filter"),
    q: Optional[str] = Query(None, description="Optional search text across message/village/id"),
    user: Dict[str, Any] = Depends(get_current_user),
):
    is_admin = bool(user.get("authenticated") and user.get("role") == "admin")
    result = mock_provider.query_logs(
        limit=limit,
        mask_recipients=not is_admin,
        station_id=station_id,
        level=level,
        status=status_filter,
        provider=provider,
        q=q,
    )
    return {
        "count": len(result["logs"]),
        "total_matching": result["total_matching"],
        "limit": limit,
        "role": user.get("role", "public"),
        "logs": result["logs"],
    }


@app.get("/api/subscribers")
def list_subscribers(
    station_id: Optional[str] = Query(None),
    language: Optional[str] = Query(None),
    active: Optional[bool] = Query(None),
    q: Optional[str] = Query(None),
    _admin: Dict[str, Any] = Depends(require_admin),
):
    subs = subscriber_service.list_subscribers(
        station_id=station_id,
        language=language,
        active=active,
        q=q,
    )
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


@app.patch("/api/subscribers/{sub_id}")
def update_subscriber(
    sub_id: str,
    req: SubscriberUpdateRequest,
    _admin: Dict[str, Any] = Depends(require_admin),
):
    if req.station_id is not None:
        station = station_service.get_station(req.station_id)
        if not station:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {req.station_id}")

    updates = req.model_dump(exclude_unset=True)
    try:
        updated = subscriber_service.update_subscriber(sub_id, updates)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Subscriber {sub_id} not found")
    return updated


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

    provider_key, provider = _resolve_provider(req.provider)

    subs = subscriber_service.list_subscribers(
        station_id=req.station_id,
        language=req.language_filter,
        active=True,
    )
    if req.village:
        vil_lower = req.village.strip().lower()
        subs = [s for s in subs if str(s.get("village", "")).strip().lower() == vil_lower]
    if req.subscriber_ids:
        id_set = set(req.subscriber_ids)
        subs = [s for s in subs if s.get("id") in id_set]

    if req.dry_run:
        return {
            "dry_run": True,
            "station_id": req.station_id,
            "provider": provider_key,
            "level": req.level,
            "total_targeted": len(subs),
            "succeeded": 0,
            "failed": 0,
            "targets": [
                {
                    "id": s["id"],
                    "name": s["name"],
                    "village": s.get("village") or station["villages"][0],
                    "language": s.get("language", "hi"),
                }
                for s in subs
            ],
            "results": [],
        }

    if not subs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active subscribers match this station/filter. Add your test phone in the Operator Directory first.",
        )

    results = []
    for sub in subs:
        try:
            res = _dispatch_rendered_alert(
                provider_key=provider_key,
                provider=provider,
                recipient=sub["phone"],
                station_id=req.station_id,
                village=sub.get("village") or station["villages"][0],
                river=station["river"],
                level=req.level,
                language=sub.get("language", "hi"),
                window=req.window or "24-48 hrs",
                emergency="112",
                metadata={
                    "subscriber_id": sub["id"],
                    "subscriber_name": sub["name"],
                    "dispatched_by": admin["email"],
                    "broadcast": True,
                },
            )
            results.append(res)
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    succeeded = sum(1 for r in results if r.get("success"))
    return {
        "dry_run": False,
        "station_id": req.station_id,
        "provider": provider_key,
        "total_targeted": len(subs),
        "succeeded": succeeded,
        "failed": len(subs) - succeeded,
        "results": results,
    }


# ==============================================================================
# ADMIN EXTRA POWERS (Feeds, Overrides, Multi-Broadcast, Export, Verify, Telemetry)
# ==============================================================================
@app.post("/api/admin/feeds/refresh")
def admin_refresh_feeds(
    req: Optional[FeedRefreshRequest] = Body(default=None),
    admin: Dict[str, Any] = Depends(require_admin),
):
    target_id = req.station_id if req else None
    all_stations = station_service.list_stations()
    if target_id and target_id.lower() != "all":
        st = station_service.get_station(target_id)
        if not st:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {target_id}")
        targets = [st]
    else:
        targets = all_stations

    results = []
    refreshed_count = 0
    for st in targets:
        st_id = st["id"]
        t0 = time.perf_counter()
        try:
            live = forecast_service.get_live_forecast(st_id, force_refresh=True)
            if live.get("is_live_data"):
                snapshot_service.record_snapshot(live)
            live = _enrich_live_forecast(live)
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            om = live.get("open_meteo_status", {})
            if om.get("flood") == "live_api":
                refreshed_count += 1
            results.append({
                "station_id": st_id,
                "station_name": st["name"],
                "success": True,
                "feed_mode": live.get("feed_mode"),
                "is_live_data": live.get("is_live_data"),
                "data_as_of": live.get("data_as_of"),
                "flood_source": om.get("flood"),
                "rain_source": om.get("rain"),
                "alert_level": live.get("alert", {}).get("level"),
                "effective_level": live.get("effective_level"),
                "latency_ms": elapsed_ms,
                "error": om.get("error"),
            })
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            results.append({
                "station_id": st_id,
                "station_name": st["name"],
                "success": False,
                "feed_mode": "error",
                "is_live_data": False,
                "latency_ms": elapsed_ms,
                "error": str(exc),
            })

    return {
        "refreshed_by": admin["email"],
        "refreshed_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_stations": len(targets),
        "live_refreshed": refreshed_count,
        "results": results,
    }


@app.post("/api/admin/advisories")
def admin_upsert_advisory(
    req: AdvisoryUpsertRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    if req.station_id.lower() != "all":
        st = station_service.get_station(req.station_id)
        if not st:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {req.station_id}")
        target_station = st["id"]
    else:
        target_station = "all"

    adv = advisory_service.upsert_advisory(
        station_id=target_station,
        override_level=req.override_level,
        headline=req.headline,
        message=req.message,
        source_reference=req.source_reference,
        expires_in_hours=req.expires_in_hours,
        issued_by=admin["email"],
    )
    return {"advisory": adv}


@app.delete("/api/admin/advisories/{station_id}")
def admin_clear_advisory(station_id: str, admin: Dict[str, Any] = Depends(require_admin)):
    target_id = "all" if station_id.lower() == "all" else station_id
    cleared = advisory_service.clear_advisory(target_id, cleared_by=admin["email"])
    if not cleared:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No active operator advisory found for '{station_id}'.",
        )
    return {"cleared": True, "station_id": target_id, "advisory": cleared}


@app.get("/api/admin/advisories/history")
def admin_advisories_history(
    station_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    _admin: Dict[str, Any] = Depends(require_admin),
):
    items = advisory_service.get_history(limit=limit, station_id=station_id)
    return {"count": len(items), "history": items}


@app.post("/api/admin/alerts/broadcast-multi")
def admin_broadcast_multi_stations(
    req: MultiBroadcastRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    provider_key, provider = _resolve_provider(req.provider)
    all_stations = station_service.list_stations()
    if req.station_ids and [s.lower() for s in req.station_ids] != ["all"]:
        target_stations = []
        for sid in req.station_ids:
            st = station_service.get_station(sid)
            if not st:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {sid}")
            target_stations.append(st)
    else:
        target_stations = all_stations

    min_rank = SEVERITY_RANK[req.min_level]
    qualifying_stations = []
    skipped_stations = []
    dispatch_queue = []

    for st in target_stations:
        st_id = st["id"]
        try:
            live = _enrich_live_forecast(forecast_service.get_live_forecast(st_id))
            eff_level = live.get("effective_level", "NORMAL")
            model_level = live.get("alert", {}).get("level", "NORMAL")
            expected_win = req.window or live.get("alert", {}).get("expected_window") or "24-48 hrs"
        except Exception as exc:
            skipped_stations.append({
                "station_id": st_id,
                "station_name": st["name"],
                "reason": f"Forecast unavailable: {exc}",
            })
            continue

        if SEVERITY_RANK.get(eff_level, 0) < min_rank:
            skipped_stations.append({
                "station_id": st_id,
                "station_name": st["name"],
                "effective_level": eff_level,
                "model_level": model_level,
                "reason": f"Below minimum threshold ({req.min_level})",
            })
            continue

        subs = subscriber_service.list_subscribers(station_id=st_id, active=True)
        tpl_level = req.level_override or eff_level.lower()
        if tpl_level not in ("watch", "warning", "danger"):
            tpl_level = "watch"

        qualifying_stations.append({
            "station_id": st_id,
            "station_name": st["name"],
            "effective_level": eff_level,
            "model_level": model_level,
            "template_level": tpl_level,
            "window": expected_win,
            "subscriber_count": len(subs),
            "targets": [
                {
                    "id": s["id"],
                    "name": s["name"],
                    "village": s.get("village") or st["villages"][0],
                    "language": s.get("language", "hi"),
                }
                for s in subs
            ],
        })
        for sub in subs:
            dispatch_queue.append((st, sub, tpl_level, expected_win))

    if req.dry_run:
        return {
            "dry_run": True,
            "provider": provider_key,
            "min_level": req.min_level,
            "qualifying_stations": qualifying_stations,
            "skipped_stations": skipped_stations,
            "total_targeted": len(dispatch_queue),
            "succeeded": 0,
            "failed": 0,
            "results": [],
        }

    if not dispatch_queue:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active subscribers found across qualifying stations meeting the threshold.",
        )

    results = []
    for st, sub, tpl_level, expected_win in dispatch_queue:
        res = _dispatch_rendered_alert(
            provider_key=provider_key,
            provider=provider,
            recipient=sub["phone"],
            station_id=st["id"],
            village=sub.get("village") or st["villages"][0],
            river=st["river"],
            level=tpl_level,
            language=sub.get("language", "hi"),
            window=expected_win,
            emergency="112",
            metadata={
                "subscriber_id": sub["id"],
                "subscriber_name": sub["name"],
                "dispatched_by": admin["email"],
                "broadcast": True,
                "multi_station": True,
            },
        )
        results.append(res)

    succeeded = sum(1 for r in results if r.get("success"))
    return {
        "dry_run": False,
        "provider": provider_key,
        "min_level": req.min_level,
        "qualifying_stations": qualifying_stations,
        "skipped_stations": skipped_stations,
        "total_targeted": len(dispatch_queue),
        "succeeded": succeeded,
        "failed": len(dispatch_queue) - succeeded,
        "results": results,
    }


@app.get("/api/admin/alerts/export")
def admin_export_alert_logs(
    format: Literal["csv", "json"] = Query("csv"),
    limit: int = Query(500, ge=1, le=2000),
    station_id: Optional[str] = Query(None),
    level: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    provider: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    admin: Dict[str, Any] = Depends(require_admin),
):
    if format == "csv":
        csv_body = mock_provider.export_csv(
            limit=limit,
            station_id=station_id,
            level=level,
            status=status_filter,
            provider=provider,
            q=q,
        )
        return Response(
            content=csv_body.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="jalsanket_alerts_export.csv"'},
        )

    res = mock_provider.query_logs(
        limit=limit,
        mask_recipients=False,
        station_id=station_id,
        level=level,
        status=status_filter,
        provider=provider,
        q=q,
    )
    payload = {
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "exported_by": admin["email"],
        "count": len(res["logs"]),
        "total_matching": res["total_matching"],
        "logs": res["logs"],
    }
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": 'attachment; filename="jalsanket_alerts_export.json"'},
    )


@app.delete("/api/admin/alerts/log")
def admin_clear_alert_logs(
    scope: Literal["simulated", "all"] = Query("simulated"),
    admin: Dict[str, Any] = Depends(require_admin),
):
    res = mock_provider.clear_logs(scope=scope)
    logger.info(
        "Alert logs cleared (scope=%s, deleted=%s) by %s",
        scope,
        res["deleted_count"],
        admin["email"],
    )
    return {
        "cleared": True,
        "scope": scope,
        "cleared_by": admin["email"],
        **res,
    }


@app.patch("/api/admin/snapshots/{snapshot_id}")
def admin_verify_snapshot(
    snapshot_id: str,
    req: SnapshotVerifyRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    updated = snapshot_service.verify_snapshot(
        snapshot_id=snapshot_id,
        observed_cwc_gauge_m3s=req.observed_cwc_gauge_m3s,
        verified_by=admin["email"],
        verification_note=req.verification_note,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Forecast snapshot '{snapshot_id}' not found.",
        )
    return {"updated": True, "snapshot": updated}


@app.get("/api/admin/telemetry")
def admin_telemetry(admin: Dict[str, Any] = Depends(require_admin)):
    stations = station_service.list_stations()
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "operator": {
            "email": admin["email"],
            "role": admin["role"],
            "expires_at": admin.get("expires_at"),
            "expires_in_seconds": admin.get("expires_in_seconds"),
        },
        "feeds": {
            "open_meteo_api_key_configured": bool(os.getenv("OPEN_METEO_API_KEY", "").strip()),
            "cache_ttl_seconds": open_meteo_client.cache_ttl,
            "stations": open_meteo_client.get_cache_status(stations),
        },
        "providers": get_providers_status(),
        "subscribers": subscriber_service.get_stats(),
        "alerts": mock_provider.get_stats(),
        "advisories": advisory_service.get_stats(),
        "snapshots": snapshot_service.get_stats(),
        "auth": auth_service.get_diagnostics(),
        "persistence": {
            "alerts_log": _file_telemetry(mock_provider.log_path),
            "subscribers": _file_telemetry(subscriber_service.file_path),
            "snapshots": _file_telemetry(snapshot_service.file_path),
            "advisories": _file_telemetry(advisory_service.file_path),
        },
    }


# Static Frontend Mounting
web_dir = Path("web")
if web_dir.exists():
    app.mount("/static", StaticFiles(directory="web"), name="static")

    @app.get("/")
    def index():
        return FileResponse(web_dir / "index.html")
