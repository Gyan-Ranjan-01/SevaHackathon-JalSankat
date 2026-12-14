"""
JalSanket FastAPI Application (v2)
Combines public hydrological forecasting endpoints, SQLite persistence,
two-role email-whitelisted OTP RBAC (admin / superadmin), rate limiting,
CSRF & security headers, and safer multi-channel SMS alert dispatch.
"""

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

if os.getenv("PYTHON_DOTENV_DISABLED") != "1":
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

import pandas as pd
import sklearn
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.db import Database
from app.providers.mock_provider import MockProvider
from app.providers.msg91_provider import MSG91Provider
from app.providers.twilio_provider import TwilioProvider
from app.schemas import (
    AdvisoryUpsertRequest,
    AlertBroadcastRequest,
    AlertDraftApproveRequest,
    AlertDraftCreateRequest,
    AlertDraftDispatchRequest,
    AlertPolicyUpdateRequest,
    AlertPreviewRequest,
    AlertSendRequest,
    AuthOTPRequest,
    AuthOTPVerifyRequest,
    CapIngestXmlRequest,
    DischargeConvertRequest,
    FeedRefreshRequest,
    HealthResponse,
    LGDVillageImportRequest,
    MultiBroadcastRequest,
    ObservedCSVImportRequest,
    OfficialThresholdRequest,
    SnapshotVerifyRequest,
    SubscriberCreateRequest,
    SubscriberImportRequest,
    SubscriberOptOutRequest,
    SubscriberUpdateRequest,
    TemplateUpdateRequest,
    ThresholdUpdateRequest,
    WebhookSMSStatusRequest,
)
from app.services.advisory_service import AdvisoryService
from app.services.alert_service import AlertService
from app.services.auth_service import (
    AuthService,
    RateLimitError,
    SESSION_TTL_SECONDS,
    is_demo_mode,
    resolve_auth_mode,
)
from app.services.cap_service import CapService
from app.services.consent import ConsentRegistry
from app.services.forecast_service import ForecastService
from app.services.observed_service import ObservedService
from app.services.open_meteo_client import OpenMeteoClient
from app.services.policy_service import PolicyService
from app.services.pilot import Event, Feedback, Pilot
from app.services.snapshot_service import SnapshotService
from app.services.station_service import StationService
from app.services.subscriber_service import SubscriberService
from app.services.verification_service import VerificationService
from app.services.village_service import VillageRegistryService
from ml.config import (
    DAILY_SMS_CAP,
    DATA_END_DATE,
    DATA_START_DATE,
    DEFAULT_REPLAY_DATE,
    EVALUATION_WINDOW_LABEL,
    LOYO_BUFFER_DAYS,
    MAX_FORECAST_AGE_HOURS,
    REPLAY_MIN_DATE,
    WALK_FORWARD_YEARS,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("jalsanket.api")

app = FastAPI(
    title="JalSanket Last-Mile Flood Alert API",
    description=(
        "Last-mile flood communication layer that combines open/official forecasts, links river checkpoints "
        "to villages, and supports human-approved local-language alerts. Does not replace CWC, IMD, NDMA, or 112."
    ),
    version="3.0.0",
)

_default_origins = ",".join([
    "https://jalsanket.vercel.app",
    "https://jalsanket.onrender.com",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
])
_raw_origins = os.getenv("CORS_ORIGINS") or os.getenv("ALLOW_ORIGINS") or _default_origins
_allowed_origins = [
    o.strip() for o in _raw_origins.split(",") if o.strip() and o.strip() != "*"
] or _default_origins.split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
)

# Shared DB & Services
db = Database()
station_service = StationService(db=db)
open_meteo_client = OpenMeteoClient()
forecast_service = ForecastService(station_service=station_service, client=open_meteo_client)
alert_service = AlertService(db=db)
auth_service = AuthService(db=db)
advisory_service = AdvisoryService(db=db)
subscriber_service = SubscriberService(db=db)
snapshot_service = SnapshotService(db=db)
observed_service = ObservedService(db=db)
verification_service = VerificationService(db=db, station_service=station_service)
village_service = VillageRegistryService(db=db)
cap_service = CapService(db=db)
policy_service = PolicyService(db=db)

mock_provider = MockProvider(db=db)
twilio_provider = TwilioProvider()
msg91_provider = MSG91Provider()

_STATIC_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://unpkg.com https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://unpkg.com https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: https://*.tile.openstreetmap.org https://server.arcgisonline.com https://*.basemaps.cartocdn.com; "
    "connect-src 'self' https://fonts.googleapis.com https://fonts.gstatic.com; "
    "frame-ancestors 'none'; "
    "base-uri 'self';"
)


MAX_REQUEST_BYTES = 524_288  # 512 KB hard request size guard


@app.middleware("http")
async def security_and_observability_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    start = time.perf_counter()

    content_len = request.headers.get("Content-Length")
    if content_len and content_len.isdigit() and int(content_len) > MAX_REQUEST_BYTES:
        return PlainTextResponse(
            json.dumps({"detail": "Payload exceeds maximum allowed size (512 KB)."}),
            status_code=413,
            media_type="application/json",
        )
    if request.method in ("POST", "PUT", "PATCH"):
        body_bytes = await request.body()
        if len(body_bytes) > MAX_REQUEST_BYTES:
            return PlainTextResponse(
                json.dumps({"detail": "Payload exceeds maximum allowed size (512 KB)."}),
                status_code=413,
                media_type="application/json",
            )

    # Enforce CSRF double-submit when cookie auth is used on authenticated state-changing routes
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        cookie_token = request.cookies.get("jalsanket_session")
        auth_header = request.headers.get("Authorization", "")
        csrf_exempt = request.url.path in (
            "/api/auth/request-otp",
            "/api/auth/verify-otp",
            "/api/auth/logout",
            "/api/alerts/preview",
            "/api/webhooks/sms",
        )
        if cookie_token and not auth_header.lower().startswith("bearer ") and not csrf_exempt:
            csrf_cookie = request.cookies.get("jalsanket_csrf", "")
            csrf_header = request.headers.get("X-CSRF-Token", "")
            if not csrf_cookie or not csrf_header or csrf_cookie != csrf_header:
                return PlainTextResponse(
                    json.dumps({"detail": "CSRF validation failed."}),
                    status_code=status.HTTP_403_FORBIDDEN,
                    media_type="application/json",
                )

    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 1)
    response.headers["X-Request-ID"] = req_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    response.headers["Content-Security-Policy"] = _STATIC_CSP

    private_prefixes = (
        "/api/admin/",
        "/api/subscribers",
        "/api/auth/",
        "/api/audit-log",
        "/api/alerts/log",
        "/api/alerts/drafts",
        "/api/policies",
        "/api/registrations",
    )
    if (
        request.url.path.startswith(private_prefixes)
        or request.headers.get("Authorization")
        or request.cookies.get("jalsanket_session")
    ):
        response.headers["Cache-Control"] = "no-store"

    if not request.url.path.startswith("/static/"):
        logger.info(
            json.dumps({
                "event": "http_request",
                "req_id": req_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "ms": elapsed_ms,
            })
        )
    return response


