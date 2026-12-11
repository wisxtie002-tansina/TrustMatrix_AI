"""Phase 14 unified intelligence overview: read-only aggregation of the Phase 6–13 results.

Guarantees:
- Read-only: only `find`, `count_documents` and `aggregate` are used. Nothing is generated, re-scored
  or modified, and no new risk score is computed: Phase 11 assessments are reproduced unchanged.
- Every query is filtered by `scan_id`, and every document read is re-checked against the requested
  scan before use, so results can never mix between scans.
- Module statuses reflect what is actually stored: a module is only "completed" when a completed
  result exists; processing, failed, pending, not-applicable and insufficient-evidence states are
  reported as such. A previous completed run shown during a newer failed or running attempt is
  flagged as coming from a previous run.
- Output is assembled from explicit field allow-lists (validated again by strict response schemas):
  no storage paths, raw decoded barcode/QR payloads, credentials or database internals.
"""

from datetime import datetime, timezone
import logging
from typing import Any

from pymongo import DESCENDING
from pymongo.database import Database

from app.services.barcode.barcode_service import COLLECTION as BARCODE_COLLECTION
from app.services.forensics.forensics_service import SUPPORTED_FORENSICS_EXTENSIONS
from app.services.image_forensics.image_forensics_service import SUPPORTED_IMAGE_FORENSICS_EXTENSIONS
from app.services.intelligence import REPORT_TYPE as INTELLIGENCE_REPORT_TYPE
from app.services.intelligence.normalizer import (
    DOCUMENT_MODULE,
    FORENSIC_MODULES,
    IMAGE_MODULE,
    SCAN_STATUS_FIELDS,
    SEVERITY_ORDER,
    TEXT_MODULE,
    collect_module_state,
    module_applicability,
    normalize_module_findings,
)
from app.services.qr.qr_service import COLLECTION as QR_COLLECTION
from app.services.risk.risk_service import NO_ACCUSATION_NOTICE, RISK_REPORT_TYPE

logger = logging.getLogger(__name__)

OVERVIEW_VERSION = "1.0.0"
REPORTS = "reports"
NO_ID = {"_id": False}

COMPLETED = "completed"
PROCESSING = "processing"
PENDING = "pending"
FAILED = "failed"
NOT_APPLICABLE = "not_applicable"
INSUFFICIENT = "insufficient_evidence"
STATUSES = (COMPLETED, PROCESSING, PENDING, FAILED, NOT_APPLICABLE, INSUFFICIENT)

BARCODE_MODULE = "barcode"
QR_MODULE = "qr"
KNOWLEDGE_MODULE = "knowledge_base"
INTELLIGENCE_MODULE = "unified_intelligence"
RISK_MODULE = "risk_assessment"

MODULE_ORDER: tuple[str, ...] = (DOCUMENT_MODULE, IMAGE_MODULE, TEXT_MODULE, BARCODE_MODULE, QR_MODULE,
                                 KNOWLEDGE_MODULE, INTELLIGENCE_MODULE, RISK_MODULE)
MODULE_INFO: dict[str, tuple[str, str]] = {
    DOCUMENT_MODULE: ("Document Forensics", "Phase 6"),
    IMAGE_MODULE: ("Image Forensics", "Phase 8"),
    TEXT_MODULE: ("AI Text Detection", "Phase 7"),
    BARCODE_MODULE: ("Barcode Security", "Phase 12"),
    QR_MODULE: ("QR Security & Phishing", "Phase 13"),
    KNOWLEDGE_MODULE: ("Knowledge Base References", "Phase 9"),
    INTELLIGENCE_MODULE: ("Unified Forensic Intelligence", "Phase 10"),
    RISK_MODULE: ("Risk Intelligence", "Phase 11"),
}
SOURCE_COLLECTION = {
    DOCUMENT_MODULE: "detection_results", IMAGE_MODULE: "detection_results", TEXT_MODULE: "detection_results",
    BARCODE_MODULE: BARCODE_COLLECTION, QR_MODULE: QR_COLLECTION, KNOWLEDGE_MODULE: REPORTS,
    INTELLIGENCE_MODULE: REPORTS, RISK_MODULE: REPORTS,
}
SCANNABLE_IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})
INSUFFICIENT_INTERPRETATION = "Inconclusive."
INSUFFICIENT_TEXT = "Insufficient text"
RISK_LEVELS = ("Low", "Moderate", "High", "Critical", "Insufficient Evidence")
QR_BANDS = ("Low", "Medium", "High", "Inconclusive")

MAX_FINDINGS = 5
MAX_LIST = 10
MAX_HISTORY = 5
MAX_TEXT = 400

OVERVIEW_NOTICES = [
    NO_ACCUSATION_NOTICE,
    "Scores shown here are reproduced unchanged from the module that produced them. They are heuristic "
    "indicators, not probabilities, and no new or combined score is calculated in this overview.",
    "Decoded QR and barcode contents are not shown here. Links are never opened or fetched automatically; "
    "open the detailed QR analysis to review masked content.",
]
OVERVIEW_LIMITATIONS = [
    "This overview summarizes stored results only. Analyses that have not been run are listed as pending; "
    "they are never assumed to be clean.",
    "Only the most significant findings of each module are listed. The detailed module reports below contain "
    "every finding with its full evidence.",
    "A unified report or risk assessment generated before a newer module run does not include that run; such "
    "results are marked as out of date until they are regenerated.",
]


