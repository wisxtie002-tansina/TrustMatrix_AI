"""REST API endpoints for Phase 11 risk assessments."""

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.routes.intelligence import _validate_identifier
from app.schemas.risk import (
    RiskAssessment,
    RiskAssessmentResponse,
    RiskLatestResponse,
    RiskMethodologyResponse,
)
from app.services.intelligence import (
    IntelligenceReportError,
    NoAnalysisResultsError,
    ScanNotFoundForIntelligenceError,
)
from app.services.risk import (
    RiskAssessmentError,
    generate_risk_assessment,
    get_latest_risk_assessment,
    get_risk_assessment,
    get_risk_methodology,
)

router = APIRouter(prefix="/api/v1", tags=["Risk Assessment"])


@router.get("/risk-assessment/methodology", response_model=RiskMethodologyResponse)
def risk_methodology_endpoint() -> dict:
    """Document the versioned scoring methodology, thresholds and gates."""
    return get_risk_methodology()


@router.post("/scans/{scan_id}/risk-assessment", response_model=RiskAssessmentResponse)
def generate_risk_assessment_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Assess the scan's current intelligence report (reusing an identical assessment when present)."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    settings = get_settings()
    try:
        return generate_risk_assessment(db, safe_scan_id, settings=settings, storage_root=settings.storage_dir)
    except ScanNotFoundForIntelligenceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except NoAnalysisResultsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (IntelligenceReportError, RiskAssessmentError) as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@router.get("/scans/{scan_id}/risk-assessment", response_model=RiskLatestResponse)
def get_latest_risk_assessment_endpoint(scan_id: str, db: Database = Depends(get_database)) -> dict:
    """Latest assessment (or null), assessment history and whether it reflects the latest report."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    try:
        return get_latest_risk_assessment(db, safe_scan_id)
    except ScanNotFoundForIntelligenceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/scans/{scan_id}/risk-assessments/{assessment_id}", response_model=RiskAssessment)
def get_risk_assessment_endpoint(scan_id: str, assessment_id: str, db: Database = Depends(get_database)) -> dict:
    """Retrieve one historical assessment."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    safe_assessment_id = _validate_identifier(assessment_id, "assessment_id")
    try:
        return get_risk_assessment(db, safe_scan_id, safe_assessment_id)
    except ScanNotFoundForIntelligenceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
