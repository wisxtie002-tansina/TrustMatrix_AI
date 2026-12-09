"""Pydantic schemas for Phase 11 risk assessments (explicit allow-lists; no internal fields leak)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.intelligence import SourceRuns

Severity = Literal["info", "low", "medium", "high"]
Reliability = Literal["low", "moderate", "high"]
RiskLevel = Literal["Low", "Moderate", "High", "Critical", "Insufficient Evidence"]
Priority = Literal["high", "medium", "low"]


class GateApplied(BaseModel):
    gate: str
    capped_from: int
    capped_to: int
    reason: str


class ScoreBreakdown(BaseModel):
    family_points: float
    corroboration_points: float
    raw_total: float
    bounded_total: int = Field(ge=0, le=100)
    gates_applied: list[GateApplied]
    final_score: int | None = Field(default=None, ge=0, le=100)


class ConfidenceComponent(BaseModel):
    name: str
    points: float
    max: int
    basis: str


class Confidence(BaseModel):
    score: int = Field(ge=0, le=100)
    level: Literal["High", "Moderate", "Low", "Insufficient"]
    components: list[ConfidenceComponent]
    label: str


class ReliabilityOverview(BaseModel):
    families_by_reliability: dict[str, int]
    direct_technical_findings: int
    derived_indicator_findings: int
    independent_families: int
    contributing_families: int
    duplicate_copies_collapsed: int
    modules: list[str]
    module_labels: dict[str, str]


class IndicatorGroup(BaseModel):
    group_id: str
    title: str
    severity: Severity
    occurrence_count: int = Field(ge=1)
    reliability: Reliability
    reliability_basis: str
    points: float
    finding_ids: list[str]
    pages: list[int]


class EvidenceFamily(BaseModel):
    family_id: str
    module: str
    module_label: str
    category: str
    top_severity: Severity
    reliability: Reliability
    evidence_kind: Literal["direct_technical", "derived_indicator"]
    points: float
    finding_count: int
    duplicate_copies: int
    corroborated_by: list[str]
    groups: list[IndicatorGroup]


class Corroboration(BaseModel):
    families: list[str] = Field(min_length=2, max_length=2)
    link_strength: Literal["strong", "moderate", "weak"]
    correlation_ids: list[str]
    rule_ids: list[str]
    points_awarded: float
    independent: bool
    note: str


class Conflict(BaseModel):
    conflict_id: str
    kind: Literal["conflicting_indicators", "input_quality"]
    description: str
    finding_ids: list[str]
    correlation_ids: list[str]
    effect: str
    affected_family: str


class RiskDriver(BaseModel):
    rank: int
    family_id: str
    module: str
    module_label: str
    category: str
    detected: str
    why_it_matters: str
    severity: Severity
    reliability: Reliability
    reliability_basis: str
    evidence_kind: str
    limitations: str | None = None
    points: float
    share_of_points: float | None = None
    contribution: str
    finding_ids: list[str]
    evidence_ids: list[str]
    pages: list[int]
    corroborated_by: list[str]
    source_run_id: str | None = None


class Recommendation(BaseModel):
    recommendation_id: str
    priority: Priority
    action: str
    rationale: str
    finding_ids: list[str]
    correlation_ids: list[str]
    modules: list[str]


class MissingEvidence(BaseModel):
    item: str | None = None
    status: str | None = None
    impact: str


class MalformedEvidence(BaseModel):
    finding_id: str | None = None
    module: str
    reason: str


class RiskAssessment(BaseModel):
    assessment_id: str
    report_type: Literal["risk_assessment"]
    scan_id: str
    engine_version: str
    methodology_version: str
    source_report_id: str
    source_report_generated_at: datetime | None = None
    source_runs: SourceRuns
    generated_at: datetime
    assessment_status: Literal["assessed", "insufficient_evidence"]
    risk_score: int | None = Field(default=None, ge=0, le=100)
    risk_level: RiskLevel
    score_label: str
    summary: str
    score_breakdown: ScoreBreakdown
    confidence: Confidence
    reliability_overview: ReliabilityOverview
    evidence_families: list[EvidenceFamily]
    corroboration: list[Corroboration]
    conflicts: list[Conflict]
    drivers: list[RiskDriver]
    recommendations: list[Recommendation]
    missing_evidence: list[MissingEvidence]
    malformed_evidence: list[MalformedEvidence]
    insufficiency_reasons: list[str] = Field(default_factory=list)
    limitations: list[str]
    notice: str


class RiskAssessmentResponse(RiskAssessment):
    reused_existing: bool = False


class RiskHistoryItem(BaseModel):
    assessment_id: str
    generated_at: datetime | None = None
    risk_score: int | None = None
    risk_level: RiskLevel | None = None
    confidence_score: int | None = None
    confidence_level: str | None = None
    methodology_version: str | None = None
    source_report_id: str | None = None


class RiskLatestResponse(BaseModel):
    scan_id: str
    assessment: RiskAssessment | None = None
    history: list[RiskHistoryItem]
    latest_intelligence_report_id: str | None = None
    is_current: bool


class RiskLevelBand(BaseModel):
    level: RiskLevel
    min: int | None = None
    max: int | None = None


class RiskMethodologyResponse(BaseModel):
    version: str
    engine_version: str
    score_label: str
    levels: list[RiskLevelBand]
    severity_points: dict[str, float]
    reliability_multipliers: dict[str, float]
    extra_group_factor: float
    family_cap_factor: float
    corroboration_points: dict[str, float]
    corroboration_cap: float
    insufficient_confidence_below: int
    rules: list[str]
    notice: str