class ScanNotFoundForOverviewError(LookupError):
    """The requested scan does not exist."""


def _ensure_trustmatrix(db: Database) -> None:
    if getattr(db, "name", None) != "trustmatrix":
        raise ValueError("The overview only reads the 'trustmatrix' database.")


def _clip(value: Any, limit: int = MAX_TEXT) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _own(doc: dict[str, Any] | None, scan_id: str) -> dict[str, Any] | None:
    """Defensive cross-scan guard: discard anything that does not belong to the requested scan."""
    return doc if doc is not None and doc.get("scan_id") == scan_id else None


def _ext(file_doc: dict[str, Any] | None) -> str:
    return str((file_doc or {}).get("extension") or "").lower()


# --------------------------------------------------------------------------- status rules (shared)


def applicability(module: str, scan: dict[str, Any], file_doc: dict[str, Any] | None) -> tuple[bool, str | None]:
    """Whether a module applies to this scan, using each module's own input rules."""
    if module in FORENSIC_MODULES:
        return module_applicability(module, scan, file_doc)
    if module in (BARCODE_MODULE, QR_MODULE):
        if scan.get("input_type") == "image" and _ext(file_doc) in SCANNABLE_IMAGE_EXTENSIONS:
            return True, None
        return False, "Barcode and QR analysis apply to JPG and PNG image uploads only."
    if any(module_applicability(m, scan, file_doc)[0] for m in FORENSIC_MODULES):
        return True, None
    return False, "No forensic module applies to this input type, so there is nothing to combine or assess."


def forensic_status(module: str, applicable: bool, attempt: str, run: dict[str, Any] | None) -> tuple[str, str | None]:
    if not applicable and run is None:
        return NOT_APPLICABLE, None
    if attempt == "processing":
        return PROCESSING, "An analysis run is in progress; its results are not available yet."
    if attempt == "failed":
        return FAILED, "The most recent analysis attempt failed."
    if run is None:
        return PENDING, "This analysis has not been run for this scan."
    if module == TEXT_MODULE and run.get("overall_classification") == INSUFFICIENT_TEXT:
        return INSUFFICIENT, "There was not enough text for a reliable text classification."
    if module != TEXT_MODULE and run.get("overall_interpretation") == INSUFFICIENT_INTERPRETATION:
        return INSUFFICIENT, "The module completed but its evidence was inconclusive."
    return COMPLETED, None


def stored_status(module: str, applicable: bool, doc: dict[str, Any] | None) -> tuple[str, str | None]:
    """Status for modules whose results are only stored once complete (barcode, QR, reports)."""
    if doc is None:
        if not applicable:
            return NOT_APPLICABLE, None
        if module == KNOWLEDGE_MODULE:
            return PENDING, "Knowledge references are retrieved when a unified intelligence report is generated."
        return PENDING, "This analysis has not been run for this scan."
    if module == QR_MODULE and doc.get("outcome") == "inconclusive":
        return INSUFFICIENT, "QR codes were located but none could be read or assessed."
    if module == RISK_MODULE and doc.get("assessment_status") == "insufficient_evidence":
        return INSUFFICIENT, "The risk assessment found insufficient evidence for a score."
    if module == KNOWLEDGE_MODULE:
        status = (doc.get("knowledge") or {}).get("status")
        if status == "empty_corpus":
            return INSUFFICIENT, "The knowledge base contains no sources, so no references could be retrieved."
        if status == "unavailable":
            return FAILED, "Knowledge retrieval was unavailable when the report was generated."
        if status == "no_matches":
            return COMPLETED, "No knowledge base passage matched this scan's findings."
    return COMPLETED, None


# --------------------------------------------------------------------------- per-scan overview


def _finding_ref(f: dict[str, Any]) -> dict[str, Any]:
    loc = f.get("location") or {}
    return {
        "finding_id": f.get("finding_id"),
        "title": _clip(f.get("title"), 200) or "Finding",
        "severity": f.get("severity") if f.get("severity") in SEVERITY_ORDER else None,
        "category": f.get("analysis_type"),
        "statement_type": f.get("statement_type"),
        "page_number": loc.get("page_number"),
        "evidence_id": f.get("evidence_id"),
        "source_run_id": f.get("source_run_id"),
        "description": _clip(f.get("description")),
    }


def _metric(label: str, value: Any) -> dict[str, Any]:
    if value is not None and not isinstance(value, (str, int, float, bool)):
        value = _clip(value, 200)
    return {"label": label, "value": value}


def _base(module: str, applicable: bool, status: str, note: str | None) -> dict[str, Any]:
    label, phase = MODULE_INFO[module]
    return {
        "module": module, "label": label, "phase": phase, "applicable": applicable, "status": status,
        "status_note": note, "latest_attempt_status": None, "source_collection": None, "source_id": None,
        "completed_at": None, "from_previous_run": False, "stale": False, "headline": None, "metrics": [],
        "findings": [], "finding_total": 0, "severity_counts": {}, "notes": [], "run_count": 0,
    }


