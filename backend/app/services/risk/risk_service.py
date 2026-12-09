"""Phase 11 risk assessment: generation, persistence and retrieval.

Assessments are derived from a stored Phase 10 intelligence report and stored in the existing
`reports` collection with `report_type: "risk_assessment"` (every Phase 10 query filters on its own
report type, and scan deletion already removes all reports of a scan).

Guarantees:
- Idempotent: one assessment per (scan, source report, methodology version), enforced by a unique
  partial index; regeneration with unchanged inputs returns the stored assessment.
- Validated against the response schema before a single `insert_one`; failed writes are cleaned up.
- Source analyses, reports and files are never modified; history is never rewritten.
"""

from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from pydantic import ValidationError
from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.config import Settings, get_settings
from app.schemas.risk import RiskAssessment
from app.services.intelligence import REPORT_TYPE as INTELLIGENCE_REPORT_TYPE
from app.services.intelligence import (
    ScanNotFoundForIntelligenceError,
    generate_intelligence_report,
)
from app.services.risk.explanations import (
    ASSESSMENT_LIMITATIONS,
    build_drivers,
    build_missing_evidence,
    build_recommendations,
    build_reliability_overview,
    public_families,
)
from app.services.risk.scoring import (
    INSUFFICIENT,
    METHODOLOGY_VERSION,
    SCORE_LABEL,
    methodology_description,
    score_report,
)

logger = logging.getLogger(__name__)

RISK_ENGINE_VERSION = "1.0.0"
RISK_REPORT_TYPE = "risk_assessment"
REPORTS_COLLECTION = "reports"
MAX_HISTORY = 100
PROJECTION_NO_ID = {"_id": False}

NO_ACCUSATION_NOTICE = (
    "This assessment ranks how strongly the available technical evidence warrants review. It is not a "
    "finding of fraud, forgery or AI generation, and must not be used as the sole basis for a decision "
    "about any person or document."
)


class RiskAssessmentError(RuntimeError):
    """Raised when an assessment cannot be built or stored; message is safe for API clients."""


def _ensure_trustmatrix(db: Database) -> None:
    if db.name != "trustmatrix":
        raise ValueError("Risk assessments are restricted to the 'trustmatrix' database.")


def build_risk_assessment(report: dict[str, Any], *, generated_at: datetime | None = None) -> dict[str, Any]:
    """Pure transformation of a Phase 10 report into an assessment document (no I/O)."""
    scored = score_report(report)
    assessment_id = str(uuid.uuid4())
    level = scored["risk_level"]
    drivers = build_drivers(scored["families"], scored["risk_score"])
    if level == INSUFFICIENT:
        summary = (
            "Insufficient evidence for a risk assessment: "
            + " ".join(scored["insufficiency_reasons"])
            + " Manual verification is recommended."
        )
    else:
        summary = (
            f"Risk index {scored['risk_score']}/100 ({level}) from {len([f for f in scored['families'] if f['points'] > 0])} "
            f"independent evidence family(ies), evidence confidence {scored['confidence']['level'].lower()} "
            f"({scored['confidence']['score']}/100)."
        )
    return {
        "assessment_id": assessment_id,
        "report_id": assessment_id,  # `reports` requires a unique report_id
        "report_type": RISK_REPORT_TYPE,
        "scan_id": report["scan_id"],
        "engine_version": RISK_ENGINE_VERSION,
        "methodology_version": METHODOLOGY_VERSION,
        "source_report_id": report["report_id"],
        "source_report_generated_at": report.get("generated_at"),
        "source_runs": report.get("source_runs") or {},
        "generated_at": generated_at or datetime.now(timezone.utc),
        "assessment_status": "insufficient_evidence" if level == INSUFFICIENT else "assessed",
        "risk_score": scored["risk_score"],
        "risk_level": level,
        "score_label": SCORE_LABEL,
        "summary": summary,
        "score_breakdown": scored["breakdown"],
        "confidence": scored["confidence"],
        "reliability_overview": build_reliability_overview(scored["families"], scored["valid_findings"]),
        "evidence_families": public_families(scored["families"]),
        "corroboration": scored["corroboration"],
        "conflicts": scored["conflicts"],
        "drivers": drivers,
        "recommendations": build_recommendations(report, scored),
        "missing_evidence": build_missing_evidence(report),
        "malformed_evidence": scored["malformed_evidence"],
        "insufficiency_reasons": scored["insufficiency_reasons"],
        "limitations": ASSESSMENT_LIMITATIONS,
        "notice": NO_ACCUSATION_NOTICE,
    }


def _find_existing(db: Database, scan_id: str, source_report_id: str) -> dict[str, Any] | None:
    return db[REPORTS_COLLECTION].find_one(
        {"scan_id": scan_id, "report_type": RISK_REPORT_TYPE, "source_report_id": source_report_id,
         "methodology_version": METHODOLOGY_VERSION},
        PROJECTION_NO_ID,
    )


