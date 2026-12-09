"""REST API endpoints for Phase 12 Barcode Intelligence & Product Identification."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.routes.intelligence import _validate_identifier
from app.schemas.barcode import (
    BarcodeAnalysisResponse,
    BarcodeCapabilitiesResponse,
    BarcodeLatestResponse,
    RecentBarcodeResponse,
)
from app.services.barcode import (
    BarcodeAnalysisError,
    ScanNotFoundForBarcodeError,
    UnsupportedScanForBarcodeError,
    execute_barcode_analysis,
    get_barcode_analysis,
    get_barcode_capabilities,
    get_latest_barcode_analysis,
    list_recent_barcode_analyses,
)

router = APIRouter(prefix="/api/v1", tags=["Barcode Intelligence"])


@router.get("/barcode/capabilities", response_model=BarcodeCapabilitiesResponse)
def barcode_capabilities_endpoint() -> dict:
    """Supported formats, decoder version, catalog source/status, limits and limitations."""
    return get_barcode_capabilities(settings=get_settings())


@router.get("/barcode-analyses", response_model=RecentBarcodeResponse)
def recent_barcode_analyses_endpoint(
    limit: int = Query(default=10, ge=1, le=50),
    db: Database = Depends(get_database),
) -> dict:
    """Most recent barcode analyses across scans (summary fields only)."""
    return list_recent_barcode_analyses(db, limit=limit)


@router.post("/scans/{scan_id}/barcode-analysis", response_model=BarcodeAnalysisResponse)
def run_barcode_analysis_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Decode, validate and (for valid GTINs) look up barcodes in an uploaded image scan."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    settings = get_settings()
    try:
        return execute_barcode_analysis(db, safe_scan_id, settings=settings, storage_root=settings.storage_dir)
    except ScanNotFoundForBarcodeError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except UnsupportedScanForBarcodeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except BarcodeAnalysisError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@router.get("/scans/{scan_id}/barcode-analysis", response_model=BarcodeLatestResponse)
def latest_barcode_analysis_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Latest stored barcode analysis for a scan (or null) plus the scan's analysis history."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    try:
        return get_latest_barcode_analysis(db, safe_scan_id)
    except ScanNotFoundForBarcodeError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/scans/{scan_id}/barcode-analyses/{analysis_id}", response_model=BarcodeAnalysisResponse)
def barcode_analysis_by_id_endpoint(scan_id: str, analysis_id: str, db: Database = Depends(get_database)) -> dict:
    """One historical barcode analysis for a scan."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    safe_analysis_id = _validate_identifier(analysis_id, "analysis_id")
    try:
        return get_barcode_analysis(db, safe_scan_id, safe_analysis_id)
    except ScanNotFoundForBarcodeError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