def _forensic_overview(db: Database, scan: dict, file_doc: dict | None, module: str) -> tuple[dict, dict | None]:
    scan_id = scan["scan_id"]
    state = collect_module_state(db, scan, file_doc, module)
    run = _own(state.get("run"), scan_id)
    attempt = str(scan.get(SCAN_STATUS_FIELDS[module]) or "not_started")
    status, note = forensic_status(module, state["applicable"], attempt, run)
    out = _base(module, state["applicable"], status, note or (state["note"] if status == NOT_APPLICABLE else None))
    out["latest_attempt_status"] = attempt
    out["run_count"] = db["detection_results"].count_documents({"scan_id": scan_id, "module": module})
    if run is None:
        return out, None
    out["source_collection"] = "detection_results"
    out["source_id"] = state["run_id"]
    out["completed_at"] = state["run_completed_at"]
    out["from_previous_run"] = status in (PROCESSING, FAILED)
    if out["from_previous_run"]:
        out["status_note"] = f"{note} The summary below is from the most recent completed run."
    try:
        state["evidence"] = [e for e in state["evidence"] if e.get("scan_id") == scan_id]
        findings = normalize_module_findings(state)
    except Exception:  # noqa: BLE001 - never fail the overview because one module's evidence is malformed
        logger.warning("Overview could not normalize findings for module %s.", module)
        findings = []
        out["notes"].append("Findings could not be summarized here; open the detailed module report.")
    ranked = sorted(findings, key=lambda f: (-SEVERITY_ORDER.get(f.get("severity"), 0), f.get("finding_id") or ""))
    out["findings"] = [_finding_ref(f) for f in ranked[:MAX_FINDINGS]]
    out["finding_total"] = len(findings)
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.get("severity") or "info"] = counts.get(f.get("severity") or "info", 0) + 1
    out["severity_counts"] = counts

    if module == TEXT_MODULE:
        out["headline"] = _clip(run.get("overall_classification"), 120)
        out["metrics"] = [
            _metric("Confidence band", run.get("confidence_band")),
            _metric("Language", run.get("language")),
            _metric("Text source", run.get("text_source")),
            _metric("Model evaluation", run.get("evaluation_status")),
        ]
        if run.get("confidence_note"):
            out["notes"].append(_clip(run["confidence_note"]))
        out["notes"].append("Text classification describes writing-style patterns; it does not establish authorship or fraud.")
    else:
        out["headline"] = _clip(run.get("overall_interpretation"), 200)
        out["metrics"] = [_metric("Anomaly score", run.get("anomaly_score")),
                          _metric("Score label", run.get("anomaly_score_label")),
                          _metric("Evidence items", run.get("evidence_count"))]
        if module == DOCUMENT_MODULE:
            out["metrics"] += [_metric("Document type", run.get("document_type")), _metric("Pages", run.get("page_count"))]
        else:
            dims = run.get("dimensions") or {}
            if dims.get("width") and dims.get("height"):
                out["metrics"].append(_metric("Dimensions", f"{dims['width']} × {dims['height']} px"))
        if run.get("reliability_notice"):
            out["notes"].append(_clip(run["reliability_notice"]))
    out["metrics"] = [m for m in out["metrics"] if m["value"] is not None]
    return out, run


def _latest(db: Database, collection: str, query: dict, sort_field: str) -> dict | None:
    return db[collection].find_one(query, NO_ID, sort=[(sort_field, DESCENDING)])


def _barcode_overview(db: Database, scan: dict, file_doc: dict | None) -> dict:
    scan_id = scan["scan_id"]
    applicable, reason = applicability(BARCODE_MODULE, scan, file_doc)
    doc = _own(_latest(db, BARCODE_COLLECTION, {"scan_id": scan_id}, "created_at"), scan_id)
    status, note = stored_status(BARCODE_MODULE, applicable, doc)
    out = _base(BARCODE_MODULE, applicable, status, note or reason)
    out["run_count"] = db[BARCODE_COLLECTION].count_documents({"scan_id": scan_id})
    if doc is None:
        return out
    s = doc.get("summary") or {}
    out.update(source_collection=BARCODE_COLLECTION, source_id=doc.get("analysis_id"), completed_at=doc.get("created_at"),
               headline=_clip(doc.get("message"), 200))
    out["metrics"] = [_metric("Detected", s.get("total_detected")), _metric("Valid", s.get("valid_count")),
                      _metric("Invalid", s.get("invalid_count")), _metric("Unreadable", s.get("unreadable_count")),
                      _metric("Unsupported formats", s.get("unsupported_count"))]
    out["metrics"] = [m for m in out["metrics"] if m["value"] is not None]
    # Values are deliberately omitted: a Code 128 label can carry serials or other private data.
    items = []
    for b in (doc.get("barcodes") or [])[:MAX_FINDINGS]:
        if b.get("decode_status") == "unreadable":
            state = "unreadable"
        else:
            state = "check digit valid" if b.get("is_valid") else "check digit invalid"
        catalog = (b.get("catalog") or {}).get("status")
        items.append({"finding_id": b.get("barcode_id"), "title": f"{b.get('format') or 'Barcode'}: {state}",
                      "severity": None, "category": "barcode", "statement_type": "direct_observation",
                      "page_number": None, "evidence_id": None, "source_run_id": doc.get("analysis_id"),
                      "description": f"Catalog lookup: {catalog.replace('_', ' ')}." if catalog else None})
    out["findings"] = items
    out["finding_total"] = len(doc.get("barcodes") or [])
    out["notes"].append("A valid barcode or catalog listing never proves that a physical product is authentic.")
    return out


