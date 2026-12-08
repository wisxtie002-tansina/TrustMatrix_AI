"""Pydantic request and response schemas for TrustMatrix AI scan records and uploads."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InputType(str, Enum):
    """Supported input types for TrustMatrix AI scans."""

    document = "document"
    image = "image"
    text = "text"
    qr = "qr"
    barcode = "barcode"


class ScanStatus(str, Enum):
    """Lifecycle statuses for a scan record."""

    queued = "queued"
    processing = "processing"
    completed = "completed"
    failed = "failed"


class ConfidenceLevel(str, Enum):
    """Evidence confidence levels."""

    low = "low"
    medium = "medium"
    high = "high"
    inconclusive = "inconclusive"


class UploadSource(str, Enum):
    """Origin of a file upload."""

    upload = "upload"
    camera = "camera"


class ScanCreate(BaseModel):
    """Payload to create a new scan record."""

    model_config = ConfigDict(extra="forbid")

    input_type: InputType
    original_filename: str | None = Field(default=None, min_length=1, max_length=255)
    status: ScanStatus = ScanStatus.queued
    risk_score: float | None = Field(default=None, ge=0, le=100)
    confidence_level: ConfidenceLevel | None = None


class ScanUpdate(BaseModel):
    """Payload to update allowlisted fields on an existing scan record."""

    model_config = ConfigDict(extra="forbid")

    original_filename: str | None = Field(default=None, min_length=1, max_length=255)
    status: ScanStatus | None = None
    risk_score: float | None = Field(default=None, ge=0, le=100)
    confidence_level: ConfidenceLevel | None = None

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "ScanUpdate":
        """Reject empty PATCH requests."""
        if not self.model_fields_set:
            raise ValueError("At least one valid field must be provided for update.")
        return self


class ScanResponse(BaseModel):
    """Public representation of a scan record (without internal MongoDB _id)."""

    scan_id: str
    input_type: InputType
    original_filename: str | None = None
    status: ScanStatus
    risk_score: float | None = None
    confidence_level: ConfidenceLevel | None = None
    size_bytes: int | None = None
    sha256: str | None = None
    ocr_status: str = "not_started"
    ocr_completed_at: datetime | None = None
    ocr_error: str | None = None
    forensics_status: str = "not_started"
    forensics_latest_run_id: str | None = None
    forensics_completed_at: datetime | None = None
    forensics_error: str | None = None
    text_detection_status: str = "not_started"
    text_detection_latest_run_id: str | None = None
    text_detection_completed_at: datetime | None = None
    text_detection_error: str | None = None
    image_forensics_status: str = "not_started"
    image_forensics_latest_run_id: str | None = None
    image_forensics_completed_at: datetime | None = None
    image_forensics_error: str | None = None
    created_at: datetime
    updated_at: datetime


class ScanListResponse(BaseModel):
    """Paginated list of scan records."""

    scans: list[ScanResponse]
    total: int
    skip: int
    limit: int


class ScanDeleteResponse(BaseModel):
    """Confirmation payload returned when a scan is deleted."""

    message: str
    scan_id: str


class PreprocessingInfo(BaseModel):
    """Safe summary of non-destructive image preprocessing."""

    status: str
    method: str
    exif_orientation_corrected: bool
    perspective_corrected: bool
    enhancements_applied: list[str]
    has_processed_preview: bool
    note: str


class ScanFileMetadataResponse(BaseModel):
    """Safe public metadata for a stored scan file (no server filesystem paths)."""

    file_id: str
    scan_id: str
    original_filename: str
    extension: str
    detected_content_type: str
    size_bytes: int
    sha256: str
    source: str
    preprocessing_status: str
    preprocessing_details: PreprocessingInfo | None = None
    character_count: int | None = None
    word_count: int | None = None
    has_original_preview: bool = False
    has_processed_preview: bool = False
    created_at: datetime


class ScanUploadResponse(BaseModel):
    """Structured response returned after a validated file upload."""

    scan_id: str
    file_id: str
    input_type: InputType
    original_filename: str
    extension: str
    detected_content_type: str
    size_bytes: int
    sha256: str
    source: UploadSource
    status: ScanStatus
    preprocessing_status: str
    preprocessing_details: PreprocessingInfo | None = None
    has_original_preview: bool = False
    has_processed_preview: bool = False
    ocr_status: str = "not_started"
    forensics_status: str = "not_started"
    text_detection_status: str = "not_started"
    image_forensics_status: str = "not_started"
    created_at: datetime
    message: str


class TextScanCreate(BaseModel):
    """Payload for submitting pasted Bangla, English, or mixed-language text."""

    model_config = ConfigDict(extra="forbid")

    text: str


class TextScanResponse(BaseModel):
    """Structured response returned after storing a pasted text submission."""

    scan_id: str
    file_id: str
    input_type: InputType
    original_filename: str
    status: ScanStatus
    size_bytes: int
    character_count: int
    word_count: int
    sha256: str
    created_at: datetime
    message: str
