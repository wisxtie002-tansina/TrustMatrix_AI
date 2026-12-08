"""Evidence builder and rule-based interpretation engine for Phase 8 Image Forensics."""

from datetime import datetime, timezone
from typing import Any
import uuid

IMAGE_FORENSICS_MODULE_NAME = "image_forensics"
IMAGE_FORENSICS_ANALYSIS_VERSION = "1.0.0"
ANOMALY_SCORE_LABEL = "Technical anomaly index — not a probability of manipulation."

VALID_IMAGE_CATEGORIES = frozenset(
    {
        "metadata",
        "ela",
        "noise_residual",
        "copy_move",
        "resampling",
        "pretrained_model",
    }
)

VALID_SEVERITIES = frozenset({"info", "low", "medium", "high"})

INTERPRETATION_NO_ANOMALIES = "No significant technical anomalies detected."
INTERPRETATION_SOME_ANOMALIES = "Some technical anomaly indicators detected."
INTERPRETATION_MULTIPLE_SUSPICIOUS = "Multiple suspicious technical indicators detected."
INTERPRETATION_INCONCLUSIVE = "Inconclusive."
INTERPRETATION_INCOMPLETE = "Analysis incomplete."

SEVERITY_WEIGHTS: dict[str, int] = {
    "info": 0,
    "low": 8,
    "medium": 20,
    "high": 35,
}

RELIABILITY_NOTICE = (
    "Image forensics indicators measure signal, compression, geometric, and metadata characteristics "
    "from the unaltered image file. Technical anomalies can originate from benign camera HDR/computational "
    "processing, social-media recompression, resizing, screenshots, or repetitive textures, and never prove "
    "deliberate tampering or authenticity on their own."
)


def normalize_region_box(
    box: dict[str, Any] | tuple | list | None,
    width: int | None = None,
    height: int | None = None,
) -> dict[str, float] | None:
    """Normalize a pixel region `{x0, y0, x1, y1}` with optional `[0..1]` percentage bounds."""
    if box is None:
        return None
    if isinstance(box, dict) and all(k in box for k in ("x0", "y0", "x1", "y1")):
        coords = {k: round(float(box[k]), 2) for k in ("x0", "y0", "x1", "y1")}
    elif isinstance(box, (tuple, list)) and len(box) == 4:
        coords = {
            "x0": round(float(box[0]), 2),
            "y0": round(float(box[1]), 2),
            "x1": round(float(box[2]), 2),
            "y1": round(float(box[3]), 2),
        }
    else:
        return None

    if width and width > 0 and height and height > 0:
        coords["nx0"] = round(max(0.0, min(1.0, coords["x0"] / width)), 4)
        coords["ny0"] = round(max(0.0, min(1.0, coords["y0"] / height)), 4)
        coords["nx1"] = round(max(0.0, min(1.0, coords["x1"] / width)), 4)
        coords["ny1"] = round(max(0.0, min(1.0, coords["y1"] / height)), 4)
    return coords


