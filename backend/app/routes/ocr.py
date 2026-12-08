"""REST endpoints for OCR engine diagnostics, triggering scan OCR, and fetching page-wise results."""

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.schemas.ocr import (
    OCRHealthResponse,
    OCRRunRequest,
    ScanOCRSummaryResponse,
)
from app.services.ocr import (
    OCREngineUnavailableError,
    OCRInputError,
    PDFPageLimitError,
    ScanNotFoundForOCRError,
    UnsupportedScanTypeForOCRError,
    execute_scan_ocr,
    get_ocr_engine_health,
    get_scan_ocr_results,
)

router = APIRouter(prefix="/api/v1", tags=["OCR"])


@router.get("/ocr/health", response_model=OCRHealthResponse)
def ocr_health_endpoint() -> dict:
    """Return Tesseract availability, traineddata language model status, and handwriting status."""
    settings = get_settings()
    return get_ocr_engine_health(settings)


@router.post(
    "/scans/{scan_id}/ocr",
    response_model=ScanOCRSummaryResponse,
)
def run_scan_ocr_endpoint(
    scan_id: str,
    payload: OCRRunRequest = Body(default_factory=OCRRunRequest),
    db: Database = Depends(get_database),
) -> dict:
    """Run Bangla/English OCR or native document extraction for `scan_id`."""
    settings = get_settings()
    try:
        return execute_scan_ocr(
            db=db,
            scan_id=scan_id,
            language=payload.language.value,
            force_ocr=payload.force_ocr,
            include_handwriting=payload.include_handwriting,
            storage_root=settings.storage_dir,
            settings=settings,
        )
    except ScanNotFoundForOCRError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except UnsupportedScanTypeForOCRError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except PDFPageLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)
        ) from exc
    except OCRInputError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except OCREngineUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get(
    "/scans/{scan_id}/ocr",
    response_model=ScanOCRSummaryResponse,
)
def get_scan_ocr_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Retrieve stored page-wise OCR results and status for `scan_id`."""
    try:
        return get_scan_ocr_results(db=db, scan_id=scan_id)
    except ScanNotFoundForOCRError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
