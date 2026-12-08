"""Pydantic request and response schemas for Phase 7 Bangla & English AI Text Detection."""

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TextDetectionSourceOption(str, Enum):
    """Supported text extraction sources for running AI text detection on a scan."""

    auto = "auto"
    stored_text = "stored_text"
    ocr_results = "ocr_results"
    native_document = "native_document"


class TextDetectionRunRequest(BaseModel):
    """Optional request payload for POST /api/v1/scans/{scan_id}/text-detection."""

    model_config = ConfigDict(extra="forbid")

    text_source: TextDetectionSourceOption = TextDetectionSourceOption.auto
    ocr_page_numbers: list[int] | None = Field(default=None, max_length=500)

    @field_validator("ocr_page_numbers")
    @classmethod
    def validate_page_numbers(cls, value: list[int] | None) -> list[int] | None:
        """Ensure optional OCR page filters contain positive unique page integers."""
        if value is None:
            return None
        cleaned: list[int] = []
        for page in value:
            if page < 1:
                raise ValueError("OCR page numbers must be positive integers (>= 1).")
            if page not in cleaned:
                cleaned.append(page)
        return cleaned or None


class LanguageDistributionResponse(BaseModel):
    """Unicode alphabetical script distribution percentages (not model accuracy)."""

    bangla: int = Field(ge=0, le=100)
    english: int = Field(ge=0, le=100)


class RuleBasedIndicatorResponse(BaseModel):
    """Transparent observational linguistic indicator (never substituted for ML scores)."""

    indicator_id: str
    label: str
    direction: str
    measured_value: str
    note: str


class ExplanationItemResponse(BaseModel):
    """Structured Explainable AI (XAI) finding with observed value, contribution, and limitation."""

    explanation_id: str
    observed_feature: str
    observed_value: str
    comparison_or_contribution: str
    direction: str
    interpretation: str
    limitation: str


class SegmentAnalysisItemResponse(BaseModel):
    """Paragraph-level or sentence-level detection record preserving verbatim original text."""

    segment_id: str
    segment_type: Literal["paragraph", "sentence"]
    index: int
    original_text: str
    language: str
    language_distribution: LanguageDistributionResponse
    word_count: int
    character_count: int
    sufficient_text: bool
    measured_features: dict[str, Any] = Field(default_factory=dict)
    raw_model_score: float | None = None
    calibrated_probability: float | None = None
    classification: str
    potentially_ai_like: bool = False
    explanation: str
    limitations: str


class SegmentSummaryResponse(BaseModel):
    """Aggregate counts across analyzed paragraph and sentence segments."""

    total_paragraphs: int
    analyzed_paragraphs: int
    scored_paragraphs: int
    insufficient_paragraphs: int
    potentially_ai_like_paragraphs: int
    total_sentences: int
    analyzed_sentences: int
    scored_sentences: int
    insufficient_sentences: int
    potentially_ai_like_sentences: int


class TextDetectionHistoricalRunSummary(BaseModel):
    """Concise summary of a stored Phase 7 text detection run."""

    detection_run_id: str
    text_source: str | None = None
    model_name: str | None = None
    model_version: str | None = None
    language: str | None = None
    overall_classification: str | None = None
    raw_model_score: float | None = None
    calibrated_probability: float | None = None
    confidence_band: Literal["Low", "Medium", "High"] | None = None
    evaluation_status: str | None = None
    processing_time_ms: int | None = None
    created_at: datetime | None = None


class TextDetectionResponse(BaseModel):
    """Complete response envelope for Phase 7 AI Text Detection execution and retrieval."""

    scan_id: str
    detection_run_id: str | None = None
    detection_status: str
    detection_error: str | None = None
    engine_version: str
    text_source: str | None = None
    selected_ocr_pages: list[int] = Field(default_factory=list)
    model_name: str | None = None
    model_version: str | None = None
    dataset_version: str | None = None
    language: str | None = None
    language_distribution: LanguageDistributionResponse | None = None
    overall_classification: str | None = None
    raw_model_score: float | None = None
    calibrated_probability: float | None = None
    is_calibrated: bool = False
    confidence_band: Literal["Low", "Medium", "High"] | None = None
    confidence_note: str | None = None
    calibration_details: dict[str, Any] | None = None
    evaluation_status: str | None = None
    model_training_status: str | None = None
    rule_based_indicators: list[RuleBasedIndicatorResponse] = Field(default_factory=list)
    segment_results: list[SegmentAnalysisItemResponse] = Field(default_factory=list)
    segment_summary: SegmentSummaryResponse | None = None
    linguistic_features: dict[str, Any] | None = None
    explanations: list[ExplanationItemResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    evidence_count: int | None = None
    inference_latency_ms: float | None = None
    processing_time_ms: int | None = None
    created_at: datetime | None = None
    previous_runs: list[TextDetectionHistoricalRunSummary] = Field(default_factory=list)


class LanguageModelHealthItem(BaseModel):
    """Per-language model readiness, training, calibration, and evaluation status."""

    language: str
    available: bool
    predict_ready: bool = False
    integrity_verified: bool = False
    manifest_verified: bool = False
    model_name: str
    model_version: str | None = None
    dataset_version: str | None = None
    training_date: str | None = None
    sha256_checksum: str | None = None
    is_calibrated: bool = False
    calibration_method: str | None = None
    calibration_status: dict[str, Any] | None = None
    training_status: str
    evaluation_status: str
    training_summary: dict[str, Any] | None = None
    evaluation_metrics: dict[str, Any] | None = None
    message: str


class TextDetectionThresholdsResponse(BaseModel):
    """Active word-count and character limits configured on the backend."""

    min_document_words: int
    recommended_document_words: int
    min_paragraph_words: int
    min_sentence_words: int
    max_text_chars: int


class TextDetectionHealthResponse(BaseModel):
    """Diagnostics returned by GET /api/v1/text-detection/health."""

    engine_version: str
    model_available: bool
    architecture: str
    model_version: str | None = None
    dataset_version: str | None = None
    registry_entry_count: int = 0
    registry_healthy: bool = True
    manifest_present: bool = False
    manifest_healthy: bool = True
    integrity_healthy: bool = True
    supported_languages: list[str]
    available_model_languages: list[str]
    evaluated_model_languages: list[str]
    training_status: str
    evaluation_status: str
    evaluation_date: str | None = None
    feature_extraction_status: str
    thresholds: TextDetectionThresholdsResponse
    monitoring: dict[str, Any] = Field(default_factory=dict)
    per_language_models: dict[str, LanguageModelHealthItem]
