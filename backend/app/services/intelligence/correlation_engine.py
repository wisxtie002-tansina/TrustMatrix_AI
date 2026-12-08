"""Deterministic, explainable correlation rules across normalized forensic findings.

Design rules:
- A correlation is created only when a rule's concrete link condition holds (identical text,
  same page, overlapping pixel region, or same analyzed file). Merely co-existing anomalies
  are never linked.
- Correlation severity is the LOWEST severity among the linked findings; correlation never
  escalates severity and never produces a probability.
- Every correlation states which findings were linked, why, the supporting evidence, and what
  cannot be concluded from it.
- When a rule's preconditions partly hold but the link condition fails, the rule records an
  `insufficient_evidence` entry instead of a correlation.
"""

from collections import defaultdict
import re
import unicodedata
from typing import Any

from app.services.intelligence.normalizer import (
    DOCUMENT_MODULE,
    IMAGE_MODULE,
    TEXT_MODULE,
    severity_rank,
)

CORRELATION_RULES_VERSION = "corr-rules-1"

STRENGTH_BASIS = {
    "strong": "Linked by an exact, verifiable match (identical text or overlapping pixel region).",
    "moderate": "Linked by a shared location (same page) or a documented input dependency.",
    "weak": "Linked only because both findings concern the same analyzed file; no location match.",
}

MIN_SNIPPET_CHARS = 10
MAX_CORRELATIONS = 100
MAX_SEGMENT_LINKS = 3

# Quoted text keys used in Phase 6 `observed_value` strings (font, layout and hidden-content rules).
_SNIPPET_PATTERNS = (
    re.compile(r"(?:Text|Line|Sample|Span A|Span B|Duplicated text)='([^']*)'"),
    re.compile(r"overlaps text '([^']*)'"),
    re.compile(r"\): '([^']*)'$"),
)
_PLACEHOLDER_SNIPPETS = {"3 tr stream operator"}

DUPLICATE_SPAN_TITLES = frozenset(
    {
        "Duplicate overlapping text spans at identical coordinates",
        "Conflicting overlapping text spans (suspicious text overlay)",
    }
)
HIDDEN_TEXT_TITLES = frozenset(
    {
        "Hidden invisible-mode text detected on native digital page",
        "White or near-white text rendered without dark vector background",
        "Hidden OOXML text runs (w:vanish / w:webHidden) detected",
    }
)
NATIVE_TEXT_SOURCES = frozenset({"native_pdf_text", "native_docx_text"})
PAGE_TEXT_SOURCES = frozenset({"native_pdf_text", "ocr_results"})
IMAGE_SIGNAL_CATEGORIES = frozenset({"ela", "noise_residual", "copy_move", "resampling"})
IMAGE_REGION_CATEGORIES = frozenset({"ela", "noise_residual", "copy_move"})
AI_LIKE_CLASSIFICATIONS = frozenset({"AI-like writing patterns", "Mixed writing patterns"})

RULES: dict[str, dict[str, str]] = {
    "DOC_TEXT_SPAN_OVERLAP": {
        "name": "Document anomaly inside a text segment flagged by text detection",
        "scope": "cross_module",
        "relation_type": "co_located_text",
        "description": (
            "A Phase 6 font/layout/hidden-content finding quotes text that appears verbatim inside a "
            "Phase 7 segment marked potentially AI-like."
        ),
    },
    "DOC_DUPLICATE_SPANS_TEXT_REPETITION": {
        "name": "Duplicated text layer may explain measured phrase repetition",
        "scope": "cross_module",
        "relation_type": "input_dependency",
        "description": (
            "Phase 6 found duplicated/overlapping text spans and Phase 7, analyzing the native text "
            "layer, measured elevated phrase repetition."
        ),
    },
    "DOC_OCR_DISCREPANCY_TEXT_INPUT": {
        "name": "Text detection analyzed a page where native and OCR text disagree",
        "scope": "cross_module",
        "relation_type": "input_dependency",
        "description": (
            "Phase 6 found a native-vs-OCR text discrepancy on a page whose text Phase 7 analyzed."
        ),
    },
    "DOC_HIDDEN_TEXT_IN_ANALYZED_TEXT": {
        "name": "Hidden document text was part of the analyzed text",
        "scope": "cross_module",
        "relation_type": "input_dependency",
        "description": (
            "Text that Phase 6 reports as hidden/invisible appears verbatim in a Phase 7 analyzed segment."
        ),
    },
    "IMAGE_TEXT_SAME_FILE": {
        "name": "Image signal anomalies and AI-like text signals in the same image",
        "scope": "cross_module",
        "relation_type": "same_file",
        "description": (
            "Phase 8 found medium/high signal-level anomalies and Phase 7, analyzing OCR text from the "
            "same image, reported AI-like signals."
        ),
    },
    "DOC_SAME_PAGE_CLUSTER": {
        "name": "Several kinds of document anomaly on the same page",
        "scope": "intra_module",
        "relation_type": "same_page",
        "description": "Two or more Phase 6 finding categories (severity low or above) occur on one page.",
    },
    "IMAGE_MULTI_METHOD_REGION": {
        "name": "Independent image methods flag overlapping regions",
        "scope": "intra_module",
        "relation_type": "overlapping_region",
        "description": (
            "Two different Phase 8 signal methods report regions whose pixel boxes overlap."
        ),
    },
}

