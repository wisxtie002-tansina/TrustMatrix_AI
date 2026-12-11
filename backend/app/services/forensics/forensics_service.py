"""Central Phase 6 Document Forensics service persisted non-destructively to MongoDB."""

from datetime import datetime, timezone
import importlib.metadata as importlib_metadata
from pathlib import Path
import time
import uuid

from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.config import Settings, get_settings
from app.services.run_persistence import persist_run
from app.services.file_processing import compute_sha256_bytes, resolve_safe_storage_path
from app.services.forensics.docx_analyzer import analyze_docx_document
from app.services.forensics.evidence_builder import (
    ANOMALY_SCORE_LABEL,
    FORENSICS_ANALYSIS_VERSION,
    RELIABILITY_NOTICE,
    evaluate_forensic_interpretation,
)
from app.services.forensics.pdf_analyzer import (
    CorruptedDocumentError,
    DocumentPageLimitForensicsError,
    ForensicsDocumentError,
    PasswordProtectedDocumentError,
    analyze_pdf_document,
)
from app.services.forensics.signature_analyzer import PYHANKO_AVAILABLE

FORENSICS_MODULE_NAME = "document_forensics"
SUPPORTED_FORENSICS_EXTENSIONS = frozenset({".pdf", ".docx"})
PROJECTION_NO_ID = {"_id": False}


class ScanNotFoundForForensicsError(LookupError):
    """Raised when a scan_id, run_id, or stored document file cannot be found."""


class UnsupportedDocumentForForensicsError(ValueError):
    """Raised when document forensics is requested on a non-PDF/DOCX scan."""


def _pkg_version(dist_name: str) -> str | None:
    try:
        return importlib_metadata.version(dist_name)
    except importlib_metadata.PackageNotFoundError:
        return None


def get_forensics_health() -> dict:
    """Return dependency status and available PDF & DOCX forensic analysis capabilities."""
    pymupdf_ver = _pkg_version("PyMuPDF")
    pikepdf_ver = _pkg_version("pikepdf")
    docx_ver = _pkg_version("python-docx")
    lxml_ver = _pkg_version("lxml")
    pyhanko_ver = _pkg_version("pyHanko")
    crypto_ver = _pkg_version("cryptography")

    pdf_ready = bool(pymupdf_ver and pikepdf_ver)
    docx_ready = bool(docx_ver and lxml_ver)

    return {
        "status": "ready" if (pdf_ready and docx_ready) else "degraded",
        "analysis_version": FORENSICS_ANALYSIS_VERSION,
        "supported_extensions": sorted(SUPPORTED_FORENSICS_EXTENSIONS),
        "dependencies": {
            "pymupdf": {"available": bool(pymupdf_ver), "version": pymupdf_ver},
            "pikepdf": {"available": bool(pikepdf_ver), "version": pikepdf_ver},
            "python_docx": {"available": bool(docx_ver), "version": docx_ver},
            "lxml": {"available": bool(lxml_ver), "version": lxml_ver},
            "pyhanko": {"available": bool(PYHANKO_AVAILABLE and pyhanko_ver), "version": pyhanko_ver},
            "cryptography": {"available": bool(crypto_ver), "version": crypto_ver},
        },
        "capabilities": {
            "pdf_metadata_and_xmp": pdf_ready,
            "pdf_font_and_layout": pdf_ready,
            "pdf_hidden_content_and_actions": pdf_ready,
            "pdf_incremental_revisions": pdf_ready,
            "pdf_digital_signatures": bool(pdf_ready and PYHANKO_AVAILABLE),
            "pdf_ocr_native_comparison": pdf_ready,
            "docx_core_app_custom_metadata": docx_ready,
            "docx_tracked_changes_comments_hidden_text": docx_ready,
            "docx_fonts_layout_and_external_relationships": docx_ready,
        },
    }


def _mark_scan_forensics_state(
    db: Database,
    scan_id: str,
    *,
    forensics_status: str,
    run_id: str | None = None,
    forensics_error: str | None = None,
    completed: bool = False,
) -> None:
    """Update forensic status fields on `scans` WITHOUT modifying `scans.status` or `scans.ocr_status`."""
    now = datetime.now(timezone.utc)
    updates: dict[str, object] = {
        "forensics_status": forensics_status,
        "forensics_error": forensics_error,
        "updated_at": now,
    }
    if run_id is not None:
        updates["forensics_latest_run_id"] = run_id
    if completed:
        updates["forensics_completed_at"] = now

    db["scans"].update_one({"scan_id": scan_id}, {"$set": updates})