def build_image_evidence(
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
    region: dict[str, Any] | tuple | list | None = None,
    image_width: int | None = None,
    image_height: int | None = None,
    content_location: str | None = None,
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Construct an explainable Phase 8 evidence item compatible with `trustmatrix.evidence`."""
    if category not in VALID_IMAGE_CATEGORIES:
        raise ValueError(f"Unsupported image forensic category: {category}")
    if severity not in VALID_SEVERITIES:
        raise ValueError(f"Unsupported image forensic severity: {severity}")

    ts = created_at if created_at is not None else datetime.now(timezone.utc)
    return {
        "evidence_id": str(uuid.uuid4()),
        "scan_id": scan_id,
        "run_id": run_id,
        "module": IMAGE_FORENSICS_MODULE_NAME,
        "category": category,
        "severity": severity,
        "title": title.strip(),
        "description": description.strip(),
        "observed_value": str(observed_value),
        "expected_context": expected_context.strip(),
        "region": normalize_region_box(region, width=image_width, height=image_height),
        "content_location": content_location.strip() if content_location else None,
        "reasoning": reasoning.strip(),
        "limitations": limitations.strip(),
        "created_at": ts,
    }


def summarize_image_evidence(
    evidence_items: list[dict[str, Any]],
) -> tuple[dict[str, int], dict[str, int]]:
    """Aggregate evidence counts by severity and image-forensics category."""
    severity_counts = {"info": 0, "low": 0, "medium": 0, "high": 0}
    category_counts = {cat: 0 for cat in sorted(VALID_IMAGE_CATEGORIES)}

    for item in evidence_items:
        sev = item.get("severity", "info")
        if sev in severity_counts:
            severity_counts[sev] += 1
        cat = item.get("category", "")
        if cat in category_counts:
            category_counts[cat] += 1

    return severity_counts, category_counts


def evaluate_image_forensic_interpretation(
    evidence_items: list[dict[str, Any]],
    *,
    method_statuses: dict[str, str],
) -> dict[str, Any]:
    """Synthesize conservative, rule-based overall technical interpretation without fraud verdicts."""
    severity_counts, category_counts = summarize_image_evidence(evidence_items)
    raw_score = sum(
        SEVERITY_WEIGHTS.get(item.get("severity", "info"), 0) for item in evidence_items
    )
    anomaly_score = min(100, raw_score)

    high_count = severity_counts["high"]
    medium_count = severity_counts["medium"]
    low_count = severity_counts["low"]
    info_count = severity_counts["info"]

    completed_dsp = sum(
        1
        for k in ("metadata", "ela", "noise_residual", "copy_move", "resampling")
        if method_statuses.get(k) == "completed"
    )
    failed_dsp = sum(
        1
        for k in ("metadata", "ela", "noise_residual", "copy_move", "resampling")
        if method_statuses.get(k) == "failed"
    )

    contributing_factors: list[str] = []

    if failed_dsp > 0 and completed_dsp == 0:
        interpretation = INTERPRETATION_INCOMPLETE
        contributing_factors.append(
            "Core image analyzers could not complete due to image decoding or size constraints."
        )
    elif completed_dsp <= 1 and high_count == 0 and medium_count == 0:
        interpretation = INTERPRETATION_INCONCLUSIVE
        contributing_factors.append(
            "Too few signal-level analyzers had sufficient resolution or format support for reliable cross-method corroboration."
        )
    elif high_count >= 1 or medium_count >= 2 or (medium_count >= 1 and low_count >= 2):
        interpretation = INTERPRETATION_MULTIPLE_SUSPICIOUS
        if high_count >= 1:
            contributing_factors.append(
                f"{high_count} high-severity localized technical inconsistency indicator(s) observed."
            )
        if medium_count >= 1:
            contributing_factors.append(
                f"{medium_count} medium-severity forensic anomaly indicator(s) observed."
            )
        if low_count >= 1:
            contributing_factors.append(
                f"{low_count} supporting low-severity observation(s) logged."
            )
    elif medium_count >= 1 or low_count >= 1:
        interpretation = INTERPRETATION_SOME_ANOMALIES
        if medium_count >= 1:
            contributing_factors.append(
                f"{medium_count} medium-severity technical anomaly indicator(s) observed."
            )
        if low_count >= 1:
            contributing_factors.append(
                f"{low_count} low-severity metadata or signal-level indicator(s) observed."
            )
    elif all(
        method_statuses.get(k) in {"inconclusive", "not_applicable", "failed"}
        for k in ("ela", "noise_residual", "copy_move", "resampling")
    ):
        interpretation = INTERPRETATION_INCONCLUSIVE
        contributing_factors.append(
            "All signal-level spatial analyzers returned inconclusive or not applicable results for this image."
        )
    else:
        interpretation = INTERPRETATION_NO_ANOMALIES
        contributing_factors.append(
            "No low-, medium-, or high-severity anomalies were triggered across completed metadata, compression, noise, clone, and resampling checks."
        )
        if info_count > 0:
            contributing_factors.append(
                f"{info_count} informational diagnostic observation(s) were recorded."
            )

    active_categories = [
        cat.replace("_", " ")
        for cat in sorted(VALID_IMAGE_CATEGORIES)
        if any(
            ev.get("category") == cat and ev.get("severity") in {"low", "medium", "high"}
            for ev in evidence_items
        )
    ]
    if active_categories:
        contributing_factors.append(
            "Signal categories with non-informational indicators: "
            + ", ".join(active_categories)
            + "."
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
