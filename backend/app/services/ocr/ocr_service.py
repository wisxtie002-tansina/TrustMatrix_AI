"""Central OCR & native text extraction orchestrator persisted to MongoDB `ocr_results`."""

from datetime import datetime, timezone
import logging
from pathlib import Path
import uuid

from pymongo import ASCENDING
from pymongo.database import Database

from app.config import Settings, get_settings
from app.services.run_persistence import persist_run
from app.services.file_processing import resolve_safe_storage_path
from app.services.ocr.docx_extractor import extract_docx_file
from app.services.ocr.engine_status import OCREngineUnavailableError, get_ocr_engine_health
from app.services.ocr.handwriting_provider import get_handwriting_provider_status
from app.services.ocr.image_ocr import OCRInputError, run_ocr_on_image_file
from app.services.ocr.pdf_ocr import PDFPageLimitError, process_pdf_file
from app.services.ocr.tesseract_provider import resolve_tesseract_language

OCR_PROJECTION = {"_id": False}
SUPPORTED_OCR_EXTENSIONS = frozenset({".pdf", ".docx", ".jpg", ".jpeg", ".png"})
logger = logging.getLogger(__name__)


class ScanNotFoundForOCRError(LookupError):
    """Raised when the requested scan_id or associated file does not exist."""


class UnsupportedScanTypeForOCRError(ValueError):
    """Raised when OCR is triggered on a scan type that does not support file OCR."""


def _mark_scan_ocr_state(
    db: Database,
    scan_id: str,
    ocr_status: str,
    ocr_error: str | None = None,
    completed: bool = False,
    run_id: str | None = None,
) -> None:
    """Update OCR status fields on `scans` without changing overall AI `status`."""
    now = datetime.now(timezone.utc)
    update_fields: dict[str, object] = {
        "ocr_status": ocr_status,
        "ocr_error": ocr_error,
        "updated_at": now,
    }
    if completed:
        update_fields["ocr_completed_at"] = now
    if run_id is not None:
        update_fields["ocr_latest_run_id"] = run_id

    db["scans"].update_one({"scan_id": scan_id}, {"$set": update_fields})


