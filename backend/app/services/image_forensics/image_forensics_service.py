"""Central Phase 8 Image Forensics orchestrator persisted non-destructively to MongoDB `trustmatrix`."""

from datetime import datetime, timezone
import importlib.metadata as importlib_metadata
from io import BytesIO
import logging
from pathlib import Path
import time
from typing import Any
import uuid

from PIL import Image, UnidentifiedImageError
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.config import Settings, get_settings
from app.services.file_processing import (
    compute_sha256_bytes,
    resolve_safe_storage_path,
    safe_delete_stored_file,
    save_forensic_artifact_bytes,
)
from app.services.image_forensics.copy_move_analyzer import analyze_copy_move
from app.services.image_forensics.ela_analyzer import analyze_ela
from app.services.image_forensics.evidence_builder import (
    ANOMALY_SCORE_LABEL,
    IMAGE_FORENSICS_ANALYSIS_VERSION,
    IMAGE_FORENSICS_MODULE_NAME,
    RELIABILITY_NOTICE,
    evaluate_image_forensic_interpretation,
)
from app.services.image_forensics.metadata_analyzer import analyze_image_metadata
from app.services.image_forensics.model_adapter import (
    evaluate_pretrained_model_adapter,
    get_pretrained_model_status,
)
from app.services.image_forensics.noise_analyzer import analyze_noise_residual
from app.services.image_forensics.resampling_analyzer import analyze_resampling

SUPPORTED_IMAGE_FORENSICS_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})
ALLOWED_ARTIFACT_NAMES = frozenset(
    {"ela_heatmap", "noise_residual", "copy_move_overlay", "resampling_map"}
)
PROJECTION_NO_ID = {"_id": False}

logger = logging.getLogger(__name__)


class ScanNotFoundForImageForensicsError(LookupError):
    """Raised when `scan_id`, `run_id`, or stored image file cannot be found."""


class UnsupportedImageForForensicsError(ValueError):
    """Raised when image forensics is requested on a non-image scan or unsupported format."""


class CorruptedImageForForensicsError(ValueError):
    """Raised when image bytes are truncated, malformed, or exceed safe decode limits."""


class ImageForensicsProcessingError(RuntimeError):
    """Raised when orchestration or persistence fails unexpectedly; carries only a safe message."""


def _pkg_version(dist_name: str) -> str | None:
    try:
        return importlib_metadata.version(dist_name)
    except importlib_metadata.PackageNotFoundError:
        return None


def get_image_forensics_health(settings: Settings | None = None) -> dict[str, Any]:
    """Return dependency status, active analyzers, and pretrained-model adapter status."""
    cfg = settings if settings is not None else get_settings()
    pil_ver = _pkg_version("pillow")
    cv_ver = _pkg_version("opencv-python-headless") or _pkg_version("opencv-python")
    np_ver = _pkg_version("numpy")
    lxml_ver = _pkg_version("lxml")
    pretrained_status = get_pretrained_model_status(cfg)
    ready = bool(pil_ver and cv_ver and np_ver)

    return {
        "status": "ready" if ready else "degraded",
        "module": IMAGE_FORENSICS_MODULE_NAME,
        "analysis_version": IMAGE_FORENSICS_ANALYSIS_VERSION,
        "supported_extensions": sorted(SUPPORTED_IMAGE_FORENSICS_EXTENSIONS),
        "dependencies": {
            "pillow": {"available": bool(pil_ver), "version": pil_ver},
            "opencv": {"available": bool(cv_ver), "version": cv_ver},
            "numpy": {"available": bool(np_ver), "version": np_ver},
            "lxml": {"available": bool(lxml_ver), "version": lxml_ver},
            "onnxruntime": {
                "available": bool(pretrained_status["onnxruntime_available"]),
                "version": pretrained_status["onnxruntime_version"],
            },
        },
        "capabilities": {
            "exif_and_xmp_metadata": bool(pil_ver and lxml_ver),
            "ela_jpeg": bool(pil_ver and cv_ver),
            "noise_residual": bool(cv_ver and np_ver),
            "copy_move_orb_zncc": bool(cv_ver and np_ver),
            "resampling_2d_fft": bool(cv_ver and np_ver),
            "pretrained_model": bool(pretrained_status["available"]),
        },
        "pretrained_model": pretrained_status,
    }


