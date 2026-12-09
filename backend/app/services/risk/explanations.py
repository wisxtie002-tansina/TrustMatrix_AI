"""Deterministic risk drivers, investigation recommendations, missing evidence and limitations.

Every recommendation is linked to the findings, correlations or module states that triggered it.
Wording is deliberately non-accusatory: actions verify evidence; they never assert fraud.
"""

from typing import Any

from app.services.risk.scoring import (
    INSUFFICIENT,
    MODULES,
    WHY_IT_MATTERS,
    WRITING_STYLE_FAMILY,
)

MAX_DRIVERS = 5
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}

ASSESSMENT_LIMITATIONS = [
    "The risk index is a rule-based summary of technical indicators. It is not a probability and has not been validated against labelled fraud cases.",
    "Thresholds and weights are expert-set, not calibrated on labelled data: ordinary documents exported or converted by common tools can reach Moderate or High on technical anomalies alone.",
    "A high index means the file shows several reliable, corroborated technical anomalies that merit review; it does not establish fraud, forgery or AI generation.",
    "A low index means few reliable indicators were found by the modules that ran; it does not establish authenticity.",
    "Repeated copies of the same indicator are counted once, and all writing-style outputs count as one source, so many findings do not automatically mean a high index.",
    "The assessment inherits every limitation of the underlying Phase 6–10 analyses listed in the intelligence report.",
]


def build_drivers(families: list[dict[str, Any]], score: int | None) -> list[dict[str, Any]]:
    drivers = []
    contributing = [f for f in families if f["points"] > 0][:MAX_DRIVERS]
    total = sum(f["points"] for f in families if f["points"] > 0) or 1.0
    for rank, fam in enumerate(contributing, start=1):
        top = fam["groups"][0]
        detected = top["title"]
        if top["occurrence_count"] > 1:
            detected += f" (×{top['occurrence_count']}, counted once)"
        others = len(fam["groups"]) - 1
        contribution = (
            f"{fam['points']:.1f} points: strongest indicator {top['severity']} severity × "
            f"{fam['reliability']} reliability"
            + (f", plus diminishing credit for {others} related indicator(s)" if others and fam["family_id"] != WRITING_STYLE_FAMILY else "")
            + (f"; corroborated by {', '.join(fam['corroborated_by'])}" if fam["corroborated_by"] else "")
            + "."
        )
        drivers.append(
            {
                "rank": rank,
                "family_id": fam["family_id"],
                "module": fam["module"],
                "module_label": fam["module_label"],
                "category": fam["category"],
                "detected": detected,
                "why_it_matters": WHY_IT_MATTERS.get(fam["category"], "Technical indicator reported by a forensic module."),
                "severity": top["severity"],
                "reliability": fam["reliability"],
                "reliability_basis": top["reliability_basis"],
                "evidence_kind": fam["evidence_kind"],
                "limitations": top.get("limitations"),
                "points": fam["points"],
                "share_of_points": round(fam["points"] / total, 3) if score is not None else None,
                "contribution": contribution,
                "finding_ids": [fid for g in fam["groups"] for fid in g["finding_ids"]][:30],
                "evidence_ids": [eid for g in fam["groups"] for eid in g["evidence_ids"]][:30],
                "pages": sorted({p for g in fam["groups"] for p in g["pages"]}),
                "corroborated_by": fam["corroborated_by"],
                "source_run_id": fam.get("source_run_id"),
            }
        )
    return drivers


def _finding_ids(families: list[dict[str, Any]], *, module: str, categories: set[str]) -> list[str]:
    return [
        fid
        for fam in families
        if fam["module"] == module and fam["category"] in categories and fam["points"] > 0
        for g in fam["groups"]
        for fid in g["finding_ids"]
    ]


