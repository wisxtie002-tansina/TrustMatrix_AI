"""REST API endpoints for the Phase 14 unified intelligence overview (read-only)."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.database import Database

from app.database import get_database
from app.routes.intelligence import _validate_identifier
from app.schemas.overview import DashboardOverviewResponse, ScanOverviewResponse
from app.services.overview import ScanNotFoundForOverviewError, get_dashboard_overview, get_scan_overview

router = APIRouter(prefix="/api/v1", tags=["Unified Overview"])


@router.get("/dashboard/overview", response_model=DashboardOverviewResponse)
def dashboard_overview_endpoint(
    recent_limit: int = Query(default=8, ge=1, le=25),
    db: Database = Depends(get_database),
) -> dict:
    """Scan counts, module status tallies, stored risk-level distribution, recent scans and engine status."""
    return get_dashboard_overview(db, recent_limit=recent_limit)


@router.get("/scans/{scan_id}/overview", response_model=ScanOverviewResponse)
def scan_overview_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Unified view of every module's stored result for one scan. Nothing is generated or re-scored."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    try:
        return get_scan_overview(db, safe_scan_id)
    except ScanNotFoundForOverviewError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scan not found.") from exc
