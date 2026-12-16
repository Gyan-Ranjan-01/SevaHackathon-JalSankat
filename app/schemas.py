"""
Pydantic Schemas for JalSanket API requests and responses (v2).
"""

import re
from typing import Optional
from pydantic import BaseModel, Field, field_validator


def _reject_unsafe_markup_or_formula(val: Optional[str], allow_plus_phone: bool = False) -> Optional[str]:
    """Block HTML/script tags (XSS) and spreadsheet formula trigger prefixes."""
    if val is None:
        return None
    if "<" in val or ">" in val or re.search(r"javascript\s*:", val, re.I):
        raise ValueError("HTML markup or script URIs are not allowed in text fields.")
    if val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
        if allow_plus_phone and re.fullmatch(r"\+[0-9]{8,15}", val.strip()):
            return val
        raise ValueError("Text fields may not start with spreadsheet formula characters (=, +, -, @).")
    return val


class AuthOTPRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254, description="Whitelisted operator email address")


class AuthOTPVerifyRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254, description="Whitelisted operator email address")
    otp: str = Field(..., min_length=4, max_length=6, description="4-to-6-digit verification code")


class AlertPreviewRequest(BaseModel):
    level: str = Field(..., description="Alert level: watch, warning, or danger")
    language: str = Field(..., description="Language code: en, bn, hi, bho, mai")
    village: str = Field(..., min_length=1, max_length=80, description="Target village name")
    river: str = Field(..., min_length=1, max_length=80, description="River name")
    window: Optional[str] = Field("24-48 hrs", max_length=60, description="Expected crossing window")
    emergency: Optional[str] = Field("112", max_length=20, description="Emergency telephone number")

    @field_validator("village", "river", "window", "emergency")
    @classmethod
    def sanitize_preview_fields(cls, v: Optional[str]) -> Optional[str]:
        return _reject_unsafe_markup_or_formula(v, allow_plus_phone=True)


class AlertSendRequest(BaseModel):
    recipient: str = Field(..., min_length=3, max_length=40, description="Recipient phone number (+91...) or subscriber id")
    station_id: str = Field(..., min_length=2, max_length=60, description="Station ID")
    village: str = Field(..., min_length=1, max_length=80, description="Village name")
    river: str = Field(..., min_length=1, max_length=80, description="River name")
    level: str = Field(..., description="Alert level: watch, warning, danger")
    language: str = Field("hi", description="Language code: en, bn, hi, bho, mai")
    window: Optional[str] = Field("24-48 hrs", max_length=60, description="Expected crossing window")
    provider: Optional[str] = Field(None, description="Provider override: mock, twilio, msg91")
    dry_run: bool = Field(False, description="Validate & record dry run without carrier dispatch or cap burn")

    @field_validator("village", "river", "window")
    @classmethod
    def sanitize_send_fields(cls, v: Optional[str]) -> Optional[str]:
        return _reject_unsafe_markup_or_formula(v)


class SubscriberCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80, description="Recipient or field officer name")
    phone: str = Field(..., min_length=8, max_length=24, description="Phone number (+9198XXXXXXXX or 10-digit Indian mobile)")
    station_id: str = Field(..., min_length=2, max_length=60, description="Assigned station ID")
    village: str = Field(..., min_length=1, max_length=80, description="Assigned village name")
    language: str = Field("bn", description="Preferred alert language: en, bn, hi, bho, mai")
    role_title: Optional[str] = Field("Test Phone / Field Officer", max_length=80, description="Role or designation")

    @field_validator("name", "village", "role_title")
    @classmethod
    def sanitize_subscriber_fields(cls, v: Optional[str]) -> Optional[str]:
        return _reject_unsafe_markup_or_formula(v)


class SubscriberImportRequest(BaseModel):
    csv_text: str = Field(..., min_length=5, max_length=200000, description="CSV text with name,phone,station_id,village,language")


class SubscriberOptOutRequest(BaseModel):
    opted_out: bool = Field(..., description="Whether recipient has opted out of SMS broadcasts")


class AlertBroadcastRequest(BaseModel):
    station_id: str = Field(..., min_length=2, max_length=60, description="Target station ID")
    level: str = Field(..., description="Alert level: watch, warning, danger")
    window: Optional[str] = Field("24-48 hrs", max_length=60, description="Expected crossing window")
    provider: Optional[str] = Field(None, description="Provider override: mock, twilio, msg91")
    dry_run: bool = Field(False, description="Dry-run broadcast preview without external send")


