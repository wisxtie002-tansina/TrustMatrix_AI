"""Phase 8 Image Forensics engine: metadata, ELA, noise residuals, copy-move, resampling, and model adapter."""

from app.services.image_forensics.copy_move_analyzer import analyze_copy_move
from app.services.image_forensics.ela_analyzer import analyze_ela
from app.services.image_forensics.evidence_builder import (
    ANOMALY_SCORE_LABEL,
    IMAGE_FORENSICS_ANALYSIS_VERSION,
    IMAGE_FORENSICS_MODULE_NAME,
    RELIABILITY_NOTICE,
    build_image_evidence,
    evaluate_image_forensic_interpretation,
)
from app.services.image_forensics.image_forensics_service import (
    ALLOWED_ARTIFACT_NAMES,
    CorruptedImageForForensicsError,
    ImageForensicsProcessingError,
    SUPPORTED_IMAGE_FORENSICS_EXTENSIONS,
    ScanNotFoundForImageForensicsError,
    UnsupportedImageForForensicsError,
    execute_image_forensics,
    get_image_forensics_health,
    get_image_forensics_run,
    get_latest_image_forensics,
    resolve_image_forensic_artifact,
)
from app.services.image_forensics.metadata_analyzer import analyze_image_metadata
from app.services.image_forensics.model_adapter import (
    evaluate_pretrained_model_adapter,
    get_pretrained_model_status,
)
from app.services.image_forensics.noise_analyzer import analyze_noise_residual
from app.services.image_forensics.resampling_analyzer import analyze_resampling

__all__ = [
    "ALLOWED_ARTIFACT_NAMES",
    "ANOMALY_SCORE_LABEL",
    "CorruptedImageForForensicsError",
    "ImageForensicsProcessingError",
    "IMAGE_FORENSICS_ANALYSIS_VERSION",
    "IMAGE_FORENSICS_MODULE_NAME",
    "RELIABILITY_NOTICE",
    "SUPPORTED_IMAGE_FORENSICS_EXTENSIONS",
    "ScanNotFoundForImageForensicsError",
    "UnsupportedImageForForensicsError",
    "analyze_copy_move",
    "analyze_ela",
    "analyze_image_metadata",
    "analyze_noise_residual",
    "analyze_resampling",
    "build_image_evidence",
    "evaluate_image_forensic_interpretation",
    "evaluate_pretrained_model_adapter",
    "execute_image_forensics",
    "get_image_forensics_health",
    "get_image_forensics_run",
    "get_latest_image_forensics",
    "get_pretrained_model_status",
    "resolve_image_forensic_artifact",
]
