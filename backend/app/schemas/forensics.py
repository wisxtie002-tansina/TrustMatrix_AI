"""Pydantic schemas for Phase 6 PDF & DOCX Document Forensics endpoints."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

EvidenceCategory = Literal[
    "metadata",
    "font",
    "layout",
    "revision",
    "signature",
    "hidden_content",
    "ocr_comparison",
]

EvidenceSeverity = Literal["info", "low", "medium", "high"]


class BoundingBoxLocation(BaseModel):
    """Page coordinate bounding box in PDF points (`{x0, y0, x1, y1}`)."""

    x0: float
    y0: float
    x1: float
    y1: float


class ForensicEvidenceResponse(BaseModel):
    """Structured, explainable forensic evidence item."""

    evidence_id: str
    scan_id: str
    run_id: str | None = None
    category: EvidenceCategory
    severity: EvidenceSeverity
    title: str
    description: str
    observed_value: str
    expected_context: str
    page_number: int | None = None
    location: BoundingBoxLocation | None = None
    content_location: str | None = None
    reasoning: str
    limitations: str
    created_at: datetime


class ForensicPageAnalysisResponse(BaseModel):
    """Page-level (PDF) or structural-package (DOCX) forensic breakdown."""

    scan_id: str
    run_id: str
    module: str = "document_forensics"
    document_type: str
    page_number: int | None = None
    unit_label: str
    layout: dict[str, Any] = Field(default_factory=dict)
    fonts: dict[str, Any] = Field(default_factory=dict)
    hidden_content: dict[str, Any] = Field(default_factory=dict)
    ocr_comparison: dict[str, Any] | None = None
    finding_count: int = 0
    findings_preview: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime | None = None


class ForensicHistoricalRunSummary(BaseModel):
    """Concise summary of a stored forensic execution run."""

    run_id: str
    document_type: str | None = None
    analysis_version: str
    forensics_status: str
    overall_interpretation: str | None = None
    anomaly_score: int | None = None
    evidence_count: int = 0
    completed_at: datetime | None = None


class DocumentForensicsResponse(BaseModel):
    """Complete response returned when running or retrieving document forensics."""

    scan_id: str
    run_id: str | None = None
    forensics_status: str
    forensics_error: str | None = None
    file_sha256: str | None = None
    original_file_unchanged: bool = True
    document_type: str | None = None
    page_count: int | None = None
    analysis_version: str
    overall_interpretation: str | None = None
    anomaly_score: int | None = None
    anomaly_score_label: str
    severity_counts: dict[str, int] = Field(default_factory=dict)
    category_counts: dict[str, int] = Field(default_factory=dict)
    contributing_factors: list[str] = Field(default_factory=list)
    reliability_notice: str
    evidence_count: int = 0
    metadata_summary: dict[str, Any] | None = None
    font_summary: dict[str, Any] | None = None
    layout_summary: dict[str, Any] | None = None
    hidden_content_summary: dict[str, Any] | None = None
    revision_summary: dict[str, Any] | None = None
    signature_summary: dict[str, Any] | None = None
    ocr_comparison_summary: dict[str, Any] | None = None
    page_analyses: list[ForensicPageAnalysisResponse] = Field(default_factory=list)
    evidence: list[ForensicEvidenceResponse] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    processing_time_ms: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    previous_runs: list[ForensicHistoricalRunSummary] = Field(default_factory=list)


class ForensicsDependencyStatus(BaseModel):
    """Availability and version of a Python forensic dependency."""

    available: bool
    version: str | None = None


class ForensicsHealthResponse(BaseModel):
    """Health and capability diagnostics for `/api/v1/forensics/health`."""

    status: str
    analysis_version: str
    supported_extensions: list[str]
    dependencies: dict[str, ForensicsDependencyStatus]
    capabilities: dict[str, bool]
