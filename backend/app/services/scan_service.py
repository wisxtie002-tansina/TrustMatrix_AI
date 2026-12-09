"""Synchronous MongoDB CRUD, upload persistence, text submission, and safe file cleanup."""

from datetime import datetime, timezone
from pathlib import Path
import uuid

from pymongo import DESCENDING, ReturnDocument
from pymongo.database import Database

from app.config import get_settings
from app.schemas.scan import (
    InputType,
    ScanCreate,
    ScanStatus,
    ScanUpdate,
    UploadSource,
)
from app.services.file_processing import (
    FileValidationError,
    preprocess_uploaded_image,
    resolve_safe_storage_path,
    safe_delete_stored_file,
    save_text_utf8,
    save_uploaded_bytes,
    validate_uploaded_file,
)

SCAN_PROJECTION = {"_id": False}
UPDATABLE_FIELDS = frozenset(
    {"original_filename", "status", "risk_score", "confidence_level"}
)
PREVIEWABLE_IMAGE_MIMES = frozenset({"image/jpeg", "image/png"})


def _attach_file_summaries(db: Database, scans: list[dict]) -> list[dict]:
    """Attach safe `size_bytes` and `sha256` fields from `scan_files` when present."""
    if not scans:
        return scans

    scan_ids = [item["scan_id"] for item in scans if "scan_id" in item]
    if not scan_ids:
        return scans

    file_docs = db["scan_files"].find(
        {"scan_id": {"$in": scan_ids}},
        {"_id": False, "scan_id": True, "size_bytes": True, "sha256": True},
    )
    by_scan_id: dict[str, dict] = {}
    for fdoc in file_docs:
        sid = fdoc.get("scan_id")
        if sid and sid not in by_scan_id:
            by_scan_id[sid] = fdoc

    for item in scans:
        fdoc = by_scan_id.get(item["scan_id"])
        item["size_bytes"] = fdoc.get("size_bytes") if fdoc else None
        item["sha256"] = fdoc.get("sha256") if fdoc else None
        item.setdefault("ocr_status", "not_started")
        item.setdefault("ocr_completed_at", None)
        item.setdefault("ocr_error", None)
        item.setdefault("forensics_status", "not_started")
        item.setdefault("forensics_latest_run_id", None)
        item.setdefault("forensics_completed_at", None)
        item.setdefault("forensics_error", None)
        item.setdefault("text_detection_status", "not_started")
        item.setdefault("text_detection_latest_run_id", None)
        item.setdefault("text_detection_completed_at", None)
        item.setdefault("text_detection_error", None)
        item.setdefault("image_forensics_status", "not_started")
        item.setdefault("image_forensics_latest_run_id", None)
        item.setdefault("image_forensics_completed_at", None)
        item.setdefault("image_forensics_error", None)

    return scans


def create_scan(db: Database, payload: ScanCreate) -> dict:
    """Create a new scan record in the `scans` collection."""
    now = datetime.now(timezone.utc)
    document = {
        "scan_id": str(uuid.uuid4()),
        "input_type": payload.input_type.value,
        "original_filename": payload.original_filename,
        "status": payload.status.value,
        "risk_score": payload.risk_score,
        "confidence_level": (
            payload.confidence_level.value if payload.confidence_level else None
        ),
        "ocr_status": "not_started",
        "ocr_completed_at": None,
        "ocr_error": None,
        "forensics_status": "not_started",
        "forensics_latest_run_id": None,
        "forensics_completed_at": None,
        "forensics_error": None,
        "text_detection_status": "not_started",
        "text_detection_latest_run_id": None,
        "text_detection_completed_at": None,
        "text_detection_error": None,
        "image_forensics_status": "not_started",
        "image_forensics_latest_run_id": None,
        "image_forensics_completed_at": None,
        "image_forensics_error": None,
        "created_at": now,
        "updated_at": now,
    }
    db["scans"].insert_one(document)
    document.pop("_id", None)
    document["size_bytes"] = None
    document["sha256"] = None
    return document


