"""Modular PDF & DOCX digital document forensics package for TrustMatrix AI Phase 6."""

from app.services.forensics.evidence_builder import (
    ANOMALY_SCORE_LABEL,
    FORENSICS_ANALYSIS_VERSION,
    INTERPRETATION_INCOMPLETE,
    INTERPRETATION_INCONCLUSIVE,
    INTERPRETATION_MULTIPLE_SUSPICIOUS,
    INTERPRETATION_NO_ANOMALIES,
    INTERPRETATION_SOME_ANOMALIES,
    build_evidence,
    evaluate_forensic_interpretation,
)
from app.services.forensics.forensics_service import (
    ScanNotFoundForForensicsError,
    UnsupportedDocumentForForensicsError,
    execute_document_forensics,
    get_document_forensics_run,
    get_forensics_health,
    get_latest_document_forensics,
)
from app.services.forensics.pdf_analyzer import (
    CorruptedDocumentError,
    DocumentPageLimitForensicsError,
    ForensicsDocumentError,
    PasswordProtectedDocumentError,
)

__all__ = [
    "ANOMALY_SCORE_LABEL",
    "CorruptedDocumentError",
    "DocumentPageLimitForensicsError",
    "FORENSICS_ANALYSIS_VERSION",
    "ForensicsDocumentError",
    "INTERPRETATION_INCOMPLETE",
    "INTERPRETATION_INCONCLUSIVE",
    "INTERPRETATION_MULTIPLE_SUSPICIOUS",
    "INTERPRETATION_NO_ANOMALIES",
    "INTERPRETATION_SOME_ANOMALIES",
    "PasswordProtectedDocumentError",
    "ScanNotFoundForForensicsError",
    "UnsupportedDocumentForForensicsError",
    "build_evidence",
    "evaluate_forensic_interpretation",
    "execute_document_forensics",
    "get_document_forensics_run",
    "get_forensics_health",
    "get_latest_document_forensics",
]