def _qr_overview(db: Database, scan: dict, file_doc: dict | None) -> dict:
    scan_id = scan["scan_id"]
    applicable, reason = applicability(QR_MODULE, scan, file_doc)
    doc = _own(_latest(db, QR_COLLECTION, {"scan_id": scan_id}, "created_at"), scan_id)
    status, note = stored_status(QR_MODULE, applicable, doc)
    out = _base(QR_MODULE, applicable, status, note or reason)
    out["run_count"] = db[QR_COLLECTION].count_documents({"scan_id": scan_id})
    if doc is None:
        return out
    s, overall = doc.get("summary") or {}, doc.get("overall") or {}
    out.update(source_collection=QR_COLLECTION, source_id=doc.get("analysis_id"), completed_at=doc.get("created_at"),
               headline=_clip(doc.get("message"), 200))
    out["metrics"] = [m for m in (
        _metric("QR security indicator", overall.get("score")), _metric("Band", overall.get("band")),
        _metric("Detected", s.get("total_detected")), _metric("Decoded", s.get("decoded_count")),
        _metric("Payload types", ", ".join(sorted((s.get("by_payload_type") or {}).keys())) or None),
    ) if m["value"] is not None]
    # Indicator titles only: no decoded content, evidence strings or URLs are copied into the overview.
    items, counts = [], {}
    for q in doc.get("qr_codes") or []:
        for ind in q.get("indicators") or []:
            sev = ind.get("severity")
            counts[sev] = counts.get(sev, 0) + 1
            if sev in ("medium", "high"):
                items.append({"finding_id": ind.get("indicator_id"), "title": _clip(ind.get("title"), 200) or "Indicator",
                              "severity": sev, "category": ind.get("code"), "statement_type": "rule_based_interpretation",
                              "page_number": None, "evidence_id": None, "source_run_id": doc.get("analysis_id"),
                              "description": f"QR code {q.get('qr_id')} · {q.get('band')}"})
    items.sort(key=lambda f: -SEVERITY_ORDER.get(f["severity"], 0))
    out["findings"], out["finding_total"], out["severity_counts"] = items[:MAX_FINDINGS], len(items), counts
    out["notes"].append(_clip(overall.get("score_label")) or "The QR security indicator is not a probability.")
    return out


