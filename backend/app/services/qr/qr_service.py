"""Phase 13 QR Code Security & Phishing Engine: orchestration, persistence and history.

Flow for `POST /scans/{scan_id}/qr-analysis`:

1. Load the scan's stored original image read-only (confined path, no symlinks) and re-verify SHA-256.
2. Decode QR-family symbols with the Phase 12 preprocessing passes (`decoder`).
3. Classify each payload, mask secrets and analyze every link OFFLINE (`payload_parser`,
   `url_analyzer`, `emvco`). No URL is fetched, no DNS lookup is made, no reputation service is called.
4. Score each symbol with the documented `qr-method-1` rules (`scoring`).
5. Validate the whole record against the strict schema, then store it with ONE insert into
   `qr_analyses`. The analysis is deterministic, so an identical stored result (same file, engine and
   method versions) is returned instead of creating a duplicate. Storage failure removes any partial
   write and reports a generic error.

Raw payloads are never stored: only their SHA-256, length and a masked, escaped display form.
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
from app.services.file_processing import compute_sha256_bytes, resolve_safe_storage_path
from app.services.qr.decoder import (
    ERROR_DESCRIPTIONS,
    MAX_QR_SYMBOLS,
    SUPPORTED_QR_FORMATS,
    UnreadableImageError,
    decode_qr_symbols,
    load_oriented_grayscale,
    qr_engine_info,
)
from app.services.qr.payload_parser import PAYLOAD_TYPES, classify_payload
from app.services.qr.scoring import (
    BANDS,
    INCONCLUSIVE,
    QR_METHOD_VERSION,
    SCORE_LABEL,
    band_for,
    dedupe_indicators,
    methodology,
    score_indicators,
)
from app.services.qr.url_analyzer import URL_METHOD_VERSION

logger = logging.getLogger(__name__)

QR_SERVICE_VERSION = "1.0.0"
COLLECTION = "qr_analyses"
SUPPORTED_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})
PROJECTION = {"_id": False, "result_fingerprint": False}

NOTICE = (
    "The QR security indicator is a rule-based score computed from the decoded content only. It is not a "
    "probability of fraud. A Low score does not mean a link or payment is safe, and a High score is a reason "
    "to verify, not proof of malice."
)
SAFETY_NOTICE = (
    "TrustMatrix never opens, fetches or resolves decoded links. Links can be opened only after you confirm, "
    "and only http/https links are offered."
)
LIMITATIONS = [
    "All URL checks are offline heuristics on the link text. Without fetching, redirects and shortened links "
    "cannot be followed, and the content of the destination is unknown.",
    "No reputation or blocklist service is consulted, so newly registered phishing domains with no "
    "suspicious features will score Low.",
    "Brand look-alike checks cover a small curated list of brands and their known official domains; "
    "genuine regional domains, partners and short common words can trigger false positives.",
    "Registrable domains are found with a small built-in list of multi-part suffixes (for example .com.bd, "
    ".co.uk), not the full Public Suffix List.",
    "Internationalized domains are decoded with Python's Punycode codec; homograph detection uses a subset of "
    "Unicode confusable characters.",
    "EMVCo and UPI checks validate structure and checksums only. They cannot verify the merchant, the receiving "
    "account, or whether a printed code was replaced with another one.",
    "Supported symbologies: QR Code, Micro QR Code and rMQR Code. QR Code Model 1 could not be verified with the "
    "installed decoder and is not claimed as supported.",
    "Severely blurred, damaged or partly hidden codes may be located but not decoded; unreadable codes "
    "printed very close together may be reported as a single located symbol.",
]


UNREADABLE_FORMAT_NOTE = (" The symbology shown is the decoder's best guess for a symbol it could not "
                          "read; it may be wrong.")


class ScanNotFoundForQrError(LookupError):
    """The scan, its stored file or the requested analysis does not exist."""


class UnsupportedScanForQrError(ValueError):
    """The scan is not an uploaded JPEG/PNG image, or the image cannot be decoded."""


class QrAnalysisError(RuntimeError):
    """The analysis could not be completed or stored."""


def _ensure_trustmatrix(db: Database) -> None:
    if db.name != "trustmatrix":
        raise ValueError("MongoDB access is restricted exclusively to 'trustmatrix'.")


def get_qr_capabilities() -> dict[str, Any]:
    return {
        "supported_formats": list(SUPPORTED_QR_FORMATS),
        "payload_types": list(PAYLOAD_TYPES),
        "engine": qr_engine_info(),
        "service_version": QR_SERVICE_VERSION,
        "url_rules_version": URL_METHOD_VERSION,
        "methodology": methodology(),
        "network_access": "none — links are never fetched, resolved or sent to reputation services",
        "accepted_inputs": "Uploaded JPEG or PNG image scans (same size limits as all uploads).",
        "max_qr_codes_per_image": MAX_QR_SYMBOLS,
        "notice": NOTICE,
        "safety_notice": SAFETY_NOTICE,
        "limitations": LIMITATIONS,
    }


def _load_scan_image(db: Database, scan_id: str, root) -> tuple[dict, bytes, str, bool]:
    scan = db["scans"].find_one({"scan_id": scan_id}, {"_id": False})
    if scan is None:
        raise ScanNotFoundForQrError(f"Scan '{scan_id}' not found.")
    if scan.get("input_type") != "image":
        raise UnsupportedScanForQrError(
            f"QR analysis requires an uploaded image scan (received input_type='{scan.get('input_type')}')."
        )
    file_doc = db["scan_files"].find_one({"scan_id": scan_id}, {"_id": False})
    if file_doc is None:
        raise ScanNotFoundForQrError(f"No uploaded image file is associated with scan '{scan_id}'.")
    if str(file_doc.get("extension") or "").lower() not in SUPPORTED_EXTENSIONS:
        raise UnsupportedScanForQrError("QR analysis supports JPEG and PNG uploads only.")
    try:
        safe_path = resolve_safe_storage_path(root, str(file_doc.get("relative_storage_path") or ""))
    except ValueError as exc:
        raise ScanNotFoundForQrError("Stored image path is invalid or inaccessible.") from exc
    if safe_path.is_symlink() or not safe_path.is_file():
        raise ScanNotFoundForQrError("Stored original image file could not be found.")
    raw = safe_path.read_bytes()
    sha = compute_sha256_bytes(raw)
    expected = file_doc.get("sha256")
    return file_doc, raw, sha, bool(not expected or expected == sha)


def _symbol_record(index: int, det) -> dict[str, Any]:
    base = {
        "qr_id": f"QR-{index:03d}",
        "format": det.format,
        "error_correction_level": det.ec_level,
        "version": det.version,
        "bounding_box": det.bbox,
        "polygon": det.polygon,
        "rotation_degrees": det.rotation,
        "detected_in_passes": list(det.passes),
        "duplicate_group_id": None,
    }
    if not det.decoder_valid:
        return {**base, "decode_status": "unreadable",
                "decoder_note": ERROR_DESCRIPTIONS.get(det.decoder_error or "Format") + UNREADABLE_FORMAT_NOTE,
                "content_kind": None, "payload_type": None, "payload_sha256": None, "payload_length": None,
                "display_payload": None, "masked_fields": [], "details": {}, "urls": [], "indicators": [],
                "score": None, "band": INCONCLUSIVE}
    parsed = classify_payload(det.payload_text, is_binary=det.is_binary, payload_length=len(det.payload_bytes))
    indicators = dedupe_indicators(parsed["indicators"])
    score = None if parsed["payload_type"] == "binary" else score_indicators(indicators)
    return {
        **base,
        "decode_status": "decoded",
        "decoder_note": None,
        "content_kind": "binary" if det.is_binary else "text",
        "payload_type": parsed["payload_type"],
        "payload_sha256": hashlib.sha256(det.payload_bytes).hexdigest(),
        "payload_length": len(det.payload_bytes),
        "display_payload": parsed["display_payload"],
        "masked_fields": parsed["masked_fields"],
        "details": parsed["details"],
        "urls": parsed["urls"],
        "indicators": indicators,
        "score": score,
        "band": band_for(score),
    }


def _assign_duplicates(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        if r["payload_sha256"]:
            groups.setdefault(r["payload_sha256"], []).append(r)
    duplicates = []
    for members in sorted(groups.values(), key=lambda m: m[0]["qr_id"]):
        if len(members) < 2:
            continue
        group_id = f"DUP-{len(duplicates) + 1}"
        for r in members:
            r["duplicate_group_id"] = group_id
        duplicates.append({
            "group_id": group_id, "count": len(members), "qr_ids": [r["qr_id"] for r in members],
            "payload_type": members[0]["payload_type"],
            "note": (f"The same content appears in {len(members)} QR codes at different positions. Repeated codes are "
                     "common on posters and packaging; a code that differs from its neighbours deserves more attention."),
        })
    return duplicates


def _summary(records, duplicates) -> dict[str, Any]:
    by_band = {name: 0 for name, _, _ in BANDS} | {INCONCLUSIVE: 0}
    by_type: dict[str, int] = {}
    for r in records:
        by_band[r["band"]] += 1
        if r["payload_type"]:
            by_type[r["payload_type"]] = by_type.get(r["payload_type"], 0) + 1
    decoded = sum(1 for r in records if r["decode_status"] == "decoded")
    return {"total_detected": len(records), "decoded_count": decoded, "unreadable_count": len(records) - decoded,
            "duplicate_groups": len(duplicates), "by_band": by_band, "by_payload_type": dict(sorted(by_type.items()))}


def _overall(records) -> dict[str, Any]:
    scored = [r for r in records if r["score"] is not None]
    if not scored:
        return {"score": None, "band": INCONCLUSIVE, "score_label": SCORE_LABEL, "highest_qr_id": None}
    top = max(scored, key=lambda r: (r["score"], -int(r["qr_id"][3:])))
    return {"score": top["score"], "band": band_for(top["score"]), "score_label": SCORE_LABEL, "highest_qr_id": top["qr_id"]}


def _outcome(records, overall) -> tuple[str, str]:
    if not records:
        return "none_found", ("No QR code was found. The image may contain no QR code, or it may be too blurred, small, "
                              "cropped or obscured to locate.")
    if overall["band"] == INCONCLUSIVE:
        return "inconclusive", ("QR codes were located, but none could be assessed (unreadable or binary content). "
                                "The result is inconclusive.")
    worst = overall["band"]
    return "assessed", f"{len(records)} QR code(s) analyzed. Highest QR security indicator: {overall['score']}/100 ({worst})."


def build_qr_analysis(raw_bytes: bytes, *, scan_id: str, file_id: str | None, sha256: str,
                      integrity_verified: bool, reader: Any = None) -> dict[str, Any]:
    """Build a complete analysis document (no database or network access)."""
    started = time.perf_counter()
    try:
        gray, width, height, image_format = load_oriented_grayscale(raw_bytes)
    except UnreadableImageError as exc:
        raise UnsupportedScanForQrError(str(exc)) from exc
    decoded = decode_qr_symbols(gray, reader=reader)
    records = [_symbol_record(i + 1, d) for i, d in enumerate(decoded["detections"])]
    duplicates = _assign_duplicates(records)
    overall = _overall(records)
    outcome, message = _outcome(records, overall)
    engine = qr_engine_info()
    warnings = []
    if not integrity_verified:
        warnings.append("The stored image's SHA-256 differs from the value recorded at upload; results may not "
                        "describe the original upload.")
    if decoded["truncated"]:
        warnings.append(f"More than {MAX_QR_SYMBOLS} QR codes were found; only the first {MAX_QR_SYMBOLS} are reported.")
    fingerprint_payload = {"scan_id": scan_id, "sha256": sha256, "engine": engine, "service": QR_SERVICE_VERSION,
                           "method": QR_METHOD_VERSION, "url_rules": URL_METHOD_VERSION, "qr_codes": records}
    return {
        "analysis_id": str(uuid.uuid4()),
        "scan_id": scan_id,
        "file_id": file_id,
        "created_at": datetime.now(timezone.utc),
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "service_version": QR_SERVICE_VERSION,
        "method_version": QR_METHOD_VERSION,
        "url_rules_version": URL_METHOD_VERSION,
        "engine": engine,
        "input": {"sha256": sha256, "integrity_verified": integrity_verified, "width": width, "height": height,
                  "image_format": image_format, "coordinate_space": "exif_oriented_pixels"},
        "outcome": outcome,
        "message": message,
        "overall": overall,
        "qr_codes": records,
        "duplicates": duplicates,
        "preprocessing_passes": decoded["passes"],
        "summary": _summary(records, duplicates),
        "warnings": warnings,
        "truncated": bool(decoded["truncated"]),
        "notice": NOTICE,
        "safety_notice": SAFETY_NOTICE,
        "limitations": list(LIMITATIONS),
        "result_fingerprint": hashlib.sha256(
            json.dumps(fingerprint_payload, sort_keys=True, default=str).encode("utf-8")).hexdigest(),
    }


def execute_qr_analysis(db: Database, scan_id: str, *, settings: Settings | None = None, storage_root=None,
                        reader: Any = None) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    cfg = settings if settings is not None else get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir
    file_doc, raw, sha, integrity_ok = _load_scan_image(db, scan_id, root)
    doc = build_qr_analysis(raw, scan_id=scan_id, file_id=file_doc.get("file_id"), sha256=sha,
                            integrity_verified=integrity_ok, reader=reader)

    from app.schemas.qr import QrAnalysis  # local import keeps the schema module free of service imports

    QrAnalysis.model_validate({k: v for k, v in doc.items() if k != "result_fingerprint"})
    query = {"scan_id": scan_id, "result_fingerprint": doc["result_fingerprint"]}
    existing = db[COLLECTION].find_one(query, PROJECTION)
    if existing is not None:
        return {**existing, "reused_existing": True}
    try:
        db[COLLECTION].insert_one(dict(doc))
    except DuplicateKeyError:
        existing = db[COLLECTION].find_one(query, PROJECTION)
        if existing is not None:
            return {**existing, "reused_existing": True}
        raise QrAnalysisError("The QR analysis could not be stored. Please retry.") from None
    except PyMongoError as exc:
        logger.error("QR analysis storage failed for scan %s (%s).", scan_id, type(exc).__name__)
        try:
            db[COLLECTION].delete_one({"analysis_id": doc["analysis_id"]})
        except PyMongoError:
            logger.error("Cleanup of partial QR analysis failed for scan %s.", scan_id)
        raise QrAnalysisError("The QR analysis could not be stored. Please retry.") from None
    return {**{k: v for k, v in doc.items() if k != "result_fingerprint"}, "reused_existing": False}


_HISTORY_PROJECTION = {"_id": False, "analysis_id": True, "scan_id": True, "created_at": True, "outcome": True,
                       "overall": True, "summary": True, "qr_codes.payload_type": True}


def _history_item(doc: dict[str, Any]) -> dict[str, Any]:
    summary = doc.get("summary") or {}
    overall = doc.get("overall") or {}
    return {
        "analysis_id": doc["analysis_id"], "scan_id": doc["scan_id"], "created_at": doc["created_at"],
        "outcome": doc.get("outcome"), "score": overall.get("score"), "band": overall.get("band", INCONCLUSIVE),
        "total_detected": summary.get("total_detected", 0), "decoded_count": summary.get("decoded_count", 0),
        "payload_types": sorted({q.get("payload_type") for q in doc.get("qr_codes") or [] if q.get("payload_type")}),
    }


def _require_scan(db: Database, scan_id: str) -> None:
    if db["scans"].find_one({"scan_id": scan_id}, {"_id": False, "scan_id": True}) is None:
        raise ScanNotFoundForQrError(f"Scan '{scan_id}' not found.")


def get_latest_qr_analysis(db: Database, scan_id: str) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    _require_scan(db, scan_id)
    history = [_history_item(d) for d in db[COLLECTION]
               .find({"scan_id": scan_id, "analysis_id": {"$type": "string"}}, _HISTORY_PROJECTION)
               .sort([("created_at", DESCENDING), ("analysis_id", DESCENDING)]).limit(50)]
    latest = None
    if history:
        latest = db[COLLECTION].find_one({"scan_id": scan_id, "analysis_id": history[0]["analysis_id"]}, PROJECTION)
    return {"scan_id": scan_id, "analysis": latest, "history": history}


def get_qr_analysis(db: Database, scan_id: str, analysis_id: str) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    _require_scan(db, scan_id)
    doc = db[COLLECTION].find_one({"scan_id": scan_id, "analysis_id": analysis_id}, PROJECTION)
    if doc is None:
        raise ScanNotFoundForQrError(f"QR analysis '{analysis_id}' not found for scan '{scan_id}'.")
    return {**doc, "reused_existing": False}


def list_recent_qr_analyses(db: Database, limit: int = 10) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    docs = list(db[COLLECTION].find({"analysis_id": {"$type": "string"}}, _HISTORY_PROJECTION)
                .sort([("created_at", DESCENDING), ("analysis_id", DESCENDING)]).limit(limit))
    names = {s["scan_id"]: s.get("original_filename") for s in db["scans"].find(
        {"scan_id": {"$in": sorted({d["scan_id"] for d in docs})}}, {"_id": False, "scan_id": True, "original_filename": True})}
    items = [{**_history_item(d), "original_filename": names.get(d["scan_id"])} for d in docs]
    return {"items": items, "count": len(items)}
