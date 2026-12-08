"""REST API endpoints for Phase 7 / 7.2 Bangla & English AI Text Detection."""

import logging

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.config import get_settings
from app.database import get_database
from app.schemas.text_detection import (
    TextDetectionHealthResponse,
    TextDetectionResponse,
    TextDetectionRunRequest,
)
from app.services.text_detection import (
    EmptyTextForDetectionError,
    ScanNotFoundForTextDetectionError,
    SensitiveContentLogFilter,
    TextInputTooLargeError,
    UnsupportedLanguageTextError,
    UnsupportedScanForTextDetectionError,
    execute_scan_text_detection,
    get_latest_text_detection,
    get_text_detection_health,
    get_text_detection_run,
)

logger = logging.getLogger(__name__)
if not any(isinstance(flt, SensitiveContentLogFilter) for flt in logger.filters):
    logger.addFilter(SensitiveContentLogFilter())

router = APIRouter(prefix="/api/v1", tags=["Text Detection"])

MAX_IDENTIFIER_CHARS = 128


def _validate_identifier(raw_id: str, label: str) -> str:
    """Validate path identifiers without echoing untrusted control characters."""
    cleaned = (raw_id or "").strip()
    if (
        not cleaned
        or len(cleaned) > MAX_IDENTIFIER_CHARS
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} parameter.",
        )
    return cleaned


@router.get("/text-detection/health", response_model=TextDetectionHealthResponse)
def text_detection_health_endpoint() -> dict:
    """Return honest Phase 7.2 model availability, integrity, monitoring, and feature status."""
    settings = get_settings()
    return get_text_detection_health(settings=settings)


@router.post(
    "/scans/{scan_id}/text-detection",
    response_model=TextDetectionResponse,
)
def run_scan_text_detection_endpoint(
    scan_id: str,
    payload: TextDetectionRunRequest = Body(default_factory=TextDetectionRunRequest),
    db: Database = Depends(get_database),
) -> dict:
    """Execute Bangla/English/Mixed AI text detection on `scan_id` and persist evidence in MongoDB."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    settings = get_settings()
    try:
        return execute_scan_text_detection(
            db=db,
            scan_id=safe_scan_id,
            text_source=payload.text_source.value,
            ocr_page_numbers=payload.ocr_page_numbers,
            storage_root=settings.storage_dir,
            settings=settings,
        )
    except ScanNotFoundForTextDetectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except TextInputTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)
        ) from exc
    except UnsupportedLanguageTextError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except (UnsupportedScanForTextDetectionError, EmptyTextForDetectionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except PyMongoError:
        raise
    except Exception as exc:
        logger.error(
            "Unexpected text detection failure for scan=%s (%s).",
            safe_scan_id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AI text detection encountered an unexpected internal error. Please retry.",
        ) from exc


@router.get(
    "/scans/{scan_id}/text-detection",
    response_model=TextDetectionResponse,
)
def get_scan_text_detection_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Retrieve the latest stored AI text detection run and historical run list for `scan_id`."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    try:
        return get_latest_text_detection(db=db, scan_id=safe_scan_id)
    except ScanNotFoundForTextDetectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except PyMongoError:
        raise


@router.get(
    "/scans/{scan_id}/text-detection/{detection_run_id}",
    response_model=TextDetectionResponse,
)
def get_scan_text_detection_by_run_endpoint(
    scan_id: str,
    detection_run_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Retrieve a specific historical Phase 7 detection run (`detection_run_id`)."""
    safe_scan_id = _validate_identifier(scan_id, "scan_id")
    safe_run_id = _validate_identifier(detection_run_id, "detection_run_id")
    try:
        return get_text_detection_run(
            db=db,
            scan_id=safe_scan_id,
            detection_run_id=safe_run_id,
        )
    except ScanNotFoundForTextDetectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except PyMongoError:
        raise
