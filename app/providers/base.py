"""
Abstract Base Class and shared result builder for Alert Delivery Providers.
"""

import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, Optional


def build_provider_error_result(
    *,
    provider: str,
    status: str,
    error: str,
    recipient: str,
    message: str,
    language: str,
    station_id: str,
    level: str,
    village: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Builds a standardized failure delivery payload matching AlertProvider contract."""
    from app.services.alert_service import compute_sms_segments

    segment_info = compute_sms_segments(message)
    return {
        "success": False,
        "message_id": f"ERR-{uuid.uuid4().hex[:8].upper()}",
        "provider": provider,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "recipient": recipient,
        "village": village,
        "station_id": station_id,
        "level": level,
        "language": language,
        "message": message,
        "char_count": segment_info["char_count"],
        "segments": segment_info["segments"],
        "encoding": segment_info["encoding"],
        "status": status,
        "error": error,
        "metadata": metadata or {},
    }


class AlertProvider(ABC):
    """Base interface for all alert providers (SMS/voice)."""

    @abstractmethod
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
        """
        Deliver an alert message to a recipient.

        Returns a dict containing:
            success (bool),
            message_id (str),
            timestamp (str),
            provider (str),
            segments (int),
            status (str),
            error (Optional[str])
        """
        pass
