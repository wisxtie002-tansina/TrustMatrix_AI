"""Pydantic schemas for Phase 10 unified intelligence reports.

These models are explicit allow-lists: only the declared fields are returned, so storage paths,
database internals and raw error text can never leak through the API.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["info", "low", "medium", "high"]
ModuleStatus = Literal["completed", "missing", "pending", "failed", "not_applicable"]
OverallStatus = Literal["complete", "partial", "pending", "not_analyzed", "not_applicable"]
StatementType = Literal[
    "direct_observation",
    "rule_based_interpretation",
    "model_output",
    "correlated_evidence",
    "external_context",
    "status",
]
LinkStrength = Literal["strong", "moderate", "weak"]


class FindingLocation(BaseModel):
    page_number: int | None = None
    content_location: str | None = None
    segment_id: str | None = None
    segment_type: str | None = None
    segment_index: int | None = None
    region: dict[str, float] | None = None
    excerpt: str | None = None


class NormalizedFinding(BaseModel):
    finding_id: str
    module: str
    module_label: str
    analysis_type: str
    statement_type: StatementType
    title: str
    description: str
    severity: Severity
    severity_basis: str
    evidence_id: str | None = None
    reference_id: str | None = None
    source_run_id: str
    location: FindingLocation
    observed_value: str | None = None
    interpretation: str | None = None
    limitations: str | None = None
    created_at: datetime | None = None


class ModuleFindings(BaseModel):
    document_forensics: list[NormalizedFinding] = Field(default_factory=list)
    text_detection: list[NormalizedFinding] = Field(default_factory=list)
    image_forensics: list[NormalizedFinding] = Field(default_factory=list)


class ModuleSummary(BaseModel):
    module: str
    label: str
    applicable: bool
    status: ModuleStatus
    latest_attempt_status: str | None = None
    run_id: str | None = None
    run_completed_at: datetime | None = None
    note: str | None = None
    interpretation: str | None = None
    interpretation_label: str | None = None
    interpretation_statement_type: StatementType = "rule_based_interpretation"
    module_score: float | None = None
    module_score_label: str | None = None
    finding_count: int
    severity_counts: dict[str, int]
    reliability_notice: str | None = None


class CorrelationLocation(BaseModel):
    page_number: int | None = None
    segment_id: str | None = None
    region: dict[str, float] | None = None


class Correlation(BaseModel):
    correlation_id: str
    rule_id: str
    rule_name: str
    scope: Literal["cross_module", "intra_module"]
    relation_type: str
    statement_type: Literal["correlated_evidence"]
    modules: list[str]
    linked_finding_ids: list[str] = Field(min_length=2)
    linked_evidence_ids: list[str]
    source_run_ids: list[str]
    why_linked: str
    supporting_evidence: list[str]
    what_cannot_be_concluded: str
    link_strength: LinkStrength
    link_strength_basis: str
    severity: Severity
    severity_basis: str
    location: CorrelationLocation


class InsufficientEvidence(BaseModel):
    rule_id: str
    reason: str
    finding_ids: list[str]


class RuleEvaluation(BaseModel):
    rule_id: str
    rule_name: str
    scope: str
    description: str
    outcome: Literal["fired", "insufficient_evidence", "not_applicable"]
    reason: str


class KnowledgeReference(BaseModel):
    citation_id: str
    content: str
    source_id: str
    chunk_id: str
    source_title: str | None = None
    source_filename: str | None = None
    section: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    relevance_score: float
    retrieved_for: list[str]
    query: str


class KnowledgeCitation(BaseModel):
    source_id: str
    title: str | None = None
    filename: str | None = None
    sha256: str | None = None
    version: int | None = None
    citation_ids: list[str]


class KnowledgeQuery(BaseModel):
    module: str
    query: str
    result_count: int


class KnowledgeSection(BaseModel):
    status: Literal["available", "no_matches", "empty_corpus", "unavailable"]
    message: str | None = None
    retrieval_method: str
    retrieval_type: str
    statement_type: Literal["external_context"]
    grounding_notice: str
    queries: list[KnowledgeQuery]
    references: list[KnowledgeReference]
    citations: list[KnowledgeCitation]
    by_module: dict[str, list[str]]


class SummaryStatement(BaseModel):
    statement_type: StatementType
    module: str
    text: str


class ExecutiveSummary(BaseModel):
    headline: str
    overall_status: OverallStatus
    statements: list[SummaryStatement]
    notice: str


class RunHash(BaseModel):
    module: str
    run_id: str | None = None
    recorded_sha256: str
    matches_intake: bool
    original_file_unchanged_during_run: bool | None = None


class IntegritySection(BaseModel):
    status: Literal["verified", "mismatch", "not_verifiable"]
    note: str
    intake_sha256: str | None = None
    current_sha256: str | None = None
    run_hashes: list[RunHash]
    analyzed_text_sha256: str | None = None


class AlternativeExplanation(BaseModel):
    applies_to: list[str]
    module: str
    analysis_type: str
    explanation: str


class Limitation(BaseModel):
    source: str
    text: str


class UnresolvedQuestion(BaseModel):
    question: str
    related_ids: list[str]
    how_to_resolve: str


class TimelineEvent(BaseModel):
    timestamp: datetime
    event: str
    module: str
    run_id: str | None = None


class ScanSummary(BaseModel):
    input_type: str | None = None
    original_filename: str | None = None
    file_extension: str | None = None


class ReportNotices(BaseModel):
    no_probability: str
    statement_types: dict[str, str]


class SourceRuns(BaseModel):
    document_forensics: str | None = None
    ai_text_detection: str | None = None
    image_forensics: str | None = None


class IntelligenceReport(BaseModel):
    """A persisted unified intelligence report (sections A–I plus provenance)."""

    report_id: str
    report_type: Literal["unified_intelligence"]
    scan_id: str
    engine_version: str
    correlation_rules_version: str
    input_fingerprint: str
    report_status: Literal["completed"]
    generated_at: datetime
    scan_summary: ScanSummary
    overall_status: OverallStatus
    source_runs: SourceRuns
    integrity: IntegritySection
    module_summaries: list[ModuleSummary]
    executive_summary: ExecutiveSummary
    findings: ModuleFindings
    correlations: list[Correlation]
    insufficient_evidence: list[InsufficientEvidence]
    rule_evaluations: list[RuleEvaluation]
    knowledge: KnowledgeSection
    alternative_explanations: list[AlternativeExplanation]
    limitations: list[Limitation]
    unresolved_questions: list[UnresolvedQuestion]
    timeline: list[TimelineEvent]
    notices: ReportNotices


class IntelligenceReportResponse(IntelligenceReport):
    reused_existing: bool = False


class ReportHistoryItem(BaseModel):
    report_id: str
    generated_at: datetime | None = None
    overall_status: OverallStatus | None = None
    engine_version: str | None = None
    correlation_rules_version: str | None = None
    source_runs: SourceRuns
    finding_count: int
    correlation_count: int
    citation_count: int


class IntelligenceReadiness(BaseModel):
    overall_status: OverallStatus
    can_generate: bool
    modules: list[ModuleSummary]
    knowledge_base_sources: int


class IntelligenceLatestResponse(BaseModel):
    scan_id: str
    report: IntelligenceReport | None = None
    history: list[ReportHistoryItem]
    readiness: IntelligenceReadiness


class IntelligenceHistoryResponse(BaseModel):
    scan_id: str
    reports: list[ReportHistoryItem]


class IntelligenceRule(BaseModel):
    rule_id: str
    name: str
    scope: str
    relation_type: str
    description: str


class IntelligenceHealthResponse(BaseModel):
    status: str
    engine_version: str
    correlation_rules_version: str
    modules: list[str]
    rules: list[IntelligenceRule]
    uses_llm: bool
    uses_vector_search: bool
    computes_fraud_probability: bool
    notice: str