def build_recommendations(
    report: dict[str, Any], scored: dict[str, Any]
) -> list[dict[str, Any]]:
    families = scored["families"]
    recs: list[dict[str, Any]] = []

    def add(priority: str, action: str, rationale: str, *, finding_ids=(), correlation_ids=(), modules=()):
        recs.append({"priority": priority, "action": action, "rationale": rationale,
                     "finding_ids": list(finding_ids)[:20], "correlation_ids": list(correlation_ids)[:20],
                     "modules": list(modules)})

    def sev_priority(ids: list[str]) -> str:
        sevs = {f["finding_id"]: f["severity"] for f in scored["valid_findings"]}
        top = max((sevs.get(i, "info") for i in ids), key=lambda s: {"info": 0, "low": 1, "medium": 2, "high": 3}[s], default="low")
        return "high" if top == "high" else "medium" if top == "medium" else "low"

    content_ids = _finding_ids(families, module="document_forensics", categories={"font", "layout", "hidden_content"})
    if content_ids:
        pages = sorted({p for fam in families if fam["module"] == "document_forensics" for g in fam["groups"] for p in g["pages"]})
        add(sev_priority(content_ids), "Request the original source file (the native, editable version) from the issuer or author and compare the flagged content.",
            "Font, layout or hidden-content indicators are best resolved by comparing against an authoritative original.",
            finding_ids=content_ids, modules=["document_forensics"])
        if pages:
            add(sev_priority(content_ids), f"Manually inspect page(s) {', '.join(map(str, pages[:15]))} of the document at high zoom.",
                "These pages carry the contributing document findings.", finding_ids=content_ids, modules=["document_forensics"])
    meta_ids = _finding_ids(families, module="document_forensics", categories={"metadata", "revision"})
    if meta_ids:
        add(sev_priority(meta_ids), "Verify document metadata and revision history (creation/modification dates, producer, incremental saves) against the issuer's records.",
            "Metadata and revision indicators describe how the file was produced and changed.", finding_ids=meta_ids, modules=["document_forensics"])
    sig_ids = _finding_ids(families, module="document_forensics", categories={"signature"})
    if sig_ids:
        add(sev_priority(sig_ids), "Validate the digital signature(s) with the signer's certificate authority or the issuing organization.",
            "Signature validation status can change with trust roots and revocation data.", finding_ids=sig_ids, modules=["document_forensics"])
    region_ids = _finding_ids(families, module="image_forensics", categories={"ela", "noise_residual", "copy_move", "resampling"})
    if region_ids:
        add(sev_priority(region_ids), "Review the flagged image regions in the Image Forensics visualizations and compare with an original capture.",
            "Signal-level indicators localize areas that differ from the rest of the image.", finding_ids=region_ids, modules=["image_forensics"])
    img_meta = _finding_ids(families, module="image_forensics", categories={"metadata"})
    if img_meta:
        add(sev_priority(img_meta), "Request the original camera or scanner file (not a re-shared copy) to check its metadata.",
            "Messaging and social platforms rewrite image metadata.", finding_ids=img_meta, modules=["image_forensics"])
    text_ids = _finding_ids(families, module="ai_text_detection", categories={"writing_style"})
    if text_ids:
        add("low", "Treat writing-style signals as context only; if authorship matters, ask for drafts, edit history or an interview with the author.",
            "Writing-style analysis cannot establish who or what wrote a text.", finding_ids=text_ids[:10], modules=["ai_text_detection"])
    qualifying = [c for c in scored["conflicts"] if c["kind"] == "input_quality"]
    if qualifying:
        add("medium", "Compare the embedded text layer with the visible content (and OCR) on the affected pages before relying on the text analysis.",
            "Phase 10 found that the analyzed text may differ from what a reader sees.",
            finding_ids=[i for c in qualifying for i in c["finding_ids"]], correlation_ids=[i for c in qualifying for i in c["correlation_ids"]],
            modules=["document_forensics", "ai_text_detection"])
    if any(c["kind"] == "conflicting_indicators" for c in scored["conflicts"]):
        add("low", "Do not rely on writing-style indicators alone: they point in conflicting directions for this text.",
            "Phase 7 reported both AI-like and human-like indicators.",
            finding_ids=[i for c in scored["conflicts"] if c["kind"] == "conflicting_indicators" for i in c["finding_ids"]],
            modules=["ai_text_detection"])
    if scored["corroboration"]:
        add("medium", "Prioritize review of corroborated findings, where independent checks point to the same content.",
            "Corroboration between independent evidence families is the strongest signal in this assessment.",
            correlation_ids=[cid for c in scored["corroboration"] for cid in c["correlation_ids"]][:20])
    for m in report.get("module_summaries") or []:
        if m.get("applicable") and m.get("status") in {"missing", "failed", "pending"}:
            add("medium", f"Run {m.get('label')} and regenerate the assessment.",
                f"{m.get('label')} is {m.get('status')}; its evidence is absent from this assessment.", modules=[m.get("module")])
    integrity = (report.get("integrity") or {}).get("status")
    if integrity in {"mismatch", "not_verifiable"}:
        add("high" if integrity == "mismatch" else "medium",
            "Re-acquire the file from its source and confirm its SHA-256 before relying on these results.",
            f"File integrity status is '{integrity}'.", modules=["document_forensics", "image_forensics"])
    if scored["risk_level"] == INSUFFICIENT:
        add("high", "Perform manual expert verification: the automated evidence is insufficient for an assessment.",
            "The methodology's insufficient-evidence conditions are met (see insufficiency reasons).")
    elif scored["risk_level"] in {"High", "Critical"}:
        add("high", "Escalate for manual expert review before any decision is taken about this document.",
            "Automated indicators are reliable and corroborated enough to warrant human review; they are not a determination.")
    recs.sort(key=lambda r: PRIORITY_RANK[r["priority"]])
    for i, r in enumerate(recs, start=1):
        r["recommendation_id"] = f"R{i}"
    return recs


