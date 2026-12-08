"""Phase 10 Unified Forensic Intelligence: report generation, persistence and retrieval.

Guarantees:
- Source analysis results (`scans`, `scan_files`, `detection_results`, `evidence`) are only read.
  The original upload is only hashed (read-only) to confirm SHA-256 integrity.
- A report is assembled fully in memory and validated against the response schema before a single
  atomic `insert_one` into `reports`; a failed write is cleaned up, so no partial report persists.
- Identical inputs (same source runs, knowledge corpus and engine/rule versions) reuse the existing
  report instead of storing a duplicate (also enforced by a unique partial index).
- Historical reports are never modified or deleted by generation.
"""

from datetime import datetime, timezone
import hashlib
import json
import logging
from typing import Any
import uuid

from pydantic import ValidationError
from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.config import Settings, get_settings
from app.schemas.intelligence import IntelligenceReport
from app.services.file_processing import compute_sha256_file, resolve_safe_storage_path
from app.services.intelligence.correlation_engine import (
    CORRELATION_RULES_VERSION,
    RULES,
    correlate_findings,
)
from app.services.intelligence.normalizer import (
    FORENSIC_MODULES,
    IMAGE_MODULE,
    DOCUMENT_MODULE,
    TEXT_MODULE,
    collect_module_state,
    normalize_module_findings,
)
from app.services.intelligence.report_builder import (
    NO_PROBABILITY_NOTICE,
    build_alternative_explanations,
    build_executive_summary,
    build_knowledge_section,
    build_limitations,
    build_module_summary,
    build_timeline,
    build_unresolved_questions,
    knowledge_corpus_signature,
    overall_status,
)

logger = logging.getLogger(__name__)

INTELLIGENCE_ENGINE_VERSION = "1.0.0"
REPORT_TYPE = "unified_intelligence"
REPORTS_COLLECTION = "reports"
MAX_HISTORY = 100
PROJECTION_NO_ID = {"_id": False}


class ScanNotFoundForIntelligenceError(LookupError):
    """Raised when the scan or a requested report does not exist."""


class NoAnalysisResultsError(ValueError):
    """Raised when no completed forensic run exists to build a report from."""


class IntelligenceReportError(RuntimeError):
    """Raised when a report cannot be built or stored; the message is safe for API clients."""


def _ensure_trustmatrix(db: Database) -> None:
    if db.name != "trustmatrix":
        raise ValueError("Intelligence reports are restricted to the 'trustmatrix' database.")


def _verify_file_integrity(
    file_doc: dict[str, Any] | None, states: dict[str, dict[str, Any]], storage_root
) -> dict[str, Any]:
    """Compare intake, per-run and current on-disk SHA-256 values (read-only; no paths returned)."""
    intake = (file_doc or {}).get("sha256")
    run_hashes = []
    for module in (DOCUMENT_MODULE, IMAGE_MODULE):
        run = states[module]["run"]
        if run and run.get("file_sha256"):
            run_hashes.append(
                {
                    "module": module,
                    "run_id": states[module]["run_id"],
                    "recorded_sha256": run["file_sha256"],
                    "matches_intake": bool(intake) and run["file_sha256"] == intake,
                    "original_file_unchanged_during_run": run.get("original_file_unchanged"),
                }
            )
    current: str | None = None
    rel_path = (file_doc or {}).get("relative_storage_path")
    if rel_path:
        try:
            path = resolve_safe_storage_path(storage_root, str(rel_path))
            if path.is_file():
                current = compute_sha256_file(path)
        except (ValueError, OSError):
            current = None

    if not intake:
        status, note = "not_verifiable", "No intake SHA-256 is recorded for this scan."
    elif current is None:
        status, note = "not_verifiable", "The stored file could not be read for re-hashing."
    elif current != intake or any(not h["matches_intake"] for h in run_hashes):
        status, note = "mismatch", "A recorded or current SHA-256 differs from the intake digest."
    else:
        status, note = "verified", "Current file, intake record and every forensic run share one SHA-256."
    text_run = states[TEXT_MODULE]["run"]
    return {
        "status": status,
        "note": note,
        "intake_sha256": intake,
        "current_sha256": current,
        "run_hashes": run_hashes,
        "analyzed_text_sha256": (text_run or {}).get("source_sha256"),
    }