def _list_historical_runs(db: Database, scan_id: str) -> list[dict]:
    """Return concise metadata for all stored forensic runs on `scan_id`, newest first."""
    cursor = (
        db["detection_results"]
        .find(
            {"scan_id": scan_id, "module": FORENSICS_MODULE_NAME},
            {
                "_id": False,
                "run_id": True,
                "document_type": True,
                "analysis_version": True,
                "forensics_status": True,
                "overall_interpretation": True,
                "anomaly_score": True,
                "evidence_count": True,
                "completed_at": True,
                "created_at": True,
            },
        )
        .sort("created_at", DESCENDING)
    )
    runs: list[dict] = []
    for doc in cursor:
        runs.append(
            {
                "run_id": doc["run_id"],
                "document_type": doc.get("document_type"),
                "analysis_version": doc.get("analysis_version", FORENSICS_ANALYSIS_VERSION),
                "forensics_status": doc.get("forensics_status", "completed"),
                "overall_interpretation": doc.get("overall_interpretation"),
                "anomaly_score": doc.get("anomaly_score"),
                "evidence_count": int(doc.get("evidence_count", 0)),
                "completed_at": doc.get("completed_at") or doc.get("created_at"),
            }
        )
    return runs


def execute_document_forensics(
    db: Database,
    scan_id: str,
    *,
    storage_root: Path | None = None,
    settings: Settings | None = None,
) -> dict:
    """Execute PDF or DOCX forensic inspection and store a new immutable `run_id` in MongoDB."""
    cfg = settings if settings is not None else get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir

    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForForensicsError(f"Scan '{scan_id}' not found.")

    file_doc = db["scan_files"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if file_doc is None:
        raise UnsupportedDocumentForForensicsError(
            f"No uploaded document file is associated with scan '{scan_id}'."
        )

    extension = str(file_doc.get("extension") or "").lower()
    if extension not in SUPPORTED_FORENSICS_EXTENSIONS:
        raise UnsupportedDocumentForForensicsError(
            f"Document forensics supports PDF (.pdf) and Word (.docx) documents only (got '{extension or 'unknown'}')."
        )

    rel_path = file_doc.get("relative_storage_path")
    try:
        safe_path = resolve_safe_storage_path(root, str(rel_path or ""))
    except ValueError as exc:
        raise ScanNotFoundForForensicsError("Stored document path is invalid or inaccessible.") from exc

    if not safe_path.is_file():
        raise ScanNotFoundForForensicsError("Stored physical document file could not be found.")

    # Verify original file byte integrity prior to read-only inspection
    raw_bytes_before = safe_path.read_bytes()
    verified_sha256 = compute_sha256_bytes(raw_bytes_before)
    expected_sha256 = file_doc.get("sha256")
    integrity_verified = bool(not expected_sha256 or verified_sha256 == expected_sha256)

    run_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc)
    t0 = time.perf_counter()

    _mark_scan_forensics_state(db, scan_id, forensics_status="processing", forensics_error=None)

    try:
        if extension == ".pdf":
            analyzed = analyze_pdf_document(
                pdf_path=safe_path,
                db=db,
                scan_id=scan_id,
                run_id=run_id,
                settings=cfg,
            )
        else:
            analyzed = analyze_docx_document(
                docx_path=safe_path,
                scan_id=scan_id,
                run_id=run_id,
            )
    except (
        PasswordProtectedDocumentError,
        CorruptedDocumentError,
        DocumentPageLimitForensicsError,
        ForensicsDocumentError,
    ) as exc:
        _mark_scan_forensics_state(
            db,
            scan_id,
            forensics_status="failed",
            forensics_error=str(exc),
            completed=False,
        )
        raise
    except PyMongoError:
        try:
            _mark_scan_forensics_state(
                db, scan_id, forensics_status="failed",
                forensics_error="Database service is temporarily unavailable. Please retry.",
            )
        except PyMongoError:
            pass  # A continuing outage must not replace the original database error.
        raise
    except Exception as exc:
        _mark_scan_forensics_state(
            db,
            scan_id,
            forensics_status="failed",
            forensics_error="Unexpected document forensic analysis error.",
            completed=False,
        )
        raise CorruptedDocumentError(
            "Document forensic analysis encountered an unexpected structural error."
        ) from exc

    elapsed_ms = max(1, round((time.perf_counter() - t0) * 1000))
    completed_at = datetime.now(timezone.utc)

    evidence_items: list[dict] = analyzed["evidence"]
    warnings: list[str] = list(analyzed["warnings"])
    if not integrity_verified:
        warnings.insert(
            0,
            "Warning: On-disk SHA-256 differed from initial intake SHA-256 record.",
        )

    inconclusive_reason: str | None = None
    if (
        analyzed["document_type"] == "pdf"
        and analyzed["font_summary"]["total_spans_inspected"] == 0
        and not analyzed["ocr_comparison_summary"].get("available")
    ):
        inconclusive_reason = (
            "PDF contains no native text layer (image-only scan) and no stored OCR results were found; "
            "text/font discrepancy checks are inconclusive until OCR is executed."
        )

    eval_result = evaluate_forensic_interpretation(
        evidence_items,
        analysis_complete=True,
        inconclusive_reason=inconclusive_reason,
    )

    page_docs: list[dict] = []
    for p_item in analyzed["page_analyses"]:
        p_copy = dict(p_item)
        p_copy["created_at"] = completed_at
        page_docs.append(p_copy)

    with persist_run(
        db, scan_id=scan_id, run_id=run_id,
        collections=("evidence", "page_analyses", "detection_results"),
        status_field="forensics_status", error_field="forensics_error",
    ):
        # Persist into `evidence`, `page_analyses`, and `detection_results` WITHOUT deleting previous runs
        if evidence_items:
            db["evidence"].insert_many(evidence_items)
            for ev in evidence_items:
                ev.pop("_id", None)

        if page_docs:
            db["page_analyses"].insert_many(page_docs)
            for pd in page_docs:
                pd.pop("_id", None)

        run_record = {
            "run_id": run_id,
            "scan_id": scan_id,
            "module": FORENSICS_MODULE_NAME,
            "file_sha256": verified_sha256,
            "original_file_unchanged": compute_sha256_bytes(safe_path.read_bytes()) == verified_sha256,
            "document_type": analyzed["document_type"],
            "page_count": analyzed["page_count"],
            "analysis_version": FORENSICS_ANALYSIS_VERSION,
            "forensics_status": "completed",
            "overall_interpretation": eval_result["overall_interpretation"],
            "anomaly_score": eval_result["anomaly_score"],
            "anomaly_score_label": eval_result["anomaly_score_label"],
            "severity_counts": eval_result["severity_counts"],
            "category_counts": eval_result["category_counts"],
            "contributing_factors": eval_result["contributing_factors"],
            "reliability_notice": eval_result["reliability_notice"],
            "evidence_count": len(evidence_items),
            "metadata_summary": analyzed["metadata_summary"],
            "font_summary": analyzed["font_summary"],
            "layout_summary": analyzed["layout_summary"],
            "hidden_content_summary": analyzed["hidden_content_summary"],
            "revision_summary": analyzed["revision_summary"],
            "signature_summary": analyzed["signature_summary"],
            "ocr_comparison_summary": analyzed["ocr_comparison_summary"],
            "warnings": warnings,
            "errors": [],
            "processing_time_ms": elapsed_ms,
            "started_at": started_at,
            "completed_at": completed_at,
            "created_at": completed_at,
        }
        db["detection_results"].insert_one(run_record)
        run_record.pop("_id", None)

        _mark_scan_forensics_state(
            db,
            scan_id,
            forensics_status="completed",
            run_id=run_id,
            forensics_error=None,
            completed=True,
        )

    previous_runs = _list_historical_runs(db, scan_id)
    return _assemble_forensics_response(
        scan_id=scan_id,
        run_record=run_record,
        page_analyses=page_docs,
        evidence=evidence_items,
        previous_runs=previous_runs,
    )


