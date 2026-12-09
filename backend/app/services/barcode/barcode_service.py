"""Phase 12 Barcode Intelligence: orchestration, persistence and history.

Flow for `POST /scans/{scan_id}/barcode-analysis`:

1. Load the scan's stored original image read-only (confined path, no symlinks) and re-verify its
   SHA-256 against the value recorded at upload.
2. Decode supported symbols (EAN-13, UPC-A, Code 128) across preprocessing passes (`detector`).
3. Validate every symbol independently of the decoder (`symbology`), group duplicates, and locate
   unsupported symbols without decoding their content.
4. Look up checksum-valid GS1 trade item numbers in the product catalog (`catalog`), once per number.
5. Build the full record, validate it against the strict schema, then store it with ONE insert into
   `barcode_analyses`. If an identical result already exists for this scan (same file, engine,
   pipeline, symbols and catalog outcome) it is returned instead, so repeated requests create no
   duplicate records. Storage failure removes any partial write and reports a generic error.

The original upload is never modified, and the scan document itself is not written to.
"""

from datetime import datetime, timezone
import hashlib
import json
import logging
import time
from typing import Any
import uuid

from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.config import Settings, get_settings
from app.services.barcode import catalog as catalog_module
from app.services.barcode.catalog import CATALOG_NOTICE, CatalogClient
from app.services.barcode.detector import (
    ERROR_DESCRIPTIONS,
    MAX_DETECTIONS,
    UnreadableImageError,
    detect_barcodes,
    engine_info,
    load_oriented_grayscale,
)
from app.services.barcode.symbology import (
    CLASSIFICATION_NOTES,
    CODE_128,
    GTIN_FORMATS,
    SUPPORTED_FORMATS,
    classify_gtin,
    validate_symbol,
)
from app.services.file_processing import compute_sha256_bytes, resolve_safe_storage_path

logger = logging.getLogger(__name__)

BARCODE_SERVICE_VERSION = "1.0.0"
COLLECTION = "barcode_analyses"
SUPPORTED_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})
MAX_CATALOG_LOOKUPS = 10
MAX_VALUE_LENGTH = 256  # display cap; Code 128 validation still sees the full decoded text
PROJECTION = {"_id": False, "result_fingerprint": False}

NOTICE = (
    "Barcode results describe what is encoded in this image. A valid check digit only shows the number is "
    "well-formed, and a catalog listing only shows what a public database records for that number; neither "
    "proves that a physical product is genuine, and a missing listing does not show that it is counterfeit."
)
LIMITATIONS = [
    "Only EAN-13, UPC-A and Code 128 are decoded. Other symbologies (for example QR Code, EAN-8, UPC-E, "
    "Code 39, Data Matrix) are located and named but their content is not decoded.",
    "Code 128 check characters are verified by the decoding library; they are not part of the decoded text "
    "and cannot be recomputed independently.",
    "GS1-128 application identifiers inside Code 128 are shown as decoded text and are not parsed further.",
    "Catalog data comes from Open Food Facts, which mainly covers food, drink and household products and is "
    "community-maintained; many valid numbers are not listed.",
    "Barcodes can be copied or reprinted, so decoding alone cannot establish product authenticity.",
    "Severely blurred, cropped, glare-covered or very low-resolution symbols may not be found.",
]

STATUS_DECODED = "decoded"
STATUS_CHECKSUM_FAILED = "checksum_failed"
STATUS_UNREADABLE = "unreadable"


class ScanNotFoundForBarcodeError(LookupError):
    """The scan, its stored file or the requested analysis does not exist."""


class UnsupportedScanForBarcodeError(ValueError):
    """The scan is not an uploaded JPEG/PNG image, or the image cannot be decoded."""


class BarcodeAnalysisError(RuntimeError):
    """The analysis could not be completed or stored."""


def _catalog_client(settings: Settings) -> CatalogClient:
    """Factory for the catalog client (replaced in tests so no live network is used)."""
    return CatalogClient(timeout_seconds=settings.barcode_catalog_timeout_seconds,
                         enabled=settings.barcode_catalog_enabled)


def _ensure_trustmatrix(db: Database) -> None:
    if db.name != "trustmatrix":
        raise ValueError("MongoDB access is restricted exclusively to 'trustmatrix'.")


