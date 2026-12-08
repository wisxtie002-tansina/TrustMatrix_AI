"""REST API endpoints for Phase 6 PDF & DOCX Document Forensics."""

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.schemas.forensics import DocumentForensicsResponse, ForensicsHealthResponse
from app.services.forensics import (
    CorruptedDocumentError,
    DocumentPageLimitForensicsError,
    ForensicsDocumentError,
    PasswordProtectedDocumentError,
    ScanNotFoundForForensicsError,
    UnsupportedDocumentForForensicsError,
    execute_document_forensics,
    get_document_forensics_run,
    get_forensics_health,
    get_latest_document_forensics,
)

router = APIRouter(prefix="/api/v1", tags=["Forensics"])


@router.get("/forensics/health", response_model=ForensicsHealthResponse)
def forensics_health_endpoint() -> dict:
    """Return available document forensic analysis capabilities and dependency versions."""
    return get_forensics_health()


@router.post(
    "/scans/{scan_id}/forensics",
    response_model=DocumentForensicsResponse,
)
def run_scan_forensics_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Start a new read-only PDF or DOCX forensic run and persist evidence in MongoDB."""
    settings = get_settings()
    try:
        return execute_document_forensics(
            db=db,
            scan_id=scan_id,
            storage_root=settings.storage_dir,
            settings=settings,
        )
    except ScanNotFoundForForensicsError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except UnsupportedDocumentForForensicsError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except DocumentPageLimitForensicsError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)
        ) from exc
    except PasswordProtectedDocumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except (CorruptedDocumentError, ForensicsDocumentError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.get(
    "/scans/{scan_id}/forensics",
    response_model=DocumentForensicsResponse,
)
def get_scan_forensics_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Retrieve the latest forensic analysis results and historical run list for `scan_id`."""
    try:
        return get_latest_document_forensics(db=db, scan_id=scan_id)
    except ScanNotFoundForForensicsError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get(
    "/scans/{scan_id}/forensics/{run_id}",
    response_model=DocumentForensicsResponse,
)
def get_scan_forensics_by_run_endpoint(
    scan_id: str,
    run_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Retrieve a specific historical forensic run (`run_id`) without altering any runs."""
    try:
        return get_document_forensics_run(db=db, scan_id=scan_id, run_id=run_id)
    except ScanNotFoundForForensicsError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
