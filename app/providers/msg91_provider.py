"""
MSG91 Alert Provider Adapter (Stub).
Enabled only when MSG91_ENABLED=true and DLT-registered templates are provided.
Note: Commercial SMS in India strictly requires TRAI DLT registration (Phase 2).
"""

import os
import logging
from typing import Dict, Any, Optional
from app.providers.base import AlertProvider

logger = logging.getLogger("jalsanket.providers.msg91")


class MSG91Provider(AlertProvider):
    """MSG91 SMS adapter stub for Indian telecom networks."""
    
    def __init__(self):
        self.auth_key = os.getenv("MSG91_AUTH_KEY", "")
        self.sender_id = os.getenv("MSG91_SENDER_ID", "JLSNKT")
        self.dlt_template_id = os.getenv("MSG91_DLT_TEMPLATE_ID", "")
        self.enabled = os.getenv("MSG91_ENABLED", "false").lower() in ("true", "1", "yes")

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
                "provider": "MSG91 (Disabled)",
                "status": "STUB_DISABLED",
                "error": "MSG91 delivery is disabled by default. Requires TRAI DLT Registration in India (Phase 2)."
            }
            
        if not self.auth_key or not self.dlt_template_id:
            return {
                "success": False,
                "provider": "MSG91",
                "status": "CONFIGURATION_ERROR",
                "error": "Missing MSG91_AUTH_KEY or MSG91_DLT_TEMPLATE_ID."
            }
            
        logger.info(f"MSG91 stub called for {recipient}")
        return {
            "success": False,
            "provider": "MSG91",
            "status": "NOT_IMPLEMENTED_STUB",
            "error": "MSG91 production adapter stubbed. Indian telecom regulations mandate TRAI DLT registration."
        }
