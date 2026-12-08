"""Read-only dashboard summary route backed by MongoDB."""

from fastapi import APIRouter, Depends
from pymongo.database import Database

from app.database import get_database
from app.schemas.dashboard import DashboardSummaryResponse
from app.services import scan_service

router = APIRouter(prefix="/api/v1/dashboard", tags=["Dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary_endpoint(
    db: Database = Depends(get_database),
) -> dict:
    """Return actual MongoDB-backed scan statistics and recent activity."""
    return scan_service.get_dashboard_summary(db)