def generate_risk_assessment(
    db: Database, scan_id: str, *, settings: Settings | None = None, storage_root=None
) -> dict[str, Any]:
    """Assess the scan's current Phase 10 report (generating/reusing it first) and persist the result."""
    _ensure_trustmatrix(db)
    cfg = settings if settings is not None else get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir

    report = generate_intelligence_report(db, scan_id, settings=cfg, storage_root=root)
    existing = _find_existing(db, scan_id, report["report_id"])
    if existing is not None:
        return {**existing, "reused_existing": True}

    try:
        assessment = build_risk_assessment(report)
        RiskAssessment.model_validate(assessment)
    except (ValidationError, KeyError, TypeError, ValueError) as exc:
        logger.error("Risk assessment for scan=%s could not be built (%s).", scan_id, type(exc).__name__)
        raise RiskAssessmentError("The risk assessment could not be assembled. Please retry.") from exc

    try:
        db[REPORTS_COLLECTION].insert_one(assessment)
    except DuplicateKeyError as exc:
        existing = _find_existing(db, scan_id, report["report_id"])
        if existing is not None:
            return {**existing, "reused_existing": True}
        raise RiskAssessmentError("The risk assessment could not be stored. Please retry.") from exc
    except PyMongoError as exc:
        logger.error("Storing risk assessment=%s for scan=%s failed (%s); cleaning up.",
                     assessment["assessment_id"], scan_id, type(exc).__name__)
        try:
            db[REPORTS_COLLECTION].delete_one({"report_id": assessment["assessment_id"], "report_type": RISK_REPORT_TYPE})
        except PyMongoError as cleanup_exc:
            logger.error("Risk assessment cleanup failed (%s).", type(cleanup_exc).__name__)
        raise RiskAssessmentError("The risk assessment could not be stored. Please retry.") from exc
    assessment.pop("_id", None)
    logger.info("Stored risk assessment=%s scan=%s level=%s", assessment["assessment_id"], scan_id, assessment["risk_level"])
    return {**assessment, "reused_existing": False}


def _require_scan(db: Database, scan_id: str) -> None:
    if db["scans"].find_one({"scan_id": scan_id}, {"_id": False, "scan_id": True}) is None:
        raise ScanNotFoundForIntelligenceError(f"Scan '{scan_id}' not found.")


def _history(db: Database, scan_id: str) -> list[dict[str, Any]]:
    cursor = (
        db[REPORTS_COLLECTION]
        .find(
            {"scan_id": scan_id, "report_type": RISK_REPORT_TYPE},
            {"_id": False, "assessment_id": True, "generated_at": True, "risk_score": True, "risk_level": True,
             "confidence.score": True, "confidence.level": True, "methodology_version": True, "source_report_id": True},
        )
        .sort("generated_at", DESCENDING)
        .limit(MAX_HISTORY)
    )
    return [
        {
            "assessment_id": d["assessment_id"],
            "generated_at": d.get("generated_at"),
            "risk_score": d.get("risk_score"),
            "risk_level": d.get("risk_level"),
            "confidence_score": (d.get("confidence") or {}).get("score"),
            "confidence_level": (d.get("confidence") or {}).get("level"),
            "methodology_version": d.get("methodology_version"),
            "source_report_id": d.get("source_report_id"),
        }
        for d in cursor
    ]


def get_latest_risk_assessment(db: Database, scan_id: str) -> dict[str, Any]:
    """Latest assessment (or None), history, and whether it reflects the latest intelligence report."""
    _ensure_trustmatrix(db)
    _require_scan(db, scan_id)
    latest = db[REPORTS_COLLECTION].find_one(
        {"scan_id": scan_id, "report_type": RISK_REPORT_TYPE}, PROJECTION_NO_ID, sort=[("generated_at", DESCENDING)]
    )
    latest_report = db[REPORTS_COLLECTION].find_one(
        {"scan_id": scan_id, "report_type": INTELLIGENCE_REPORT_TYPE},
        {"_id": False, "report_id": True},
        sort=[("generated_at", DESCENDING)],
    )
    latest_report_id = (latest_report or {}).get("report_id")
    return {
        "scan_id": scan_id,
        "assessment": latest,
        "history": _history(db, scan_id),
        "latest_intelligence_report_id": latest_report_id,
        "is_current": bool(latest and latest_report_id and latest["source_report_id"] == latest_report_id),
    }


def get_risk_assessment(db: Database, scan_id: str, assessment_id: str) -> dict[str, Any]:
    _ensure_trustmatrix(db)
    _require_scan(db, scan_id)
    doc = db[REPORTS_COLLECTION].find_one(
        {"scan_id": scan_id, "report_type": RISK_REPORT_TYPE, "assessment_id": assessment_id}, PROJECTION_NO_ID
    )
    if doc is None:
        raise ScanNotFoundForIntelligenceError(f"Risk assessment '{assessment_id}' not found for scan '{scan_id}'.")
    return doc


def get_risk_methodology() -> dict[str, Any]:
    return {**methodology_description(), "engine_version": RISK_ENGINE_VERSION, "notice": NO_ACCUSATION_NOTICE}