def _report_overviews(db: Database, scan: dict, file_doc: dict | None, latest_runs: dict[str, dict | None]):
    scan_id = scan["scan_id"]
    report = _own(_latest(db, REPORTS, {"scan_id": scan_id, "report_type": INTELLIGENCE_REPORT_TYPE}, "generated_at"), scan_id)
    assessment = _own(_latest(db, REPORTS, {"scan_id": scan_id, "report_type": RISK_REPORT_TYPE}, "generated_at"), scan_id)

    # Phase 10 unified intelligence
    applicable, reason = applicability(INTELLIGENCE_MODULE, scan, file_doc)
    status, note = stored_status(INTELLIGENCE_MODULE, applicable, report)
    intel = _base(INTELLIGENCE_MODULE, applicable, status, note or reason)
    intel["run_count"] = db[REPORTS].count_documents({"scan_id": scan_id, "report_type": INTELLIGENCE_REPORT_TYPE})
    stale_modules = []
    if report is not None:
        findings = report.get("findings") or {}
        total = sum(len(v or []) for v in findings.values())
        intel.update(source_collection=REPORTS, source_id=report.get("report_id"), completed_at=report.get("generated_at"),
                     headline=_clip((report.get("executive_summary") or {}).get("headline"), 300), finding_total=total)
        intel["metrics"] = [_metric("Coverage", report.get("overall_status")),
                            _metric("Findings combined", total),
                            _metric("Cross-module correlations", len(report.get("correlations") or [])),
                            _metric("Insufficient-evidence notes", len(report.get("insufficient_evidence") or []))]
        source_runs = report.get("source_runs") or {}
        for module in FORENSIC_MODULES:
            run = latest_runs.get(module)
            current = None if run is None else str(run.get("detection_run_id") or run.get("run_id"))
            if current and source_runs.get(module) != current:
                stale_modules.append(MODULE_INFO[module][0])
        if stale_modules:
            intel["stale"] = True
            intel["notes"].append("Out of date: newer results exist for " + ", ".join(stale_modules)
                                  + ". Regenerate the unified report to include them.")
        notices = report.get("notices") or {}
        for value in notices.values() if isinstance(notices, dict) else []:
            if isinstance(value, str):
                intel["notes"].append(_clip(value))

    # Phase 9 knowledge references (only those genuinely retrieved for the latest report)
    applicable_k, _ = applicability(KNOWLEDGE_MODULE, scan, file_doc)
    status, note = stored_status(KNOWLEDGE_MODULE, applicable_k, report)
    knowledge = _base(KNOWLEDGE_MODULE, applicable_k, status, note or reason)
    refs: list[dict[str, Any]] = []
    k = (report or {}).get("knowledge") or {}
    if report is not None:
        knowledge.update(source_collection=REPORTS, source_id=report.get("report_id"), completed_at=report.get("generated_at"),
                         run_count=intel["run_count"])
        if k.get("status") == "available":
            for r in (k.get("references") or [])[:MAX_LIST]:
                refs.append({"citation_id": str(r.get("citation_id")), "source_title": _clip(r.get("source_title"), 200),
                             "section": _clip(r.get("section"), 200), "page_start": r.get("page_start"),
                             "page_end": r.get("page_end"), "relevance_score": float(r.get("relevance_score") or 0),
                             "retrieved_for": [str(x) for x in (r.get("retrieved_for") or [])][:MAX_LIST]})
        knowledge["finding_total"] = len(k.get("references") or []) if k.get("status") == "available" else 0
        knowledge["metrics"] = [m for m in (_metric("Retrieval status", k.get("status")),
                                            _metric("References", knowledge["finding_total"]),
                                            _metric("Retrieval method", k.get("retrieval_method"))) if m["value"] is not None]
        if k.get("grounding_notice"):
            knowledge["notes"].append(_clip(k["grounding_notice"]))
        knowledge["stale"] = intel["stale"]

    # Phase 11 risk assessment (reproduced unchanged; never recalculated here)
    applicable_r, _ = applicability(RISK_MODULE, scan, file_doc)
    status, note = stored_status(RISK_MODULE, applicable_r, assessment)
    risk_mod = _base(RISK_MODULE, applicable_r, status, note or reason)
    risk_mod["run_count"] = db[REPORTS].count_documents({"scan_id": scan_id, "report_type": RISK_REPORT_TYPE})
    risk = None
    if assessment is not None:
        latest_report_id = (report or {}).get("report_id")
        stale = bool(latest_report_id and assessment.get("source_report_id") != latest_report_id) or intel["stale"]
        stale_note = ("Out of date: the assessment was generated from an earlier unified report or before newer module "
                      "results. Regenerate it to include the latest evidence.") if stale else None
        conf = assessment.get("confidence") or {}
        risk = {
            "assessment_id": assessment.get("assessment_id"),
            "generated_at": assessment.get("generated_at"),
            "methodology_version": assessment.get("methodology_version"),
            "assessment_status": assessment.get("assessment_status"),
            "risk_score": assessment.get("risk_score"),
            "risk_level": assessment.get("risk_level"),
            "score_label": _clip(assessment.get("score_label")),
            "summary": _clip(assessment.get("summary"), 800),
            "confidence_score": conf.get("score"),
            "confidence_level": conf.get("level"),
            "confidence_label": _clip(conf.get("label")),
            "source_report_id": assessment.get("source_report_id"),
            "stale": stale,
            "stale_note": stale_note,
            "drivers": [{
                "rank": d.get("rank"), "module_label": d.get("module_label"), "category": d.get("category"),
                "detected": _clip(d.get("detected")), "why_it_matters": _clip(d.get("why_it_matters")),
                "severity": d.get("severity"), "reliability": d.get("reliability"),
                "contribution": _clip(d.get("contribution"), 200), "points": d.get("points"),
                "finding_ids": list(d.get("finding_ids") or [])[:MAX_LIST],
                "evidence_ids": list(d.get("evidence_ids") or [])[:MAX_LIST],
                "pages": list(d.get("pages") or [])[:MAX_LIST], "source_run_id": d.get("source_run_id"),
            } for d in (assessment.get("drivers") or [])[:MAX_LIST]],
            "recommendations": [{
                "priority": r.get("priority"), "action": _clip(r.get("action")), "rationale": _clip(r.get("rationale")),
                "modules": list(r.get("modules") or []),
            } for r in (assessment.get("recommendations") or [])[:MAX_LIST]],
            "limitations": [_clip(x) for x in (assessment.get("limitations") or [])[:MAX_LIST]],
            "notice": _clip(assessment.get("notice"), 800),
        }
        risk_mod.update(source_collection=REPORTS, source_id=assessment.get("assessment_id"),
                        completed_at=assessment.get("generated_at"), stale=stale,
                        headline=f"{assessment.get('risk_level')}"
                                 + (f" · {assessment['risk_score']}/100" if assessment.get("risk_score") is not None else ""),
                        finding_total=len(assessment.get("drivers") or []))
        risk_mod["metrics"] = [m for m in (_metric("Risk level", assessment.get("risk_level")),
                                           _metric("Risk score", assessment.get("risk_score")),
                                           _metric("Confidence", conf.get("level")),
                                           _metric("Methodology", assessment.get("methodology_version"))) if m["value"] is not None]
        if stale_note:
            risk_mod["notes"].append(stale_note)
    return intel, knowledge, risk_mod, risk, refs, assessment, (k.get("status") if report is not None else None)


