"""Pydantic schemas for dashboard summary statistics."""

from pydantic import BaseModel

from app.schemas.scan import ScanResponse


class ScanActivityPoint(BaseModel):
    """Daily scan count derived from actual MongoDB records."""

    date: str
    count: int


class InputTypeBreakdown(BaseModel):
    """Count of stored scans grouped by input type."""

    input_type: str
    count: int


class DashboardSummaryResponse(BaseModel):
    """Real MongoDB-backed summary statistics for the TrustMatrix AI dashboard."""

    total_scans: int
    low_risk: int
    medium_risk: int
    high_risk: int
    unscored_scans: int
    recent_scans: list[ScanResponse]
    scan_activity: list[ScanActivityPoint]
    input_type_breakdown: list[InputTypeBreakdown]