CROSS_MODULE_FILE_TYPE_NOTE = (
    "Image forensics (JPG/PNG) and document forensics (PDF/DOCX) apply to different file types, so a "
    "single scan never has both; no direct image-to-document correlation is possible. Images embedded "
    "inside PDFs are not analyzed by Phase 8."
)


def normalize_for_match(text: str | None) -> str:
    """NFKC + casefold and remove all whitespace/zero-width characters for robust exact matching."""
    if not text:
        return ""
    folded = unicodedata.normalize("NFKC", str(text)).casefold()
    return "".join(ch for ch in folded if not ch.isspace() and ch not in "​‌‍﻿")


def extract_quoted_snippets(observed_value: str | None) -> list[str]:
    """Return quoted text snippets from a Phase 6 observed_value (font names are never matched)."""
    snippets: list[str] = []
    for pattern in _SNIPPET_PATTERNS:
        for match in pattern.findall(str(observed_value or "")):
            cleaned = match.strip().rstrip("…").strip()
            if (
                len(normalize_for_match(cleaned)) >= MIN_SNIPPET_CHARS
                and cleaned.casefold() not in _PLACEHOLDER_SNIPPETS
                and cleaned not in snippets
            ):
                snippets.append(cleaned)
    return snippets


def _min_severity(findings: list[dict[str, Any]]) -> str:
    return min((f["severity"] for f in findings), key=severity_rank)


def _severity_basis(findings: list[dict[str, Any]]) -> str:
    listed = ", ".join(f"{f['finding_id']}={f['severity']}" for f in findings)
    return f"Lowest severity among linked findings ({listed}); correlation never raises severity."