def _history(db: Database, scan_id: str) -> list[dict[str, Any]]:
    history = []

    def add(module: str, collection: str, query: dict, sort_field: str, id_fields: tuple[str, ...], summarize) -> None:
        q = {"scan_id": scan_id, **query}
        count = db[collection].count_documents(q)
        items = []
        for d in db[collection].find(q, NO_ID).sort(sort_field, DESCENDING).limit(MAX_HISTORY):
            if d.get("scan_id") != scan_id:
                continue
            ident = next((str(d[f]) for f in id_fields if d.get(f)), None)
            items.append({"id": ident or "—", "created_at": d.get(sort_field), "summary": _clip(summarize(d), 160)})
        history.append({"module": module, "label": MODULE_INFO[module][0], "count": count, "items": items})

    add(DOCUMENT_MODULE, "detection_results", {"module": DOCUMENT_MODULE}, "created_at", ("run_id",),
        lambda d: d.get("overall_interpretation"))
    add(IMAGE_MODULE, "detection_results", {"module": IMAGE_MODULE}, "created_at", ("run_id",),
        lambda d: d.get("overall_interpretation"))
    add(TEXT_MODULE, "detection_results", {"module": TEXT_MODULE}, "created_at", ("detection_run_id", "run_id"),
        lambda d: d.get("overall_classification"))
    add(BARCODE_MODULE, BARCODE_COLLECTION, {}, "created_at", ("analysis_id",), lambda d: d.get("outcome"))
    add(QR_MODULE, QR_COLLECTION, {}, "created_at", ("analysis_id",),
        lambda d: f"{(d.get('overall') or {}).get('band')}" + (f" · {(d.get('overall') or {}).get('score')}"
                                                                if (d.get("overall") or {}).get("score") is not None else ""))
    add(INTELLIGENCE_MODULE, REPORTS, {"report_type": INTELLIGENCE_REPORT_TYPE}, "generated_at", ("report_id",),
        lambda d: d.get("overall_status"))
    add(RISK_MODULE, REPORTS, {"report_type": RISK_REPORT_TYPE}, "generated_at", ("assessment_id",),
        lambda d: f"{d.get('risk_level')}" + (f" · {d.get('risk_score')}" if d.get("risk_score") is not None else ""))
    return [h for h in history if h["count"]]


def _file_info(file_doc: dict | None) -> dict | None:
    if not file_doc:
        return None
    return {k: file_doc.get(k) for k in ("file_id", "original_filename", "extension", "detected_content_type", "size_bytes",
                                         "sha256", "source", "preprocessing_status", "character_count", "word_count",
                                         "created_at")}


def _completeness(modules: list[dict]) -> dict[str, Any]:
    counts = {s: 0 for s in STATUSES}
    for m in modules:
        counts[m["status"]] += 1
    applicable = len(modules) - counts[NOT_APPLICABLE]
    done = counts[COMPLETED] + counts[INSUFFICIENT]
    if applicable == 0:
        label = "No analysis module applies to this scan."
    elif done == applicable:
        label = "All applicable analyses have results."
    else:
        label = f"{done} of {applicable} applicable analyses have results."
    return {"applicable": applicable, **counts, "label": label}


def get_scan_overview(db: Database, scan_id: str) -> dict[str, Any]:
    """Unified, read-only overview of every module's stored result for one scan."""
    _ensure_trustmatrix(db)
    scan = db["scans"].find_one({"scan_id": scan_id}, NO_ID)
    if scan is None:
        raise ScanNotFoundForOverviewError(f"Scan '{scan_id}' not found.")
    file_doc = _own(db["scan_files"].find_one({"scan_id": scan_id}, NO_ID), scan_id)

    by_module: dict[str, dict] = {}
    latest_runs: dict[str, dict | None] = {}
    for module in FORENSIC_MODULES:
        by_module[module], latest_runs[module] = _forensic_overview(db, scan, file_doc, module)
    by_module[BARCODE_MODULE] = _barcode_overview(db, scan, file_doc)
    by_module[QR_MODULE] = _qr_overview(db, scan, file_doc)
    intel, knowledge, risk_mod, risk, refs, assessment, knowledge_status = _report_overviews(db, scan, file_doc, latest_runs)
    by_module[INTELLIGENCE_MODULE], by_module[KNOWLEDGE_MODULE], by_module[RISK_MODULE] = intel, knowledge, risk_mod
    modules = [by_module[m] for m in MODULE_ORDER]

    missing: list[dict[str, Any]] = []
    for m in modules:
        if m["status"] in (PENDING, PROCESSING, FAILED, INSUFFICIENT) or m["stale"]:
            reason = m["status_note"] or ("Results are out of date." if m["stale"] else "No result available.")
            missing.append({"module": m["module"], "label": m["label"], "status": m["status"], "reason": reason})
    for item in (assessment or {}).get("missing_evidence") or []:
        missing.append({"module": RISK_MODULE, "label": item.get("item") or "Risk assessment",
                        "status": item.get("status"), "reason": _clip(item.get("impact")) or "—"})

    return {
        "overview_version": OVERVIEW_VERSION,
        "generated_at": datetime.now(timezone.utc),
        "scan": {
            "scan_id": scan_id,
            "input_type": scan.get("input_type"),
            "status": scan.get("status"),
            "original_filename": scan.get("original_filename") or (file_doc or {}).get("original_filename"),
            "ocr_status": scan.get("ocr_status") or "not_started",
            "created_at": scan.get("created_at"),
            "updated_at": scan.get("updated_at"),
        },
        "file": _file_info(file_doc),
        "completeness": _completeness(modules),
        "modules": modules,
        "risk": risk,
        "knowledge_status": knowledge_status,
        "knowledge_references": refs,
        "missing_evidence": missing[:30],
        "limitations": list(OVERVIEW_LIMITATIONS),
        "history": _history(db, scan_id),
        "notices": list(OVERVIEW_NOTICES),
    }


# --------------------------------------------------------------------------- dashboard overview


def _latest_per_scan(db: Database, collection: str, match: dict, sort_field: str, fields: dict[str, str],
                     key_fields: tuple[str, ...] = ("scan_id",)) -> list[dict[str, Any]]:
    group_id = {k: f"${k}" for k in key_fields}
    pipeline = [
        {"$match": {**match, "scan_id": {"$type": "string"}}},
        {"$sort": {sort_field: -1}},
        {"$group": {"_id": group_id, **{name: {"$first": f"${path}"} for name, path in fields.items()}}},
    ]
    out = []
    for row in db[collection].aggregate(pipeline):
        out.append({**row["_id"], **{k: v for k, v in row.items() if k != "_id"}})
    return out