def _fingerprint(scan_id: str, intake_sha: str | None, states: dict, corpus: list) -> str:
    payload = {
        "engine": INTELLIGENCE_ENGINE_VERSION,
        "rules": CORRELATION_RULES_VERSION,
        "scan_id": scan_id,
        "intake_sha256": intake_sha,
        "modules": {m: [states[m]["status"], states[m]["run_id"]] for m in FORENSIC_MODULES},
        "knowledge": corpus,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _load_scan(db: Database, scan_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForIntelligenceError(f"Scan '{scan_id}' not found.")
    file_doc = db["scan_files"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    return scan, file_doc


def _collect_states(db: Database, scan: dict, file_doc: dict | None) -> dict[str, dict[str, Any]]:
    return {m: collect_module_state(db, scan, file_doc, m) for m in FORENSIC_MODULES}


def get_intelligence_readiness(db: Database, scan_id: str) -> dict[str, Any]:
    """Return module statuses without generating anything (used before the first report)."""
    _ensure_trustmatrix(db)
    scan, file_doc = _load_scan(db, scan_id)
    states = _collect_states(db, scan, file_doc)
    summaries = [build_module_summary(states[m], normalize_module_findings(states[m])) for m in FORENSIC_MODULES]
    status = overall_status(summaries)
    return {
        "overall_status": status,
        "can_generate": any(s["run_id"] for s in summaries),
        "modules": summaries,
        "knowledge_base_sources": len(knowledge_corpus_signature(db)),
    }


def build_intelligence_report(
    db: Database, scan_id: str, *, settings: Settings, storage_root
) -> dict[str, Any]:
    """Assemble a full report document in memory from stored results (no writes)."""
    scan, file_doc = _load_scan(db, scan_id)
    states = _collect_states(db, scan, file_doc)
    findings = {m: normalize_module_findings(states[m]) for m in FORENSIC_MODULES}
    summaries = [build_module_summary(states[m], findings[m]) for m in FORENSIC_MODULES]
    if not any(s["run_id"] for s in summaries):
        raise NoAnalysisResultsError(
            "No completed document forensics, text detection or image forensics results exist for this "
            "scan. Run at least one analysis before generating an intelligence report."
        )

    corpus = knowledge_corpus_signature(db)
    status = overall_status(summaries)
    correlation_result = correlate_findings(findings, text_run=states[TEXT_MODULE]["run"])
    knowledge = build_knowledge_section(db, findings, states, settings=settings)
    generated_at = datetime.now(timezone.utc)

    return {
        "report_id": str(uuid.uuid4()),
        "report_type": REPORT_TYPE,
        "scan_id": scan_id,
        "engine_version": INTELLIGENCE_ENGINE_VERSION,
        "correlation_rules_version": CORRELATION_RULES_VERSION,
        "input_fingerprint": _fingerprint(scan_id, (file_doc or {}).get("sha256"), states, corpus),
        "report_status": "completed",
        "generated_at": generated_at,
        "scan_summary": {
            "input_type": scan.get("input_type"),
            "original_filename": scan.get("original_filename"),
            "file_extension": (file_doc or {}).get("extension"),
        },
        "overall_status": status,
        "source_runs": {m: states[m]["run_id"] for m in FORENSIC_MODULES},
        "integrity": _verify_file_integrity(file_doc, states, storage_root),
        "module_summaries": summaries,
        "executive_summary": build_executive_summary(summaries, findings, correlation_result, knowledge, status),
        "findings": {
            "document_forensics": findings[DOCUMENT_MODULE],
            "text_detection": findings[TEXT_MODULE],
            "image_forensics": findings[IMAGE_MODULE],
        },
        "correlations": correlation_result["correlations"],
        "insufficient_evidence": correlation_result["insufficient_evidence"],
        "rule_evaluations": correlation_result["rule_evaluations"],
        "knowledge": knowledge,
        "alternative_explanations": build_alternative_explanations(findings, correlation_result["correlations"]),
        "limitations": build_limitations(summaries, states),
        "unresolved_questions": build_unresolved_questions(summaries, findings, correlation_result, states),
        "timeline": build_timeline(scan, summaries, generated_at),
        "notices": {
            "no_probability": NO_PROBABILITY_NOTICE,
            "statement_types": {
                "direct_observation": "Measured by a forensic module from the file.",
                "rule_based_interpretation": "Produced by a fixed, documented rule applied to observations.",
                "model_output": "Produced by an evaluated Phase 7 model; describes writing style only.",
                "correlated_evidence": "Linked by a Phase 10 correlation rule; shows a relationship, not a cause.",
                "external_context": "Background from the Knowledge Base; not evidence about this scan.",
            },
        },
    }


def _find_existing(db: Database, scan_id: str, fingerprint: str) -> dict[str, Any] | None:
    return db[REPORTS_COLLECTION].find_one(
        {"scan_id": scan_id, "report_type": REPORT_TYPE, "input_fingerprint": fingerprint},
        PROJECTION_NO_ID,
    )


def generate_intelligence_report(
    db: Database,
    scan_id: str,
    *,
    settings: Settings | None = None,
    storage_root=None,
) -> dict[str, Any]:
    """Build, validate and persist a new report (or return the identical existing one)."""
    _ensure_trustmatrix(db)
    cfg = settings if settings is not None else get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir

    report = build_intelligence_report(db, scan_id, settings=cfg, storage_root=root)

    existing = _find_existing(db, scan_id, report["input_fingerprint"])
    if existing is not None:
        return {**existing, "reused_existing": True}

    try:
        IntelligenceReport.model_validate(report)
    except ValidationError as exc:
        logger.error("Intelligence report for scan=%s failed schema validation (%s).", scan_id, type(exc).__name__)
        raise IntelligenceReportError("The intelligence report could not be assembled. Please retry.") from exc

    try:
        db[REPORTS_COLLECTION].insert_one(report)
    except DuplicateKeyError as exc:
        # A concurrent request stored the identical report first: return that one.
        report.pop("_id", None)
        existing = _find_existing(db, scan_id, report["input_fingerprint"])
        if existing is not None:
            return {**existing, "reused_existing": True}
        raise IntelligenceReportError("The intelligence report could not be stored. Please retry.") from exc
    except PyMongoError as exc:
        logger.error(
            "Storing intelligence report=%s for scan=%s failed (%s); cleaning up.",
            report["report_id"], scan_id, type(exc).__name__,
        )
        try:
            db[REPORTS_COLLECTION].delete_one({"report_id": report["report_id"]})
        except PyMongoError as cleanup_exc:
            logger.error("Report cleanup for report=%s failed (%s).", report["report_id"], type(cleanup_exc).__name__)
        raise IntelligenceReportError("The intelligence report could not be stored. Please retry.") from exc
    report.pop("_id", None)
    logger.info("Stored intelligence report=%s scan=%s status=%s", report["report_id"], scan_id, report["overall_status"])
    return {**report, "reused_existing": False}


def _history(db: Database, scan_id: str) -> list[dict[str, Any]]:
    cursor = (
        db[REPORTS_COLLECTION]
        .find(
            {"scan_id": scan_id, "report_type": REPORT_TYPE},
            {
                "_id": False,
                "report_id": True,
                "generated_at": True,
                "overall_status": True,
                "engine_version": True,
                "correlation_rules_version": True,
                "source_runs": True,
                "correlations.correlation_id": True,
                "knowledge.references.citation_id": True,
                "module_summaries.finding_count": True,
            },
        )
        .sort("generated_at", DESCENDING)
        .limit(MAX_HISTORY)
    )
    history = []
    for doc in cursor:
        history.append(
            {
                "report_id": doc["report_id"],
                "generated_at": doc.get("generated_at"),
                "overall_status": doc.get("overall_status"),
                "engine_version": doc.get("engine_version"),
                "correlation_rules_version": doc.get("correlation_rules_version"),
                "source_runs": doc.get("source_runs") or {},
                "finding_count": sum(int(s.get("finding_count", 0)) for s in doc.get("module_summaries") or []),
                "correlation_count": len(doc.get("correlations") or []),
                "citation_count": len((doc.get("knowledge") or {}).get("references") or []),
            }
        )
    return history


def list_intelligence_reports(db: Database, scan_id: str) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    _load_scan(db, scan_id)
    return {"scan_id": scan_id, "reports": _history(db, scan_id)}


def get_latest_intelligence_report(db: Database, scan_id: str) -> dict[str, Any]:
    """Latest stored report (or None), report history and current module readiness."""
    _ensure_trustmatrix(db)
    readiness = get_intelligence_readiness(db, scan_id)
    latest = db[REPORTS_COLLECTION].find_one(
        {"scan_id": scan_id, "report_type": REPORT_TYPE},
        PROJECTION_NO_ID,
        sort=[("generated_at", DESCENDING)],
    )
    return {
        "scan_id": scan_id,
        "report": latest,
        "history": _history(db, scan_id),
        "readiness": readiness,
    }


def get_intelligence_report(db: Database, scan_id: str, report_id: str) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    _load_scan(db, scan_id)
    report = db[REPORTS_COLLECTION].find_one(
        {"scan_id": scan_id, "report_id": report_id, "report_type": REPORT_TYPE}, PROJECTION_NO_ID
    )
    if report is None:
        raise ScanNotFoundForIntelligenceError(
            f"Intelligence report '{report_id}' not found for scan '{scan_id}'."
        )
    return report


def get_intelligence_health() -> dict[str, Any]:
    return {
        "status": "ready",
        "engine_version": INTELLIGENCE_ENGINE_VERSION,
        "correlation_rules_version": CORRELATION_RULES_VERSION,
        "modules": list(FORENSIC_MODULES) + ["knowledge_base"],
        "rules": [
            {"rule_id": rid, "name": r["name"], "scope": r["scope"], "relation_type": r["relation_type"], "description": r["description"]}
            for rid, r in RULES.items()
        ],
        "uses_llm": False,
        "uses_vector_search": False,
        "computes_fraud_probability": False,
        "notice": NO_PROBABILITY_NOTICE,
    }