def build_missing_evidence(report: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for m in report.get("module_summaries") or []:
        if m.get("applicable") and m.get("status") != "completed":
            items.append({"item": m.get("label"), "status": m.get("status"), "impact": "Lowers coverage and evidence confidence."})
        elif m.get("module") == "ai_text_detection" and m.get("status") == "completed" and m.get("interpretation_statement_type") != "model_output":
            items.append({"item": "Evaluated text-detection model result", "status": str(m.get("interpretation") or "unavailable"),
                          "impact": "Only heuristic writing-style indicators are available."})
    knowledge = report.get("knowledge") or {}
    if knowledge.get("status") in {"empty_corpus", "unavailable"}:
        items.append({"item": "Knowledge Base references", "status": knowledge.get("status"),
                      "impact": "No background references; does not affect the score."})
    integrity = (report.get("integrity") or {}).get("status")
    if integrity != "verified":
        items.append({"item": "Verified file integrity", "status": integrity or "unknown", "impact": "Lowers evidence confidence."})
    return items


def build_reliability_overview(families: list[dict[str, Any]], valid: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {"high": 0, "moderate": 0, "low": 0}
    for fam in families:
        counts[fam["reliability"]] += 1
    direct = sum(1 for f in valid if f.get("statement_type") == "direct_observation")
    return {
        "families_by_reliability": counts,
        "direct_technical_findings": direct,
        "derived_indicator_findings": len(valid) - direct,
        "independent_families": len(families),
        "contributing_families": sum(1 for f in families if f["points"] > 0),
        "duplicate_copies_collapsed": sum(f["duplicate_copies"] for f in families),
        "modules": sorted({f["module"] for f in families}),
        "module_labels": {k: v for k, v in MODULES.items()},
    }


def public_families(families: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip internal working fields (e.g. representative finding copies) before persistence."""
    out = []
    for fam in families:
        out.append(
            {
                "family_id": fam["family_id"],
                "module": fam["module"],
                "module_label": fam["module_label"],
                "category": fam["category"],
                "top_severity": fam["top_severity"],
                "reliability": fam["reliability"],
                "evidence_kind": fam["evidence_kind"],
                "points": fam["points"],
                "finding_count": fam["finding_count"],
                "duplicate_copies": fam["duplicate_copies"],
                "corroborated_by": fam["corroborated_by"],
                "groups": [
                    {k: g[k] for k in ("group_id", "title", "severity", "occurrence_count", "reliability",
                                       "reliability_basis", "points", "finding_ids", "pages")}
                    for g in fam["groups"][:25]
                ],
            }
        )
    return out
