"""Pydantic schemas for Phase 12 barcode analyses (strict: unknown fields are rejected, nothing leaks)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BarcodeFormat = Literal["EAN-13", "UPC-A", "Code 128"]
DecodeStatus = Literal["decoded", "checksum_failed", "unreadable"]
ChecksumStatus = Literal["valid", "invalid", "not_evaluated"]
CatalogStatus = Literal["found", "not_found", "timeout", "error", "disabled", "not_applicable", "skipped"]
Outcome = Literal["all_valid", "mixed", "none_valid", "none_found", "unsupported_only"]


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


class Validation(_Strict):
    structure_valid: bool
    checksum_status: ChecksumStatus
    checksum_method: str | None
    expected_check_digit: int | None = Field(default=None, ge=0, le=9)
    actual_check_digit: int | None = Field(default=None, ge=0, le=9)
    explanation: str


class CatalogProduct(_Strict):
    product_name: str | None = None
    generic_name: str | None = None
    brands: list[str] | None = None
    quantity: str | None = None
    categories: list[str] | None = None
    countries: list[str] | None = None


class CatalogResult(_Strict):
    status: CatalogStatus
    source: str
    gtin_13: str | None = Field(default=None, pattern=r"^[0-9]{13}$")
    product: CatalogProduct | None = None
    unavailable_fields: list[str] = Field(default_factory=list)
    source_url: str | None = Field(default=None, pattern=r"^https://world\.openfoodfacts\.org/product/[0-9]{13}$")
    message: str
    retrieved_at: datetime | None = None
    from_cache: bool = False


class DetectedBarcode(_Strict):
    barcode_id: str
    format: BarcodeFormat
    value: str | None = Field(default=None, max_length=256)
    gtin_13: str | None = Field(default=None, pattern=r"^[0-9]{13}$")
    symbology_identifier: str | None = None
    decode_status: DecodeStatus
    decoder_note: str | None = None
    is_valid: bool
    validation: Validation
    classification: str
    classification_note: str
    bounding_box: BoundingBox
    polygon: list[Point] = Field(min_length=4, max_length=4)
    rotation_degrees: int
    detected_in_passes: list[str] = Field(min_length=1)
    duplicate_group_id: str | None = None
    catalog: CatalogResult


class DuplicateGroup(_Strict):
    group_id: str
    format: BarcodeFormat
    value: str
    count: int = Field(ge=2)
    barcode_ids: list[str]
    note: str


class UnsupportedSymbol(_Strict):
    symbol_id: str
    format: str
    bounding_box: BoundingBox
    polygon: list[Point] = Field(min_length=4, max_length=4)
    note: str


class PreprocessingPass(_Strict):
    name: str
    symbols_read: int = Field(ge=0)


class AnalysisSummary(_Strict):
    total_detected: int = Field(ge=0)
    valid_count: int = Field(ge=0)
    invalid_count: int = Field(ge=0)
    unreadable_count: int = Field(ge=0)
    unique_values: int = Field(ge=0)
    duplicate_groups: int = Field(ge=0)
    unsupported_count: int = Field(ge=0)
    by_format: dict[str, int]
    catalog: dict[str, int]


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


class BarcodeAnalysis(_Strict):
    analysis_id: str
    scan_id: str
    file_id: str | None = None
    created_at: datetime
    duration_ms: float = Field(ge=0)
    service_version: str
    engine: EngineInfo
    input: AnalysisInput
    outcome: Outcome
    message: str
    barcodes: list[DetectedBarcode]
    duplicates: list[DuplicateGroup]
    unsupported_symbols: list[UnsupportedSymbol]
    preprocessing_passes: list[PreprocessingPass]
    summary: AnalysisSummary
    warnings: list[str]
    truncated: bool
    notice: str
    catalog_notice: str
    limitations: list[str]


class BarcodeAnalysisResponse(BarcodeAnalysis):
    reused_existing: bool = False


class BarcodeHistoryItem(_Strict):
    analysis_id: str
    scan_id: str
    created_at: datetime
    outcome: Outcome | None = None
    total_detected: int
    valid_count: int
    invalid_count: int
    formats: list[str]


class RecentBarcodeItem(BarcodeHistoryItem):
    original_filename: str | None = None


class BarcodeLatestResponse(_Strict):
    scan_id: str
    analysis: BarcodeAnalysis | None
    history: list[BarcodeHistoryItem]


class RecentBarcodeResponse(_Strict):
    items: list[RecentBarcodeItem]
    count: int


class CatalogCapabilities(_Strict):
    enabled: bool
    source: str
    applies_to: list[str]
    timeout_seconds: float
    notice: str


class BarcodeCapabilitiesResponse(_Strict):
    supported_formats: list[str]
    engine: EngineInfo
    service_version: str
    catalog: CatalogCapabilities
    accepted_inputs: str
    max_barcodes_per_image: int
    max_catalog_lookups_per_analysis: int
    notice: str
    limitations: list[str]