def execute_scan_ocr(
    db: Database,
    scan_id: str,
    language: str = "auto",
    force_ocr: bool = False,
    include_handwriting: bool = False,
    storage_root: Path | None = None,
    settings: Settings | None = None,
) -> dict:
    """Run OCR or native text extraction for a stored scan and save page-wise records in MongoDB."""
    cfg = settings if settings is not None else get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir

    # Validate language option upfront
    resolve_tesseract_language(language)

    scan = db["scans"].find_one({"scan_id": scan_id}, {"_id": False})
    if scan is None:
        raise ScanNotFoundForOCRError(f"Scan '{scan_id}' not found.")

    if scan.get("input_type") == "text":
        raise UnsupportedScanTypeForOCRError(
            "Pasted text scans already contain UTF-8 text and do not require OCR."
        )

    file_doc = db["scan_files"].find_one({"scan_id": scan_id}, {"_id": False})
    if file_doc is None:
        raise ScanNotFoundForOCRError(
            f"No stored file metadata found for scan '{scan_id}'."
        )

    extension = str(file_doc.get("extension", "")).lower()
    if extension not in SUPPORTED_OCR_EXTENSIONS:
        raise UnsupportedScanTypeForOCRError(
            f"File extension '{extension}' is not supported by the OCR & text extraction service."
        )

    rel_path = file_doc.get("relative_storage_path")
    try:
        file_path = resolve_safe_storage_path(root, str(rel_path or ""))
    except ValueError as exc:
        raise ScanNotFoundForOCRError("Stored file path is invalid or inaccessible.") from exc

    if not file_path.is_file():
        raise ScanNotFoundForOCRError(
            "Stored physical file could not be found on disk."
        )

    _mark_scan_ocr_state(db, scan_id, ocr_status="processing", ocr_error=None)

    handwriting_notice: str | None = None
    if include_handwriting:
        hw_status = get_handwriting_provider_status(cfg)
        if not hw_status["available"]:
            handwriting_notice = (
                "Handwriting OCR is experimental and not configured. "
                "Output below comes from printed-text / native extraction only."
            )

    try:
        if extension in {".jpg", ".jpeg", ".png"}:
            raw_pages = run_ocr_on_image_file(
                image_path=file_path,
                language=language,
                settings=cfg,
            )
        elif extension == ".pdf":
            raw_pages = process_pdf_file(
                pdf_path=file_path,
                language=language,
                force_ocr=force_ocr,
                settings=cfg,
            )
        else:
            raw_pages = extract_docx_file(
                docx_path=file_path,
                language=language,
                force_ocr=force_ocr,
                settings=cfg,
            )
    except (OCREngineUnavailableError, OCRInputError, PDFPageLimitError) as exc:
        _mark_scan_ocr_state(
            db, scan_id, ocr_status="failed", ocr_error=str(exc), completed=False
        )
        raise
    except Exception as exc:
        _mark_scan_ocr_state(
            db,
            scan_id,
            ocr_status="failed",
            ocr_error="Unexpected OCR processing failure.",
            completed=False,
        )
        raise OCRInputError("Unexpected error during OCR processing.") from exc

    ocr_run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    docs_to_insert: list[dict] = []

    non_empty_pages = 0
    for page_data in raw_pages:
        page_warnings = list(page_data.get("warnings", []))
        if handwriting_notice and page_data["page_number"] == 1:
            page_warnings.insert(0, handwriting_notice)

        if page_data.get("word_count", 0) > 0:
            non_empty_pages += 1

        doc_record = {
            "ocr_id": str(uuid.uuid4()),
            "scan_id": scan_id,
            "ocr_run_id": ocr_run_id,
            "ocr_pending": True,
            "page_number": page_data["page_number"],
            "extraction_method": page_data["extraction_method"],
            "engine": page_data["engine"],
            "engine_version": page_data["engine_version"],
            "language_requested": page_data["language_requested"],
            "language_detected": page_data["language_detected"],
            "script_label": page_data.get("script_label", "Unknown"),
            "extracted_text": page_data["extracted_text"],
            "word_count": page_data["word_count"],
            "mean_word_confidence": page_data["mean_word_confidence"],
            "confidence_band": page_data.get("confidence_band"),
            "confidence_type": page_data["confidence_type"],
            "blocks": page_data["blocks"],
            "low_quality_lines": page_data.get("low_quality_lines", []),
            "page_width": page_data["page_width"],
            "page_height": page_data["page_height"],
            "processing_time_ms": page_data["processing_time_ms"],
            "warnings": page_warnings,
            "created_at": now,
        }
        docs_to_insert.append(doc_record)

    final_status = (
        "completed"
        if non_empty_pages == len(docs_to_insert) or len(docs_to_insert) == 1
        else ("partial" if non_empty_pages > 0 else "completed")
    )
    # Publish a complete run by atomically switching the scan pointer. Readers never
    # see staged/partial pages, and failed inserts cannot destroy the previous run.
    previous_ids = [p["_id"] for p in db["ocr_results"].find({"scan_id": scan_id}, {"_id": True})]
    with persist_run(
        db, scan_id=scan_id, run_id=ocr_run_id, collections=("ocr_results",),
        status_field="ocr_status", error_field="ocr_error", run_field="ocr_run_id",
    ):
        if docs_to_insert:
            db["ocr_results"].insert_many(docs_to_insert)
            for item in docs_to_insert:
                item.pop("_id", None)
        _mark_scan_ocr_state(
            db, scan_id, ocr_status=final_status, ocr_error=None, completed=True,
            run_id=ocr_run_id,
        )
    # Cleanup is post-commit and bounded to records observed before this run.
    if previous_ids:
        try:
            db["ocr_results"].delete_many({"scan_id": scan_id, "_id": {"$in": previous_ids}})
        except Exception as exc:
            logger.warning("Previous OCR cleanup unavailable (%s).", type(exc).__name__)

    return build_scan_ocr_summary(
        scan_id=scan_id,
        ocr_status=final_status,
        ocr_completed_at=now,
        ocr_error=None,
        pages=docs_to_insert,
    )


