"""REST CRUD, secure file upload, pasted-text submission, and preview endpoints for scans."""

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.schemas.scan import (
    InputType,
    ScanCreate,
    ScanDeleteResponse,
    ScanFileMetadataResponse,
    ScanListResponse,
    ScanResponse,
    ScanStatus,
    ScanUpdate,
    ScanUploadResponse,
    TextScanCreate,
    TextScanResponse,
    UploadSource,
)
from app.services import scan_service
from app.services.file_processing import FileValidationError

router = APIRouter(prefix="/api/v1/scans", tags=["Scans"])

READ_CHUNK_BYTES = 65_536


def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an uploaded stream in bounded chunks to reject oversized files early."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = upload.file.read(READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            max_mb = round(max_bytes / (1024 * 1024), 1)
            raise FileValidationError(
                f"File exceeds the maximum allowed upload size of {max_mb:g} MB.",
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post(
    "/upload",
    response_model=ScanUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_scan_file_endpoint(
    file: UploadFile = File(...),
    source: UploadSource = Form(default=UploadSource.upload),
    db: Database = Depends(get_database),
) -> dict:
    """Validate and securely store an uploaded document, screenshot, or camera image."""
    settings = get_settings()
    try:
        raw_bytes = _read_upload_bounded(file, settings.max_upload_size_bytes)
        return scan_service.create_uploaded_scan(
            db=db,
            raw_filename=file.filename,
            declared_content_type=file.content_type,
            data=raw_bytes,
            source=source,
            storage_root=settings.storage_dir,
            max_size_bytes=settings.max_upload_size_bytes,
        )
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Secure file storage failed. Check available disk space and permissions.",
        ) from exc
    finally:
        try:
            file.file.close()
        except Exception:
            pass


@router.post(
    "/text",
    response_model=TextScanResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_text_scan_endpoint(
    payload: TextScanCreate,
    db: Database = Depends(get_database),
) -> dict:
    """Validate and securely store pasted Bangla, English, or mixed-language text."""
    settings = get_settings()
    try:
        return scan_service.create_text_scan(
            db=db,
            raw_text=payload.text,
            storage_root=settings.storage_dir,
            max_text_chars=settings.max_text_chars,
        )
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Secure text storage failed. Check available disk space and permissions.",
        ) from exc


@router.post("", response_model=ScanResponse, status_code=status.HTTP_201_CREATED)
def create_scan_endpoint(
    payload: ScanCreate,
    db: Database = Depends(get_database),
) -> dict:
    """Create a new scan record."""
    return scan_service.create_scan(db, payload)


@router.get("", response_model=ScanListResponse)
def list_scans_endpoint(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    status_filter: ScanStatus | None = Query(default=None, alias="status"),
    input_type: InputType | None = Query(default=None),
    db: Database = Depends(get_database),
) -> dict:
    """List scan records with optional pagination and filters."""
    return scan_service.list_scans(
        db=db,
        skip=skip,
        limit=limit,
        status=status_filter,
        input_type=input_type,
    )


@router.get("/{scan_id}/files", response_model=list[ScanFileMetadataResponse])
def get_scan_files_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> list[dict]:
    """Fetch safe public file metadata associated with `scan_id`."""
    scan = scan_service.get_scan_by_id(db, scan_id)
    if scan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scan '{scan_id}' not found.",
        )
    return scan_service.get_scan_files_metadata(db, scan_id)


@router.get("/{scan_id}/preview/{variant}")
def get_scan_image_preview_endpoint(
    scan_id: str,
    variant: str,
    db: Database = Depends(get_database),
) -> FileResponse:
    """Stream a confined `original` or `processed` image preview without exposing disk paths."""
    if variant not in {"original", "processed"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Preview variant must be 'original' or 'processed'.",
        )

    resolved = scan_service.resolve_scan_image_preview(db, scan_id, variant)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Image preview '{variant}' is not available for scan '{scan_id}'.",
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


@router.get("/{scan_id}", response_model=ScanResponse)
def get_scan_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Fetch a single scan record by `scan_id`."""
    scan = scan_service.get_scan_by_id(db, scan_id)
    if scan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scan '{scan_id}' not found.",
        )
    return scan


@router.patch("/{scan_id}", response_model=ScanResponse)
def update_scan_endpoint(
    scan_id: str,
    payload: ScanUpdate,
    db: Database = Depends(get_database),
) -> dict:
    """Partially update an existing scan record."""
    updated = scan_service.update_scan(db, scan_id, payload)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scan '{scan_id}' not found.",
        )
    return updated


@router.delete("/{scan_id}", response_model=ScanDeleteResponse)
def delete_scan_endpoint(
    scan_id: str,
    db: Database = Depends(get_database),
) -> dict:
    """Delete an existing scan record, its file metadata, and associated stored files."""
    deleted = scan_service.delete_scan(db, scan_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scan '{scan_id}' not found.",
        )
    return {"message": "Scan deleted successfully.", "scan_id": scan_id}