def _assemble_forensics_response(
    *,
    scan_id: str,
    run_record: dict | None,
    page_analyses: list[dict],
    evidence: list[dict],
    previous_runs: list[dict],
    forensics_status: str = "completed",
    forensics_error: str | None = None,
) -> dict:
    """Build a consistent public response envelope for latest or specific `run_id` queries."""
    if run_record is None:
        return {
            "scan_id": scan_id,
            "run_id": None,
            "forensics_status": forensics_status,
            "forensics_error": forensics_error,
            "file_sha256": None,
            "original_file_unchanged": True,
            "document_type": None,
            "page_count": None,
            "analysis_version": FORENSICS_ANALYSIS_VERSION,
            "overall_interpretation": None,
            "anomaly_score": None,
            "anomaly_score_label": ANOMALY_SCORE_LABEL,
            "severity_counts": {"info": 0, "low": 0, "medium": 0, "high": 0},
            "category_counts": {},
            "contributing_factors": [],
            "reliability_notice": RELIABILITY_NOTICE,
            "evidence_count": 0,
            "metadata_summary": None,
            "font_summary": None,
            "layout_summary": None,
            "hidden_content_summary": None,
            "revision_summary": None,
            "signature_summary": None,
            "ocr_comparison_summary": None,
            "page_analyses": [],
            "evidence": [],
            "warnings": [],
            "errors": [forensics_error] if forensics_error else [],
            "processing_time_ms": None,
            "started_at": None,
            "completed_at": None,
            "previous_runs": previous_runs,
        }

    return {
        "scan_id": scan_id,
        "run_id": run_record["run_id"],
        "forensics_status": run_record.get("forensics_status", "completed"),
        "forensics_error": forensics_error,
        "file_sha256": run_record.get("file_sha256"),
        "original_file_unchanged": bool(run_record.get("original_file_unchanged", True)),
        "document_type": run_record.get("document_type"),
        "page_count": run_record.get("page_count"),
        "analysis_version": run_record.get("analysis_version", FORENSICS_ANALYSIS_VERSION),
        "overall_interpretation": run_record.get("overall_interpretation"),
        "anomaly_score": run_record.get("anomaly_score"),
        "anomaly_score_label": run_record.get("anomaly_score_label", ANOMALY_SCORE_LABEL),
        "severity_counts": run_record.get(
            "severity_counts", {"info": 0, "low": 0, "medium": 0, "high": 0}
        ),
        "category_counts": run_record.get("category_counts", {}),
        "contributing_factors": run_record.get("contributing_factors", []),
        "reliability_notice": run_record.get("reliability_notice", RELIABILITY_NOTICE),
        "evidence_count": len(evidence),
        "metadata_summary": run_record.get("metadata_summary"),
        "font_summary": run_record.get("font_summary"),
        "layout_summary": run_record.get("layout_summary"),
        "hidden_content_summary": run_record.get("hidden_content_summary"),
        "revision_summary": run_record.get("revision_summary"),
        "signature_summary": run_record.get("signature_summary"),
        "ocr_comparison_summary": run_record.get("ocr_comparison_summary"),
        "page_analyses": page_analyses,
        "evidence": evidence,
        "warnings": run_record.get("warnings", []),
        "errors": run_record.get("errors", []),
        "processing_time_ms": run_record.get("processing_time_ms"),
        "started_at": run_record.get("started_at"),
        "completed_at": run_record.get("completed_at"),
        "previous_runs": previous_runs,
    }


