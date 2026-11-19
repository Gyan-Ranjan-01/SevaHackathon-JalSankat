"""
Twilio Alert Provider Adapter (Stub).
Enabled only when TWILIO_ENABLED=true and credentials are provided.
"""

import os
import logging
from typing import Dict, Any, Optional
from app.providers.base import AlertProvider

logger = logging.getLogger("jalsanket.providers.twilio")


class TwilioProvider(AlertProvider):
    """Twilio SMS delivery adapter stub."""
    
    def __init__(self):
        self.account_sid = os.getenv("TWILIO_ACCOUNT_SID", "")
        self.auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
        self.from_number = os.getenv("TWILIO_FROM_NUMBER", "")
        self.enabled = os.getenv("TWILIO_ENABLED", "false").lower() in ("true", "1", "yes")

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
        if not self.enabled:
            return {
                "success": False,
                "provider": "Twilio (Disabled)",
                "status": "STUB_DISABLED",
                "error": "Twilio delivery is disabled by default. Set TWILIO_ENABLED=true and configure TWILIO_ACCOUNT_SID."
            }
            
        if not self.account_sid or not self.auth_token:
            return {
                "success": False,
                "provider": "Twilio",
                "status": "CONFIGURATION_ERROR",
                "error": "Missing TWILIO_ACCOUNT_SID or TWILIO_AUTH_TOKEN in environment."
            }
            
        # In production with twilio installed:
        # from twilio.rest import Client
        # client = Client(self.account_sid, self.auth_token)
        # response = client.messages.create(body=message, from_=self.from_number, to=recipient)
        # return {"success": True, "message_id": response.sid, "status": response.status}
        
        logger.info(f"Twilio stub called for {recipient}")
        return {
            "success": False,
            "provider": "Twilio",
            "status": "NOT_IMPLEMENTED_STUB",
            "error": "Twilio client SDK stubbed for prototype. Use MockProvider for live demo."
        }