def list_scans(
    db: Database,
    skip: int = 0,
    limit: int = 50,
    status: ScanStatus | None = None,
    input_type: InputType | None = None,
) -> dict:
    """Return paginated scan records sorted by newest first."""
    query: dict[str, str] = {}
    if status is not None:
        query["status"] = status.value
    if input_type is not None:
        query["input_type"] = input_type.value

    collection = db["scans"]
    total = collection.count_documents(query)
    cursor = (
        collection.find(query, SCAN_PROJECTION)
        .sort("created_at", DESCENDING)
        .skip(skip)
        .limit(limit)
    )
    items = _attach_file_summaries(db, list(cursor))
    return {
        "scans": items,
        "total": total,
        "skip": skip,
        "limit": limit,
    }


def get_scan_by_id(db: Database, scan_id: str) -> dict | None:
    """Fetch a single scan record by its public UUID `scan_id`."""
    scan = db["scans"].find_one({"scan_id": scan_id}, SCAN_PROJECTION)
    if scan is None:
        return None
    _attach_file_summaries(db, [scan])
    return scan


def update_scan(db: Database, scan_id: str, payload: ScanUpdate) -> dict | None:
    """Update only explicitly allowlisted scan fields and refresh `updated_at`."""
    raw_updates = payload.model_dump(exclude_unset=True)
    update_fields: dict[str, object] = {}

    for key, value in raw_updates.items():
        if key not in UPDATABLE_FIELDS:
            continue
        if hasattr(value, "value"):
            update_fields[key] = value.value
        else:
            update_fields[key] = value

    update_fields["updated_at"] = datetime.now(timezone.utc)

    updated = db["scans"].find_one_and_update(
        {"scan_id": scan_id},
        {"$set": update_fields},
        projection=SCAN_PROJECTION,
        return_document=ReturnDocument.AFTER,
    )
    if updated is not None:
        _attach_file_summaries(db, [updated])
    return updated


def delete_scan(
    db: Database, scan_id: str, storage_root: Path | None = None
) -> bool:
    """Delete a scan record, its file metadata, and confined stored files."""
    root = storage_root if storage_root is not None else get_settings().storage_dir
    file_docs = list(
        db["scan_files"].find(
            {"scan_id": scan_id},
            {
                "_id": False,
                "relative_storage_path": True,
                "processed_relative_path": True,
            },
        )
    )
    forensic_artifact_docs = list(
        db["detection_results"].find(
            {"scan_id": scan_id, "module": "image_forensics"},
            {"_id": False, "artifacts": True},
        )
    )

    result = db["scans"].delete_one({"scan_id": scan_id})
    if result.deleted_count != 1:
        return False

    db["scan_files"].delete_many({"scan_id": scan_id})
    db["ocr_results"].delete_many({"scan_id": scan_id})
    db["evidence"].delete_many({"scan_id": scan_id})
    db["page_analyses"].delete_many({"scan_id": scan_id})
    db["detection_results"].delete_many({"scan_id": scan_id})
    db["reports"].delete_many({"scan_id": scan_id})
    db["barcode_analyses"].delete_many({"scan_id": scan_id})
    db["qr_analyses"].delete_many({"scan_id": scan_id})

    for fdoc in file_docs:
        safe_delete_stored_file(root, fdoc.get("relative_storage_path"))
        safe_delete_stored_file(root, fdoc.get("processed_relative_path"))

    for adoc in forensic_artifact_docs:
        artifacts = adoc.get("artifacts")
        if isinstance(artifacts, dict):
            for info in artifacts.values():
                if isinstance(info, dict):
                    safe_delete_stored_file(root, info.get("relative_storage_path"))

    return True


