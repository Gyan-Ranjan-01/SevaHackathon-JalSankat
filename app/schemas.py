"""
Pydantic Schemas for JalSanket API requests and responses.
"""

import math
import re
from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMERGENCY_REGEX = re.compile(r"^[0-9+\-\s]{2,20}$")
VALID_ALERT_LEVELS = ("watch", "warning", "danger")
VALID_OVERRIDE_LEVELS = ("NORMAL", "WATCH", "WARNING", "DANGER")
VALID_BROADCAST_MIN_LEVELS = ("WATCH", "WARNING", "DANGER")
VALID_LANGUAGES = ("en", "bn", "hi", "bho", "mai")
VALID_PROVIDERS = ("mock", "twilio", "msg91")


def _clean_non_empty(value: str, field_name: str, max_len: int = 120) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if len(cleaned) > max_len:
        raise ValueError(f"{field_name} must be at most {max_len} characters.")
    return cleaned


def _normalize_choice(value: str, allowed: tuple, field_name: str, upper: bool = False) -> str:
    cleaned = value.strip()
    norm = cleaned.upper() if upper else cleaned.lower()
    if norm not in allowed:
        raise ValueError(f"Invalid {field_name} '{value}'. Valid: {', '.join(allowed)}")
    return norm


class AuthOTPRequest(BaseModel):
    email: str = Field(..., description="Whitelisted operator email address")

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = _clean_non_empty(v, "email", max_len=254).lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned


class AuthOTPVerifyRequest(BaseModel):
    email: str = Field(..., description="Whitelisted operator email address")
    otp: str = Field(..., description="6-digit verification code")

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = _clean_non_empty(v, "email", max_len=254).lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Invalid email address format.")
        return cleaned

    @field_validator("otp")
    @classmethod
    def validate_otp(cls, v: str) -> str:
        cleaned = v.strip()
        if not re.fullmatch(r"\d{6}", cleaned):
            raise ValueError("Verification code must be a 6-digit number.")
        return cleaned


class AlertPreviewRequest(BaseModel):
    level: str = Field(..., description="Alert level: watch, warning, or danger")
    language: str = Field(..., description="Language code: en, bn, hi, bho, mai")
    village: str = Field(..., description="Target village name")
    river: str = Field(..., description="River name")
    window: Optional[str] = Field("24-48 hrs", description="Expected crossing window")
    emergency: Optional[str] = Field("112", description="Emergency telephone number")

    @field_validator("level")
    @classmethod
    def validate_level(cls, v: str) -> str:
        return _normalize_choice(v, VALID_ALERT_LEVELS, "level")

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        return _normalize_choice(v, VALID_LANGUAGES, "language")

    @field_validator("village", "river")
    @classmethod
    def validate_place(cls, v: str, info) -> str:
        return _clean_non_empty(v, info.field_name, max_len=100)

    @field_validator("window")
    @classmethod
    def validate_window(cls, v: Optional[str]) -> str:
        if v is None or not v.strip():
            return "24-48 hrs"
        return _clean_non_empty(v, "window", max_len=80)

    @field_validator("emergency")
    @classmethod
    def validate_emergency(cls, v: Optional[str]) -> str:
        if v is None or not v.strip():
            return "112"
        cleaned = v.strip()
        if not EMERGENCY_REGEX.match(cleaned):
            raise ValueError("Emergency number must contain 2-20 valid phone characters.")
        return cleaned


