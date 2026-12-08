"""Phase 7 Bangla & English AI Text Detection modular NLP, ML, and Explainable AI package."""

from app.services.text_detection.calibration import (
    build_calibration_details,
    clamp_calibrated_probability,
    compute_calibration_metrics,
    fit_optional_calibrator,
    resolve_confidence_band,
)
from app.services.text_detection.classifier import (
    DEFAULT_LANGUAGE_MODEL_CONFIGS,
    DEFAULT_MODEL_VERSION,
    MODEL_ARCHITECTURE_NAME,
    SUPPORTED_MODEL_LANGUAGES,
    build_language_pipeline,
    predict_with_bundle,
    train_language_bundle,
)
from app.services.text_detection.explanation_engine import (
    build_standard_limitations,
    generate_explanations,
)
from app.services.text_detection.feature_extractor import (
    FEATURE_EXTRACTOR_VERSION,
    NUMERIC_FEATURE_NAMES,
    StylometricFeatureTransformer,
    extract_all_features,
)
from app.services.text_detection.inference_monitor import (
    INFERENCE_MONITOR,
    InferenceTelemetryMonitor,
    SensitiveContentLogFilter,
    install_privacy_log_filter,
    redact_sensitive_text,
    sanitize_validation_errors,
)
from app.services.text_detection.language_detector import detect_language
from app.services.text_detection.model_provider import (
    ARTIFACT_FILENAMES,
    EVALUATION_FILENAME,
    MANIFEST_FILENAME,
    REGISTRY_FILENAME,
    BaseTextDetectionModelProvider,
    LocalJoblibModelProvider,
    get_default_model_provider,
)
from app.services.text_detection.model_registry import (
    get_active_registry_entry,
    load_model_registry,
    record_unavailable_language_reason,
    register_trained_model_artifact,
    update_registry_evaluation_metrics,
)
from app.services.text_detection.repetition_analyzer import analyze_repetition
from app.services.text_detection.segment_analyzer import (
    INSUFFICIENT_SEGMENT_MESSAGE,
    analyze_document_segments,
    combine_document_and_segment_results,
)
from app.services.text_detection.sentence_segmenter import (
    segment_document,
    split_paragraphs,
    split_sentences,
)
from app.services.text_detection.statistical_features import compute_statistical_features
from app.services.text_detection.stylometric_analyzer import analyze_stylometry
from app.services.text_detection.text_detection_service import (
    TEXT_DETECTION_ENGINE_VERSION,
    TEXT_DETECTION_MODULE_NAME,
    EmptyTextForDetectionError,
    ScanNotFoundForTextDetectionError,
    TextInputTooLargeError,
    UnsupportedLanguageTextError,
    UnsupportedScanForTextDetectionError,
    analyze_raw_text,
    execute_scan_text_detection,
    get_latest_text_detection,
    get_text_detection_health,
    get_text_detection_run,
    resolve_scan_text_for_detection,
)
from app.services.text_detection.text_preprocessor import (
    classify_token_script,
    extract_lexical_tokens,
    normalize_text_nfc,
    preprocess_text_for_analysis,
)

__all__ = [
    "ARTIFACT_FILENAMES",
    "BaseTextDetectionModelProvider",
    "DEFAULT_LANGUAGE_MODEL_CONFIGS",
    "DEFAULT_MODEL_VERSION",
    "EVALUATION_FILENAME",
    "EmptyTextForDetectionError",
    "FEATURE_EXTRACTOR_VERSION",
    "INFERENCE_MONITOR",
    "INSUFFICIENT_SEGMENT_MESSAGE",
    "InferenceTelemetryMonitor",
    "LocalJoblibModelProvider",
    "MANIFEST_FILENAME",
    "MODEL_ARCHITECTURE_NAME",
    "NUMERIC_FEATURE_NAMES",
    "REGISTRY_FILENAME",
    "SUPPORTED_MODEL_LANGUAGES",
    "ScanNotFoundForTextDetectionError",
    "SensitiveContentLogFilter",
    "StylometricFeatureTransformer",
    "TEXT_DETECTION_ENGINE_VERSION",
    "TEXT_DETECTION_MODULE_NAME",
    "TextInputTooLargeError",
    "UnsupportedLanguageTextError",
    "UnsupportedScanForTextDetectionError",
    "analyze_document_segments",
    "analyze_raw_text",
    "analyze_repetition",
    "analyze_stylometry",
    "build_calibration_details",
    "build_language_pipeline",
    "build_standard_limitations",
    "clamp_calibrated_probability",
    "classify_token_script",
    "combine_document_and_segment_results",
    "compute_calibration_metrics",
    "compute_statistical_features",
    "detect_language",
    "execute_scan_text_detection",
    "extract_all_features",
    "extract_lexical_tokens",
    "fit_optional_calibrator",
    "generate_explanations",
    "get_active_registry_entry",
    "get_default_model_provider",
    "get_latest_text_detection",
    "get_text_detection_health",
    "get_text_detection_run",
    "install_privacy_log_filter",
    "load_model_registry",
    "normalize_text_nfc",
    "predict_with_bundle",
    "preprocess_text_for_analysis",
    "record_unavailable_language_reason",
    "redact_sensitive_text",
    "register_trained_model_artifact",
    "resolve_confidence_band",
    "resolve_scan_text_for_detection",
    "sanitize_validation_errors",
    "segment_document",
    "split_paragraphs",
    "split_sentences",
    "train_language_bundle",
    "update_registry_evaluation_metrics",
]
