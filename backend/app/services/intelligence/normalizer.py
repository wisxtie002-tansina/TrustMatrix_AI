"""Read-only collection and normalization of Phase 6, 7 and 8 results for the intelligence report.

Every function here only *reads* `scans`, `scan_files`, `detection_results` and `evidence`.
Severities, interpretations and scores are copied verbatim from the producing module; nothing is
re-scored. Each normalized finding keeps the original `evidence_id` (when one exists) and the
`source_run_id` that produced it, so every statement in a report can be traced back.
"""

from typing import Any

from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database

from app.services.forensics.forensics_service import (
    FORENSICS_MODULE_NAME,
    SUPPORTED_FORENSICS_EXTENSIONS,
)
from app.services.image_forensics.evidence_builder import IMAGE_FORENSICS_MODULE_NAME
from app.services.image_forensics.image_forensics_service import (
    SUPPORTED_IMAGE_FORENSICS_EXTENSIONS,
)
from app.services.text_detection.text_detection_service import TEXT_DETECTION_MODULE_NAME

DOCUMENT_MODULE = FORENSICS_MODULE_NAME
TEXT_MODULE = TEXT_DETECTION_MODULE_NAME
IMAGE_MODULE = IMAGE_FORENSICS_MODULE_NAME
FORENSIC_MODULES: tuple[str, ...] = (DOCUMENT_MODULE, TEXT_MODULE, IMAGE_MODULE)

MODULE_LABELS: dict[str, str] = {
    DOCUMENT_MODULE: "Document Forensics (Phase 6)",
    TEXT_MODULE: "Text Detection (Phase 7)",
    IMAGE_MODULE: "Image Forensics (Phase 8)",
}
FINDING_PREFIX: dict[str, str] = {DOCUMENT_MODULE: "DOC", TEXT_MODULE: "TXT", IMAGE_MODULE: "IMG"}

# Field on `scans` that each module uses for its latest attempt status.
SCAN_STATUS_FIELDS: dict[str, str] = {
    DOCUMENT_MODULE: "forensics_status",
    TEXT_MODULE: "text_detection_status",
    IMAGE_MODULE: "image_forensics_status",
}

SEVERITY_ORDER: dict[str, int] = {"info": 0, "low": 1, "medium": 2, "high": 3}
VALID_SEVERITIES = tuple(SEVERITY_ORDER)

STATEMENT_DIRECT = "direct_observation"
STATEMENT_RULE = "rule_based_interpretation"
STATEMENT_MODEL = "model_output"

MAX_FINDINGS_PER_MODULE = 200
MAX_OBSERVED_CHARS = 300
MAX_TEXT_FIELD_CHARS = 1200
MAX_EXCERPT_CHARS = 240

PROJECTION_NO_ID = {"_id": False}

DOC_SEVERITY_BASIS = (
    "Severity assigned by the Phase 6 document forensics rule that produced this evidence item; "
    "copied unchanged."
)
IMAGE_SEVERITY_BASIS = (
    "Severity assigned by the Phase 8 image forensics analyzer that produced this evidence item; "
    "copied unchanged."
)
TEXT_EVIDENCE_SEVERITY_BASIS = (
    "Severity assigned by Phase 7 when the explanation was stored: AI-like indicator = medium, "
    "human-like indicator = low, neutral observation = info; copied unchanged."
)
TEXT_CLASSIFICATION_SEVERITY_BASIS = (
    "Report display rule: 'AI-like writing patterns' = medium, 'Mixed writing patterns' = low, "
    "any other classification = info. The Phase 7 classification itself is unchanged."
)
TEXT_INDICATOR_SEVERITY_BASIS = (
    "Report display rule: Phase 7 rule-based indicators pointing toward AI-like patterns = low, "
    "others = info. Indicators are stylistic measurements, not authorship evidence."
)
TEXT_SEGMENT_SEVERITY_BASIS = (
    "Report display rule: a segment that Phase 7 marked 'potentially AI-like' = medium, matching "
    "the severity Phase 7 uses for AI-like indicators."
)