def _is_https_request(request: Request) -> bool:
    proto = request.headers.get("X-Forwarded-Proto", "").lower()
    return request.url.scheme == "https" or proto == "https"


def _client_ip(request: Request) -> str:
    # Avoid blind trust of leftmost attacker-controlled X-Forwarded-For values:
    # on Render/reverse proxies take rightmost proxy-appended IP, otherwise peer socket host.
    if os.getenv("RENDER", "").strip().lower() == "true":
        xff = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
        if xff:
            return xff[-1]
    return request.client.host if request.client else "unknown"


def _extract_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.cookies.get("jalsanket_session")


def get_current_user(request: Request) -> Dict[str, Any]:
    token = _extract_token(request)
    session = auth_service.verify_token(token)
    if session:
        role = session["role"]
        return {
            "authenticated": True,
            "email": session["email"],
            "role": role,
            "expires_at": session.get("exp"),
            "capabilities": AuthService.capabilities_for_role(role),
        }
    return {
        "authenticated": False,
        "email": None,
        "role": "public",
        "capabilities": AuthService.capabilities_for_role("public"),
    }


def require_admin(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    if not user.get("authenticated") or user.get("role") not in ("admin", "superadmin"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Operator authentication required. Sign in with a whitelisted email.",
        )
    return user


def require_superadmin(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    if not user.get("authenticated") or user.get("role") not in ("admin", "superadmin"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Operator authentication required. Sign in with a whitelisted email.",
        )
    if user.get("role") != "superadmin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Superadmin role required for sending alerts, managing recipients, or editing thresholds.",
        )
    return user


def _resolve_provider(provider_override: Optional[str]):
    raw_name = provider_override or os.getenv("ALERT_PROVIDER") or "mock"
    provider_name = raw_name.strip().lower()
    if provider_name not in ("mock", "twilio", "msg91"):
        raise HTTPException(status_code=400, detail=f"Unsupported SMS provider '{raw_name}'.")
    if provider_name in ("twilio", "msg91"):
        raise HTTPException(403, "Public delivery disabled. Use mock delivery.")
    return "mock", mock_provider


def _check_dispatch_safety(station_id: str, dry_run: bool, recipient_count: int = 1) -> None:
    """Enforce daily send cap and stale-forecast safety guard for non-dry sends."""
    if dry_run:
        return

    cap = int(os.getenv("DAILY_SMS_CAP", str(DAILY_SMS_CAP)))
    sent_today = mock_provider.count_sends_today(exclude_dry_run=True)
    if sent_today + max(1, int(recipient_count)) > cap:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Daily alert send cap ({cap}) reached or exceeded by batch. Use dry-run mode for testing.",
        )

    st = station_service.get_station(station_id)
    if st:
        cache_key = f"flood_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7"
        entry = open_meteo_client._cache.get(cache_key)
        if entry and not entry.get("is_seeded"):
            age_hours = (time.time() - float(entry.get("timestamp", time.time()))) / 3600.0
            max_age = float(os.getenv("MAX_FORECAST_AGE_HOURS", str(MAX_FORECAST_AGE_HOURS)))
            if age_hours > max_age:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Cached forecast for {station_id} is stale ({age_hours:.1f}h old > {max_age:.0f}h limit). Refresh data first or use dry_run=true.",
                )


_SEVERITY_RANK = {"NORMAL": 0, "WATCH": 1, "WARNING": 2, "DANGER": 3}


def _enrich_live_forecast(res: Dict[str, Any], station_id: str) -> Dict[str, Any]:
    """Attach public-safe operator_override and effective_level without altering raw GloFAS/ML alert."""
    adv = advisory_service.get_effective_advisory(station_id, public=True)
    raw_level = str(res.get("alert", {}).get("level") or "NORMAL").upper()
    eff_level = adv["override_level"] if (adv and adv.get("override_level")) else raw_level
    res["operator_override"] = adv
    res["effective_level"] = eff_level
    return res


# ==============================================================================
# HEALTH, CONFIG & STATUS ENDPOINTS
# ==============================================================================
@app.get("/healthz", response_model=HealthResponse)
def health_check():
    stations = station_service.list_stations()
    models_ready = all(Path(f"models/{st['id']}_models.joblib").exists() for st in stations)
    return {
        "status": "healthy",
        "service": "JalSanket Early Warning API",
        "version": "2.0.0",
        "stations_loaded": len(stations),
        "models_ready": models_ready,
    }


@app.get("/api/config")
def get_system_config():
    max_replay = str(pd.Timestamp(DATA_END_DATE) - pd.Timedelta(days=3))[:10]
    auth_mode = resolve_auth_mode()
    demo_on = auth_mode["explicit_demo"]
    demo_hint = None
    if demo_on and auth_mode["static_otp_enabled"]:
        raw_hint = os.getenv("DEMO_STATIC_OTP", "123456").strip()
        demo_hint = raw_hint if (len(raw_hint) == 6 and raw_hint.isdigit()) else "123456"
    return {
        "data_start_date": DATA_START_DATE,
        "data_end_date": DATA_END_DATE,
        "replay_min_date": REPLAY_MIN_DATE,
        "replay_max_date": max_replay,
        "default_replay_date": DEFAULT_REPLAY_DATE,
        "evaluation_window_label": EVALUATION_WINDOW_LABEL,
        "walk_forward_years": WALK_FORWARD_YEARS,
        "loyo_buffer_days": LOYO_BUFFER_DAYS,
        "max_forecast_age_hours": MAX_FORECAST_AGE_HOURS,
        "daily_sms_cap": DAILY_SMS_CAP,
        "sklearn_version": sklearn.__version__,
        "auth_mode": auth_mode["mode"],
        "static_otp_enabled": auth_mode["static_otp_enabled"],
        "demo_mode": demo_on,
        "demo_otp_hint": demo_hint,
    }


@app.get("/api/claims")
def get_verified_claims():
    """Serve verified Walk-Forward headline metrics derived strictly from models/model_metrics.json."""
    metrics_path = Path("models/model_metrics.json")
    stations_path = Path("data/stations.json")
    if not metrics_path.exists() or not stations_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Metrics or station metadata missing.")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    stations = json.loads(stations_path.read_text(encoding="utf-8"))
    meta = metrics.get("_meta", {})
    rows = []
    warning_summary = []
    for st in stations:
        st_id = st["id"]
        st_m = metrics.get(st_id, {})
        for h in ("t+1d", "t+2d", "t+3d"):
            hd = st_m.get("horizons", {}).get(h, {})
            a = hd.get("all_days", {})
            u = hd.get("uncertainty_p10_p90", {})
            ewn = hd.get("events_warning_level", {})
            rows.append({
                "station_id": st_id,
                "station_name": st["name"],
                "river": st["river"],
                "horizon": h,
                "nse_ml": a.get("nse_ml"),
                "nse_persistence": a.get("nse_persistence"),
                "p10_p90_coverage": u.get("empirical_coverage"),
                "warning_hits": ewn.get("hits"),
                "warning_misses": ewn.get("misses"),
                "warning_csi": ewn.get("csi"),
                "warning_false_alarms": ewn.get("false_alarms"),
            })
        exp = st_m.get("warning_analysis", {}).get("experiments", {}).get("baselines", {})
        p50_b = exp.get("current_p50_median", {})
        p90_b = exp.get("upper_p90_trigger", {})
        warning_summary.append({
            "station_id": st_id,
            "station_name": st["name"],
            "p50_episodes_hit": p50_b.get("episodes_hit"),
            "p50_episodes_total": p50_b.get("episodes_total"),
            "p90_episodes_hit": p90_b.get("episodes_hit"),
            "p90_false_alarms_per_season": p90_b.get("false_alarms_per_season"),
        })
    return {
        "positioning": "Last-mile flood communication layer (does not replace official CWC, IMD, NDMA, or Google forecasts).",
        "evaluation_window": f"Walk-Forward ({meta.get('data_start_date', '1997-01-01')} to {meta.get('data_end_date', '2026-12-04')}, tested 2010–2026 against GloFAS v4 reanalysis)",
        "rows": rows,
        "warning_episodes": warning_summary,
    }