def get_latest_document_forensics(db: Database, scan_id: str) -> dict:
    """Retrieve the latest stored forensic run for `scan_id` (or clean `not_started` state)."""
    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForForensicsError(f"Scan '{scan_id}' not found.")

    previous_runs = _list_historical_runs(db, scan_id)
    latest_run = db["detection_results"].find_one(
        {"scan_id": scan_id, "module": FORENSICS_MODULE_NAME},
        PROJECTION_NO_ID,
        sort=[("created_at", DESCENDING)],
    )

    if latest_run is None:
        return _assemble_forensics_response(
            scan_id=scan_id,
            run_record=None,
            page_analyses=[],
            evidence=[],
            previous_runs=[],
            forensics_status=str(scan.get("forensics_status") or "not_started"),
            forensics_error=scan.get("forensics_error"),
        )

    target_run_id = latest_run["run_id"]
    pages = list(
        db["page_analyses"]
        .find(
            {"scan_id": scan_id, "run_id": target_run_id, "module": FORENSICS_MODULE_NAME},
            PROJECTION_NO_ID,
        )
        .sort("page_number", ASCENDING)
    )
    ev_items = list(
        db["evidence"]
        .find({"scan_id": scan_id, "run_id": target_run_id}, PROJECTION_NO_ID)
        .sort("created_at", ASCENDING)
    )

    return _assemble_forensics_response(
        scan_id=scan_id,
        run_record=latest_run,
        page_analyses=pages,
        evidence=ev_items,
        previous_runs=previous_runs,
        forensics_error=scan.get("forensics_error"),
    )


def get_document_forensics_run(db: Database, scan_id: str, run_id: str) -> dict:
    """Retrieve a specific historical forensic `run_id` for `scan_id`."""
    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForForensicsError(f"Scan '{scan_id}' not found.")

    run_record = db["detection_results"].find_one(
        {"scan_id": scan_id, "run_id": run_id, "module": FORENSICS_MODULE_NAME},
        PROJECTION_NO_ID,
    )
    if run_record is None:
        raise ScanNotFoundForForensicsError(
            f"Forensic run '{run_id}' not found for scan '{scan_id}'."
        )

    pages = list(
        db["page_analyses"]
        .find(
            {"scan_id": scan_id, "run_id": run_id, "module": FORENSICS_MODULE_NAME},
            PROJECTION_NO_ID,
        )
        .sort("page_number", ASCENDING)
    )
    ev_items = list(
        db["evidence"]
        .find({"scan_id": scan_id, "run_id": run_id}, PROJECTION_NO_ID)
        .sort("created_at", ASCENDING)
    )
    previous_runs = _list_historical_runs(db, scan_id)

    return _assemble_forensics_response(
        scan_id=scan_id,
        run_record=run_record,
        page_analyses=pages,
        evidence=ev_items,
        previous_runs=previous_runs,
    )
