"""Pydantic schemas for Phase 8 Image Forensics endpoints."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ImageEvidenceCategory = Literal[
    "metadata",
    "ela",
    "noise_residual",
    "copy_move",
    "resampling",
    "pretrained_model",
]

ImageEvidenceSeverity = Literal["info", "low", "medium", "high"]


class ImageRegionBox(BaseModel):
    """Pixel and normalized `[0..1]` region bounding box inside the analyzed image."""

    x0: float
    y0: float
    x1: float
    y1: float
    nx0: float | None = None
    ny0: float | None = None
    nx1: float | None = None
    ny1: float | None = None


class ImageForensicEvidenceResponse(BaseModel):
    """Structured, explainable image forensic evidence item."""

    evidence_id: str
    scan_id: str
    run_id: str | None = None
    module: str = "image_forensics"
    category: ImageEvidenceCategory
    severity: ImageEvidenceSeverity
    title: str
    description: str
    observed_value: str
    expected_context: str
    region: ImageRegionBox | None = None
    content_location: str | None = None
    reasoning: str
    limitations: str
    created_at: datetime


class ImageForensicArtifactResponse(BaseModel):
    """Safe reference to a generated visual forensic artifact (PNG map/overlay)."""

    artifact_name: str
    available: bool
    content_type: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None
    url: str | None = None
    reason: str | None = None


class ImageForensicHistoricalRunSummary(BaseModel):
    """Concise summary of a stored Phase 8 image forensic run."""

    run_id: str
    image_format: str | None = None
    analysis_version: str
    image_forensics_status: str
    overall_interpretation: str | None = None
    anomaly_score: int | None = None
    evidence_count: int = 0
    completed_at: datetime | None = None


class ImageForensicsResponse(BaseModel):
    """Complete response envelope for executing or retrieving image forensics."""

    scan_id: str
    run_id: str | None = None
    image_forensics_status: str
    image_forensics_error: str | None = None
    file_sha256: str | None = None
    original_file_unchanged: bool = True
    image_format: str | None = None
    dimensions: dict[str, int] | None = None
    analysis_version: str
    overall_interpretation: str | None = None
    anomaly_score: int | None = None
    anomaly_score_label: str
    severity_counts: dict[str, int] = Field(default_factory=dict)
    category_counts: dict[str, int] = Field(default_factory=dict)
    contributing_factors: list[str] = Field(default_factory=list)
    reliability_notice: str
    method_statuses: dict[str, str] = Field(default_factory=dict)
    metadata_summary: dict[str, Any] | None = None
    ela_summary: dict[str, Any] | None = None
    noise_summary: dict[str, Any] | None = None
    copy_move_summary: dict[str, Any] | None = None
    resampling_summary: dict[str, Any] | None = None
    pretrained_model_summary: dict[str, Any] | None = None
    artifacts: dict[str, ImageForensicArtifactResponse] = Field(default_factory=dict)
    evidence_count: int = 0
    evidence: list[ImageForensicEvidenceResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    processing_time_ms: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    previous_runs: list[ImageForensicHistoricalRunSummary] = Field(default_factory=list)


class ImageForensicsDependencyStatus(BaseModel):
    """Availability and version of an image forensic runtime dependency."""

    available: bool
    version: str | None = None


class ImageForensicsHealthResponse(BaseModel):
    """Capabilities and diagnostics returned by `GET /api/v1/image-forensics/health`."""

    status: str
    module: str
    analysis_version: str
    supported_extensions: list[str]
    dependencies: dict[str, ImageForensicsDependencyStatus]
    capabilities: dict[str, bool]
    pretrained_model: dict[str, Any]