def create_uploaded_scan(
    db: Database,
    raw_filename: str | None,
    declared_content_type: str | None,
    data: bytes,
    source: UploadSource,
    storage_root: Path | None = None,
    max_size_bytes: int | None = None,
) -> dict:
    """Validate an uploaded file, store it safely, run image preprocessing if applicable, and persist to MongoDB."""
    settings = get_settings()
    root = storage_root if storage_root is not None else settings.storage_dir
    size_limit = (
        max_size_bytes
        if max_size_bytes is not None
        else settings.max_upload_size_bytes
    )

    validated = validate_uploaded_file(
        raw_filename=raw_filename,
        declared_content_type=declared_content_type,
        data=data,
        max_size_bytes=size_limit,
    )

    stored = save_uploaded_bytes(
        data=data,
        extension=validated.extension,
        storage_root=root,
    )

    preproc_public: dict | None = None
    processed_rel_path: str | None = None
    if validated.input_type == InputType.image:
        preproc = preprocess_uploaded_image(
            image_bytes=data,
            file_id=stored.file_id,
            extension=validated.extension,
            source=source.value,
            storage_root=root,
        )
        preprocessing_status = preproc.status
        processed_rel_path = preproc.processed_relative_path
        preproc_public = preproc.to_public_dict()
    else:
        preprocessing_status = "not_applicable"

    scan_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    scan_doc = {
        "scan_id": scan_id,
        "input_type": validated.input_type.value,
        "original_filename": validated.sanitized_filename,
        "status": ScanStatus.queued.value,
        "risk_score": None,
        "confidence_level": None,
        "ocr_status": "not_started",
        "ocr_completed_at": None,
        "ocr_error": None,
        "forensics_status": "not_started",
        "forensics_latest_run_id": None,
        "forensics_completed_at": None,
        "forensics_error": None,
        "text_detection_status": "not_started",
        "text_detection_latest_run_id": None,
        "text_detection_completed_at": None,
        "text_detection_error": None,
        "image_forensics_status": "not_started",
        "image_forensics_latest_run_id": None,
        "image_forensics_completed_at": None,
        "image_forensics_error": None,
        "created_at": now,
        "updated_at": now,
    }

    scan_file_doc = {
        "file_id": stored.file_id,
        "scan_id": scan_id,
        "original_filename": validated.sanitized_filename,
        "stored_filename": stored.stored_filename,
        "relative_storage_path": stored.relative_storage_path,
        "processed_relative_path": processed_rel_path,
        "extension": validated.extension,
        "detected_content_type": validated.detected_content_type,
        "size_bytes": stored.size_bytes,
        "sha256": stored.sha256,
        "source": source.value,
        "created_at": now,
        "preprocessing_status": preprocessing_status,
        "preprocessing_details": preproc_public,
    }

    scan_inserted = False
    try:
        db["scans"].insert_one(scan_doc)
        scan_inserted = True
        db["scan_files"].insert_one(scan_file_doc)
    except Exception:
        if scan_inserted:
            try:
                db["scans"].delete_one({"scan_id": scan_id})
            except Exception:
                pass
        safe_delete_stored_file(root, stored.relative_storage_path)
        safe_delete_stored_file(root, processed_rel_path)
        raise

    has_original_preview = validated.detected_content_type in PREVIEWABLE_IMAGE_MIMES
    has_processed_preview = bool(processed_rel_path)

    default_msg = (
        "Your document has been securely received. AI and OCR analysis will be available in subsequent processing stages."
        if validated.input_type == InputType.document
        else "Image securely received and preprocessed copy prepared. Forensic analysis will be available in subsequent stages."
    )

    return {
        "scan_id": scan_id,
        "file_id": stored.file_id,
        "input_type": validated.input_type.value,
        "original_filename": validated.sanitized_filename,
        "extension": validated.extension,
        "detected_content_type": validated.detected_content_type,
        "size_bytes": stored.size_bytes,
        "sha256": stored.sha256,
        "source": source.value,
        "status": ScanStatus.queued.value,
        "preprocessing_status": preprocessing_status,
        "preprocessing_details": preproc_public,
        "has_original_preview": has_original_preview,
        "has_processed_preview": has_processed_preview,
        "ocr_status": "not_started",
        "forensics_status": "not_started",
        "text_detection_status": "not_started",
        "image_forensics_status": "not_started",
        "created_at": now,
        "message": default_msg,
    }