def _mark_scan_image_forensics_state(
    db: Database,
    scan_id: str,
    *,
    image_forensics_status: str,
    run_id: str | None = None,
    image_forensics_error: str | None = None,
    completed: bool = False,
) -> None:
    """Update Phase 8 fields on `scans` WITHOUT modifying `scans.status`, `ocr_status`, or `forensics_status`."""
    now = datetime.now(timezone.utc)
    updates: dict[str, Any] = {
        "image_forensics_status": image_forensics_status,
        "image_forensics_error": image_forensics_error,
        "updated_at": now,
    }
    if run_id is not None:
        updates["image_forensics_latest_run_id"] = run_id
    if completed:
        updates["image_forensics_completed_at"] = now

    db["scans"].update_one({"scan_id": scan_id}, {"$set": updates})


def _list_historical_runs(db: Database, scan_id: str) -> list[dict[str, Any]]:
    """Return concise metadata for all Phase 8 runs on `scan_id`, newest first."""
    cursor = (
        db["detection_results"]
        .find(
            {"scan_id": scan_id, "module": IMAGE_FORENSICS_MODULE_NAME},
            {
                "_id": False,
                "run_id": True,
                "image_format": True,
                "analysis_version": True,
                "image_forensics_status": True,
                "overall_interpretation": True,
                "anomaly_score": True,
                "evidence_count": True,
                "completed_at": True,
                "created_at": True,
            },
        )
        .sort("created_at", DESCENDING)
    )
    runs: list[dict[str, Any]] = []
    for doc in cursor:
        runs.append(
            {
                "run_id": doc["run_id"],
                "image_format": doc.get("image_format"),
                "analysis_version": doc.get(
                    "analysis_version", IMAGE_FORENSICS_ANALYSIS_VERSION
                ),
                "image_forensics_status": doc.get("image_forensics_status", "completed"),
                "overall_interpretation": doc.get("overall_interpretation"),
                "anomaly_score": doc.get("anomaly_score"),
                "evidence_count": int(doc.get("evidence_count", 0)),
                "completed_at": doc.get("completed_at") or doc.get("created_at"),
            }
        )
    return runs


