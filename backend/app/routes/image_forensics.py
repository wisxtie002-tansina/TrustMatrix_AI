"""REST API endpoints for Phase 8 Image Forensics Engine."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.schemas.image_forensics import (
    ImageForensicsHealthResponse,
    ImageForensicsResponse,
)
from app.services.image_forensics import (
    ALLOWED_ARTIFACT_NAMES,
    CorruptedImageForForensicsError,
    ImageForensicsProcessingError,
    ScanNotFoundForImageForensicsError,
    UnsupportedImageForForensicsError,
    execute_image_forensics,
    get_image_forensics_health,
    get_image_forensics_run,
    get_latest_image_forensics,
    resolve_image_forensic_artifact,
)

router = APIRouter(prefix="/api/v1", tags=["Image Forensics"])


@router.get("/image-forensics/health", response_model=ImageForensicsHealthResponse)
def image_forensics_health_endpoint() -> dict:
    """Return available image forensic capabilities, dependency versions, and model adapter status."""
    settings = get_settings()
    return get_image_forensics_health(settings=settings)


@router.post(
    "/scans/{scan_id}/image-forensics",
    response_model=ImageForensicsResponse,
)
def run_scan_image_forensics_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Execute read-only Phase 8 image forensics on `scan_id` and persist evidence in MongoDB."""
    settings = get_settings()
    try:
        return execute_image_forensics(
            db=db,
            scan_id=scan_id,
            storage_root=settings.storage_dir,
            settings=settings,
        )
    except ScanNotFoundForImageForensicsError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except (UnsupportedImageForForensicsError, CorruptedImageForForensicsError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    except ImageForensicsProcessingError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc


@router.get(
    "/scans/{scan_id}/image-forensics",
    response_model=ImageForensicsResponse,
)
def get_scan_image_forensics_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Retrieve the latest stored Phase 8 image forensics results and run history for `scan_id`."""
    try:
        return get_latest_image_forensics(db=db, scan_id=scan_id)
    except ScanNotFoundForImageForensicsError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get(
    "/scans/{scan_id}/image-forensics/artifacts/{artifact_name}",
)
def get_scan_image_forensics_artifact_endpoint(
    scan_id: str,
    artifact_name: str,
    run_id: str | None = Query(default=None),
    db: Database = Depends(get_database),
) -> FileResponse:
    """Stream a confined PNG forensic visualization artifact without exposing storage paths."""
    if artifact_name not in ALLOWED_ARTIFACT_NAMES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Artifact must be one of: {', '.join(sorted(ALLOWED_ARTIFACT_NAMES))}.",
        )

    settings = get_settings()
    resolved = resolve_image_forensic_artifact(
        db=db,
        scan_id=scan_id,
        artifact_name=artifact_name,
        run_id=run_id,
        storage_root=settings.storage_dir,
    )
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Image forensic visualization '{artifact_name}' is not available for scan '{scan_id}'.",
        )

    safe_path, media_type = resolved
    return FileResponse(
        path=safe_path,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/scans/{scan_id}/image-forensics/{run_id}",
    response_model=ImageForensicsResponse,
)
def get_scan_image_forensics_by_run_endpoint(
    scan_id: str,
    run_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Retrieve a specific historical Phase 8 image forensic run (`run_id`)."""
    try:
        return get_image_forensics_run(db=db, scan_id=scan_id, run_id=run_id)
    except ScanNotFoundForImageForensicsError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