ENGINE_SPECS = (
    ("document_forensics", "Document Forensics"), ("ocr", "OCR (Bangla & English)"), ("image_forensics", "Image Forensics"),
    ("ai_text_detection", "AI Text Detection"), ("barcode", "Barcode Decoder"), ("qr", "QR Security Engine"),
    ("knowledge_base", "Knowledge Base"), ("unified_intelligence", "Unified Intelligence"),
    ("risk_assessment", "Risk Intelligence"),
)


def _engine_statuses(db: Database) -> list[dict[str, Any]]:
    """Local engine readiness from each module's own health function (no network calls)."""
    from app.config import get_settings

    settings = get_settings()

    def check(engine: str):
        if engine == "document_forensics":
            from app.services.forensics.forensics_service import get_forensics_health
            h = get_forensics_health()
            return ("available" if h.get("status") == "ready" else "degraded"), h.get("analysis_version"), None
        if engine == "ocr":
            from app.services.ocr.ocr_service import get_ocr_engine_health
            h = get_ocr_engine_health(settings)
            if h.get("ready"):
                return "available", h.get("tesseract_version"), None
            return "unavailable", None, "Tesseract or its language models are not available."
        if engine == "image_forensics":
            from app.services.image_forensics.image_forensics_service import get_image_forensics_health
            h = get_image_forensics_health(settings=settings)
            return ("available" if h.get("status") == "ready" else "degraded"), h.get("analysis_version"), None
        if engine == "ai_text_detection":
            from app.services.text_detection.text_detection_service import get_text_detection_health
            h = get_text_detection_health(settings=settings)
            if not h.get("model_available"):
                return "degraded", h.get("engine_version"), "No trained model is available; rule-based indicators only."
            if not h.get("integrity_healthy", True):
                return "degraded", h.get("model_version"), "The model artifact failed its integrity check."
            return "available", h.get("model_version"), h.get("training_status") and f"Training status: {h['training_status']}."
        if engine == "barcode":
            from app.services.barcode.detector import engine_info
            return "available", engine_info().get("version"), None
        if engine == "qr":
            from app.services.qr.decoder import qr_engine_info
            from app.services.qr.qr_service import QR_SERVICE_VERSION
            qr_engine_info()
            return "available", QR_SERVICE_VERSION, "Offline only: links are never fetched."
        if engine == "knowledge_base":
            from app.services.knowledge.knowledge_service import get_knowledge_health
            h = get_knowledge_health(db, settings=settings)
            if h.get("status") == "ready":
                return "available", None, f"{h.get('source_count', 0)} source(s), {h.get('chunk_count', 0)} passage(s)."
            return "degraded", None, "No knowledge sources have been ingested yet."
        if engine == "unified_intelligence":
            from app.services.intelligence import get_intelligence_health
            h = get_intelligence_health()
            return ("available" if h.get("status") == "ready" else "degraded"), h.get("engine_version"), None
        from app.services.risk.risk_service import get_risk_methodology
        meth = get_risk_methodology()
        return "available", meth.get("methodology_version") or meth.get("version") or meth.get("engine_version"), None

    out = []
    for engine, label in ENGINE_SPECS:
        try:
            status, version, note = check(engine)
        except Exception:  # noqa: BLE001 - report unavailability without leaking internals
            logger.warning("Engine status check failed for %s.", engine)
            status, version, note = "unavailable", None, "The engine could not be checked."
        out.append({"engine": engine, "label": label, "status": status,
                    "version": None if version is None else str(version), "note": note})
    return out