def create_text_scan(
    db: Database,
    raw_text: str,
    storage_root: Path | None = None,
    max_text_chars: int | None = None,
) -> dict:
    """Validate Bangla/English text, store UTF-8 file in `storage/texts/`, and persist metadata."""
    settings = get_settings()
    root = storage_root if storage_root is not None else settings.storage_dir
    char_limit = (
        max_text_chars if max_text_chars is not None else settings.max_text_chars
    )

    if "\x00" in raw_text:
        raise FileValidationError(
            "Text input contains invalid null characters.", status_code=400
        )

    try:
        raw_text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise FileValidationError(
            "Text input contains invalid UTF-8 sequences.", status_code=400
        ) from exc

    trimmed = raw_text.strip(" \t\n\r\u00ad\ufeff\u200b\u200c\u200d\u200e\u200f\u2060")
    if not trimmed:
        raise FileValidationError(
            "Text input cannot be empty or whitespace only.", status_code=400
        )

    if len(raw_text) > char_limit:
        raise FileValidationError(
            f"Text input exceeds the maximum limit of {char_limit:,} characters.",
            status_code=413,
        )

    character_count = len(raw_text)
    word_count = len(trimmed.split())

    stored = save_text_utf8(raw_text, storage_root=root)

    scan_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    display_filename = "pasted_text.txt"

    scan_doc = {
        "scan_id": scan_id,
        "input_type": InputType.text.value,
        "original_filename": display_filename,
        "status": ScanStatus.queued.value,
        "risk_score": None,
        "confidence_level": None,
        "ocr_status": "not_started",
        "ocr_completed_at": None,
        "ocr_error": None,
        "forensics_status": "not_started",
        "forensics_latest_run_id": None,
        "forensics_completed_at": None,
        "forensics_error": None,
        "text_detection_status": "not_started",
        "text_detection_latest_run_id": None,
        "text_detection_completed_at": None,
        "text_detection_error": None,
        "image_forensics_status": "not_started",
        "image_forensics_latest_run_id": None,
        "image_forensics_completed_at": None,
        "image_forensics_error": None,
        "created_at": now,
        "updated_at": now,
    }

    scan_file_doc = {
        "file_id": stored.file_id,
        "scan_id": scan_id,
        "original_filename": display_filename,
        "stored_filename": stored.stored_filename,
        "relative_storage_path": stored.relative_storage_path,
        "processed_relative_path": None,
        "extension": ".txt",
        "detected_content_type": "text/plain; charset=utf-8",
        "size_bytes": stored.size_bytes,
        "sha256": stored.sha256,
        "source": "paste",
        "character_count": character_count,
        "word_count": word_count,
        "created_at": now,
        "preprocessing_status": "not_applicable",
        "preprocessing_details": None,
    }

    scan_inserted = False
    try:
        db["scans"].insert_one(scan_doc)
        scan_inserted = True
        db["scan_files"].insert_one(scan_file_doc)
    except Exception:
        if scan_inserted:
            try:
                db["scans"].delete_one({"scan_id": scan_id})
            except Exception:
                pass
        safe_delete_stored_file(root, stored.relative_storage_path)
        raise

    return {
        "scan_id": scan_id,
        "file_id": stored.file_id,
        "input_type": InputType.text.value,
        "original_filename": display_filename,
        "status": ScanStatus.queued.value,
        "size_bytes": stored.size_bytes,
        "character_count": character_count,
        "word_count": word_count,
        "sha256": stored.sha256,
        "created_at": now,
        "message": "Text received successfully. AI analysis will be enabled in a later phase.",
    }