def _sanitize_public_artifacts(
    scan_id: str,
    run_id: str | None,
    stored_artifacts: dict[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    """Convert stored artifact references into safe public API URLs without filesystem paths."""
    public: dict[str, dict[str, Any]] = {}
    for key in sorted(ALLOWED_ARTIFACT_NAMES):
        raw_entry = (stored_artifacts or {}).get(key)
        if isinstance(raw_entry, dict) and raw_entry.get("available") and run_id:
            public[key] = {
                "artifact_name": key,
                "available": True,
                "content_type": raw_entry.get("content_type", "image/png"),
                "sha256": raw_entry.get("sha256"),
                "size_bytes": raw_entry.get("size_bytes"),
                "url": f"/api/v1/scans/{scan_id}/image-forensics/artifacts/{key}?run_id={run_id}",
                "reason": None,
            }
        else:
            public[key] = {
                "artifact_name": key,
                "available": False,
                "content_type": None,
                "sha256": None,
                "size_bytes": None,
                "url": None,
                "reason": (
                    raw_entry.get("reason")
                    if isinstance(raw_entry, dict)
                    else "Not generated for this run."
                ),
            }
    return public


def _assemble_image_forensics_response(
    *,
    scan_id: str,
    run_record: dict[str, Any] | None,
    evidence: list[dict[str, Any]],
    previous_runs: list[dict[str, Any]],
    image_forensics_status: str = "completed",
    image_forensics_error: str | None = None,
) -> dict[str, Any]:
    """Assemble consistent public API response envelope without `_id` or filesystem paths."""
    if run_record is None:
        return {
            "scan_id": scan_id,
            "run_id": None,
            "image_forensics_status": image_forensics_status,
            "image_forensics_error": image_forensics_error,
            "file_sha256": None,
            "original_file_unchanged": True,
            "image_format": None,
            "dimensions": None,
            "analysis_version": IMAGE_FORENSICS_ANALYSIS_VERSION,
            "overall_interpretation": None,
            "anomaly_score": None,
            "anomaly_score_label": ANOMALY_SCORE_LABEL,
            "severity_counts": {"info": 0, "low": 0, "medium": 0, "high": 0},
            "category_counts": {},
            "contributing_factors": [],
            "reliability_notice": RELIABILITY_NOTICE,
            "method_statuses": {},
            "metadata_summary": None,
            "ela_summary": None,
            "noise_summary": None,
            "copy_move_summary": None,
            "resampling_summary": None,
            "pretrained_model_summary": None,
            "artifacts": _sanitize_public_artifacts(scan_id, None, None),
            "evidence_count": 0,
            "evidence": [],
            "warnings": [],
            "errors": [image_forensics_error] if image_forensics_error else [],
            "processing_time_ms": None,
            "started_at": None,
            "completed_at": None,
            "previous_runs": previous_runs,
        }

    run_id = run_record["run_id"]
    return {
        "scan_id": scan_id,
        "run_id": run_id,
        "image_forensics_status": run_record.get("image_forensics_status", "completed"),
        "image_forensics_error": image_forensics_error,
        "file_sha256": run_record.get("file_sha256"),
        "original_file_unchanged": bool(run_record.get("original_file_unchanged", True)),
        "image_format": run_record.get("image_format"),
        "dimensions": run_record.get("dimensions"),
        "analysis_version": run_record.get(
            "analysis_version", IMAGE_FORENSICS_ANALYSIS_VERSION
        ),
        "overall_interpretation": run_record.get("overall_interpretation"),
        "anomaly_score": run_record.get("anomaly_score"),
        "anomaly_score_label": run_record.get("anomaly_score_label", ANOMALY_SCORE_LABEL),
        "severity_counts": run_record.get(
            "severity_counts", {"info": 0, "low": 0, "medium": 0, "high": 0}
        ),
        "category_counts": run_record.get("category_counts", {}),
        "contributing_factors": run_record.get("contributing_factors", []),
        "reliability_notice": run_record.get("reliability_notice", RELIABILITY_NOTICE),
        "method_statuses": run_record.get("method_statuses", {}),
        "metadata_summary": run_record.get("metadata_summary"),
        "ela_summary": run_record.get("ela_summary"),
        "noise_summary": run_record.get("noise_summary"),
        "copy_move_summary": run_record.get("copy_move_summary"),
        "resampling_summary": run_record.get("resampling_summary"),
        "pretrained_model_summary": run_record.get("pretrained_model_summary"),
        "artifacts": _sanitize_public_artifacts(scan_id, run_id, run_record.get("artifacts")),
        "evidence_count": len(evidence),
        "evidence": evidence,
        "warnings": run_record.get("warnings", []),
        "errors": run_record.get("errors", []),
        "processing_time_ms": run_record.get("processing_time_ms"),
        "started_at": run_record.get("started_at"),
        "completed_at": run_record.get("completed_at"),
        "previous_runs": previous_runs,
    }


def _persist_artifact(
    *,
    vis_bytes: bytes | None,
    reason: str | None,
    scan_id: str,
    run_id: str,
    artifact_key: str,
    storage_root: Path,
    written_paths: list[str],
) -> dict[str, Any]:
    if not vis_bytes:
        return {
            "available": False,
            "relative_storage_path": None,
            "sha256": None,
            "size_bytes": None,
            "content_type": None,
            "reason": reason or "Visualization not applicable or unavailable.",
        }
    rel_path = save_forensic_artifact_bytes(
        vis_bytes,
        scan_id=scan_id,
        run_id=run_id,
        artifact_key=artifact_key,
        extension=".png",
        storage_root=storage_root,
    )
    written_paths.append(rel_path)
    return {
        "available": True,
        "relative_storage_path": rel_path,
        "sha256": compute_sha256_bytes(vis_bytes),
        "size_bytes": len(vis_bytes),
        "content_type": "image/png",
        "reason": None,
    }


def _rollback_failed_run(
    db: Database,
    *,
    scan_id: str,
    run_id: str,
    storage_root: Path,
    artifact_paths: list[str],
) -> None:
    """Best-effort removal of ONLY this failed run's evidence, run record, and generated artifacts.

    `run_id` is a fresh UUID created for this execution, so earlier runs and the original upload
    are never matched. Cleanup errors are logged and never mask the original failure.
    """
    run_query = {"scan_id": scan_id, "run_id": run_id, "module": IMAGE_FORENSICS_MODULE_NAME}
    for collection in ("evidence", "detection_results"):
        try:
            db[collection].delete_many(run_query)
        except Exception as cleanup_exc:  # pragma: no cover - depends on DB availability
            logger.warning(
                "Could not remove partial %s records for image forensics run %s (%s).",
                collection,
                run_id,
                type(cleanup_exc).__name__,
            )
    for rel_path in artifact_paths:
        try:
            safe_delete_stored_file(storage_root, rel_path)
        except OSError as cleanup_exc:  # pragma: no cover - filesystem dependent
            logger.warning(
                "Could not remove partial artifact for image forensics run %s (%s).",
                run_id,
                type(cleanup_exc).__name__,
            )


def execute_image_forensics(
    db: Database,
    scan_id: str,
    *,
    storage_root: Path | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run non-destructive Phase 8 image forensics and persist run & evidence in `trustmatrix`."""
    if db.name != "trustmatrix":
        raise ValueError("MongoDB writes are restricted exclusively to 'trustmatrix'.")

    cfg = settings if settings is not None else get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir

    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForImageForensicsError(f"Scan '{scan_id}' not found.")

    if scan.get("input_type") != "image":
        raise UnsupportedImageForForensicsError(
            f"Image forensics requires an uploaded image scan (received input_type='{scan.get('input_type')}')."
        )

    file_doc = db["scan_files"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if file_doc is None:
        raise UnsupportedImageForForensicsError(
            f"No uploaded image file is associated with scan '{scan_id}'."
        )

    extension = str(file_doc.get("extension") or "").lower()
    if extension not in SUPPORTED_IMAGE_FORENSICS_EXTENSIONS:
        raise UnsupportedImageForForensicsError(
            f"Image forensics supports JPEG and PNG uploads only (got '{extension or 'unknown'}')."
        )

    rel_path = file_doc.get("relative_storage_path")
    try:
        safe_path = resolve_safe_storage_path(root, str(rel_path or ""))
    except ValueError as exc:
        raise ScanNotFoundForImageForensicsError(
            "Stored image path is invalid or inaccessible."
        ) from exc

    if safe_path.is_symlink() or not safe_path.is_file():
        raise ScanNotFoundForImageForensicsError(
            "Stored original image file could not be found."
        )

    raw_bytes = safe_path.read_bytes()
    verified_sha256 = compute_sha256_bytes(raw_bytes)
    expected_sha256 = file_doc.get("sha256")
    integrity_verified = bool(not expected_sha256 or verified_sha256 == expected_sha256)

    run_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc)
    t0 = time.perf_counter()

    _mark_scan_image_forensics_state(
        db, scan_id, image_forensics_status="processing", image_forensics_error=None
    )

    # Validate full pixel decoding read-only before launching individual analyzers
    try:
        with Image.open(BytesIO(raw_bytes)) as probe_img:
            detected_format = str(probe_img.format or "UNKNOWN").upper()
            width, height = probe_img.size
            probe_img.load()
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError) as exc:
        err_msg = f"Image decoding failed cleanly ({type(exc).__name__}): file may be corrupted or truncated."
        _mark_scan_image_forensics_state(
            db, scan_id, image_forensics_status="failed", image_forensics_error=err_msg
        )
        raise CorruptedImageForForensicsError(err_msg) from exc

    if width < 1 or height < 1:
        err_msg = "Decoded image has zero pixel dimensions."
        _mark_scan_image_forensics_state(
            db, scan_id, image_forensics_status="failed", image_forensics_error=err_msg
        )
        raise CorruptedImageForForensicsError(err_msg)

    written_artifact_paths: list[str] = []
    try:
        evidence_items: list[dict[str, Any]] = []
        warnings: list[str] = []
        errors: list[str] = []
        if not integrity_verified:
            warnings.append(
                "Warning: On-disk SHA-256 of the stored image differed from initial intake SHA-256."
            )

        def _run_safe(method_key: str, fn) -> dict[str, Any]:
            try:
                res = fn()
                evidence_items.extend(res.get("evidence", []))
                return res
            except Exception as exc:  # pragma: no cover - defensive per-analyzer isolation
                errors.append(f"{method_key} analyzer encountered an error ({type(exc).__name__}).")
                return {
                    "summary": {"status": "failed", "reason": f"Analyzer error ({type(exc).__name__})."},
                    "visualization_bytes": None,
                    "evidence": [],
                }

        meta_res = _run_safe(
            "metadata",
            lambda: analyze_image_metadata(raw_bytes=raw_bytes, scan_id=scan_id, run_id=run_id),
        )
        ela_res = _run_safe(
            "ela",
            lambda: analyze_ela(raw_bytes=raw_bytes, scan_id=scan_id, run_id=run_id),
        )
        noise_res = _run_safe(
            "noise_residual",
            lambda: analyze_noise_residual(raw_bytes=raw_bytes, scan_id=scan_id, run_id=run_id),
        )
        copy_res = _run_safe(
            "copy_move",
            lambda: analyze_copy_move(raw_bytes=raw_bytes, scan_id=scan_id, run_id=run_id),
        )
        resamp_res = _run_safe(
            "resampling",
            lambda: analyze_resampling(raw_bytes=raw_bytes, scan_id=scan_id, run_id=run_id),
        )
        model_res = _run_safe(
            "pretrained_model",
            lambda: evaluate_pretrained_model_adapter(
                raw_bytes=raw_bytes, scan_id=scan_id, run_id=run_id, settings=cfg
            ),
        )

        stored_artifacts: dict[str, dict[str, Any]] = {}
        for artifact_key, analyzer_res in (
            ("ela_heatmap", ela_res),
            ("noise_residual", noise_res),
            ("copy_move_overlay", copy_res),
            ("resampling_map", resamp_res),
        ):
            stored_artifacts[artifact_key] = _persist_artifact(
                vis_bytes=analyzer_res.get("visualization_bytes"),
                reason=analyzer_res["summary"].get("reason"),
                scan_id=scan_id,
                run_id=run_id,
                artifact_key=artifact_key,
                storage_root=root,
                written_paths=written_artifact_paths,
            )

        method_statuses = {
            "metadata": str(meta_res["summary"].get("status", "failed")),
            "ela": str(ela_res["summary"].get("status", "failed")),
            "noise_residual": str(noise_res["summary"].get("status", "failed")),
            "copy_move": str(copy_res["summary"].get("status", "failed")),
            "resampling": str(resamp_res["summary"].get("status", "failed")),
            "pretrained_model": str(model_res["summary"].get("status", "unavailable")),
        }

        eval_result = evaluate_image_forensic_interpretation(
            evidence_items,
            method_statuses=method_statuses,
        )

        elapsed_ms = max(1, round((time.perf_counter() - t0) * 1000))
        completed_at = datetime.now(timezone.utc)

        if evidence_items:
            db["evidence"].insert_many(evidence_items)
            for ev in evidence_items:
                ev.pop("_id", None)

        original_unchanged = compute_sha256_bytes(safe_path.read_bytes()) == verified_sha256

        run_record = {
            "run_id": run_id,
            "scan_id": scan_id,
            "module": IMAGE_FORENSICS_MODULE_NAME,
            "file_sha256": verified_sha256,
            "original_file_unchanged": original_unchanged,
            "image_format": detected_format,
            "dimensions": {"width": width, "height": height},
            "analysis_version": IMAGE_FORENSICS_ANALYSIS_VERSION,
            "image_forensics_status": "completed",
            "overall_interpretation": eval_result["overall_interpretation"],
            "anomaly_score": eval_result["anomaly_score"],
            "anomaly_score_label": eval_result["anomaly_score_label"],
            "severity_counts": eval_result["severity_counts"],
            "category_counts": eval_result["category_counts"],
            "contributing_factors": eval_result["contributing_factors"],
            "reliability_notice": eval_result["reliability_notice"],
            "method_statuses": method_statuses,
            "metadata_summary": meta_res["summary"],
            "ela_summary": ela_res["summary"],
            "noise_summary": noise_res["summary"],
            "copy_move_summary": copy_res["summary"],
            "resampling_summary": resamp_res["summary"],
            "pretrained_model_summary": model_res["summary"],
            "artifacts": stored_artifacts,
            "evidence_count": len(evidence_items),
            "warnings": warnings,
            "errors": errors,
            "processing_time_ms": elapsed_ms,
            "started_at": started_at,
            "completed_at": completed_at,
            "created_at": completed_at,
        }
        db["detection_results"].insert_one(run_record)
        run_record.pop("_id", None)

        _mark_scan_image_forensics_state(
            db,
            scan_id,
            image_forensics_status="completed",
            run_id=run_id,
            image_forensics_error=None,
            completed=True,
        )
    except Exception as exc:
        # Unexpected orchestration/persistence failure: never leave the scan stuck in `processing`.
        # Log only safe identifiers and the exception class: no traceback or exception message,
        # which may contain database URIs, credentials, or internal filesystem paths.
        logger.error(
            "Image forensics run %s for scan %s failed (%s); rolling back partial results.",
            run_id,
            scan_id,
            type(exc).__name__,
        )
        err_msg = (
            "Image forensics could not be completed because of an internal processing error "
            f"({type(exc).__name__}). Partial results from this run were discarded."
        )
        _rollback_failed_run(
            db,
            scan_id=scan_id,
            run_id=run_id,
            storage_root=root,
            artifact_paths=written_artifact_paths,
        )
        try:
            _mark_scan_image_forensics_state(
                db, scan_id, image_forensics_status="failed", image_forensics_error=err_msg
            )
        except Exception as mark_exc:  # pragma: no cover - depends on DB availability
            logger.warning(
                "Could not mark scan %s image forensics as failed (%s).",
                scan_id,
                type(mark_exc).__name__,
            )
        if isinstance(exc, PyMongoError):
            raise  # Preserve the shared API's 503 database-unavailable response.
        raise ImageForensicsProcessingError(err_msg) from exc

    # Run is fully committed; the remaining steps are read-only response assembly.
    previous_runs = _list_historical_runs(db, scan_id)
    return _assemble_image_forensics_response(
        scan_id=scan_id,
        run_record=run_record,
        evidence=evidence_items,
        previous_runs=previous_runs,
    )


def get_latest_image_forensics(db: Database, scan_id: str) -> dict[str, Any]:
    """Retrieve the latest stored image forensics run for `scan_id` (or clean `not_started` state)."""
    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForImageForensicsError(f"Scan '{scan_id}' not found.")

    previous_runs = _list_historical_runs(db, scan_id)
    latest_run = db["detection_results"].find_one(
        {"scan_id": scan_id, "module": IMAGE_FORENSICS_MODULE_NAME},
        PROJECTION_NO_ID,
        sort=[("created_at", DESCENDING)],
    )
    if latest_run is None:
        return _assemble_image_forensics_response(
            scan_id=scan_id,
            run_record=None,
            evidence=[],
            previous_runs=[],
            image_forensics_status=str(scan.get("image_forensics_status") or "not_started"),
            image_forensics_error=scan.get("image_forensics_error"),
        )

    target_run_id = latest_run["run_id"]
    ev_items = list(
        db["evidence"]
        .find({"scan_id": scan_id, "run_id": target_run_id}, PROJECTION_NO_ID)
        .sort("created_at", ASCENDING)
    )
    return _assemble_image_forensics_response(
        scan_id=scan_id,
        run_record=latest_run,
        evidence=ev_items,
        previous_runs=previous_runs,
        image_forensics_error=scan.get("image_forensics_error"),
    )


def get_image_forensics_run(
    db: Database, scan_id: str, run_id: str
) -> dict[str, Any]:
    """Retrieve a specific historical Phase 8 image forensic run without modifying state."""
    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForImageForensicsError(f"Scan '{scan_id}' not found.")

    run_record = db["detection_results"].find_one(
        {"scan_id": scan_id, "run_id": run_id, "module": IMAGE_FORENSICS_MODULE_NAME},
        PROJECTION_NO_ID,
    )
    if run_record is None:
        raise ScanNotFoundForImageForensicsError(
            f"Image forensic run '{run_id}' not found for scan '{scan_id}'."
        )

    ev_items = list(
        db["evidence"]
        .find({"scan_id": scan_id, "run_id": run_id}, PROJECTION_NO_ID)
        .sort("created_at", ASCENDING)
    )
    previous_runs = _list_historical_runs(db, scan_id)
    return _assemble_image_forensics_response(
        scan_id=scan_id,
        run_record=run_record,
        evidence=ev_items,
        previous_runs=previous_runs,
    )


def resolve_image_forensic_artifact(
    db: Database,
    scan_id: str,
    artifact_name: str,
    *,
    run_id: str | None = None,
    storage_root: Path | None = None,
) -> tuple[Path, str] | None:
    """Resolve a generated forensic PNG safely within `storage_root` without exposing disk paths."""
    if artifact_name not in ALLOWED_ARTIFACT_NAMES:
        return None

    cfg = get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir

    query: dict[str, Any] = {"scan_id": scan_id, "module": IMAGE_FORENSICS_MODULE_NAME}
    if run_id:
        query["run_id"] = run_id

    run_doc = db["detection_results"].find_one(
        query,
        {"_id": False, "artifacts": True},
        sort=[("created_at", DESCENDING)],
    )
    if not run_doc:
        return None

    art_info = (run_doc.get("artifacts") or {}).get(artifact_name)
    if not isinstance(art_info, dict) or not art_info.get("available"):
        return None

    rel_path = art_info.get("relative_storage_path")
    if not rel_path:
        return None

    try:
        resolved = resolve_safe_storage_path(root, str(rel_path))
    except ValueError:
        return None

    raw_candidate = root.resolve() / str(rel_path)
    if raw_candidate.is_symlink() or not resolved.is_file():
        return None

    return resolved, str(art_info.get("content_type") or "image/png")