def get_dashboard_overview(db: Database, *, recent_limit: int = 8, include_engines: bool = True) -> dict[str, Any]:
    """Real, read-only dashboard statistics across all scans. No value is estimated or hard-coded."""
    _ensure_trustmatrix(db)
    scans = list(db["scans"].find({"scan_id": {"$type": "string"}},
                                  {"_id": False, "scan_id": True, "input_type": True, "status": True, "created_at": True,
                                   "original_filename": True, **{f: True for f in SCAN_STATUS_FIELDS.values()}}))
    files = {f["scan_id"]: f for f in db["scan_files"].find({"scan_id": {"$type": "string"}},
                                                           {"_id": False, "scan_id": True, "extension": True,
                                                            "original_filename": True})}
    runs = {(r["scan_id"], r["module"]): r for r in _latest_per_scan(
        db, "detection_results", {"module": {"$in": list(FORENSIC_MODULES)}}, "created_at",
        {"overall_interpretation": "overall_interpretation", "overall_classification": "overall_classification"},
        key_fields=("scan_id", "module"))}
    barcodes = {r["scan_id"]: r for r in _latest_per_scan(db, BARCODE_COLLECTION, {}, "created_at", {"outcome": "outcome"})}
    qrs = {r["scan_id"]: r for r in _latest_per_scan(db, QR_COLLECTION, {}, "created_at",
                                                     {"outcome": "outcome", "band": "overall.band"})}
    reports = {r["scan_id"]: r for r in _latest_per_scan(db, REPORTS, {"report_type": INTELLIGENCE_REPORT_TYPE},
                                                         "generated_at", {"knowledge_status": "knowledge.status"})}
    risks = {r["scan_id"]: r for r in _latest_per_scan(db, REPORTS, {"report_type": RISK_REPORT_TYPE}, "generated_at",
                                                       {"assessment_status": "assessment_status", "risk_level": "risk_level",
                                                        "risk_score": "risk_score"})}

    tallies = {m: {s: 0 for s in STATUSES} for m in MODULE_ORDER}
    per_scan_done: dict[str, tuple[int, int]] = {}
    by_type: dict[str, int] = {}
    by_status: dict[str, int] = {}
    risk_counts = {level: 0 for level in RISK_LEVELS}
    qr_counts = {band: 0 for band in QR_BANDS}
    for scan in scans:
        sid = scan["scan_id"]
        file_doc = files.get(sid)
        by_type[str(scan.get("input_type"))] = by_type.get(str(scan.get("input_type")), 0) + 1
        by_status[str(scan.get("status"))] = by_status.get(str(scan.get("status")), 0) + 1
        statuses = {}
        for module in FORENSIC_MODULES:
            applicable, _ = applicability(module, scan, file_doc)
            attempt = str(scan.get(SCAN_STATUS_FIELDS[module]) or "not_started")
            statuses[module] = forensic_status(module, applicable, attempt, runs.get((sid, module)))[0]
        for module, store in ((BARCODE_MODULE, barcodes), (QR_MODULE, qrs), (INTELLIGENCE_MODULE, reports), (RISK_MODULE, risks)):
            applicable, _ = applicability(module, scan, file_doc)
            statuses[module] = stored_status(module, applicable, store.get(sid))[0]
        applicable_k, _ = applicability(KNOWLEDGE_MODULE, scan, file_doc)
        rep = reports.get(sid)
        statuses[KNOWLEDGE_MODULE] = stored_status(
            KNOWLEDGE_MODULE, applicable_k, None if rep is None else {"knowledge": {"status": rep.get("knowledge_status")}})[0]
        for module, status in statuses.items():
            tallies[module][status] += 1
        applicable_n = sum(1 for s in statuses.values() if s != NOT_APPLICABLE)
        done_n = sum(1 for s in statuses.values() if s in (COMPLETED, INSUFFICIENT))
        per_scan_done[sid] = (done_n, applicable_n)
        if sid in risks and risks[sid].get("risk_level") in risk_counts:
            risk_counts[risks[sid]["risk_level"]] += 1
        if sid in qrs and qrs[sid].get("band") in qr_counts:
            qr_counts[qrs[sid]["band"]] += 1

    module_tallies = [{"module": m, "label": MODULE_INFO[m][0], "phase": MODULE_INFO[m][1],
                       "applicable": len(scans) - tallies[m][NOT_APPLICABLE], **tallies[m]} for m in MODULE_ORDER]
    completed = sum(t[COMPLETED] + t[INSUFFICIENT] for t in tallies.values())
    pending = sum(t[PENDING] for t in tallies.values())
    processing = sum(t[PROCESSING] for t in tallies.values())
    failed = sum(t[FAILED] for t in tallies.values())

    recent_docs = sorted((s for s in scans if s.get("created_at") is not None),
                         key=lambda s: s["created_at"], reverse=True)[:recent_limit]
    recent = []
    for s in recent_docs:
        sid = s["scan_id"]
        risk = risks.get(sid) or {}
        done_n, applicable_n = per_scan_done[sid]
        recent.append({"scan_id": sid, "original_filename": s.get("original_filename") or (files.get(sid) or {}).get("original_filename"),
                       "input_type": s.get("input_type"), "status": s.get("status"), "created_at": s["created_at"],
                       "risk_level": risk.get("risk_level"), "risk_score": risk.get("risk_score"),
                       "modules_with_results": done_n, "modules_applicable": applicable_n})

    activity: dict[str, int] = {}
    for s in scans:
        created = s.get("created_at")
        if isinstance(created, datetime):
            day = created.strftime("%Y-%m-%d")
            activity[day] = activity.get(day, 0) + 1
    activity_points = [{"date": d, "count": activity[d]} for d in sorted(activity)[-14:]]

    def counts(d: dict[str, int], order: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        keys = order or tuple(sorted(d, key=lambda k: (-d[k], k)))
        return [{"key": k, "count": d.get(k, 0)} for k in keys]

    return {
        "overview_version": OVERVIEW_VERSION,
        "generated_at": datetime.now(timezone.utc),
        "total_scans": len(scans),
        "scans_by_type": counts(by_type),
        "scans_by_status": counts(by_status),
        "activity": activity_points,
        "analyses": {"with_results": completed, "processing": processing, "pending": pending, "failed": failed},
        "module_tallies": module_tallies,
        "risk_distribution": counts(risk_counts, RISK_LEVELS),
        "risk_assessed_scans": sum(risk_counts.values()),
        "risk_not_assessed_scans": len(scans) - sum(risk_counts.values()),
        "qr_band_distribution": counts(qr_counts, QR_BANDS),
        "recent_scans": recent,
        "engines": _engine_statuses(db) if include_engines else [],
        "notices": [
            "Risk levels come from stored Phase 11 assessments (latest per scan). Scans without an assessment are "
            "counted as not assessed, never as low risk.",
            "Risk scores are indicators of how strongly evidence warrants review, not probabilities of fraud.",
        ],
    }