class TemplateUpdateRequest(BaseModel):
    level: str = Field(..., description="Alert level: watch, warning, danger")
    language: str = Field(..., description="Language code: en, bn, hi, bho, mai")
    text: str = Field(..., min_length=10, max_length=400, description="Template body containing {village}, {river}, {window}, {emergency}")
    review_status: str = Field("draft", description="draft or native_reviewed")

    @field_validator("text")
    @classmethod
    def sanitize_template_text(cls, v: str) -> str:
        res = _reject_unsafe_markup_or_formula(v)
        return res or v


class ThresholdUpdateRequest(BaseModel):
    watch: float = Field(..., gt=0, description="2-yr Watch threshold (m3/s)")
    warning: float = Field(..., gt=0, description="5-yr Warning threshold (m3/s)")
    danger: float = Field(..., gt=0, description="20-yr Danger threshold (m3/s)")
    rising_fast_24h: float = Field(..., gt=0, description="24-hr rapid surge trigger (m3/s)")
    note: Optional[str] = Field(None, max_length=200, description="Justification for threshold adjustment")

    @field_validator("danger")
    @classmethod
    def check_monotonic(cls, v: float, info) -> float:
        data = info.data
        if "watch" in data and "warning" in data:
            if not (data["watch"] < data["warning"] < v):
                raise ValueError("Thresholds must satisfy watch < warning < danger")
        return v


class WebhookSMSStatusRequest(BaseModel):
    message_id: str = Field(..., min_length=2, max_length=80)
    status: str = Field(..., min_length=2, max_length=40)


class ObservedCSVImportRequest(BaseModel):
    csv_text: str = Field(..., min_length=10, max_length=450000)
    source: Optional[str] = Field("CWC/State CSV Upload", max_length=120)


class OfficialThresholdRequest(BaseModel):
    active_mode: str = Field(..., description="model_relative or official_cwc_gauge")
    cwc_warning_m: Optional[float] = Field(None, gt=0)
    cwc_danger_m: Optional[float] = Field(None, gt=0)
    rating_curve: Optional[dict] = None
    curve_source: Optional[str] = Field(None, max_length=200)


class DischargeConvertRequest(BaseModel):
    discharge_m3s: float = Field(..., ge=0)


class LGDVillageImportRequest(BaseModel):
    csv_text: str = Field(..., min_length=10, max_length=450000)


class CapIngestXmlRequest(BaseModel):
    xml_text: str = Field(..., min_length=20, max_length=300000)
    source: Optional[str] = Field("NDMA SACHET CAP", max_length=120)


class AlertPolicyUpdateRequest(BaseModel):
    dispatch_roles: Optional[list[str]] = None
    approvers_required: Optional[dict] = None
    cooldown_hours: Optional[int] = Field(None, ge=0, le=168)
    dedupe_window_hours: Optional[int] = Field(None, ge=0, le=168)
    auto_expire_hours: Optional[int] = Field(None, ge=1, le=72)
    escalation_minutes: Optional[int] = Field(None, ge=1, le=1440)
    require_all_lang_previews: Optional[bool] = None
    daily_cap: Optional[int] = Field(None, ge=1, le=100000)
    note: Optional[str] = Field(None, max_length=200)


class AlertDraftCreateRequest(BaseModel):
    station_id: str = Field(..., min_length=2, max_length=60)
    village: str = Field(..., min_length=1, max_length=80)
    river: str = Field(..., min_length=1, max_length=80)
    level: str = Field(..., description="watch, warning, or danger")
    window: Optional[str] = Field("24-48 hrs", max_length=60)
    preview_texts: dict[str, str]
    previews_viewed: list[str] = Field(default_factory=list)
    sources_snapshot: Optional[dict] = None


class AlertDraftApproveRequest(BaseModel):
    reason: Optional[str] = Field("Verified forecast sources & local readiness copy", max_length=240)


class AlertDraftDispatchRequest(BaseModel):
    recipient: str = Field(..., min_length=3, max_length=40)
    language: str = Field("hi")
    provider: Optional[str] = None
    dry_run: bool = False
    reason: Optional[str] = Field("Human-approved last-mile dispatch", max_length=240)


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    stations_loaded: int
    models_ready: bool
