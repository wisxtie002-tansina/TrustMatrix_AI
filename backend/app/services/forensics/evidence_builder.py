"""Evidence item builder and transparent rule-based interpretation engine for Phase 6 forensics."""

from datetime import datetime, timezone
import uuid

FORENSICS_ANALYSIS_VERSION = "1.0.0"
ANOMALY_SCORE_LABEL = "Rule-based anomaly score — not a probability of fraud."

VALID_CATEGORIES = frozenset(
    {
        "metadata",
        "font",
        "layout",
        "revision",
        "signature",
        "hidden_content",
        "ocr_comparison",
    }
)

VALID_SEVERITIES = frozenset({"info", "low", "medium", "high"})

INTERPRETATION_NO_ANOMALIES = "No significant anomalies detected."
INTERPRETATION_SOME_ANOMALIES = "Some technical anomalies detected."
INTERPRETATION_MULTIPLE_SUSPICIOUS = "Multiple suspicious indicators detected."
INTERPRETATION_INCONCLUSIVE = "Inconclusive."
INTERPRETATION_INCOMPLETE = "Analysis incomplete."

SEVERITY_WEIGHTS: dict[str, int] = {
    "info": 0,
    "low": 6,
    "medium": 18,
    "high": 35,
}

RELIABILITY_NOTICE = (
    "Forensic findings report observable technical characteristics of the file. "
    "Technical anomalies can arise from legitimate format conversions, accessibility/OCR layers, "
    "collaborative editing, or PDF optimization tools and do not by themselves prove deliberate "
    "tampering or AI editing. Conversely, the absence of anomalies does not guarantee authenticity."
)


def normalize_bbox(bbox: tuple | list | dict | None) -> dict[str, float] | None:
    """Convert a `(x0, y0, x1, y1)` tuple/list or dict into a clean `{x0, y0, x1, y1}` dictionary."""
    if bbox is None:
        return None
    if isinstance(bbox, dict):
        keys = ("x0", "y0", "x1", "y1")
        if all(k in bbox for k in keys):
            return {k: round(float(bbox[k]), 2) for k in keys}
        return None
    if isinstance(bbox, (tuple, list)) and len(bbox) == 4:
        return {
            "x0": round(float(bbox[0]), 2),
            "y0": round(float(bbox[1]), 2),
            "x1": round(float(bbox[2]), 2),
            "y1": round(float(bbox[3]), 2),
        }
    return None


def build_evidence(
    *,
    scan_id: str,
    run_id: str,
    category: str,
    severity: str,
    title: str,
    description: str,
    observed_value: str,
    expected_context: str,
    reasoning: str,
    limitations: str,
    page_number: int | None = None,
    location: tuple | list | dict | None = None,
    content_location: str | None = None,
    created_at: datetime | None = None,
) -> dict:
    """Construct a validated, explainable evidence item adhering to the Phase 6 schema."""
    if category not in VALID_CATEGORIES:
        raise ValueError(f"Unsupported forensic evidence category: {category}")
    if severity not in VALID_SEVERITIES:
        raise ValueError(f"Unsupported forensic evidence severity: {severity}")

    ts = created_at if created_at is not None else datetime.now(timezone.utc)
    return {
        "evidence_id": str(uuid.uuid4()),
        "scan_id": scan_id,
        "run_id": run_id,
        "category": category,
        "severity": severity,
        "title": title.strip(),
        "description": description.strip(),
        "observed_value": str(observed_value),
        "expected_context": expected_context.strip(),
        "page_number": page_number,
        "location": normalize_bbox(location),
        "content_location": content_location.strip() if content_location else None,
        "reasoning": reasoning.strip(),
        "limitations": limitations.strip(),
        "created_at": ts,
    }


def summarize_evidence_counts(evidence_items: list[dict]) -> tuple[dict[str, int], dict[str, int]]:
    """Return `(severity_counts, category_counts)` across a list of evidence items."""
    severity_counts = {"info": 0, "low": 0, "medium": 0, "high": 0}
    category_counts = {cat: 0 for cat in sorted(VALID_CATEGORIES)}

    for item in evidence_items:
        sev = item.get("severity", "info")
        if sev in severity_counts:
            severity_counts[sev] += 1
        cat = item.get("category", "")
        if cat in category_counts:
            category_counts[cat] += 1

    return severity_counts, category_counts


def evaluate_forensic_interpretation(
    evidence_items: list[dict],
    *,
    analysis_complete: bool = True,
    inconclusive_reason: str | None = None,
) -> dict:
    """Group evidence transparently into one of the five Phase 6 interpretations."""
    severity_counts, category_counts = summarize_evidence_counts(evidence_items)

    raw_score = sum(
        SEVERITY_WEIGHTS.get(item.get("severity", "info"), 0)
        for item in evidence_items
    )
    anomaly_score = min(100, raw_score)

    high_count = severity_counts["high"]
    medium_count = severity_counts["medium"]
    low_count = severity_counts["low"]
    info_count = severity_counts["info"]

    contributing_factors: list[str] = []

    if not analysis_complete:
        interpretation = INTERPRETATION_INCOMPLETE
        contributing_factors.append(
            "One or more forensic sub-analyzers could not complete due to document structure or missing readable streams."
        )
    elif inconclusive_reason:
        interpretation = INTERPRETATION_INCONCLUSIVE
        contributing_factors.append(inconclusive_reason)
    elif high_count >= 1 or medium_count >= 3 or (medium_count >= 2 and low_count >= 2):
        interpretation = INTERPRETATION_MULTIPLE_SUSPICIOUS
        if high_count >= 1:
            contributing_factors.append(
                f"{high_count} high-severity structural indicator(s) detected."
            )
        if medium_count >= 1:
            contributing_factors.append(
                f"{medium_count} medium-severity technical discrepancy indicator(s) detected."
            )
        if low_count >= 1:
            contributing_factors.append(
                f"{low_count} additional low-severity anomaly indicator(s) recorded."
            )
    elif medium_count >= 1 or low_count >= 1:
        interpretation = INTERPRETATION_SOME_ANOMALIES
        if medium_count >= 1:
            contributing_factors.append(
                f"{medium_count} medium-severity technical anomaly indicator(s) detected."
            )
        if low_count >= 1:
            contributing_factors.append(
                f"{low_count} low-severity structural or metadata anomaly indicator(s) detected."
            )
    else:
        interpretation = INTERPRETATION_NO_ANOMALIES
        contributing_factors.append(
            "No low-, medium-, or high-severity structural, font, layout, signature, or hidden-content anomalies were triggered."
        )
        if info_count > 0:
            contributing_factors.append(
                f"{info_count} informational observation(s) were logged for transparency."
            )

    active_categories = [
        cat.replace("_", " ")
        for cat, count in category_counts.items()
        if any(
            ev.get("category") == cat and ev.get("severity") in {"low", "medium", "high"}
            for ev in evidence_items
        )
    ]
    if active_categories:
        contributing_factors.append(
            "Categories with non-informational anomalies: " + ", ".join(active_categories) + "."
        )

    return {
        "overall_interpretation": interpretation,
        "anomaly_score": anomaly_score,
        "anomaly_score_label": ANOMALY_SCORE_LABEL,
        "severity_counts": severity_counts,
        "category_counts": category_counts,
        "contributing_factors": contributing_factors,
        "reliability_notice": RELIABILITY_NOTICE,
    }
