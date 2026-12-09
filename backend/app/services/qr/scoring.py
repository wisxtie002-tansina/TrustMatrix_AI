"""Phase 13 QR security indicator scoring — method `qr-method-1` (separate from Phase 11 risk scoring).

The score is a rule-based QR security INDICATOR from 0 to 100. It is NOT a probability that a code is
malicious, and it has not been calibrated against labelled phishing data.

1. Each indicator has a severity: info 0, low 10, medium 30, high 60 points.
2. Per symbol, each indicator code counts once (its highest severity), so repeated links or duplicated
   evidence cannot inflate the score.
3. Points combine with diminishing weight: strongest + 0.5 × second + 0.25 × all others, capped at 100.
4. Bands: Low 0–29, Medium 30–59, High 60–100.
5. Inconclusive (no score): the symbol could not be decoded, or the payload is binary data that cannot
   be assessed. An image is Inconclusive when no symbol has a score; otherwise it takes the highest
   symbol score.
"""

from typing import Any

from app.services.qr.common import SEVERITY_POINTS, SEVERITY_RANK

QR_METHOD_VERSION = "qr-method-1"
SCORE_LABEL = "QR security indicator (0–100). A rule-based indicator, not a probability of fraud or phishing."
BANDS = (("Low", 0, 29), ("Medium", 30, 59), ("High", 60, 100))
INCONCLUSIVE = "Inconclusive"
SECOND_WEIGHT = 0.5
OTHER_WEIGHT = 0.25


def band_for(score: int | None) -> str:
    if score is None:
        return INCONCLUSIVE
    for name, low, high in BANDS:
        if low <= score <= high:
            return name
    return "High"


def dedupe_indicators(indicators: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one indicator per code (highest severity); note how many times it occurred."""
    best: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    for ind in indicators:
        code = ind["code"]
        counts[code] = counts.get(code, 0) + 1
        if code not in best or SEVERITY_RANK[ind["severity"]] > SEVERITY_RANK[best[code]["severity"]]:
            best[code] = dict(ind)
    out = []
    for code, ind in best.items():
        ind["occurrences"] = counts[code]
        out.append(ind)
    out.sort(key=lambda i: (-SEVERITY_RANK[i["severity"]], i["code"]))
    for n, ind in enumerate(out, 1):
        ind["indicator_id"] = f"I-{n:02d}"
    return out


def score_indicators(indicators: list[dict[str, Any]]) -> int:
    points = sorted((SEVERITY_POINTS[i["severity"]] for i in indicators), reverse=True)
    if not points:
        return 0
    total = points[0] + (points[1] * SECOND_WEIGHT if len(points) > 1 else 0) + sum(points[2:]) * OTHER_WEIGHT
    return int(round(min(100.0, total)))


def methodology() -> dict[str, Any]:
    return {
        "version": QR_METHOD_VERSION,
        "score_label": SCORE_LABEL,
        "severity_points": dict(SEVERITY_POINTS),
        "combination": "strongest + 0.5 × second + 0.25 × all others, capped at 100; each indicator code counts once",
        "bands": [{"band": name, "min": low, "max": high} for name, low, high in BANDS],
        "inconclusive_when": "No QR code could be decoded, or the payload is binary data that cannot be assessed.",
        "calibration": "Not calibrated against labelled phishing data; thresholds are documented rules.",
    }
