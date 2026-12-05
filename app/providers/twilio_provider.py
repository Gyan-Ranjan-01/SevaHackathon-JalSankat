"""
Twilio Alert Provider Adapter.
Sends real SMS via Twilio REST API when TWILIO_ENABLED=true and credentials are set in .env.
"""

import logging
import os
from datetime import datetime, timezone
from typing import Dict, Any, Optional
import requests

from app.providers.base import AlertProvider, build_provider_error_result
from app.services.alert_service import compute_sms_segments

logger = logging.getLogger("jalsanket.providers.twilio")


class TwilioProvider(AlertProvider):
    """Real Twilio SMS delivery adapter using Twilio REST API."""

    @staticmethod
    def get_status() -> Dict[str, Any]:
        enabled = os.getenv("TWILIO_ENABLED", "false").lower() in ("true", "1", "yes")
        sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
        token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
        from_num = os.getenv("TWILIO_FROM_NUMBER", "").strip()
        configured = bool(sid and token and from_num)
        return {
            "provider": "twilio",
            "enabled": enabled,
            "configured": configured,
            "ready": enabled and configured,
            "from_number": from_num if from_num else None,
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
        enabled = os.getenv("TWILIO_ENABLED", "false").lower() in ("true", "1", "yes")
        account_sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
        auth_token = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
        from_number = os.getenv("TWILIO_FROM_NUMBER", "").strip()

        if not enabled:
            return build_provider_error_result(
                provider="Twilio (Disabled)",
                status="PROVIDER_DISABLED",
                error="Twilio delivery is disabled. Set TWILIO_ENABLED=true in .env to send live SMS.",
                recipient=recipient,
                message=message,
                language=language,
                station_id=station_id,
                level=level,
                village=village,
                metadata=metadata,
            )

        if not account_sid or not auth_token or not from_number:
            return build_provider_error_result(
                provider="Twilio",
                status="CONFIGURATION_ERROR",
                error="Missing TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, or TWILIO_FROM_NUMBER in .env.",
                recipient=recipient,
                message=message,
                language=language,
                station_id=station_id,
                level=level,
                village=village,
                metadata=metadata,
            )

        url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
        segment_info = compute_sms_segments(message)
        ts = datetime.now(timezone.utc).isoformat()

        try:
            resp = requests.post(
                url,
                auth=(account_sid, auth_token),
                data={
                    "To": recipient.strip(),
                    "From": from_number,
                    "Body": message,
                },
                timeout=15,
            )
            data = resp.json() if resp.content else {}
            if resp.status_code not in (200, 201):
                err_detail = data.get("message") or resp.text or f"HTTP {resp.status_code}"
                logger.error("Twilio SMS failed (%s): %s", resp.status_code, err_detail)
                return build_provider_error_result(
                    provider="Twilio (Real SMS)",
                    status="DELIVERY_FAILED",
                    error=err_detail,
                    recipient=recipient,
                    message=message,
                    language=language,
                    station_id=station_id,
                    level=level,
                    village=village,
                    metadata=metadata,
                )

            sid = data.get("sid", "TWILIO-SENT")
            twilio_status = str(data.get("status", "queued")).upper()
            logger.info("Real Twilio SMS dispatched [%s] to %s (%s)", sid, recipient, twilio_status)
            return {
                "success": True,
                "message_id": sid,
                "provider": "Twilio (Real SMS)",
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
                "status": f"LIVE_SMS_{twilio_status}",
                "metadata": metadata or {},
            }
        except requests.RequestException as exc:
            logger.error("Twilio network error for %s: %s", recipient, exc)
            return build_provider_error_result(
                provider="Twilio (Real SMS)",
                status="NETWORK_ERROR",
                error=f"Failed to reach Twilio API: {exc}",
                recipient=recipient,
                message=message,
                language=language,
                station_id=station_id,
                level=level,
                village=village,
                metadata=metadata,
            )
