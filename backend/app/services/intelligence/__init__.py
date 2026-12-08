"""Phase 10 Unified Forensic Intelligence & Evidence Correlation Engine."""

from app.services.intelligence.correlation_engine import (
    CORRELATION_RULES_VERSION,
    RULES,
    correlate_findings,
    extract_quoted_snippets,
    normalize_for_match,
)
from app.services.intelligence.intelligence_service import (
    INTELLIGENCE_ENGINE_VERSION,
    REPORT_TYPE,
    IntelligenceReportError,
    NoAnalysisResultsError,
    ScanNotFoundForIntelligenceError,
    build_intelligence_report,
    generate_intelligence_report,
    get_intelligence_health,
    get_intelligence_readiness,
    get_intelligence_report,
    get_latest_intelligence_report,
    list_intelligence_reports,
)
from app.services.intelligence.normalizer import (
    collect_module_state,
    normalize_module_findings,
)

__all__ = [
    "CORRELATION_RULES_VERSION",
    "INTELLIGENCE_ENGINE_VERSION",
    "REPORT_TYPE",
    "RULES",
    "IntelligenceReportError",
    "NoAnalysisResultsError",
    "ScanNotFoundForIntelligenceError",
    "build_intelligence_report",
    "collect_module_state",
    "correlate_findings",
    "extract_quoted_snippets",
    "generate_intelligence_report",
    "get_intelligence_health",
    "get_intelligence_readiness",
    "get_intelligence_report",
    "get_latest_intelligence_report",
    "list_intelligence_reports",
    "normalize_for_match",
    "normalize_module_findings",
]