def _boxes_overlap(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    if not a or not b:
        return False
    try:
        return (
            min(float(a["x1"]), float(b["x1"])) > max(float(a["x0"]), float(b["x0"]))
            and min(float(a["y1"]), float(b["y1"])) > max(float(a["y0"]), float(b["y0"]))
        )
    except (KeyError, TypeError, ValueError):
        return False


class _Builder:
    def __init__(self) -> None:
        self.correlations: list[dict[str, Any]] = []
        self.insufficient: list[dict[str, Any]] = []
        self.evaluations: dict[str, dict[str, Any]] = {}

    def evaluated(self, rule_id: str, outcome: str, reason: str) -> None:
        current = self.evaluations.get(rule_id)
        if current is None or current["outcome"] != "fired":
            self.evaluations[rule_id] = {"rule_id": rule_id, "outcome": outcome, "reason": reason}

    def not_enough(self, rule_id: str, reason: str, finding_ids: list[str]) -> None:
        self.insufficient.append(
            {"rule_id": rule_id, "reason": reason, "finding_ids": sorted(set(finding_ids))}
        )
        self.evaluated(rule_id, "insufficient_evidence", reason)

    def add(
        self,
        rule_id: str,
        findings: list[dict[str, Any]],
        *,
        why_linked: str,
        supporting_evidence: list[str],
        cannot_conclude: str,
        strength: str,
        location: dict[str, Any] | None = None,
    ) -> None:
        if len(self.correlations) >= MAX_CORRELATIONS:
            return
        rule = RULES[rule_id]
        self.correlations.append(
            {
                "correlation_id": f"C{len(self.correlations) + 1}",
                "rule_id": rule_id,
                "rule_name": rule["name"],
                "scope": rule["scope"],
                "relation_type": rule["relation_type"],
                "statement_type": "correlated_evidence",
                "modules": sorted({f["module"] for f in findings}),
                "linked_finding_ids": [f["finding_id"] for f in findings],
                "linked_evidence_ids": [f["evidence_id"] for f in findings if f.get("evidence_id")],
                "source_run_ids": sorted({f["source_run_id"] for f in findings}),
                "why_linked": why_linked,
                "supporting_evidence": supporting_evidence,
                "what_cannot_be_concluded": cannot_conclude,
                "link_strength": strength,
                "link_strength_basis": STRENGTH_BASIS[strength],
                "severity": _min_severity(findings),
                "severity_basis": _severity_basis(findings),
                "location": location or {},
            }
        )
        self.evaluated(rule_id, "fired", "Link condition satisfied.")


def _segments_by_id(text_run: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [s for s in (text_run or {}).get("segment_results") or [] if s.get("original_text")]


def _segment_finding(findings: list[dict[str, Any]], segment_id: str) -> dict[str, Any] | None:
    for f in findings:
        if f["analysis_type"] == "segment_classification" and f["location"].get("segment_id") == segment_id:
            return f
    return None


def _classification_finding(findings: list[dict[str, Any]]) -> dict[str, Any] | None:
    for f in findings:
        if f["analysis_type"] == "document_classification":
            return f
    return None


def _indicator_finding(findings: list[dict[str, Any]], indicator_id: str) -> dict[str, Any] | None:
    for f in findings:
        if f["analysis_type"] == "rule_indicator" and f.get("reference_id") == indicator_id:
            return f
    return None


def _rule_doc_text_overlap(b: _Builder, doc: list, txt: list, segments: list) -> None:
    rule = "DOC_TEXT_SPAN_OVERLAP"
    candidates = [
        f for f in doc
        if f["analysis_type"] in {"font", "layout", "hidden_content"}
        and severity_rank(f["severity"]) >= 1
        and extract_quoted_snippets(f["observed_value"])
    ]
    if not candidates:
        b.evaluated(rule, "not_applicable", "No document finding (low or above) quotes a text span.")
        return
    flagged = [s for s in segments if s.get("potentially_ai_like")]
    if not flagged:
        b.not_enough(
            rule,
            "Document findings quote text spans, but Phase 7 marked no segment as potentially AI-like, "
            "so there is no flagged text to link them to.",
            [f["finding_id"] for f in candidates],
        )
        return
    for f in candidates:
        snippets = extract_quoted_snippets(f["observed_value"])
        matched_segments = []
        for seg in flagged:
            seg_norm = normalize_for_match(seg["original_text"])
            hit = next((s for s in snippets if normalize_for_match(s) in seg_norm), None)
            if hit:
                matched_segments.append((seg, hit))
        # Prefer the most specific (sentence) segments.
        matched_segments.sort(key=lambda item: (item[0].get("segment_type") != "sentence", item[0].get("index", 0)))
        linked = [(_segment_finding(txt, seg["segment_id"]), seg, hit) for seg, hit in matched_segments[:MAX_SEGMENT_LINKS]]
        linked = [item for item in linked if item[0] is not None]
        if not linked:
            b.not_enough(
                rule,
                f"{f['finding_id']} quotes text that does not occur in any segment marked potentially AI-like.",
                [f["finding_id"]],
            )
            continue
        seg_findings = [item[0] for item in linked]
        hit_text = linked[0][2]
        b.add(
            rule,
            [f, *seg_findings],
            why_linked=(
                f"The text quoted by {f['finding_id']} ('{hit_text[:80]}') occurs verbatim in "
                + ", ".join(sf["finding_id"] for sf in seg_findings)
                + ", which Phase 7 marked potentially AI-like."
            ),
            supporting_evidence=[
                f"{f['finding_id']}: {f['title']} (observed: {f['observed_value']})",
                *[f"{sf['finding_id']}: {sf['title']}" for sf in seg_findings],
            ],
            cannot_conclude=(
                "A formatting anomaly and an AI-like writing pattern in the same text do not show that the "
                "text was inserted, edited or machine-written. Both can come from pasting text between "
                "documents or editors."
            ),
            strength="strong",
            location={"page_number": f["location"].get("page_number"), "segment_id": seg_findings[0]["location"].get("segment_id")},
        )


def _rule_duplicate_spans_repetition(b: _Builder, doc: list, txt: list, text_run: dict | None, segments: list) -> None:
    rule = "DOC_DUPLICATE_SPANS_TEXT_REPETITION"
    dup = [f for f in doc if f["title"] in DUPLICATE_SPAN_TITLES]
    if not dup:
        b.evaluated(rule, "not_applicable", "No duplicated or overlapping text spans were reported.")
        return
    repetition = _indicator_finding(txt, "elevated_phrase_repetition")
    source = (text_run or {}).get("text_source")
    if repetition is None:
        b.not_enough(
            rule,
            "Duplicated text spans exist, but Phase 7 did not report elevated phrase repetition.",
            [f["finding_id"] for f in dup],
        )
        return
    if source not in NATIVE_TEXT_SOURCES:
        b.not_enough(
            rule,
            f"Phase 7 analyzed '{source}' text (not the native text layer), so duplicated layer spans "
            "would not be duplicated in its input.",
            [f["finding_id"] for f in dup] + [repetition["finding_id"]],
        )
        return
    paragraphs = [s for s in segments if s.get("segment_type") == "paragraph"]
    for f in dup:
        snippets = extract_quoted_snippets(f["observed_value"])
        repeats = 0
        if snippets:
            needle = normalize_for_match(snippets[0])
            repeats = sum(normalize_for_match(p["original_text"]).count(needle) for p in paragraphs)
        strength = "strong" if repeats >= 2 else "moderate"
        b.add(
            rule,
            [f, repetition],
            why_linked=(
                f"{f['finding_id']} reports text drawn twice at the same position on page "
                f"{f['location'].get('page_number')}, and Phase 7 analyzed the native text layer, where "
                "such duplicates are extracted twice and can raise the measured phrase repetition "
                f"({repetition['finding_id']})."
                + (f" The duplicated text occurs {repeats} times in the analyzed paragraphs." if repeats >= 2 else "")
            ),
            supporting_evidence=[
                f"{f['finding_id']}: {f['title']} (observed: {f['observed_value']})",
                f"{repetition['finding_id']}: {repetition['title']} ({repetition['observed_value']})",
                f"Phase 7 text source: {source}",
            ],
            cannot_conclude=(
                "This does not show that the repetition is fully explained by the duplicated layer, nor that "
                "the duplication was deliberate; PDF generators and OCR tools also emit duplicate spans."
            ),
            strength=strength,
            location={"page_number": f["location"].get("page_number")},
        )


def _rule_ocr_discrepancy_input(b: _Builder, doc: list, txt: list, text_run: dict | None) -> None:
    rule = "DOC_OCR_DISCREPANCY_TEXT_INPUT"
    disc = [f for f in doc if f["analysis_type"] == "ocr_comparison" and severity_rank(f["severity"]) >= 1]
    if not disc:
        b.evaluated(rule, "not_applicable", "No native-vs-OCR discrepancy (low or above) was reported.")
        return
    classification = _classification_finding(txt)
    if classification is None or text_run is None:
        b.not_enough(rule, "No completed text detection run is available to link to.", [f["finding_id"] for f in disc])
        return
    source = text_run.get("text_source")
    pages = {int(p) for p in text_run.get("selected_ocr_pages") or [] if isinstance(p, int)}
    for f in disc:
        page = f["location"].get("page_number")
        if source not in PAGE_TEXT_SOURCES or page not in pages:
            b.not_enough(
                rule,
                f"{f['finding_id']} concerns page {page}, which was not part of the text Phase 7 analyzed "
                f"(source '{source}', pages {sorted(pages) or 'none'}).",
                [f["finding_id"]],
            )
            continue
        b.add(
            rule,
            [f, classification],
            why_linked=(
                f"Phase 7 analyzed {source} text that includes page {page}, where {f['finding_id']} found that "
                "the native text layer and the OCR text disagree; the analyzed text may not match what a "
                "reader sees on that page."
            ),
            supporting_evidence=[
                f"{f['finding_id']}: {f['title']} (observed: {f['observed_value']})",
                f"Phase 7 text source: {source}; pages analyzed: {sorted(pages)}",
                f"{classification['finding_id']}: {classification['title']}",
            ],
            cannot_conclude=(
                "The discrepancy does not show which version of the text is authentic, and it does not change "
                "the Phase 7 result; it only qualifies how representative the analyzed text is."
            ),
            strength="moderate",
            location={"page_number": page},
        )


def _rule_hidden_text_input(b: _Builder, doc: list, txt: list, segments: list) -> None:
    rule = "DOC_HIDDEN_TEXT_IN_ANALYZED_TEXT"
    hidden = [f for f in doc if f["title"] in HIDDEN_TEXT_TITLES and extract_quoted_snippets(f["observed_value"])]
    if not hidden:
        b.evaluated(rule, "not_applicable", "No hidden-text finding with a quoted text sample was reported.")
        return
    classification = _classification_finding(txt)
    if classification is None or not segments:
        b.not_enough(rule, "No analyzed text segments are available to compare against.", [f["finding_id"] for f in hidden])
        return
    for f in hidden:
        needles = [normalize_for_match(s) for s in extract_quoted_snippets(f["observed_value"])]
        seg = next(
            (s for s in segments if any(n in normalize_for_match(s["original_text"]) for n in needles)),
            None,
        )
        if seg is None:
            b.not_enough(rule, f"The hidden text quoted by {f['finding_id']} does not occur in the analyzed text.", [f["finding_id"]])
            continue
        b.add(
            rule,
            [f, classification],
            why_linked=(
                f"Text that {f['finding_id']} reports as hidden from readers occurs verbatim in analyzed "
                f"{seg.get('segment_type')} {seg.get('index')}, so the Phase 7 result partly reflects text a "
                "reader may not see."
            ),
            supporting_evidence=[
                f"{f['finding_id']}: {f['title']} (observed: {f['observed_value']})",
                f"Matched {seg.get('segment_type')} {seg.get('index')} (segment {seg.get('segment_id')})",
                f"{classification['finding_id']}: {classification['title']}",
            ],
            cannot_conclude=(
                "Hidden text may be a legitimate OCR or accessibility layer; its presence in the analyzed text "
                "does not indicate intent or authorship."
            ),
            strength="strong",
            location={"page_number": f["location"].get("page_number"), "segment_id": seg.get("segment_id")},
        )


def _rule_image_text_same_file(b: _Builder, img: list, txt: list, text_run: dict | None) -> None:
    rule = "IMAGE_TEXT_SAME_FILE"
    signals = [f for f in img if f["analysis_type"] in IMAGE_SIGNAL_CATEGORIES and severity_rank(f["severity"]) >= 2]
    if not signals:
        b.evaluated(rule, "not_applicable", "No medium/high image signal anomaly was reported.")
        return
    if text_run is None:
        b.not_enough(rule, "Image anomalies exist, but no text detection run is available for this image.", [f["finding_id"] for f in signals])
        return
    ai_text = [
        f for f in txt
        if (f["analysis_type"] == "segment_classification")
        or (f["analysis_type"] == "rule_indicator" and f["severity"] == "low")
        or (f["analysis_type"] == "document_classification"
            and (text_run.get("overall_classification") in AI_LIKE_CLASSIFICATIONS))
    ]
    if not ai_text:
        b.not_enough(
            rule,
            "Image anomalies exist, but text detection reported no AI-like signal for the image's OCR text "
            f"(classification '{text_run.get('overall_classification')}').",
            [f["finding_id"] for f in signals],
        )
        return
    linked = signals[:3] + ai_text[:3]
    b.add(
        rule,
        linked,
        why_linked=(
            "Both modules analyzed the same uploaded image: Phase 8 reported "
            + ", ".join(f"{f['finding_id']} ({f['analysis_type']})" for f in signals[:3])
            + " and Phase 7, using OCR text from this image, reported "
            + ", ".join(f["finding_id"] for f in ai_text[:3])
            + "."
        ),
        supporting_evidence=[f"{f['finding_id']}: {f['title']}" for f in linked],
        cannot_conclude=(
            "OCR text is not mapped to pixel regions, so it cannot be determined whether the flagged image "
            "regions contain the flagged text. The two signals are independent and may be unrelated."
        ),
        strength="weak",
    )


def _rule_doc_same_page(b: _Builder, doc: list) -> None:
    rule = "DOC_SAME_PAGE_CLUSTER"
    by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for f in doc:
        page = f["location"].get("page_number")
        if page is not None and severity_rank(f["severity"]) >= 1:
            by_page[page].append(f)
    fired = False
    for page in sorted(by_page):
        items = by_page[page]
        categories = sorted({f["analysis_type"] for f in items})
        if len(categories) < 2:
            continue
        fired = True
        chosen: list[dict[str, Any]] = []
        for cat in categories:
            chosen.append(max((f for f in items if f["analysis_type"] == cat), key=lambda f: severity_rank(f["severity"])))
        b.add(
            rule,
            chosen,
            why_linked=(
                f"Page {page} has findings from {len(categories)} independent Phase 6 checks "
                f"({', '.join(categories)})."
            ),
            supporting_evidence=[f"{f['finding_id']}: {f['title']}" for f in chosen],
            cannot_conclude=(
                "Sharing a page does not show the findings have a common cause; a page with dense or complex "
                "content naturally triggers more checks."
            ),
            strength="moderate",
            location={"page_number": page},
        )
    if not fired:
        b.evaluated(rule, "not_applicable", "No page has findings from two or more Phase 6 categories.")


def _rule_image_regions(b: _Builder, img: list) -> None:
    rule = "IMAGE_MULTI_METHOD_REGION"
    regional = [
        f for f in img
        if f["analysis_type"] in IMAGE_REGION_CATEGORIES
        and severity_rank(f["severity"]) >= 1
        and f["location"].get("region")
    ]
    pairs = []
    for i, a in enumerate(regional):
        for c in regional[i + 1:]:
            if a["analysis_type"] != c["analysis_type"] and _boxes_overlap(a["location"]["region"], c["location"]["region"]):
                pairs.append((a, c))
    if not pairs:
        if len({f["analysis_type"] for f in regional}) >= 2:
            b.not_enough(rule, "Several image methods reported regions, but the regions do not overlap.", [f["finding_id"] for f in regional])
        else:
            b.evaluated(rule, "not_applicable", "Fewer than two image methods reported a localized region.")
        return
    for a, c in pairs:
        b.add(
            rule,
            [a, c],
            why_linked=(
                f"{a['finding_id']} ({a['analysis_type']}) and {c['finding_id']} ({c['analysis_type']}) report "
                "pixel regions that overlap in the same image."
            ),
            supporting_evidence=[
                f"{a['finding_id']}: {a['title']} region={a['location']['region']}",
                f"{c['finding_id']}: {c['title']} region={c['location']['region']}",
            ],
            cannot_conclude=(
                "Agreement between methods strengthens the observation that the region differs from its "
                "surroundings, but local edits, compression, text overlays or strong textures can all cause it."
            ),
            strength="strong",
            location={"region": a["location"]["region"]},
        )


def correlate_findings(
    findings_by_module: dict[str, list[dict[str, Any]]],
    *,
    text_run: dict[str, Any] | None,
) -> dict[str, Any]:
    """Evaluate every rule in fixed order and return correlations plus transparent rule outcomes."""
    doc = findings_by_module.get(DOCUMENT_MODULE, [])
    txt = findings_by_module.get(TEXT_MODULE, [])
    img = findings_by_module.get(IMAGE_MODULE, [])
    segments = _segments_by_id(text_run)
    b = _Builder()

    if doc and txt:
        _rule_doc_text_overlap(b, doc, txt, segments)
        _rule_duplicate_spans_repetition(b, doc, txt, text_run, segments)
        _rule_ocr_discrepancy_input(b, doc, txt, text_run)
        _rule_hidden_text_input(b, doc, txt, segments)
    else:
        for rule in ("DOC_TEXT_SPAN_OVERLAP", "DOC_DUPLICATE_SPANS_TEXT_REPETITION",
                     "DOC_OCR_DISCREPANCY_TEXT_INPUT", "DOC_HIDDEN_TEXT_IN_ANALYZED_TEXT"):
            b.evaluated(rule, "not_applicable", "Requires completed document forensics and text detection results.")

    if img and txt:
        _rule_image_text_same_file(b, img, txt, text_run)
    else:
        b.evaluated("IMAGE_TEXT_SAME_FILE", "not_applicable", "Requires completed image forensics and text detection results.")

    if doc:
        _rule_doc_same_page(b, doc)
    else:
        b.evaluated("DOC_SAME_PAGE_CLUSTER", "not_applicable", "Requires completed document forensics results.")
    if img:
        _rule_image_regions(b, img)
    else:
        b.evaluated("IMAGE_MULTI_METHOD_REGION", "not_applicable", "Requires completed image forensics results.")

    evaluations = []
    for rule_id, rule in RULES.items():
        outcome = b.evaluations.get(rule_id, {"rule_id": rule_id, "outcome": "not_applicable", "reason": "Not evaluated."})
        evaluations.append({**outcome, "rule_name": rule["name"], "scope": rule["scope"], "description": rule["description"]})

    return {
        "rules_version": CORRELATION_RULES_VERSION,
        "correlations": b.correlations,
        "insufficient_evidence": b.insufficient,
        "rule_evaluations": evaluations,
    }
