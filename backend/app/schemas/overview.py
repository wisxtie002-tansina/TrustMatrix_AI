"""Pydantic schemas for the Phase 14 unified overview (strict allow-lists: unknown fields are rejected).

No schema here has a field for storage paths, raw decoded barcode/QR content, fingerprints or
database identifiers, so such data cannot be returned even if a source document contains it.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ModuleStatus = Literal["completed", "processing", "pending", "failed", "not_applicable", "insufficient_evidence"]
Severity = Literal["info", "low", "medium", "high"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Metric(_Strict):
    label: str
    value: str | int | float | bool | None


class FindingRef(_Strict):
    finding_id: str | None = None
    title: str
    severity: Severity | None = None
    category: str | None = None
    statement_type: str | None = None
    page_number: int | None = None
    evidence_id: str | None = None
    source_run_id: str | None = None
    description: str | None = None


class ModuleOverview(_Strict):
    module: str
    label: str
    phase: str
    applicable: bool
    status: ModuleStatus
    status_note: str | None = None
    latest_attempt_status: str | None = None
    source_collection: Literal["detection_results", "barcode_analyses", "qr_analyses", "reports"] | None = None
    source_id: str | None = None
    completed_at: datetime | None = None
    from_previous_run: bool
    stale: bool
    headline: str | None = None
    metrics: list[Metric]
    findings: list[FindingRef]
    finding_total: int = Field(ge=0)
    severity_counts: dict[str, int]
    notes: list[str]
    run_count: int = Field(ge=0)


class RiskDriverRef(_Strict):
    rank: int | None = None
    module_label: str | None = None
    category: str | None = None
    detected: str | None = None
    why_it_matters: str | None = None
    severity: str | None = None
    reliability: str | None = None
    contribution: str | None = None
    points: float | None = None
    finding_ids: list[str]
    evidence_ids: list[str]
    pages: list[int]
    source_run_id: str | None = None


class RecommendationRef(_Strict):
    priority: str | None = None
    action: str | None = None
    rationale: str | None = None
    modules: list[str]


class RiskOverview(_Strict):
    assessment_id: str | None = None
    generated_at: datetime | None = None
    methodology_version: str | None = None
    assessment_status: str | None = None
    risk_score: int | None = Field(default=None, ge=0, le=100)
    risk_level: str | None = None
    score_label: str | None = None
    summary: str | None = None
    confidence_score: int | None = Field(default=None, ge=0, le=100)
    confidence_level: str | None = None
    confidence_label: str | None = None
    source_report_id: str | None = None
    stale: bool
    stale_note: str | None = None
    drivers: list[RiskDriverRef]
    recommendations: list[RecommendationRef]
    limitations: list[str]
    notice: str | None = None


class KnowledgeRef(_Strict):
    citation_id: str
    source_title: str | None = None
    section: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    relevance_score: float
    retrieved_for: list[str]


class MissingItem(_Strict):
    module: str | None = None
    label: str | None = None
    status: str | None = None
    reason: str


class HistoryItem(_Strict):
    id: str
    created_at: datetime | None = None
    summary: str | None = None


class ModuleHistory(_Strict):
    module: str
    label: str
    count: int = Field(ge=0)
    items: list[HistoryItem]


class ScanInfo(_Strict):
    scan_id: str
    input_type: str | None = None
    status: str | None = None
    original_filename: str | None = None
    ocr_status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class FileInfo(_Strict):
    file_id: str | None = None
    original_filename: str | None = None
    extension: str | None = None
    detected_content_type: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None
    source: str | None = None
    preprocessing_status: str | None = None
    character_count: int | None = None
    word_count: int | None = None
    created_at: datetime | None = None


class Completeness(_Strict):
    applicable: int = Field(ge=0)
    completed: int = Field(ge=0)
    processing: int = Field(ge=0)
    pending: int = Field(ge=0)
    failed: int = Field(ge=0)
    not_applicable: int = Field(ge=0)
    insufficient_evidence: int = Field(ge=0)
    label: str


class ScanOverviewResponse(_Strict):
    overview_version: str
    generated_at: datetime
    scan: ScanInfo
    file: FileInfo | None = None
    completeness: Completeness
    modules: list[ModuleOverview]
    risk: RiskOverview | None = None
    knowledge_status: str | None = None
    knowledge_references: list[KnowledgeRef]
    missing_evidence: list[MissingItem]
    limitations: list[str]
    history: list[ModuleHistory]
    notices: list[str]


class CountItem(_Strict):
    key: str
    count: int = Field(ge=0)


class ActivityPoint(_Strict):
    date: str
    count: int = Field(ge=0)


class AnalysisTotals(_Strict):
    with_results: int = Field(ge=0)
    processing: int = Field(ge=0)
    pending: int = Field(ge=0)
    failed: int = Field(ge=0)


class ModuleTally(_Strict):
    module: str
    label: str
    phase: str
    applicable: int = Field(ge=0)
    completed: int = Field(ge=0)
    processing: int = Field(ge=0)
    pending: int = Field(ge=0)
    failed: int = Field(ge=0)
    not_applicable: int = Field(ge=0)
    insufficient_evidence: int = Field(ge=0)


class RecentScanItem(_Strict):
    scan_id: str
    original_filename: str | None = None
    input_type: str | None = None
    status: str | None = None
    created_at: datetime
    risk_level: str | None = None
    risk_score: int | None = None
    modules_with_results: int = Field(ge=0)
    modules_applicable: int = Field(ge=0)


class EngineStatus(_Strict):
    engine: str
    label: str
    status: Literal["available", "degraded", "unavailable"]
    version: str | None = None
    note: str | None = None


class DashboardOverviewResponse(_Strict):
    overview_version: str
    generated_at: datetime
    total_scans: int = Field(ge=0)
    scans_by_type: list[CountItem]
    scans_by_status: list[CountItem]
    activity: list[ActivityPoint]
    analyses: AnalysisTotals
    module_tallies: list[ModuleTally]
    risk_distribution: list[CountItem]
    risk_assessed_scans: int = Field(ge=0)
    risk_not_assessed_scans: int = Field(ge=0)
    qr_band_distribution: list[CountItem]
    recent_scans: list[RecentScanItem]
    engines: list[EngineStatus]
    notices: list[str]