def get_scan_files_metadata(db: Database, scan_id: str) -> list[dict]:
    """Return safe public `scan_files` metadata for a scan (never exposing filesystem paths)."""
    docs = list(db["scan_files"].find({"scan_id": scan_id}, {"_id": False}))
    safe_items: list[dict] = []

    for doc in docs:
        mime = doc.get("detected_content_type", "")
        has_orig = mime in PREVIEWABLE_IMAGE_MIMES and bool(
            doc.get("relative_storage_path")
        )
        has_proc = bool(doc.get("processed_relative_path"))
        safe_items.append(
            {
                "file_id": doc["file_id"],
                "scan_id": doc["scan_id"],
                "original_filename": doc["original_filename"],
                "extension": doc["extension"],
                "detected_content_type": mime,
                "size_bytes": doc["size_bytes"],
                "sha256": doc["sha256"],
                "source": doc["source"],
                "preprocessing_status": doc.get("preprocessing_status", "not_applicable"),
                "preprocessing_details": doc.get("preprocessing_details"),
                "character_count": doc.get("character_count"),
                "word_count": doc.get("word_count"),
                "has_original_preview": has_orig,
                "has_processed_preview": has_proc,
                "created_at": doc["created_at"],
            }
        )

    return safe_items


def resolve_scan_image_preview(
    db: Database,
    scan_id: str,
    variant: str,
    storage_root: Path | None = None,
) -> tuple[Path, str] | None:
    """Resolve a confined on-disk image path and MIME type for safe original/processed preview."""
    if variant not in {"original", "processed"}:
        return None

    doc = db["scan_files"].find_one({"scan_id": scan_id}, {"_id": False})
    if doc is None:
        return None

    mime = doc.get("detected_content_type", "")
    if mime not in PREVIEWABLE_IMAGE_MIMES:
        return None

    rel_path = (
        doc.get("relative_storage_path")
        if variant == "original"
        else doc.get("processed_relative_path")
    )
    if not rel_path:
        return None

    root = storage_root if storage_root is not None else get_settings().storage_dir
    try:
        safe_path = resolve_safe_storage_path(root, rel_path)
    except ValueError:
        return None

    if not safe_path.exists() or not safe_path.is_file():
        return None

    preview_mime = (
        "image/png" if safe_path.suffix.lower() == ".png" else "image/jpeg"
    )
    return safe_path, preview_mime


def get_dashboard_summary(db: Database) -> dict:
    """Aggregate real dashboard counts and activity from the `scans` collection.

    Records with `risk_score` equal to None are counted in `unscored_scans` and
    are never classified as low, medium, or high risk.
    """
    collection = db["scans"]

    total_scans = collection.count_documents({})
    low_risk = collection.count_documents(
        {"risk_score": {"$ne": None, "$gte": 0, "$lt": 30}}
    )
    medium_risk = collection.count_documents(
        {"risk_score": {"$ne": None, "$gte": 30, "$lt": 60}}
    )
    high_risk = collection.count_documents(
        {"risk_score": {"$ne": None, "$gte": 60, "$lte": 100}}
    )
    unscored_scans = collection.count_documents({"risk_score": None})

    recent_scans = _attach_file_summaries(
        db,
        list(
            collection.find({}, SCAN_PROJECTION)
            .sort("created_at", DESCENDING)
            .limit(5)
        ),
    )

    activity_pipeline = [
        {"$match": {"created_at": {"$type": "date"}}},
        {
            "$group": {
                "_id": {
                    "$dateToString": {"format": "%Y-%m-%d", "date": "$created_at"}
                },
                "count": {"$sum": 1},
            }
        },
        {"$sort": {"_id": -1}},
        {"$limit": 14},
        {"$sort": {"_id": 1}},
    ]
    scan_activity = [
        {"date": item["_id"], "count": item["count"]}
        for item in collection.aggregate(activity_pipeline)
    ]

    type_pipeline = [
        {"$match": {"input_type": {"$type": "string"}}},
        {"$group": {"_id": "$input_type", "count": {"$sum": 1}}},
        {"$sort": {"count": -1, "_id": 1}},
    ]
    input_type_breakdown = [
        {"input_type": item["_id"], "count": item["count"]}
        for item in collection.aggregate(type_pipeline)
    ]

    return {
        "total_scans": total_scans,
        "low_risk": low_risk,
        "medium_risk": medium_risk,
        "high_risk": high_risk,
        "unscored_scans": unscored_scans,
        "recent_scans": recent_scans,
        "scan_activity": scan_activity,
        "input_type_breakdown": input_type_breakdown,
    }