def get_stored_ocr_pages(db: Database, scan_id: str, scan: dict | None = None) -> list[dict]:
    """Read only the published run, with support for pre-pointer legacy records."""
    if scan is None:
        scan = db["scans"].find_one({"scan_id": scan_id}, OCR_PROJECTION) or {}
    query = {"scan_id": scan_id}
    if scan.get("ocr_latest_run_id"):
        query["ocr_run_id"] = scan["ocr_latest_run_id"]
    else:
        query["ocr_pending"] = {"$ne": True}
    return list(db["ocr_results"].find(query, OCR_PROJECTION).sort("page_number", ASCENDING))


def get_scan_ocr_results(db: Database, scan_id: str) -> dict:
    """Retrieve stored page-wise OCR results and scan OCR status from MongoDB."""
    scan = db["scans"].find_one({"scan_id": scan_id}, {"_id": False})
    if scan is None:
        raise ScanNotFoundForOCRError(f"Scan '{scan_id}' not found.")

    pages = get_stored_ocr_pages(db, scan_id, scan)
    ocr_status = scan.get("ocr_status") or ("completed" if pages else "not_started")
    return build_scan_ocr_summary(
        scan_id=scan_id,
        ocr_status=ocr_status,
        ocr_completed_at=scan.get("ocr_completed_at"),
        ocr_error=scan.get("ocr_error"),
        pages=pages,
    )


def build_scan_ocr_summary(
    scan_id: str,
    ocr_status: str,
    ocr_completed_at: datetime | None,
    ocr_error: str | None,
    pages: list[dict],
) -> dict:
    """Aggregate page-wise OCR records into a clean frontend-ready response."""
    total_words = sum(int(p.get("word_count", 0)) for p in pages)
    total_time_ms = sum(int(p.get("processing_time_ms", 0)) for p in pages)
    combined_text = "\n\n".join(
        p.get("extracted_text", "") for p in pages if p.get("extracted_text")
    )

    scored_pages = [
        float(p["mean_word_confidence"])
        for p in pages
        if p.get("mean_word_confidence") is not None
    ]
    overall_conf = (
        round(sum(scored_pages) / len(scored_pages), 2) if scored_pages else None
    )

    methods = list(
        dict.fromkeys(p.get("extraction_method", "") for p in pages if p.get("extraction_method"))
    )
    detected_langs = list(
        dict.fromkeys(
            p.get("language_detected", "")
            for p in pages
            if p.get("language_detected") and p.get("language_detected") != "unknown"
        )
    )
    if len(detected_langs) > 1 or "bn+en" in detected_langs:
        overall_lang = "bn+en"
    elif len(detected_langs) == 1:
        overall_lang = detected_langs[0]
    else:
        overall_lang = "unknown"

    return {
        "scan_id": scan_id,
        "ocr_status": ocr_status,
        "ocr_completed_at": ocr_completed_at,
        "ocr_error": ocr_error,
        "page_count": len(pages),
        "total_word_count": total_words,
        "overall_mean_confidence": overall_conf,
        "extraction_methods": methods,
        "language_detected": overall_lang,
        "combined_text": combined_text,
        "total_processing_time_ms": total_time_ms,
        "pages": pages,
    }


__all__ = [
    "OCREngineUnavailableError",
    "OCRInputError",
    "PDFPageLimitError",
    "ScanNotFoundForOCRError",
    "UnsupportedScanTypeForOCRError",
    "execute_scan_ocr",
    "get_ocr_engine_health",
    "get_scan_ocr_results",
]
