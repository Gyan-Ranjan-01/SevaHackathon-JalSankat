"""
Pydantic Schemas for JalSanket API requests and responses.
"""

from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field


class AlertPreviewRequest(BaseModel):
    level: str = Field(..., description="Alert level: watch, warning, or danger")
    language: str = Field(..., description="Language code: en, bn, hi, bho, mai")
    village: str = Field(..., description="Target village name")
    river: str = Field(..., description="River name")
    window: Optional[str] = Field("24-48 hrs", description="Expected crossing window")
    emergency: Optional[str] = Field("112", description="Emergency telephone number")


class AlertSendRequest(BaseModel):
    recipient: str = Field(..., description="Recipient phone number or subscriber id")
    station_id: str = Field(..., description="Station ID")
    village: str = Field(..., description="Village name")
    river: str = Field(..., description="River name")
    level: str = Field(..., description="Alert level: watch, warning, danger")
    language: str = Field("hi", description="Language code: en, bn, hi, bho, mai")
    window: Optional[str] = Field("24-48 hrs", description="Expected crossing window")
    provider: Optional[str] = Field("mock", description="Provider override: mock, twilio, msg91")


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    stations_loaded: int
    models_ready: bool