def _clip(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def severity_rank(severity: str | None) -> int:
    return SEVERITY_ORDER.get(str(severity or "info"), 0)


def normalize_severity(severity: str | None) -> str:
    return severity if severity in SEVERITY_ORDER else "info"


def module_applicability(module: str, scan: dict[str, Any], file_doc: dict[str, Any] | None) -> tuple[bool, str | None]:
    """Return `(applicable, reason_if_not)` using the same file-type rules as each module."""
    input_type = scan.get("input_type")
    extension = str((file_doc or {}).get("extension") or "").lower()
    if module == DOCUMENT_MODULE:
        if input_type == "document" and extension in SUPPORTED_FORENSICS_EXTENSIONS:
            return True, None
        return False, "Document forensics applies to PDF and DOCX uploads only."
    if module == IMAGE_MODULE:
        if input_type == "image" and extension in SUPPORTED_IMAGE_FORENSICS_EXTENSIONS:
            return True, None
        return False, "Image forensics applies to JPG and PNG uploads only."
    if input_type in {"text", "document", "image"}:
        return True, None
    return False, f"Text detection does not support input type '{input_type}'."


def _latest_run(db: Database, scan_id: str, module: str) -> dict[str, Any] | None:
    return db["detection_results"].find_one(
        {"scan_id": scan_id, "module": module},
        PROJECTION_NO_ID,
        sort=[("created_at", DESCENDING)],
    )


def _run_id_of(module: str, run: dict[str, Any]) -> str:
    if module == TEXT_MODULE:
        return str(run.get("detection_run_id") or run.get("run_id"))
    return str(run.get("run_id"))


def _run_completed_at(run: dict[str, Any]) -> Any:
    return run.get("completed_at") or run.get("created_at")


def collect_module_state(
    db: Database, scan: dict[str, Any], file_doc: dict[str, Any] | None, module: str
) -> dict[str, Any]:
    """Read one module's status, latest completed run and its evidence without modifying anything."""
    scan_id = scan["scan_id"]
    applicable, not_applicable_reason = module_applicability(module, scan, file_doc)
    state: dict[str, Any] = {
        "module": module,
        "label": MODULE_LABELS[module],
        "applicable": applicable,
        "status": "not_applicable",
        "latest_attempt_status": None,
        "run_id": None,
        "run_completed_at": None,
        "note": not_applicable_reason,
        "run": None,
        "evidence": [],
    }
    run = _latest_run(db, scan_id, module)
    attempt = str(scan.get(SCAN_STATUS_FIELDS[module]) or "not_started")
    state["latest_attempt_status"] = attempt

    if not applicable and run is None:
        return state

    if attempt == "processing":
        state["status"] = "pending"
        state["note"] = "An analysis run is in progress; its results are not included yet."
    elif attempt == "failed":
        state["status"] = "failed"
        state["note"] = "The most recent analysis attempt failed."
    elif run is not None:
        state["status"] = "completed"
        state["note"] = None
    else:
        state["status"] = "missing"
        state["note"] = "This analysis has not been run for this scan."

    if run is not None:
        run_id = _run_id_of(module, run)
        state["run"] = run
        state["run_id"] = run_id
        state["run_completed_at"] = _run_completed_at(run)
        if state["status"] in {"pending", "failed"}:
            state["note"] += " The report uses the most recent completed run instead."
        state["evidence"] = list(
            db["evidence"]
            .find({"scan_id": scan_id, "run_id": run_id}, PROJECTION_NO_ID)
            .sort([("created_at", ASCENDING)])
            .limit(MAX_FINDINGS_PER_MODULE)
        )
    return state


def _location(**fields: Any) -> dict[str, Any]:
    return {
        "page_number": fields.get("page_number"),
        "content_location": _clip(fields.get("content_location"), 200),
        "segment_id": fields.get("segment_id"),
        "segment_type": fields.get("segment_type"),
        "segment_index": fields.get("segment_index"),
        "region": fields.get("region"),
        "excerpt": _clip(fields.get("excerpt"), MAX_EXCERPT_CHARS),
    }


def _finding(
    *,
    module: str,
    analysis_type: str,
    statement_type: str,
    title: str,
    description: str,
    severity: str,
    severity_basis: str,
    source_run_id: str,
    evidence_id: str | None = None,
    reference_id: str | None = None,
    location: dict[str, Any] | None = None,
    observed_value: Any = None,
    interpretation: Any = None,
    limitations: Any = None,
    created_at: Any = None,
) -> dict[str, Any]:
    return {
        "finding_id": "",  # assigned after ordering
        "module": module,
        "module_label": MODULE_LABELS[module],
        "analysis_type": analysis_type,
        "statement_type": statement_type,
        "title": _clip(title, 300) or "Untitled finding",
        "description": _clip(description, MAX_TEXT_FIELD_CHARS) or "",
        "severity": normalize_severity(severity),
        "severity_basis": severity_basis,
        "evidence_id": evidence_id,
        "reference_id": reference_id,
        "source_run_id": source_run_id,
        "location": location or _location(),
        "observed_value": _clip(observed_value, MAX_OBSERVED_CHARS),
        "interpretation": _clip(interpretation, MAX_TEXT_FIELD_CHARS),
        "limitations": _clip(limitations, MAX_TEXT_FIELD_CHARS),
        "created_at": created_at,
    }


def normalize_document_findings(state: dict[str, Any]) -> list[dict[str, Any]]:
    run_id = state["run_id"]
    findings = []
    for ev in state["evidence"]:
        findings.append(
            _finding(
                module=DOCUMENT_MODULE,
                analysis_type=str(ev.get("category") or "unknown"),
                statement_type=STATEMENT_DIRECT,
                title=ev.get("title"),
                description=ev.get("description"),
                severity=ev.get("severity"),
                severity_basis=DOC_SEVERITY_BASIS,
                source_run_id=run_id,
                evidence_id=ev.get("evidence_id"),
                location=_location(
                    page_number=ev.get("page_number"),
                    content_location=ev.get("content_location"),
                ),
                observed_value=ev.get("observed_value"),
                interpretation=ev.get("reasoning"),
                limitations=ev.get("limitations"),
                created_at=ev.get("created_at"),
            )
        )
    return findings


def normalize_image_findings(state: dict[str, Any]) -> list[dict[str, Any]]:
    run_id = state["run_id"]
    findings = []
    for ev in state["evidence"]:
        region = ev.get("region") if isinstance(ev.get("region"), dict) else None
        findings.append(
            _finding(
                module=IMAGE_MODULE,
                analysis_type=str(ev.get("category") or "unknown"),
                statement_type=STATEMENT_DIRECT,
                title=ev.get("title"),
                description=ev.get("description"),
                severity=ev.get("severity"),
                severity_basis=IMAGE_SEVERITY_BASIS,
                source_run_id=run_id,
                evidence_id=ev.get("evidence_id"),
                location=_location(content_location=ev.get("content_location"), region=region),
                observed_value=ev.get("observed_value"),
                interpretation=ev.get("reasoning"),
                limitations=ev.get("limitations"),
                created_at=ev.get("created_at"),
            )
        )
    return findings


def _classification_severity(classification: str | None) -> str:
    if classification == "AI-like writing patterns":
        return "medium"
    if classification == "Mixed writing patterns":
        return "low"
    return "info"


def normalize_text_findings(state: dict[str, Any]) -> list[dict[str, Any]]:
    run = state["run"] or {}
    run_id = state["run_id"]
    created = run.get("created_at")
    findings: list[dict[str, Any]] = []

    classification = run.get("overall_classification")
    has_model_score = run.get("raw_model_score") is not None
    findings.append(
        _finding(
            module=TEXT_MODULE,
            analysis_type="document_classification",
            statement_type=STATEMENT_MODEL if has_model_score else STATEMENT_RULE,
            title=f"Text classification: {classification or 'not available'}",
            description=(
                f"Phase 7 classified the analyzed text ({run.get('language') or 'unknown language'}, "
                f"source: {run.get('text_source') or 'unknown'}) as '{classification}'. "
                f"Evaluation status: {run.get('evaluation_status') or 'unknown'}."
            ),
            severity=_classification_severity(classification),
            severity_basis=TEXT_CLASSIFICATION_SEVERITY_BASIS,
            source_run_id=run_id,
            reference_id="overall_classification",
            observed_value=(
                f"classification={classification}; confidence_band={run.get('confidence_band') or 'n/a'}"
            ),
            interpretation=run.get("confidence_note"),
            limitations=(
                "Writing-style classification describes statistical patterns only; it does not identify "
                "an author and is not a probability of fraud."
            ),
            created_at=created,
        )
    )

    for indicator in run.get("rule_based_indicators") or []:
        ai_like = indicator.get("direction") == "ai_like_indicator"
        findings.append(
            _finding(
                module=TEXT_MODULE,
                analysis_type="rule_indicator",
                statement_type=STATEMENT_RULE,
                title=indicator.get("label") or indicator.get("indicator_id") or "Rule-based indicator",
                description=indicator.get("note") or "",
                severity="low" if ai_like else "info",
                severity_basis=TEXT_INDICATOR_SEVERITY_BASIS,
                source_run_id=run_id,
                reference_id=indicator.get("indicator_id"),
                observed_value=indicator.get("measured_value"),
                interpretation=f"Direction: {indicator.get('direction') or 'neutral'}",
                limitations=indicator.get("note"),
                created_at=created,
            )
        )

    for seg in run.get("segment_results") or []:
        if not seg.get("potentially_ai_like"):
            continue
        findings.append(
            _finding(
                module=TEXT_MODULE,
                analysis_type="segment_classification",
                statement_type=STATEMENT_MODEL if seg.get("raw_model_score") is not None else STATEMENT_RULE,
                title=f"{str(seg.get('segment_type') or 'segment').capitalize()} {seg.get('index')} marked potentially AI-like",
                description=seg.get("explanation") or "",
                severity="medium",
                severity_basis=TEXT_SEGMENT_SEVERITY_BASIS,
                source_run_id=run_id,
                reference_id=seg.get("segment_id"),
                location=_location(
                    segment_id=seg.get("segment_id"),
                    segment_type=seg.get("segment_type"),
                    segment_index=seg.get("index"),
                    excerpt=seg.get("original_text"),
                ),
                observed_value=f"classification={seg.get('classification')}; words={seg.get('word_count')}",
                interpretation=seg.get("explanation"),
                limitations=seg.get("limitations"),
                created_at=created,
            )
        )

    for ev in state["evidence"]:
        findings.append(
            _finding(
                module=TEXT_MODULE,
                analysis_type="explanation",
                statement_type=STATEMENT_RULE,
                title=ev.get("title"),
                description=ev.get("description"),
                severity=ev.get("severity"),
                severity_basis=TEXT_EVIDENCE_SEVERITY_BASIS,
                source_run_id=run_id,
                evidence_id=ev.get("evidence_id"),
                observed_value=ev.get("observed_value"),
                interpretation=ev.get("reasoning"),
                limitations=ev.get("limitations"),
                created_at=ev.get("created_at"),
            )
        )
    return findings[:MAX_FINDINGS_PER_MODULE]


NORMALIZERS = {
    DOCUMENT_MODULE: normalize_document_findings,
    TEXT_MODULE: normalize_text_findings,
    IMAGE_MODULE: normalize_image_findings,
}


def normalize_module_findings(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize a module's findings and assign stable report-local IDs (e.g. DOC-001)."""
    if state["run"] is None:
        return []
    findings = NORMALIZERS[state["module"]](state)
    prefix = FINDING_PREFIX[state["module"]]
    for position, finding in enumerate(findings, start=1):
        finding["finding_id"] = f"{prefix}-{position:03d}"
    return findings
