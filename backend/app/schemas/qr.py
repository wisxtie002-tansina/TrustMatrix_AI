"""Pydantic schemas for Phase 13 QR analyses (strict: unknown fields are rejected; no raw payloads)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Band = Literal["Low", "Medium", "High", "Inconclusive"]
Severity = Literal["info", "low", "medium", "high"]
Outcome = Literal["assessed", "inconclusive", "none_found"]
PayloadType = Literal["url", "wifi", "email", "phone", "sms", "geo", "contact", "calendar", "otp_secret",
                      "crypto_payment", "emvco_payment", "upi_payment", "text", "binary"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Point(_Strict):
    x: int = Field(ge=0)
    y: int = Field(ge=0)


class BoundingBox(_Strict):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class Indicator(_Strict):
    indicator_id: str
    code: str
    severity: Severity
    points: int = Field(ge=0, le=100)
    title: str
    evidence: str
    explanation: str
    limitation: str | None = None
    source: str
    occurrences: int = Field(ge=1)


class UrlRecord(_Strict):
    display_url: str
    scheme: str | None
    host_unicode: str | None
    host_ascii: str | None
    registrable_domain: str | None
    is_ip_host: bool
    port: int | None
    masked: bool
    openable_url: str | None = Field(default=None, pattern=r"^https?://")
    open_blocked_reason: str | None
    source: str


class QrCodeResult(_Strict):
    qr_id: str
    format: str
    error_correction_level: str | None
    version: str | None
    decode_status: Literal["decoded", "unreadable"]
    decoder_note: str | None
    content_kind: Literal["text", "binary"] | None
    payload_type: PayloadType | None
    payload_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    payload_length: int | None = Field(default=None, ge=0)
    display_payload: str | None = Field(default=None, max_length=2100)
    masked_fields: list[str]
    details: dict[str, Any]
    urls: list[UrlRecord]
    indicators: list[Indicator]
    score: int | None = Field(default=None, ge=0, le=100)
    band: Band
    duplicate_group_id: str | None
    bounding_box: BoundingBox
    polygon: list[Point] = Field(min_length=4, max_length=4)
    rotation_degrees: int
    detected_in_passes: list[str] = Field(min_length=1)


class DuplicateGroup(_Strict):
    group_id: str
    count: int = Field(ge=2)
    qr_ids: list[str]
    payload_type: PayloadType | None
    note: str


class Overall(_Strict):
    score: int | None = Field(default=None, ge=0, le=100)
    band: Band
    score_label: str
    highest_qr_id: str | None


class PreprocessingPass(_Strict):
    name: str
    symbols_read: int = Field(ge=0)


class Summary(_Strict):
    total_detected: int = Field(ge=0)
    decoded_count: int = Field(ge=0)
    unreadable_count: int = Field(ge=0)
    duplicate_groups: int = Field(ge=0)
    by_band: dict[str, int]
    by_payload_type: dict[str, int]


class EngineInfo(_Strict):
    name: str
    version: str
    pipeline_version: str


class AnalysisInput(_Strict):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    integrity_verified: bool
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    image_format: str
    coordinate_space: Literal["exif_oriented_pixels"]


class QrAnalysis(_Strict):
    analysis_id: str
    scan_id: str
    file_id: str | None = None
    created_at: datetime
    duration_ms: float = Field(ge=0)
    service_version: str
    method_version: str
    url_rules_version: str
    engine: EngineInfo
    input: AnalysisInput
    outcome: Outcome
    message: str
    overall: Overall
    qr_codes: list[QrCodeResult]
    duplicates: list[DuplicateGroup]
    preprocessing_passes: list[PreprocessingPass]
    summary: Summary
    warnings: list[str]
    truncated: bool
    notice: str
    safety_notice: str
    limitations: list[str]


class QrAnalysisResponse(QrAnalysis):
    reused_existing: bool = False


class QrHistoryItem(_Strict):
    analysis_id: str
    scan_id: str
    created_at: datetime
    outcome: Outcome | None = None
    score: int | None = None
    band: Band
    total_detected: int
    decoded_count: int
    payload_types: list[str]


class RecentQrItem(QrHistoryItem):
    original_filename: str | None = None


class QrLatestResponse(_Strict):
    scan_id: str
    analysis: QrAnalysis | None
    history: list[QrHistoryItem]


class RecentQrResponse(_Strict):
    items: list[RecentQrItem]
    count: int


class QrCapabilitiesResponse(_Strict):
    supported_formats: list[str]
    payload_types: list[str]
    engine: EngineInfo
    service_version: str
    url_rules_version: str
    methodology: dict[str, Any]
    network_access: str
    accepted_inputs: str
    max_qr_codes_per_image: int
    notice: str
    safety_notice: str
    limitations: list[str]
