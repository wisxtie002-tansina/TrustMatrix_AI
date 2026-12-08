"""Pydantic request and response schemas for Phase 5 OCR and native text extraction."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict


class OCRLanguageOption(str, Enum):
    """Language selection options exposed by the OCR API."""

    auto = "auto"
    mixed = "mixed"
    bn = "bn"
    ben = "ben"
    bangla = "bangla"
    en = "en"
    eng = "eng"
    english = "english"


class OCRStatus(str, Enum):
    """Lifecycle states for OCR execution on a scan."""

    not_started = "not_started"
    processing = "processing"
    completed = "completed"
    partial = "partial"
    failed = "failed"


class OCRRunRequest(BaseModel):
    """Request payload for POST /api/v1/scans/{scan_id}/ocr."""

    model_config = ConfigDict(extra="forbid")

    language: OCRLanguageOption = OCRLanguageOption.auto
    force_ocr: bool = False
    include_handwriting: bool = False


class BoundingBox(BaseModel):
    """Pixel or point bounding rectangle for a recognized word."""

    x: int
    y: int
    width: int
    height: int


class OCRWordBlock(BaseModel):
    """Recognized word token with bounding box, confidence, and layout coordinates."""

    text: str
    bbox: BoundingBox
    confidence: float | None = None
    block_num: int
    par_num: int
    line_num: int


class LowQualityLine(BaseModel):
    """Line flagged for low average Tesseract word confidence."""

    block_num: int
    par_num: int
    line_num: int
    mean_confidence: float
    text: str


class OCRPageResult(BaseModel):
    """Single page or logical document unit extraction result."""

    ocr_id: str
    scan_id: str
    ocr_run_id: str
    page_number: int
    extraction_method: str
    engine: str
    engine_version: str
    language_requested: str
    language_detected: str
    script_label: str = "Unknown"
    extracted_text: str
    word_count: int
    mean_word_confidence: float | None = None
    confidence_band: str | None = None
    confidence_type: str | None = None
    blocks: list[OCRWordBlock] = []
    low_quality_lines: list[LowQualityLine] = []
    page_width: int | None = None
    page_height: int | None = None
    processing_time_ms: int
    warnings: list[str] = []
    created_at: datetime


class ScanOCRSummaryResponse(BaseModel):
    """Aggregated OCR & native extraction response for a scan."""

    scan_id: str
    ocr_status: OCRStatus
    ocr_completed_at: datetime | None = None
    ocr_error: str | None = None
    page_count: int
    total_word_count: int
    overall_mean_confidence: float | None = None
    extraction_methods: list[str]
    language_detected: str
    combined_text: str
    total_processing_time_ms: int
    pages: list[OCRPageResult]


class HandwritingProviderHealth(BaseModel):
    """Configuration and license status of the experimental handwriting adapter."""

    enabled: bool
    available: bool
    experimental: bool
    provider: str
    candidate_model: str
    license: str
    status: str
    message: str


class OCRHealthResponse(BaseModel):
    """Diagnostic status returned by GET /api/v1/ocr/health."""

    ready: bool
    tesseract_available: bool
    tesseract_version: str | None = None
    bengali_model_available: bool
    english_model_available: bool
    osd_model_available: bool
    supported_languages: list[str]
    tessdata_variant: str
    handwriting: HandwritingProviderHealth