def get_barcode_capabilities(settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings if settings is not None else get_settings()
    return {
        "supported_formats": list(SUPPORTED_FORMATS),
        "engine": engine_info(),
        "service_version": BARCODE_SERVICE_VERSION,
        "catalog": {
            "enabled": bool(cfg.barcode_catalog_enabled),
            "source": catalog_module.CATALOG_SOURCE,
            "applies_to": ["EAN-13", "UPC-A"],
            "timeout_seconds": cfg.barcode_catalog_timeout_seconds,
            "notice": CATALOG_NOTICE,
        },
        "accepted_inputs": "Uploaded JPEG or PNG image scans (same size limits as all uploads).",
        "max_barcodes_per_image": MAX_DETECTIONS,
        "max_catalog_lookups_per_analysis": MAX_CATALOG_LOOKUPS,
        "notice": NOTICE,
        "limitations": LIMITATIONS,
    }


# --------------------------------------------------------------------------------------- loading


def _load_scan_image(db: Database, scan_id: str, root) -> tuple[dict, dict, bytes, str, bool]:
    scan = db["scans"].find_one({"scan_id": scan_id}, {"_id": False})
    if scan is None:
        raise ScanNotFoundForBarcodeError(f"Scan '{scan_id}' not found.")
    if scan.get("input_type") != "image":
        raise UnsupportedScanForBarcodeError(
            f"Barcode analysis requires an uploaded image scan (received input_type='{scan.get('input_type')}')."
        )
    file_doc = db["scan_files"].find_one({"scan_id": scan_id}, {"_id": False})
    if file_doc is None:
        raise ScanNotFoundForBarcodeError(f"No uploaded image file is associated with scan '{scan_id}'.")
    extension = str(file_doc.get("extension") or "").lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedScanForBarcodeError("Barcode analysis supports JPEG and PNG uploads only.")
    try:
        safe_path = resolve_safe_storage_path(root, str(file_doc.get("relative_storage_path") or ""))
    except ValueError as exc:
        raise ScanNotFoundForBarcodeError("Stored image path is invalid or inaccessible.") from exc
    if safe_path.is_symlink() or not safe_path.is_file():
        raise ScanNotFoundForBarcodeError("Stored original image file could not be found.")
    raw = safe_path.read_bytes()
    sha = compute_sha256_bytes(raw)
    expected = file_doc.get("sha256")
    return scan, file_doc, raw, sha, bool(not expected or expected == sha)


# --------------------------------------------------------------------------------------- building


def _symbol_record(index: int, det) -> dict[str, Any]:
    if det.decoder_valid:
        decode_status = STATUS_DECODED
    elif det.decoder_error == "Checksum" and det.value:
        decode_status = STATUS_CHECKSUM_FAILED
    else:
        decode_status = STATUS_UNREADABLE

    if decode_status == STATUS_UNREADABLE:
        validation = {
            "structure_valid": False, "checksum_status": "not_evaluated", "checksum_method": None,
            "expected_check_digit": None, "actual_check_digit": None,
            "explanation": "The symbol was located but could not be decoded, so no check was possible.",
        }
    else:
        validation = validate_symbol(det.format, det.value, decoder_valid=det.decoder_valid)
    is_valid = decode_status == STATUS_DECODED and validation["structure_valid"] and validation["checksum_status"] == "valid"
    classification, lookup_meaningful = classify_gtin(det.gtin_13 if is_valid else None, det.format)
    if det.format in GTIN_FORMATS and not is_valid:
        classification = "not_evaluated"
    return {
        "barcode_id": f"BC-{index:03d}",
        "format": det.format,
        "value": det.value[:MAX_VALUE_LENGTH] if det.value else None,
        "gtin_13": det.gtin_13 if is_valid else None,
        "symbology_identifier": det.symbology_identifier or None,
        "decode_status": decode_status,
        "decoder_note": ERROR_DESCRIPTIONS.get(det.decoder_error) if det.decoder_error else None,
        "is_valid": bool(is_valid),
        "validation": validation,
        "classification": classification,
        "classification_note": CLASSIFICATION_NOTES.get(classification,
                                                        "Not classified because the number did not pass validation."),
        "bounding_box": det.bbox,
        "polygon": det.polygon,
        "rotation_degrees": det.rotation,
        "detected_in_passes": list(det.passes),
        "duplicate_group_id": None,
        "catalog": None,
        "_lookup_meaningful": lookup_meaningful,
    }


def _assign_duplicates(barcodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for b in barcodes:
        if b["value"]:
            groups.setdefault((b["format"], b["value"]), []).append(b)
    duplicates = []
    for (fmt, value), members in sorted(groups.items(), key=lambda kv: kv[1][0]["barcode_id"]):
        if len(members) < 2:
            continue
        group_id = f"DUP-{len(duplicates) + 1}"
        for b in members:
            b["duplicate_group_id"] = group_id
        duplicates.append({
            "group_id": group_id,
            "format": fmt,
            "value": value,
            "count": len(members),
            "barcode_ids": [b["barcode_id"] for b in members],
            "note": (f"The same {fmt} value appears {len(members)} times at different positions in this image. "
                     "Multipacks and repeated labels commonly do this; it is noted for review, not as a sign of tampering."),
        })
    return duplicates


def _attach_catalog(barcodes: list[dict[str, Any]], client: CatalogClient) -> None:
    looked_up: dict[str, dict[str, Any]] = {}
    for b in barcodes:
        meaningful = b.pop("_lookup_meaningful")
        if b["format"] == CODE_128:
            b["catalog"] = catalog_module.not_applicable(
                "Code 128 carries free-form data (for example serial or logistics numbers) and is not looked up in a product catalog.")
        elif not b["is_valid"]:
            b["catalog"] = catalog_module.not_applicable("Not looked up because the barcode did not pass validation.")
        elif not meaningful:
            b["catalog"] = catalog_module.not_applicable(
                "Not looked up: this GS1 number range is not a globally unique product number.")
        elif b["gtin_13"] in looked_up:
            b["catalog"] = dict(looked_up[b["gtin_13"]])
        elif len(looked_up) >= MAX_CATALOG_LOOKUPS:
            b["catalog"] = catalog_module.not_applicable(
                f"Not looked up: at most {MAX_CATALOG_LOOKUPS} distinct numbers are looked up per analysis.")
            b["catalog"]["status"] = catalog_module.STATUS_SKIPPED
        else:
            result = client.lookup(b["gtin_13"])
            looked_up[b["gtin_13"]] = result
            b["catalog"] = dict(result)


def _summary(barcodes, duplicates, unsupported) -> dict[str, Any]:
    by_format = {fmt: sum(1 for b in barcodes if b["format"] == fmt) for fmt in SUPPORTED_FORMATS}
    catalog_counts: dict[str, int] = {}
    for b in barcodes:
        status = (b.get("catalog") or {}).get("status", "not_applicable")
        catalog_counts[status] = catalog_counts.get(status, 0) + 1
    valid = sum(1 for b in barcodes if b["is_valid"])
    unreadable = sum(1 for b in barcodes if b["decode_status"] == STATUS_UNREADABLE)
    return {
        "total_detected": len(barcodes),
        "valid_count": valid,
        "invalid_count": len(barcodes) - valid - unreadable,
        "unreadable_count": unreadable,
        "unique_values": len({(b["format"], b["value"]) for b in barcodes if b["value"]}),
        "duplicate_groups": len(duplicates),
        "unsupported_count": len(unsupported),
        "by_format": by_format,
        "catalog": dict(sorted(catalog_counts.items())),
    }


def _outcome(summary: dict[str, Any]) -> tuple[str, str]:
    if summary["total_detected"] == 0:
        if summary["unsupported_count"]:
            return "unsupported_only", ("Barcodes were found, but none use a supported format "
                                        "(EAN-13, UPC-A or Code 128).")
        return "none_found", ("No supported barcode could be read. The image may contain no barcode, or the symbol "
                              "may be too blurred, small, cropped or obscured to decode.")
    if summary["valid_count"] == summary["total_detected"]:
        return "all_valid", f"{summary['valid_count']} barcode(s) decoded and validated."
    if summary["valid_count"] == 0:
        return "none_valid", "Barcodes were located, but none passed decoding and validation."
    return "mixed", (f"{summary['valid_count']} of {summary['total_detected']} barcode(s) passed validation; "
                     "the others are marked invalid or unreadable.")


def _fingerprint(scan_id: str, sha: str, engine: dict, barcodes, unsupported) -> str:
    stable_barcodes = []
    for b in barcodes:
        cat = b.get("catalog") or {}
        stable_barcodes.append({
            **{k: v for k, v in b.items() if k != "catalog"},
            "catalog": {k: cat.get(k) for k in ("status", "gtin_13", "product", "unavailable_fields")},
        })
    payload = {"scan_id": scan_id, "sha256": sha, "engine": engine, "service": BARCODE_SERVICE_VERSION,
               "barcodes": stable_barcodes, "unsupported": unsupported}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def build_barcode_analysis(raw_bytes: bytes, *, scan_id: str, file_id: str | None, sha256: str,
                           integrity_verified: bool, client: CatalogClient, reader: Any = None) -> dict[str, Any]:
    """Build a complete analysis document (no database access)."""
    started = time.perf_counter()
    try:
        gray, width, height, image_format = load_oriented_grayscale(raw_bytes)
    except UnreadableImageError as exc:
        raise UnsupportedScanForBarcodeError(str(exc)) from exc
    detection = detect_barcodes(gray, reader=reader)
    barcodes = [_symbol_record(i + 1, d) for i, d in enumerate(detection["detections"])]
    duplicates = _assign_duplicates(barcodes)
    _attach_catalog(barcodes, client)
    unsupported = [
        {"symbol_id": f"US-{i + 1:03d}", "format": u.format, "bounding_box": u.bbox, "polygon": u.polygon,
         "note": f"{u.format} is not a supported barcode format here; its content was not decoded."}
        for i, u in enumerate(detection["unsupported"])
    ]
    summary = _summary(barcodes, duplicates, unsupported)
    outcome, message = _outcome(summary)
    engine = engine_info()
    warnings = []
    if not integrity_verified:
        warnings.append("The stored image's SHA-256 differs from the value recorded at upload; results may not "
                        "describe the original upload.")
    if detection["truncated"]:
        warnings.append(f"More than {MAX_DETECTIONS} symbols were found; only the first {MAX_DETECTIONS} are reported.")
    if any((b.get("catalog") or {}).get("status") in ("timeout", "error") for b in barcodes):
        warnings.append("At least one catalog lookup failed; product information for those numbers is unavailable. "
                        "Run the analysis again later to retry.")
    now = datetime.now(timezone.utc)
    return {
        "analysis_id": str(uuid.uuid4()),
        "scan_id": scan_id,
        "file_id": file_id,
        "created_at": now,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "service_version": BARCODE_SERVICE_VERSION,
        "engine": engine,
        "input": {"sha256": sha256, "integrity_verified": integrity_verified, "width": width, "height": height,
                  "image_format": image_format, "coordinate_space": "exif_oriented_pixels"},
        "outcome": outcome,
        "message": message,
        "barcodes": barcodes,
        "duplicates": duplicates,
        "unsupported_symbols": unsupported,
        "preprocessing_passes": detection["passes"],
        "summary": summary,
        "warnings": warnings,
        "truncated": bool(detection["truncated"]),
        "notice": NOTICE,
        "catalog_notice": CATALOG_NOTICE,
        "limitations": list(LIMITATIONS),
        "result_fingerprint": _fingerprint(scan_id, sha256, engine, barcodes, unsupported),
    }


# --------------------------------------------------------------------------------------- persistence


def execute_barcode_analysis(db: Database, scan_id: str, *, settings: Settings | None = None,
                             storage_root=None, reader: Any = None) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    cfg = settings if settings is not None else get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir
    _scan, file_doc, raw, sha, integrity_ok = _load_scan_image(db, scan_id, root)
    doc = build_barcode_analysis(raw, scan_id=scan_id, file_id=file_doc.get("file_id"), sha256=sha,
                                 integrity_verified=integrity_ok, client=_catalog_client(cfg), reader=reader)

    from app.schemas.barcode import BarcodeAnalysis  # local import: schema module imports nothing from here

    BarcodeAnalysis.model_validate({k: v for k, v in doc.items() if k != "result_fingerprint"})

    existing = db[COLLECTION].find_one({"scan_id": scan_id, "result_fingerprint": doc["result_fingerprint"]}, PROJECTION)
    if existing is not None:
        return {**existing, "reused_existing": True}
    try:
        db[COLLECTION].insert_one(dict(doc))
    except DuplicateKeyError:
        existing = db[COLLECTION].find_one({"scan_id": scan_id, "result_fingerprint": doc["result_fingerprint"]},
                                           PROJECTION)
        if existing is not None:
            return {**existing, "reused_existing": True}
        raise BarcodeAnalysisError("The barcode analysis could not be stored. Please retry.") from None
    except PyMongoError as exc:
        logger.error("Barcode analysis storage failed for scan %s (%s).", scan_id, type(exc).__name__)
        try:
            db[COLLECTION].delete_one({"analysis_id": doc["analysis_id"]})
        except PyMongoError:
            logger.error("Cleanup of partial barcode analysis failed for scan %s.", scan_id)
        raise BarcodeAnalysisError("The barcode analysis could not be stored. Please retry.") from None
    out = {k: v for k, v in doc.items() if k != "result_fingerprint"}
    return {**out, "reused_existing": False}


def _require_scan(db: Database, scan_id: str) -> dict[str, Any]:
    scan = db["scans"].find_one({"scan_id": scan_id}, {"_id": False, "scan_id": True, "original_filename": True})
    if scan is None:
        raise ScanNotFoundForBarcodeError(f"Scan '{scan_id}' not found.")
    return scan


def _history_item(doc: dict[str, Any]) -> dict[str, Any]:
    summary = doc.get("summary") or {}
    return {
        "analysis_id": doc["analysis_id"],
        "scan_id": doc["scan_id"],
        "created_at": doc["created_at"],
        "outcome": doc.get("outcome"),
        "total_detected": summary.get("total_detected", 0),
        "valid_count": summary.get("valid_count", 0),
        "invalid_count": summary.get("invalid_count", 0),
        "formats": sorted({b.get("format") for b in doc.get("barcodes") or [] if b.get("format")}),
    }


_HISTORY_PROJECTION = {"_id": False, "analysis_id": True, "scan_id": True, "created_at": True, "outcome": True,
                       "summary": True, "barcodes.format": True}


def get_latest_barcode_analysis(db: Database, scan_id: str) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    _require_scan(db, scan_id)
    history = [_history_item(d) for d in db[COLLECTION]
               .find({"scan_id": scan_id, "analysis_id": {"$type": "string"}}, _HISTORY_PROJECTION)
               .sort([("created_at", DESCENDING), ("analysis_id", DESCENDING)]).limit(50)]
    latest = None
    if history:
        latest = db[COLLECTION].find_one({"scan_id": scan_id, "analysis_id": history[0]["analysis_id"]}, PROJECTION)
    return {"scan_id": scan_id, "analysis": latest, "history": history}


def get_barcode_analysis(db: Database, scan_id: str, analysis_id: str) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    _require_scan(db, scan_id)
    doc = db[COLLECTION].find_one({"scan_id": scan_id, "analysis_id": analysis_id}, PROJECTION)
    if doc is None:
        raise ScanNotFoundForBarcodeError(f"Barcode analysis '{analysis_id}' not found for scan '{scan_id}'.")
    return {**doc, "reused_existing": False}


def list_recent_barcode_analyses(db: Database, limit: int = 10) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    docs = list(db[COLLECTION].find({"analysis_id": {"$type": "string"}}, _HISTORY_PROJECTION)
                .sort([("created_at", DESCENDING), ("analysis_id", DESCENDING)]).limit(limit))
    names = {s["scan_id"]: s.get("original_filename") for s in db["scans"].find(
        {"scan_id": {"$in": sorted({d["scan_id"] for d in docs})}}, {"_id": False, "scan_id": True, "original_filename": True})}
    items = [{**_history_item(d), "original_filename": names.get(d["scan_id"])} for d in docs]
    return {"items": items, "count": len(items)}
