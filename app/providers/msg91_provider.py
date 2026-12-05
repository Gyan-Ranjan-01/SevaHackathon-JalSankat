"""
MSG91 Alert Provider Adapter for Indian Telecom Networks.
Sends SMS via MSG91 Flow API when MSG91_ENABLED=true and DLT credentials are set in .env.
Note: Commercial SMS in India strictly requires TRAI DLT registration (Phase 2).
"""

import logging
import os
import re
from datetime import datetime, timezone
from typing import Dict, Any, Optional
import requests

from app.providers.base import AlertProvider, build_provider_error_result
from app.services.alert_service import compute_sms_segments

logger = logging.getLogger("jalsanket.providers.msg91")

MSG91_FLOW_URL = "https://control.msg91.com/api/v5/flow/"


class MSG91Provider(AlertProvider):
    """MSG91 SMS adapter using the v5 DLT Flow API."""

    @staticmethod
    def get_status() -> Dict[str, Any]:
        enabled = os.getenv("MSG91_ENABLED", "false").lower() in ("true", "1", "yes")
        auth_key = os.getenv("MSG91_AUTH_KEY", "").strip()
        dlt_id = os.getenv("MSG91_DLT_TEMPLATE_ID", "").strip()
        sender_id = os.getenv("MSG91_SENDER_ID", "JLSNKT").strip()
        configured = bool(auth_key and dlt_id)
        return {
            "provider": "msg91",
            "enabled": enabled,
            "configured": configured,
            "ready": enabled and configured,
            "sender_id": sender_id,
            "dlt_note": "Commercial Indian SMS requires TRAI DLT registration.",
        }

    def send_alert(
        self,
        recipient: str,
        message: str,
        language: str,
        station_id: str,
        level: str,
        village: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        enabled = os.getenv("MSG91_ENABLED", "false").lower() in ("true", "1", "yes")
        auth_key = os.getenv("MSG91_AUTH_KEY", "").strip()
        sender_id = os.getenv("MSG91_SENDER_ID", "JLSNKT").strip()
        dlt_template_id = os.getenv("MSG91_DLT_TEMPLATE_ID", "").strip()

        if not enabled:
            return build_provider_error_result(
                provider="MSG91 (Disabled)",
                status="PROVIDER_DISABLED",
                error="MSG91 delivery is disabled. Set MSG91_ENABLED=true and DLT credentials in .env.",
                recipient=recipient,
                message=message,
                language=language,
                station_id=station_id,
                level=level,
                village=village,
                metadata=metadata,
            )

        if not auth_key or not dlt_template_id:
            return build_provider_error_result(
                provider="MSG91",
                status="CONFIGURATION_ERROR",
                error="Missing MSG91_AUTH_KEY or MSG91_DLT_TEMPLATE_ID in .env.",
                recipient=recipient,
                message=message,
                language=language,
                station_id=station_id,
                level=level,
                village=village,
                metadata=metadata,
            )

        digits = re.sub(r"\D", "", recipient)
        if len(digits) == 10:
            digits = f"91{digits}"

        segment_info = compute_sms_segments(message)
        ts = datetime.now(timezone.utc).isoformat()
        payload = {
            "template_id": dlt_template_id,
            "sender": sender_id,
            "short_url": "0",
            "recipients": [
                {
                    "mobiles": digits,
                    "message": message,
                    "village": village,
                    "level": level.upper(),
                }
            ],
        }

        try:
            resp = requests.post(
                MSG91_FLOW_URL,
                headers={"authkey": auth_key, "content-type": "application/json"},
                json=payload,
                timeout=15,
            )
            data = resp.json() if resp.content else {}
            if resp.status_code not in (200, 201, 202) or data.get("type") == "error":
                err_msg = data.get("message") or resp.text or f"HTTP {resp.status_code}"
                logger.error("MSG91 API error: %s", err_msg)
                return build_provider_error_result(
                    provider="MSG91 (Real SMS)",
                    status="DELIVERY_FAILED",
                    error=err_msg,
                    recipient=recipient,
                    message=message,
                    language=language,
                    station_id=station_id,
                    level=level,
                    village=village,
                    metadata=metadata,
                )

            req_id = data.get("request_id") or data.get("message") or "MSG91-QUEUED"
            logger.info("Real MSG91 SMS dispatched [%s] to %s", req_id, digits)
            return {
                "success": True,
                "message_id": str(req_id),
                "provider": "MSG91 (Real SMS)",
                "timestamp": ts,
                "recipient": recipient,
                "village": village,
                "station_id": station_id,
                "level": level,
                "language": language,
                "message": message,
                "char_count": segment_info["char_count"],
                "segments": segment_info["segments"],
                "encoding": segment_info["encoding"],
                "status": "LIVE_SMS_QUEUED",
                "metadata": metadata or {},
            }
        except requests.RequestException as exc:
            logger.error("MSG91 network error for %s: %s", recipient, exc)
            return build_provider_error_result(
                provider="MSG91 (Real SMS)",
                status="NETWORK_ERROR",
                error=f"Failed to reach MSG91 API: {exc}",
                recipient=recipient,
                message=message,
                language=language,
                station_id=station_id,
                level=level,
                village=village,
                metadata=metadata,
            )