@app.get("/api/status")
def get_operational_status():
    stations = station_service.list_stations()
    per_station: Dict[str, Any] = {}
    now_ts = time.time()
    for st in stations:
        st_id = st["id"]
        cache_key = f"flood_{st['snapped_lat']:.3f}_{st['snapped_lon']:.3f}_30_7"
        entry = open_meteo_client._cache.get(cache_key)
        age_hours = None
        is_stale = True
        is_seeded = True
        data_as_of = None
        if entry:
            age_hours = round((now_ts - float(entry.get("timestamp", now_ts))) / 3600.0, 2)
            is_seeded = bool(entry.get("is_seeded"))
            rain = open_meteo_client._cache.get(cache_key.replace("flood_", "rain_")) or {}
            limit = float(os.getenv("MAX_FORECAST_AGE_HOURS", str(MAX_FORECAST_AGE_HOURS)))
            is_stale = is_seeded or age_hours >= limit or bool(rain.get("is_seeded")) or now_ts - rain.get("timestamp", 0) >= limit * 3600
            times = entry.get("data", {}).get("daily", {}).get("time", [])
            data_as_of = entry.get("archive_end_date") if is_seeded else (times[-8] if len(times) > 8 else (times[-1] if times else None))

        per_station[st_id] = {
            "station_name": st["name"],
            "river": st["river"],
            "model_loaded": Path(f"models/{st_id}_models.joblib").exists(),
            "is_seeded_archive": is_seeded,
            "is_stale": is_stale,
            "cache_age_hours": age_hours,
            "data_as_of": data_as_of,
            "last_snapshot_utc": snapshot_service.get_latest_snapshot_time(st_id),
        }

    ages = [v["cache_age_hours"] for v in per_station.values() if v["cache_age_hours"] is not None]
    dates = [v["data_as_of"] for v in per_station.values() if v["data_as_of"]]
    return {
        "status": "healthy" if db.health_check() else "degraded",
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "db_ok": db.health_check(),
        "schema_version": db.get_schema_version(),
        "models_ready": all(v["model_loaded"] for v in per_station.values()),
        "sklearn_version": sklearn.__version__,
        "data_end_date": DATA_END_DATE,
        "data_fresh": not any(v["is_stale"] for v in per_station.values()),
        "forecast_age_hours": max(ages) if ages else None,
        "latest_snapshot_date": max(dates) if dates else DATA_END_DATE,
        "daily_sms_sent_today": mock_provider.count_sends_today(exclude_dry_run=True),
        "daily_sms_cap": int(os.getenv("DAILY_SMS_CAP", str(DAILY_SMS_CAP))),
        "stations": per_station,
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
    if not station_service.get_station(station_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station ID: {station_id}")
    try:
        res = forecast_service.get_live_forecast(station_id)
        try:
            snapshot_service.record_snapshot(res)
        except Exception as snap_exc:
            logger.warning("Failed to record snapshot for %s: %s", station_id, snap_exc)
        return _enrich_live_forecast(res, station_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
    except Exception as e:
        logger.error("Error generating live forecast for %s: %s", station_id, e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/api/forecasts/snapshots")
def get_forecast_snapshots(
    station_id: Optional[str] = Query(None, description="Optional filter by station ID"),
    limit: int = Query(40, ge=1, le=200),
    user: Dict[str, Any] = Depends(get_current_user),
):
    is_op = user.get("authenticated") and user.get("role") in ("admin", "superadmin")
    snaps = snapshot_service.list_snapshots(station_id=station_id, limit=limit, include_internal=is_op)
    return {
        "count": len(snaps),
        "note": "Daily prospective log comparing JalSanket ML vs GloFAS operational forecasts.",
        "snapshots": snaps,
    }


@app.get("/api/station/{station_id}/replay")
def get_station_replay(
    station_id: str,
    asof: str = Query(DEFAULT_REPLAY_DATE, description="As-of date YYYY-MM-DD"),
):
    if not station_service.get_station(station_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station ID: {station_id}")
    try:
        return forecast_service.get_replay_forecast(station_id, asof)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("Error generating replay for %s: %s", station_id, e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.get("/api/metrics")
def get_metrics():
    metrics = forecast_service._get_metrics()
    if not metrics:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation metrics not found.")
    return metrics


@app.get("/api/metrics/summary")
def get_metrics_summary():
    path = Path("models/model_metrics.json")
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation metrics not found.")
    data = json.loads(path.read_text(encoding="utf-8"))
    meta = data.get("_meta")
    if not meta:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation summary metadata not found.")
    return meta


# ==============================================================================
# OPERATOR AUTHENTICATION (Two-role Email Whitelist + Rate-Limited OTP)
# ==============================================================================
@app.post("/api/auth/request-otp")
def auth_request_otp(req: AuthOTPRequest, request: Request):
    try:
        return auth_service.request_otp(req.email, client_ip=_client_ip(request))
    except RateLimitError as e:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(e))


@app.post("/api/auth/verify-otp")
def auth_verify_otp(req: AuthOTPVerifyRequest, request: Request, response: Response):
    try:
        # Session fixation defense: revoke any prior session token supplied during login
        prior_token = _extract_token(request)
        if prior_token:
            auth_service.revoke_token(prior_token)
        res = auth_service.verify_otp(req.email, req.otp, client_ip=_client_ip(request))
        is_https = _is_https_request(request)
        response.set_cookie(
            key="jalsanket_session",
            value=res["token"],
            httponly=True,
            samesite="lax",
            secure=is_https,
            max_age=SESSION_TTL_SECONDS,
        )
        response.set_cookie(
            key="jalsanket_csrf",
            value=res["csrf_token"],
            httponly=False,
            samesite="lax",
            secure=is_https,
            max_age=SESSION_TTL_SECONDS,
        )
        return res
    except RateLimitError as e:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/auth/me")
def auth_me(user: Dict[str, Any] = Depends(get_current_user)):
    return user


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    prior_token = _extract_token(request)
    if prior_token:
        auth_service.revoke_token(prior_token)
    response.delete_cookie("jalsanket_session")
    response.delete_cookie("jalsanket_csrf")
    return {"authenticated": False, "role": "public"}


# ==============================================================================
# ALERTS, TEMPLATES, SUBSCRIBERS & SUPERADMIN CONTROLS
# ==============================================================================
@app.get("/api/providers/status")
def get_providers_status():
    return {
        "default_provider": os.getenv("ALERT_PROVIDER", "mock").lower(),
        "daily_sms_sent_today": mock_provider.count_sends_today(exclude_dry_run=True),
        "daily_sms_cap": int(os.getenv("DAILY_SMS_CAP", str(DAILY_SMS_CAP))),
        "providers": {
            "mock": mock_provider.get_status(),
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
            emergency="112",
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/alerts/compose")
def compose_alert_admin(req: AlertPreviewRequest, admin: Dict[str, Any] = Depends(require_admin)):
    res = preview_alert(req)
    res["composed_by"] = admin["email"]
    res["role"] = admin["role"]
    return res


@app.post("/api/alerts/send")
def send_alert(req: AlertSendRequest, superadmin: Dict[str, Any] = Depends(require_superadmin)):
    if not station_service.get_station(req.station_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station ID: {req.station_id}")
    _check_dispatch_safety(req.station_id, dry_run=req.dry_run)
    resolved_recipient = req.recipient.strip()
    extra_meta: Dict[str, Any] = {}
    if resolved_recipient.upper().startswith("SUB-"):
        sub = subscriber_service.get_subscriber(resolved_recipient)
        if not sub:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown subscriber ID: {resolved_recipient}")
        if sub.get("opted_out") or not sub.get("active", True) or sub.get("suppressed"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Subscriber is opted out or inactive.")
        resolved_recipient = sub["phone"]
        extra_meta["subscriber_id"] = sub["id"]
        extra_meta["subscriber_name"] = sub["name"]
    else:
        try:
            resolved_recipient = subscriber_service.normalize_phone(resolved_recipient)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    try:
        rendered = alert_service.render(
            level=req.level,
            lang=req.language,
            village=req.village,
            river=req.river,
            window=req.window or "24-48 hrs",
            emergency="112",
        )
        if req.dry_run:
            return mock_provider.send_alert(
                recipient=resolved_recipient,
                message=rendered["rendered_text"],
                language=req.language,
                station_id=req.station_id,
                level=req.level,
                village=req.village,
                dry_run=True,
                metadata={
                    "segment_info": rendered["segment_info"],
                    "dispatched_by": superadmin["email"],
                    **extra_meta,
                },
            )

        provider_key, provider = _resolve_provider(req.provider)
        delivery_res = provider.send_alert(
            recipient=resolved_recipient,
            message=rendered["rendered_text"],
            language=req.language,
            station_id=req.station_id,
            level=req.level,
            village=req.village,
            metadata={
                "segment_info": rendered["segment_info"],
                "voice": rendered["voice"],
                "dispatched_by": superadmin["email"],
                **extra_meta,
            },
        )
        if provider_key != "mock" and delivery_res.get("success"):
            mock_provider.record_delivery(delivery_res)
        return delivery_res
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to send alert: %s", e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/alerts/log")
def get_alerts_log(
    limit: int = Query(50, ge=1, le=200),
    station_id: Optional[str] = Query(None),
    level: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    provider: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    user: Dict[str, Any] = Depends(get_current_user),
):
    is_op = user.get("authenticated") and user.get("role") in ("admin", "superadmin")
    logs, total_matching = mock_provider.query_logs(
        limit=limit,
        mask_recipients=not is_op,
        station_id=station_id,
        level=level,
        status_filter=status_filter,
        provider=provider,
        q=q,
    )
    return {
        "count": len(logs),
        "total_matching": total_matching,
        "limit": limit,
        "role": user.get("role", "public"),
        "logs": logs,
    }


@app.get("/api/alerts/verification")
def get_alert_verification(limit: int = Query(30, ge=1, le=100)):
    """Join sent/simulated alert logs with actual GloFAS discharge over next 3 days where available."""
    logs = mock_provider.get_logs(limit=limit, mask_recipients=True)
    raw_cache: Dict[str, pd.DataFrame] = {}
    verified: List[Dict[str, Any]] = []
    for log in logs:
        st_id = log.get("station_id", "")
        ts_str = str(log.get("timestamp", ""))[:10]
        outcome: Dict[str, Any] = {"observed_max_3d_m3s": None, "exceeded_watch": None}
        csv_path = Path(f"data/raw/{st_id}_merged.csv")
        if csv_path.exists() and ts_str:
            if st_id not in raw_cache:
                d = pd.read_csv(csv_path)
                d["date"] = pd.to_datetime(d["date"])
                raw_cache[st_id] = d
            d = raw_cache[st_id]
            try:
                t0 = pd.Timestamp(ts_str)
                win = d[(d["date"] >= t0) & (d["date"] <= t0 + pd.Timedelta(days=3))]
                if not win.empty:
                    obs_max = round(float(win["river_discharge"].max()), 2)
                    st = station_service.get_station(st_id)
                    watch_th = float(st["thresholds"]["watch"]) if st else None
                    outcome = {
                        "observed_max_3d_m3s": obs_max,
                        "exceeded_watch": (obs_max >= watch_th) if watch_th else None,
                    }
            except Exception:
                pass
        verified.append({**log, **outcome})
    return {"count": len(verified), "records": verified}


@app.post("/api/webhooks/sms")
async def sms_delivery_webhook(request: Request):
    """Receive SMS delivery status callbacks from Twilio/MSG91 (JSON or form-encoded)."""
    from urllib.parse import parse_qs
    from app.services.auth_service import is_production_env
    if is_production_env():
        raise HTTPException(403, "Unsigned delivery callbacks disabled")

    content_type = (request.headers.get("content-type") or "").lower()
    message_id = ""
    delivery_status = ""
    if "application/json" in content_type:
        body = await request.json()
        parsed = WebhookSMSStatusRequest(**body)
        message_id = parsed.message_id
        delivery_status = parsed.status
    else:
        raw_body = (await request.body()).decode("utf-8", errors="ignore")
        form_map = parse_qs(raw_body)
        message_id = str((form_map.get("MessageSid") or form_map.get("message_id") or form_map.get("requestId") or [""])[0])
        delivery_status = str((form_map.get("MessageStatus") or form_map.get("SmsStatus") or form_map.get("status") or [""])[0])
    if not message_id or not delivery_status:
        raise HTTPException(status_code=400, detail="Missing message_id/MessageSid or status/MessageStatus")
    if not message_id.startswith("MOCK-"):
        raise HTTPException(403, "Only simulated receipts allowed")
    updated = mock_provider.update_delivery_status(message_id, delivery_status)
    return {"updated": updated, "message_id": message_id, "delivery_status": delivery_status.upper()}


@app.post("/api/registrations/{source}")
def record_registrations(source: str, req: LGDVillageImportRequest, _operator: Dict[str, Any] = Depends(require_superadmin)):
    try:
        return {"processed": ConsentRegistry(db).register(source, req.csv_text)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/templates/reviews")
def import_review(req: TemplateUpdateRequest, operator: Dict[str, Any] = Depends(require_superadmin)):
    try:
        return alert_service.review(req.level, req.language, req.text, operator["email"])
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/pilot/events")
def record_pilot_event(req: Event, _operator: Dict[str, Any] = Depends(require_superadmin)):
    try:
        Pilot(db).event(req)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"accepted": True}


@app.post("/api/pilot/feedback")
def pilot_feedback(req: Feedback, _operator: Dict[str, Any] = Depends(require_admin)):
    Pilot(db).feedback(req)
    return {"accepted": True}


@app.get("/api/pilot/metrics")
def pilot_metrics(_operator: Dict[str, Any] = Depends(require_admin)):
    return Pilot(db).dashboard()


@app.get("/api/templates")
def list_alert_templates(_user: Dict[str, Any] = Depends(get_current_user)):
    return {"templates": alert_service.list_templates()}


@app.put("/api/templates")
def update_alert_template(
    req: TemplateUpdateRequest,
    superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return alert_service.update_template(
            level=req.level,
            language=req.language,
            text=req.text,
            review_status="draft",
            edited_by=superadmin["email"],
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/templates/{level}/{language}/history")
def get_alert_template_history(
    level: str, language: str, _admin: Dict[str, Any] = Depends(require_admin)
):
    return {"history": alert_service.get_template_history(level, language)}


@app.put("/api/stations/{station_id}/thresholds")
def update_station_thresholds(
    station_id: str,
    req: ThresholdUpdateRequest,
    superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        updated = station_service.set_threshold_override(
            dual_control=True,
            station_id=station_id,
            watch=req.watch,
            warning=req.warning,
            danger=req.danger,
            rising_fast_24h=req.rising_fast_24h,
            updated_by=superadmin["email"],
            note=req.note,
        )
        return updated
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/observed/import")
def import_observed_csv(
    req: ObservedCSVImportRequest,
    _superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    valid_ids = {s["id"] for s in station_service.list_stations()}
    try:
        res = observed_service.import_csv(
            req.csv_text, valid_stations=valid_ids, default_source=req.source or "CWC/State CSV Upload"
        )
        verification_service.score_due_snapshots()
        return res
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/observed/{station_id}")
def get_observed_readings(station_id: str, limit: int = Query(100, ge=1, le=500)):
    if not station_service.get_station(station_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {station_id}")
    rows = observed_service.list_readings(station_id, limit=limit)
    return {"station_id": station_id, "count": len(rows), "readings": rows}


@app.get("/api/verification/track-record")
def get_public_track_record(station_id: Optional[str] = Query(None)):
    if station_id and not station_service.get_station(station_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {station_id}")
    return verification_service.get_track_record(station_id=station_id)


@app.get("/api/verification/exceedance-summary")
def get_exceedance_summary():
    path = Path("models/exceedance_evaluation.json")
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exceedance evaluation summary not generated yet.")
    return json.loads(path.read_text(encoding="utf-8"))


@app.put("/api/stations/{station_id}/official-threshold")
def update_official_threshold_curve(
    station_id: str,
    req: OfficialThresholdRequest,
    superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return station_service.set_official_threshold_and_curve(
            dual_control=True,
            station_id=station_id,
            active_mode=req.active_mode,
            cwc_warning_m=req.cwc_warning_m,
            cwc_danger_m=req.cwc_danger_m,
            rating_curve=req.rating_curve,
            curve_source=req.curve_source,
            verified_by=superadmin["email"],
        )
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/stations/{station_id}/convert-stage")
def convert_station_discharge_to_stage(station_id: str, req: DischargeConvertRequest):
    try:
        stage_m = station_service.convert_discharge_to_stage_m(station_id, req.discharge_m3s)
        return {"station_id": station_id, "discharge_m3s": req.discharge_m3s, "stage_m": stage_m}
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


# ==============================================================================
# PHASE 2: LGD VILLAGE REGISTRY, EXPOSURE OVERLAYS, CAP FEEDS & POLICY ENGINE
# ==============================================================================
@app.get("/api/villages")
def list_lgd_villages(station_id: Optional[str] = Query(None)):
    rows = village_service.list_villages(station_id=station_id)
    return {
        "count": len(rows),
        "link_disclosure": "Village-river links are operator-assigned (not hydrological inundation boundaries).",
        "villages": rows,
    }


@app.post("/api/villages/import")
def import_lgd_villages(
    req: LGDVillageImportRequest,
    superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    valid_ids = {s["id"] for s in station_service.list_stations()}
    try:
        return village_service.import_lgd_csv(req.csv_text, valid_stations=valid_ids, assigned_by=superadmin["email"])
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/exposure/layers")
def list_exposure_layers():
    exp_dir = Path("data/exposure")
    layers: List[Dict[str, Any]] = []
    if exp_dir.exists():
        for p in sorted(exp_dir.glob("*.geojson")):
            try:
                layers.append({
                    "name": p.stem,
                    "label": "Historically Flooded Area (Reference Only — Does Not Predict Future Inundation)",
                    "geojson": json.loads(p.read_text(encoding="utf-8")),
                })
            except Exception:
                continue
    return {
        "count": len(layers),
        "disclaimer": "Historical flood extent or hazard reference only — does not predict future inundation.",
        "layers": layers,
    }


@app.get("/api/alerts/official-cap")
def list_official_cap_alerts(_admin: Dict[str, Any] = Depends(require_admin), limit: int = Query(20, ge=1, le=100)):
    return {
        "disclosure": "Imported archive. Origin and current validity unconfirmed.",
        "live_ingest_enabled": cap_service.is_live_ingest_enabled(),
        "alerts": cap_service.list_alerts(limit=limit),
    }


@app.post("/api/alerts/official-cap/ingest")
def ingest_official_cap_xml(
    req: CapIngestXmlRequest,
    _superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        return cap_service.ingest_xml(req.xml_text, source_label=req.source or "NDMA SACHET CAP")
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/policies/current")
def get_current_alert_policy(_admin: Dict[str, Any] = Depends(require_admin)):
    return policy_service.get_current_policy()


@app.put("/api/policies")
def update_alert_policy(
    req: AlertPolicyUpdateRequest,
    superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        payload = req.model_dump(exclude_none=True)
        note = payload.pop("note", None)
        return policy_service.update_policy(payload, updated_by=superadmin["email"], note=note)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/alerts/drafts")
def create_alert_draft(
    req: AlertDraftCreateRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    station = station_service.get_station(req.station_id)
    if not station or req.village not in station["villages"] or req.river != station["river"]:
        raise HTTPException(400, "Choose a registered village and its assigned station and river.")
    if not req.sources_snapshot:
        raise HTTPException(400, "Record the sources used for this draft.")
    if req.level not in ("watch", "warning", "danger"):
        raise HTTPException(400, "Unknown severity")
    rendered_all: Dict[str, str] = {}
    for lc in ("en", "bn", "hi", "bho", "mai"):
        rendered = alert_service.render(
            level=req.level,
            lang=lc,
            village=req.village,
            river=req.river,
            window=req.window or "24-48 hrs",
            emergency="112",
        )
        rendered_all[lc] = rendered["rendered_text"]
    try:
        if req.preview_texts != rendered_all:
            raise ValueError("Preview changed, check all languages again")
        return policy_service.create_draft(
            station_id=req.station_id,
            village=req.village,
            river=req.river,
            level=req.level,
            window_str=req.window or "24-48 hrs",
            rendered_by_lang=rendered_all,
            previews_viewed=req.previews_viewed,
            created_by=admin["email"],
            actor_role=admin["role"],
            sources_snapshot=req.sources_snapshot,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.get("/api/alerts/drafts")
def list_alert_drafts(limit: int = Query(40, ge=1, le=100), _admin: Dict[str, Any] = Depends(require_admin)):
    return {"drafts": policy_service.list_drafts(limit=limit)}


@app.post("/api/alerts/drafts/{draft_id}/approve")
def approve_alert_draft(
    draft_id: str,
    req: AlertDraftApproveRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    try:
        return policy_service.approve_draft(
            draft_id=draft_id,
            approver_email=admin["email"],
            approver_role=admin["role"],
            reason=req.reason or "Approved by authorized operator",
        )
    except KeyError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/alerts/drafts/{draft_id}/dispatch")
def dispatch_approved_draft(
    draft_id: str,
    req: AlertDraftDispatchRequest,
    superadmin: Dict[str, Any] = Depends(require_admin),
):
    draft = policy_service.get_draft(draft_id)
    if not draft:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Draft {draft_id} not found")
    if draft["status"] != "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Human-in-the-loop gate: draft {draft_id} status is {draft['status']}, requires APPROVED ({draft['approvals_required']} approver(s)).",
        )
    _check_dispatch_safety(draft["station_id"], dry_run=req.dry_run)
    msg_text = draft["rendered_by_lang"].get(req.language)
    if not msg_text:
        raise HTTPException(400, "Language missing from approved previews")
    if not req.dry_run:
        _resolve_provider(req.provider)
    try:
        updated = policy_service.mark_dispatched(
            draft_id, superadmin["email"], superadmin["role"],
            req.reason or "Simulated dispatch", dry_run=req.dry_run,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    delivery_res = mock_provider.send_alert(
        recipient=req.recipient,
        message=msg_text,
        language=req.language,
        station_id=draft["station_id"],
        level=draft["level"],
        village=draft["village"],
        dry_run=req.dry_run,
        metadata={"draft_id": draft_id, "dispatched_by": superadmin["email"]},
    )
    return {"draft": updated, "delivery": delivery_res}


@app.post("/api/alerts/drafts/maintenance")
def run_draft_policy_maintenance(_superadmin: Dict[str, Any] = Depends(require_superadmin)):
    return policy_service.run_maintenance()


@app.get("/api/audit-log")
def get_approval_audit_log(limit: int = Query(100, ge=1, le=500), _admin: Dict[str, Any] = Depends(require_admin)):
    return {"entries": policy_service.list_audit_log(limit=limit)}


@app.get("/api/audit-log/export")
def export_approval_audit_log(
    fmt: str = Query("csv", description="csv or json"),
    _admin: Dict[str, Any] = Depends(require_admin),
):
    if fmt.lower() == "json":
        return {"entries": policy_service.list_audit_log(limit=2000)}
    return PlainTextResponse(
        content=policy_service.export_audit_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=jalsanket_approval_audit.csv"},
    )


@app.get("/api/subscribers")
def list_subscribers(
    station_id: Optional[str] = Query(None),
    language: Optional[str] = Query(None),
    active: Optional[bool] = Query(None),
    q: Optional[str] = Query(None),
    _super: Dict[str, Any] = Depends(require_superadmin),
):
    subs = subscriber_service.list_subscribers(
        include_opted_out=True,
        station_id=station_id,
        language=language,
        active=active,
        q=q,
    )
    return {"count": len(subs), "subscribers": subs}


@app.patch("/api/subscribers/{sub_id}")
def update_subscriber(
    sub_id: str,
    req: SubscriberUpdateRequest,
    _super: Dict[str, Any] = Depends(require_superadmin),
):
    if req.station_id is not None and not station_service.get_station(req.station_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {req.station_id}")
    try:
        updated = subscriber_service.update_subscriber(
            sub_id,
            name=req.name,
            phone=req.phone,
            station_id=req.station_id,
            village=req.village,
            language=req.language,
            role_title=req.role_title,
            active=req.active,
        )
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Subscriber {sub_id} not found")
        return updated
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.post("/api/subscribers")
def add_subscriber(req: SubscriberCreateRequest, _super: Dict[str, Any] = Depends(require_superadmin)):
    station = station_service.get_station(req.station_id)
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {req.station_id}")
    try:
        return subscriber_service.add_subscriber(
            name=req.name,
            phone=req.phone,
            station_id=req.station_id,
            village=req.village,
            language=req.language,
            role_title=req.role_title or "Test Phone / Field Officer",
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@app.post("/api/subscribers/import")
def import_subscribers_csv(
    req: SubscriberImportRequest,
    _super: Dict[str, Any] = Depends(require_superadmin),
):
    valid_ids = {s["id"] for s in station_service.list_stations()}
    return subscriber_service.import_csv(req.csv_text, valid_stations=valid_ids)


@app.get("/api/subscribers/export")
def export_subscribers_csv(_super: Dict[str, Any] = Depends(require_superadmin)):
    csv_data = subscriber_service.export_csv()
    return PlainTextResponse(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=jalsanket_subscribers.csv"},
    )


@app.patch("/api/subscribers/{sub_id}/opt-out")
def set_subscriber_opt_out(
    sub_id: str,
    req: SubscriberOptOutRequest,
    _super: Dict[str, Any] = Depends(require_superadmin),
):
    res = subscriber_service.set_opt_out(sub_id, opted_out=req.opted_out)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Subscriber {sub_id} not found")
    return res


@app.delete("/api/subscribers/{sub_id}")
def remove_subscriber(sub_id: str, _super: Dict[str, Any] = Depends(require_superadmin)):
    deleted = subscriber_service.delete_subscriber(sub_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Subscriber {sub_id} not found")
    return {"deleted": True, "id": sub_id}


@app.post("/api/alerts/broadcast")
def broadcast_station_alerts(
    req: AlertBroadcastRequest,
    superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    station = station_service.get_station(req.station_id)
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station: {req.station_id}")

    subs = [
        s
        for s in subscriber_service.list_subscribers(
            include_opted_out=False,
            station_id=req.station_id,
            language=req.language_filter,
            active=True,
        )
    ]
    if req.village:
        v_target = req.village.strip().lower()
        subs = [s for s in subs if str(s.get("village", "")).strip().lower() == v_target]
    if req.subscriber_ids is not None:
        allow_ids = set(req.subscriber_ids)
        subs = [s for s in subs if s.get("id") in allow_ids]

    _check_dispatch_safety(req.station_id, dry_run=req.dry_run, recipient_count=len(subs))
    if not subs:
        if req.dry_run:
            return {
                "station_id": req.station_id,
                "provider": "mock (dry-run)",
                "dry_run": True,
                "total_targeted": 0,
                "succeeded": 0,
                "failed": 0,
                "results": [],
            }
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active eligible subscribers matched the target filters for this station.",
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
        if req.dry_run:
            res = mock_provider.send_alert(
                recipient=sub["phone"],
                message=rendered["rendered_text"],
                language=sub.get("language", "hi"),
                station_id=req.station_id,
                level=req.level,
                village=sub.get("village", station["villages"][0]),
                dry_run=True,
                metadata={
                    "subscriber_id": sub["id"],
                    "dispatched_by": superadmin["email"],
                    "broadcast": True,
                },
            )
        else:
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
                    "dispatched_by": superadmin["email"],
                    "broadcast": True,
                },
            )
            if provider_key != "mock" and res.get("success"):
                mock_provider.record_delivery(res)
        results.append(res)

    succeeded = sum(1 for r in results if r.get("success"))
    return {
        "station_id": req.station_id,
        "provider": "mock (dry-run)" if req.dry_run else provider_key,
        "dry_run": req.dry_run,
        "total_targeted": len(subs),
        "succeeded": succeeded,
        "failed": len(subs) - succeeded,
        "results": results,
    }


# ==============================================================================
# OPERATOR EXTRA POWERS (Feeds Refresh, Advisories, Multi-Broadcast, Export, Telemetry)
# ==============================================================================
@app.post("/api/admin/feeds/refresh")
def admin_refresh_feeds(
    req: Optional[FeedRefreshRequest] = None,
    _admin: Dict[str, Any] = Depends(require_admin),
):
    target = (req.station_id if req and req.station_id else "all").strip()
    stations = station_service.list_stations()
    if target != "all":
        st = station_service.get_station(target)
        if not st:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station ID: {target}")
        targets = [st]
    else:
        targets = stations

    results = []
    for st in targets:
        st_id = st["id"]
        t0 = time.perf_counter()
        try:
            live = forecast_service.get_live_forecast(st_id, force_refresh=True)
            live = _enrich_live_forecast(live, st_id)
            try:
                snapshot_service.record_snapshot(live)
            except Exception as snap_exc:
                logger.warning("Snapshot record failed during refresh for %s: %s", st_id, snap_exc)
            om = live.get("open_meteo_status", {})
            results.append({
                "station_id": st_id,
                "station_name": st["name"],
                "flood_source": om.get("flood"),
                "rain_source": om.get("rain"),
                "feed_mode": live.get("feed_mode"),
                "data_as_of": live.get("data_as_of"),
                "alert_level": live.get("alert", {}).get("level"),
                "effective_level": live.get("effective_level"),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "error": om.get("error"),
            })
        except Exception as exc:
            results.append({
                "station_id": st_id,
                "station_name": st["name"],
                "flood_source": "error",
                "rain_source": "error",
                "feed_mode": "error",
                "data_as_of": None,
                "alert_level": None,
                "effective_level": None,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "error": str(exc),
            })
    return {
        "refreshed_at_utc": datetime.now(timezone.utc).isoformat(),
        "count": len(results),
        "results": results,
    }


@app.get("/api/advisories")
def get_active_advisories():
    items = advisory_service.list_active_advisories(public=True)
    return {"count": len(items), "advisories": items}


@app.post("/api/admin/advisories")
def upsert_operator_advisory(
    req: AdvisoryUpsertRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    if req.station_id != "all" and not station_service.get_station(req.station_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station ID: {req.station_id}")
    return advisory_service.upsert_advisory(
        station_id=req.station_id,
        headline=req.headline,
        message=req.message,
        issued_by=admin["email"],
        override_level=req.override_level,
        source_reference=req.source_reference,
        expires_in_hours=req.expires_in_hours,
    )


@app.delete("/api/admin/advisories/{station_id}")
def clear_operator_advisory(
    station_id: str,
    admin: Dict[str, Any] = Depends(require_admin),
):
    cleared = advisory_service.clear_advisory(station_id, cleared_by=admin["email"])
    if not cleared:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No active advisory for {station_id}")
    return {"cleared": True, "advisory": cleared}


@app.get("/api/admin/advisories/history")
def get_advisory_history(
    station_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    _admin: Dict[str, Any] = Depends(require_admin),
):
    entries = advisory_service.get_history(limit=limit, station_id=station_id)
    return {"count": len(entries), "history": entries}


@app.post("/api/admin/alerts/broadcast-multi")
def admin_broadcast_multi_stations(
    req: MultiBroadcastRequest,
    user: Dict[str, Any] = Depends(require_admin),
):
    stations = station_service.list_stations()
    station_map = {s["id"]: s for s in stations}
    if req.station_ids is not None:
        unknown = [sid for sid in req.station_ids if sid not in station_map]
        if unknown:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown station ID(s): {unknown}")
        target_stations = [station_map[sid] for sid in req.station_ids]
    else:
        target_stations = stations

    min_rank = _SEVERITY_RANK[req.min_level]
    qualifying: List[Dict[str, Any]] = []
    skipped_stations: List[Dict[str, Any]] = []
    required_scopes: List[tuple[str, str, str]] = []
    total_recipients = 0

    for st in target_stations:
        sid = st["id"]
        live = _enrich_live_forecast(forecast_service.get_live_forecast(sid), sid)
        raw_lvl = str(live.get("alert", {}).get("level") or "NORMAL").upper()
        eff_lvl = str(live.get("effective_level") or raw_lvl).upper()
        if _SEVERITY_RANK.get(eff_lvl, 0) < min_rank:
            skipped_stations.append({"station_id": sid, "effective_level": eff_lvl, "raw_level": raw_lvl})
            continue

        subs = subscriber_service.list_subscribers(include_opted_out=False, station_id=sid, active=True)
        chosen_tpl_level = (req.level_override or eff_lvl).lower()
        if chosen_tpl_level == "normal":
            chosen_tpl_level = "watch"
        lang_counts: Dict[str, int] = {}
        for s in subs:
            lang = s.get("language", "hi")
            lang_counts[lang] = lang_counts.get(lang, 0) + 1
            v_name = (s.get("village") or "").strip() or st["villages"][0]
            required_scopes.append((sid, v_name, chosen_tpl_level))

        total_recipients += len(subs)
        qualifying.append({
            "station": st,
            "station_id": sid,
            "station_name": st["name"],
            "raw_level": raw_lvl,
            "effective_level": eff_lvl,
            "template_level": chosen_tpl_level,
            "subscribers": subs,
            "recipient_count": len(subs),
            "languages": lang_counts,
        })

    if req.dry_run:
        return {
            "dry_run": True,
            "min_level": req.min_level,
            "qualifying_stations": [
                {
                    "station_id": q["station_id"],
                    "station_name": q["station_name"],
                    "raw_level": q["raw_level"],
                    "effective_level": q["effective_level"],
                    "template_level": q["template_level"],
                    "recipient_count": q["recipient_count"],
                    "languages": q["languages"],
                }
                for q in qualifying
            ],
            "skipped_stations": skipped_stations,
            "total_qualifying_stations": len(qualifying),
            "total_targeted_recipients": total_recipients,
        }

    # Governed actual dispatch requires superadmin + immutable approved drafts covering all target scopes
    if user.get("role") != "superadmin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Superadmin role required for governed multi-station dispatch.",
        )
    if total_recipients == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active eligible recipients matched qualifying stations.",
        )

    provider_key, provider = _resolve_provider(req.provider)
    for q in qualifying:
        _check_dispatch_safety(q["station_id"], dry_run=False, recipient_count=total_recipients)

    try:
        batch = policy_service.authorize_multi_station_batch(
            draft_ids=req.draft_ids or [],
            required_scopes=required_scopes,
            actor_email=user["email"],
            actor_role=user["role"],
            recipient_count=total_recipients,
            reason=req.reason or "Governed multi-station flood dispatch",
            idempotency_key=req.idempotency_key,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    results = []
    draft_map = batch.get("draft_map", {})
    for q in qualifying:
        st = q["station"]
        sid = q["station_id"]
        tpl_level = q["template_level"]
        for sub in q["subscribers"]:
            lang = sub.get("language", "hi")
            village = (sub.get("village") or "").strip() or st["villages"][0]
            scope_key = f"{sid}::{village.lower()}::{tpl_level.lower()}"
            bound_draft = draft_map.get(scope_key)
            if bound_draft:
                rendered_map = json.loads(bound_draft["rendered_by_lang_json"])
                msg_text = rendered_map.get(lang)
                if not msg_text:
                    raise HTTPException(status_code=400, detail=f"Approved draft missing language {lang}")
            else:
                msg_text = alert_service.render(
                    level=tpl_level,
                    lang=lang,
                    village=village,
                    river=st["river"],
                    window=req.window or "24-48 hrs",
                    emergency="112",
                )["rendered_text"]

            res = provider.send_alert(
                recipient=sub["phone"],
                message=msg_text,
                language=lang,
                station_id=sid,
                level=tpl_level,
                village=village,
                metadata={
                    "subscriber_id": sub["id"],
                    "subscriber_name": sub["name"],
                    "dispatched_by": user["email"],
                    "batch_id": batch["batch_id"],
                    "raw_level": q["raw_level"],
                    "effective_level": q["effective_level"],
                    "multi_broadcast": True,
                },
            )
            if provider_key != "mock" and res.get("success"):
                mock_provider.record_delivery(res)
            results.append(res)

    succeeded = sum(1 for r in results if r.get("success"))
    failed = len(results) - succeeded
    batch_status = policy_service.finalize_dispatch_batch(
        batch["batch_id"], delivered_count=succeeded, failed_count=failed, simulated=(provider_key == "mock")
    )
    return {
        "dry_run": False,
        "batch_id": batch["batch_id"],
        "batch_status": batch_status,
        "provider": provider_key,
        "total_qualifying_stations": len(qualifying),
        "total_targeted_recipients": total_recipients,
        "succeeded": succeeded,
        "failed": failed,
        "results": results,
    }


@app.get("/api/admin/alerts/export")
def admin_export_alert_logs(
    format: str = Query("csv", description="csv or json"),
    station_id: Optional[str] = Query(None),
    level: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    provider: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    _super: Dict[str, Any] = Depends(require_superadmin),
):
    fmt = format.strip().lower()
    if fmt == "json":
        items, total = mock_provider.query_logs(
            limit=2000,
            mask_recipients=False,
            station_id=station_id,
            level=level,
            status_filter=status_filter,
            provider=provider,
            q=q,
        )
        return {"count": len(items), "total_matching": total, "logs": items}
    if fmt == "csv":
        csv_body = mock_provider.export_logs_csv(
            station_id=station_id,
            level=level,
            status_filter=status_filter,
            provider=provider,
            q=q,
        )
        return PlainTextResponse(
            content=csv_body,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=jalsanket_alert_logs.csv"},
        )
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported export format; use csv or json.")


@app.delete("/api/admin/alerts/log")
def admin_clear_alert_logs(
    scope: str = Query("simulated", description="simulated or all"),
    superadmin: Dict[str, Any] = Depends(require_superadmin),
):
    try:
        res = mock_provider.clear_logs(scope=scope)
        policy_service.record_governance_event(
            draft_id="DELIVERY-LOG-MAINTENANCE",
            actor_email=superadmin["email"],
            actor_role=superadmin["role"],
            action="SIMULATED_LOG_PURGED" if scope == "simulated" else "DELIVERY_LOG_PURGED",
            reason=f"Cleared {res['cleared']} {scope} delivery rows; {res['remaining']} remaining.",
        )
        return res
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.patch("/api/admin/snapshots/{snapshot_id}")
def admin_verify_snapshot(
    snapshot_id: str,
    req: SnapshotVerifyRequest,
    admin: Dict[str, Any] = Depends(require_admin),
):
    try:
        updated = snapshot_service.verify_snapshot(
            snapshot_id=snapshot_id,
            observed_cwc_gauge_m3s=req.observed_cwc_gauge_m3s,
            verified_by=admin["email"],
            observation_date=req.observation_date,
            horizon_days=req.horizon_days,
            observation_source=req.observation_source or "CWC Gauge Manual Entry",
            verification_note=req.verification_note,
        )
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Snapshot {snapshot_id} not found")
        return updated
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.get("/api/admin/telemetry")
def admin_telemetry(admin: Dict[str, Any] = Depends(require_admin)):
    stations = station_service.list_stations()
    subs = subscriber_service.list_subscribers()
    active_subs = sum(1 for s in subs if s.get("active", True) and not s.get("opted_out"))
    auth_mode = resolve_auth_mode()
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "operator": {"email": admin["email"], "role": admin["role"]},
        "database": {
            "healthy": db.health_check(),
            "schema_version": db.get_schema_version(),
            "path": str(db.db_path),
            "size_kb": round(db.db_path.stat().st_size / 1024.0, 1) if db.db_path.exists() else 0.0,
        },
        "feeds_cache": open_meteo_client.get_cache_status(stations),
        "providers": {
            "default_provider": os.getenv("ALERT_PROVIDER", "mock").lower(),
            "mock": mock_provider.get_status(),
            "twilio": twilio_provider.get_status(),
            "msg91": msg91_provider.get_status(),
            "live_sms_armed": auth_mode["live_sms_armed"],
        },
        "counts": {
            "stations": len(stations),
            "subscribers_total": len(subs),
            "subscribers_eligible": active_subs,
            "advisories": advisory_service.get_stats(),
            "alerts": mock_provider.get_stats(),
            "snapshots": snapshot_service.get_stats(),
            "drafts": len(policy_service.list_drafts(limit=200)),
        },
        "auth_posture": {
            "mode": auth_mode["mode"],
            "is_production": auth_mode["is_production"],
            "smtp_configured": auth_mode["smtp_configured"],
            "static_otp_enabled": auth_mode["static_otp_enabled"],
            "ephemeral_secret_in_use": auth_service._ephemeral_secret_in_use,
            "whitelist_count": len(AuthService.get_whitelist()),
            "superadmin_count": len(AuthService.get_superadmin_whitelist()),
            "revoked_tokens_count": auth_service.revoked_count(),
        },
    }


# Static Frontend & PWA Assets Mounting
web_dir = Path("web")
if web_dir.exists():
    app.mount("/static", StaticFiles(directory="web"), name="static")

    @app.get("/manifest.webmanifest")
    def pwa_manifest():
        return FileResponse(web_dir / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js")
    def pwa_service_worker():
        return FileResponse(web_dir / "sw.js", media_type="application/javascript")

    @app.get("/")
    def index():
        return FileResponse(web_dir / "index.html")

    @app.get("/demo")
    def demo_index():
        return FileResponse(web_dir / "index.html")
