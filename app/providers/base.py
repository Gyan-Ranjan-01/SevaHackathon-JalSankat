"""
Abstract Base Class for Alert Delivery Providers.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from datetime import datetime, timezone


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
        metadata: Optional[Dict[str, Any]] = None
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
