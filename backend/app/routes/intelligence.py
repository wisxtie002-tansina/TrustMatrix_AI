"""REST API endpoints for Phase 10 Unified Forensic Intelligence reports."""

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.schemas.intelligence import (
    IntelligenceHealthResponse,
    IntelligenceHistoryResponse,
    IntelligenceLatestResponse,
    IntelligenceReport,
    IntelligenceReportResponse,
)
from app.services.intelligence import (
    IntelligenceReportError,
    NoAnalysisResultsError,
    ScanNotFoundForIntelligenceError,
    generate_intelligence_report,
    get_intelligence_health,
    get_intelligence_report,
    get_latest_intelligence_report,
    list_intelligence_reports,
)

router = APIRouter(prefix="/api/v1", tags=["Intelligence"])

MAX_IDENTIFIER_CHARS = 128


def _validate_identifier(raw_id: str, label: str) -> str:
    """Reject empty, oversized or control-character identifiers without echoing them back."""
    cleaned = (raw_id or "").strip()
    if (
        not cleaned
        or len(cleaned) > MAX_IDENTIFIER_CHARS
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned)
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid {label} parameter.")
    return cleaned


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/intelligence/health", response_model=IntelligenceHealthResponse)
def intelligence_health_endpoint() -> dict:
    """Describe the correlation rules and confirm no LLM, vector search or fraud probability is used."""
    return get_intelligence_health()


@router.post("/scans/{scan_id}/intelligence-report", response_model=IntelligenceReportResponse)
def generate_intelligence_report_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Generate (or reuse an identical) unified intelligence report from stored Phase 6–9 results."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    settings = get_settings()
    try:
        return generate_intelligence_report(
            db, safe_scan_id, settings=settings, storage_root=settings.storage_dir
        )
    except ScanNotFoundForIntelligenceError as exc:
        raise _not_found(exc) from exc
    except NoAnalysisResultsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except IntelligenceReportError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@router.get("/scans/{scan_id}/intelligence-report", response_model=IntelligenceLatestResponse)
def get_latest_intelligence_report_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Return the latest stored report (or null), report history and current module readiness."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    try:
        return get_latest_intelligence_report(db, safe_scan_id)
    except ScanNotFoundForIntelligenceError as exc:
        raise _not_found(exc) from exc


@router.get("/scans/{scan_id}/intelligence-reports", response_model=IntelligenceHistoryResponse)
def list_intelligence_reports_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """List all stored intelligence reports for `scan_id`, newest first."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    try:
        return list_intelligence_reports(db, safe_scan_id)
    except ScanNotFoundForIntelligenceError as exc:
        raise _not_found(exc) from exc


@router.get("/scans/{scan_id}/intelligence-reports/{report_id}", response_model=IntelligenceReport)
def get_intelligence_report_endpoint(
    scan_id: str, report_id: str, db: Database = Depends(get_database)
) -> dict:
    """Retrieve one historical intelligence report by `report_id`."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    safe_report_id = _validate_identifier(report_id, "report_id")
    try:
        return get_intelligence_report(db, safe_scan_id, safe_report_id)
    except ScanNotFoundForIntelligenceError as exc:
        raise _not_found(exc) from exc
