"""REST API endpoints for the Phase 13 QR Code Security & Phishing Engine."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.routes.intelligence import _validate_identifier
from app.schemas.qr import QrAnalysisResponse, QrCapabilitiesResponse, QrLatestResponse, RecentQrResponse
from app.services.qr import (
    QrAnalysisError,
    ScanNotFoundForQrError,
    UnsupportedScanForQrError,
    execute_qr_analysis,
    get_latest_qr_analysis,
    get_qr_analysis,
    get_qr_capabilities,
    list_recent_qr_analyses,
)

router = APIRouter(prefix="/api/v1", tags=["QR Security"])


@router.get("/qr/capabilities", response_model=QrCapabilitiesResponse)
def qr_capabilities_endpoint() -> dict:
    """Supported QR formats, payload types, scoring methodology, network policy and limitations."""
    return get_qr_capabilities()


@router.get("/qr-analyses", response_model=RecentQrResponse)
def recent_qr_analyses_endpoint(
    limit: int = Query(default=10, ge=1, le=50),
    db: Database = Depends(get_database),
) -> dict:
    """Most recent QR analyses across scans (summary fields only)."""
    return list_recent_qr_analyses(db, limit=limit)


@router.post("/scans/{scan_id}/qr-analysis", response_model=QrAnalysisResponse)
def run_qr_analysis_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Decode QR codes in an uploaded image scan and analyze their content offline."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    settings = get_settings()
    try:
        return execute_qr_analysis(db, safe_scan_id, settings=settings, storage_root=settings.storage_dir)
    except ScanNotFoundForQrError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except UnsupportedScanForQrError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except QrAnalysisError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@router.get("/scans/{scan_id}/qr-analysis", response_model=QrLatestResponse)
def latest_qr_analysis_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Latest stored QR analysis for a scan (or null) plus the scan's analysis history."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    try:
        return get_latest_qr_analysis(db, safe_scan_id)
    except ScanNotFoundForQrError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/scans/{scan_id}/qr-analyses/{analysis_id}", response_model=QrAnalysisResponse)
def qr_analysis_by_id_endpoint(scan_id: str, analysis_id: str, db: Database = Depends(get_database)) -> dict:
    """One historical QR analysis for a scan."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    safe_analysis_id = _validate_identifier(analysis_id, "analysis_id")
    try:
        return get_qr_analysis(db, safe_scan_id, safe_analysis_id)
    except ScanNotFoundForQrError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
