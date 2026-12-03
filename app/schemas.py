"""
Pydantic Schemas for JalSanket API requests and responses.
"""

from typing import Optional
from pydantic import BaseModel, Field


class AuthOTPRequest(BaseModel):
    email: str = Field(..., description="Whitelisted operator email address")


class AuthOTPVerifyRequest(BaseModel):
    email: str = Field(..., description="Whitelisted operator email address")
    otp: str = Field(..., description="6-digit verification code")


class AlertPreviewRequest(BaseModel):
    level: str = Field(..., description="Alert level: watch, warning, or danger")
    language: str = Field(..., description="Language code: en, bn, hi, bho, mai")
    village: str = Field(..., description="Target village name")
    river: str = Field(..., description="River name")
    window: Optional[str] = Field("24-48 hrs", description="Expected crossing window")
    emergency: Optional[str] = Field("112", description="Emergency telephone number")


class AlertSendRequest(BaseModel):
    recipient: str = Field(..., description="Recipient phone number (+91...) or subscriber id")
    station_id: str = Field(..., description="Station ID")
    village: str = Field(..., description="Village name")
    river: str = Field(..., description="River name")
    level: str = Field(..., description="Alert level: watch, warning, danger")
    language: str = Field("hi", description="Language code: en, bn, hi, bho, mai")
    window: Optional[str] = Field("24-48 hrs", description="Expected crossing window")
    provider: Optional[str] = Field(None, description="Provider override: mock, twilio, msg91")


class SubscriberCreateRequest(BaseModel):
    name: str = Field(..., description="Recipient or field officer name")
    phone: str = Field(..., description="Phone number (+9198XXXXXXXX or 10-digit Indian mobile)")
    station_id: str = Field(..., description="Assigned station ID")
    village: str = Field(..., description="Assigned village name")
    language: str = Field("bn", description="Preferred alert language: en, bn, hi, bho, mai")
    role_title: Optional[str] = Field("Test Phone / Field Officer", description="Role or designation")


class AlertBroadcastRequest(BaseModel):
    station_id: str = Field(..., description="Target station ID")
    level: str = Field(..., description="Alert level: watch, warning, danger")
    window: Optional[str] = Field("24-48 hrs", description="Expected crossing window")
    provider: Optional[str] = Field(None, description="Provider override: mock, twilio, msg91")


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    stations_loaded: int
    models_ready: bool