class AlertSendRequest(BaseModel):
    recipient: str = Field(..., description="Recipient phone number (+91...) or subscriber id")
    station_id: str = Field(..., description="Station ID")
    village: str = Field(..., description="Village name")
    river: str = Field(..., description="River name")
    level: str = Field(..., description="Alert level: watch, warning, danger")
    language: str = Field("hi", description="Language code: en, bn, hi, bho, mai")
    window: Optional[str] = Field("24-48 hrs", description="Expected crossing window")
    emergency: Optional[str] = Field("112", description="Emergency telephone number")
    provider: Optional[str] = Field(None, description="Provider override: mock, twilio, msg91")

    @field_validator("recipient", "station_id", "village", "river")
    @classmethod
    def validate_required_strings(cls, v: str, info) -> str:
        return _clean_non_empty(v, info.field_name, max_len=100)

    @field_validator("level")
    @classmethod
    def validate_level(cls, v: str) -> str:
        return _normalize_choice(v, VALID_ALERT_LEVELS, "level")

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        return _normalize_choice(v, VALID_LANGUAGES, "language")

    @field_validator("window")
    @classmethod
    def validate_window(cls, v: Optional[str]) -> str:
        if v is None or not v.strip():
            return "24-48 hrs"
        return _clean_non_empty(v, "window", max_len=80)

    @field_validator("emergency")
    @classmethod
    def validate_emergency(cls, v: Optional[str]) -> str:
        if v is None or not v.strip():
            return "112"
        cleaned = v.strip()
        if not EMERGENCY_REGEX.match(cleaned):
            raise ValueError("Emergency number must contain 2-20 valid phone characters.")
        return cleaned

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _normalize_choice(v, VALID_PROVIDERS, "provider")


class SubscriberCreateRequest(BaseModel):
    name: str = Field(..., description="Recipient or field officer name")
    phone: str = Field(..., description="Phone number (+9198XXXXXXXX or 10-digit Indian mobile)")
    station_id: str = Field(..., description="Assigned station ID")
    village: str = Field(..., description="Assigned village name")
    language: str = Field("bn", description="Preferred alert language: en, bn, hi, bho, mai")
    role_title: Optional[str] = Field("Test Phone / Field Officer", description="Role or designation")

    @field_validator("name", "phone", "station_id", "village")
    @classmethod
    def validate_required_strings(cls, v: str, info) -> str:
        return _clean_non_empty(v, info.field_name, max_len=100)

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: str) -> str:
        return _normalize_choice(v, VALID_LANGUAGES, "language")

    @field_validator("role_title")
    @classmethod
    def validate_role_title(cls, v: Optional[str]) -> str:
        if v is None or not v.strip():
            return "Test Phone / Field Officer"
        return _clean_non_empty(v, "role_title", max_len=100)


class SubscriberUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, description="Updated recipient or field officer name")
    phone: Optional[str] = Field(None, description="Updated phone number")
    station_id: Optional[str] = Field(None, description="Updated station ID")
    village: Optional[str] = Field(None, description="Updated village name")
    language: Optional[str] = Field(None, description="Updated language: en, bn, hi, bho, mai")
    role_title: Optional[str] = Field(None, description="Updated role or designation")
    active: Optional[bool] = Field(None, description="Whether subscriber receives broadcasts")

    @field_validator("name", "phone", "station_id", "village", "role_title")
    @classmethod
    def validate_optional_strings(cls, v: Optional[str], info) -> Optional[str]:
        if v is None:
            return None
        return _clean_non_empty(v, info.field_name, max_len=100)

    @field_validator("language")
    @classmethod
    def validate_language(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return _normalize_choice(v, VALID_LANGUAGES, "language")


class AlertBroadcastRequest(BaseModel):
    station_id: str = Field(..., description="Target station ID")
    level: str = Field(..., description="Alert level: watch, warning, danger")
    window: Optional[str] = Field("24-48 hrs", description="Expected crossing window")
    provider: Optional[str] = Field(None, description="Provider override: mock, twilio, msg91")
    village: Optional[str] = Field(None, description="Optional village filter")
    language_filter: Optional[str] = Field(None, description="Optional language filter")
    subscriber_ids: Optional[List[str]] = Field(None, description="Optional explicit subscriber IDs")
    dry_run: bool = Field(False, description="Preview targeted recipients without sending")

    @field_validator("station_id")
    @classmethod
    def validate_station_id(cls, v: str) -> str:
        return _clean_non_empty(v, "station_id", max_len=64)

    @field_validator("level")
    @classmethod
    def validate_level(cls, v: str) -> str:
        return _normalize_choice(v, VALID_ALERT_LEVELS, "level")

    @field_validator("window")
    @classmethod
    def validate_window(cls, v: Optional[str]) -> str:
        if v is None or not v.strip():
            return "24-48 hrs"
        return _clean_non_empty(v, "window", max_len=80)

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _normalize_choice(v, VALID_PROVIDERS, "provider")

    @field_validator("language_filter")
    @classmethod
    def validate_lang_filter(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _normalize_choice(v, VALID_LANGUAGES, "language_filter")


class MultiBroadcastRequest(BaseModel):
    station_ids: Optional[List[str]] = Field(
        None, description="Station IDs to evaluate (omit or ['all'] for all stations)"
    )
    min_level: str = Field(
        "WATCH", description="Minimum effective flood level to trigger broadcast: WATCH, WARNING, DANGER"
    )
    level_override: Optional[str] = Field(
        None, description="Optional alert template level override: watch, warning, danger"
    )
    window: Optional[str] = Field(None, description="Optional crossing window override")
    provider: Optional[str] = Field(None, description="Provider override: mock, twilio, msg91")
    dry_run: bool = Field(False, description="Preview qualifying stations and subscribers without sending")

    @field_validator("min_level")
    @classmethod
    def validate_min_level(cls, v: str) -> str:
        return _normalize_choice(v, VALID_BROADCAST_MIN_LEVELS, "min_level", upper=True)

    @field_validator("level_override")
    @classmethod
    def validate_level_override(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _normalize_choice(v, VALID_ALERT_LEVELS, "level_override")

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _normalize_choice(v, VALID_PROVIDERS, "provider")


class FeedRefreshRequest(BaseModel):
    station_id: Optional[str] = Field(
        None, description="Station ID to refresh, or omit / 'all' for all stations"
    )

    @field_validator("station_id")
    @classmethod
    def validate_station_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return v.strip()


class AdvisoryUpsertRequest(BaseModel):
    station_id: str = Field(..., description="Station ID or 'all' for basin-wide notice")
    override_level: Optional[str] = Field(
        None, description="Optional manual flood level override: NORMAL, WATCH, WARNING, DANGER"
    )
    headline: str = Field(..., description="Short advisory headline")
    message: str = Field(..., description="Detailed operator advisory message")
    source_reference: Optional[str] = Field(
        None, description="Field source e.g. CWC Physical Gauge / DVC Dam Gate Notice"
    )
    expires_in_hours: int = Field(24, ge=1, le=168, description="Expiry duration in hours (1-168)")

    @field_validator("station_id")
    @classmethod
    def validate_station_id(cls, v: str) -> str:
        return _clean_non_empty(v, "station_id", max_len=64)

    @field_validator("override_level")
    @classmethod
    def validate_override_level(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _normalize_choice(v, VALID_OVERRIDE_LEVELS, "override_level", upper=True)

    @field_validator("headline")
    @classmethod
    def validate_headline(cls, v: str) -> str:
        return _clean_non_empty(v, "headline", max_len=160)

    @field_validator("message")
    @classmethod
    def validate_message(cls, v: str) -> str:
        return _clean_non_empty(v, "message", max_len=1000)

    @field_validator("source_reference")
    @classmethod
    def validate_source_reference(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _clean_non_empty(v, "source_reference", max_len=160)


class SnapshotVerifyRequest(BaseModel):
    observed_cwc_gauge_m3s: float = Field(..., ge=0.0, le=500000.0, description="Observed physical CWC gauge discharge (m3/s)")
    verification_note: Optional[str] = Field(None, max_length=300, description="Optional verification notes")

    @field_validator("observed_cwc_gauge_m3s")
    @classmethod
    def validate_finite_gauge(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("observed_cwc_gauge_m3s must be a finite number.")
        return round(float(v), 2)

    @field_validator("verification_note")
    @classmethod
    def validate_note(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _clean_non_empty(v, "verification_note", max_len=300)


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    stations_loaded: int
    models_ready: bool
