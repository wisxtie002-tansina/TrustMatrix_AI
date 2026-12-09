"""Deterministic, documented risk scoring over a Phase 10 intelligence report (methodology risk-method-1).

The engine is a pure function of the report dictionary: same report + same methodology version always
yields the same assessment. It never re-runs analysis and never changes module scores.

Method summary (all constants below are part of the versioned methodology):

1. Validation: findings missing an ID, module, known severity or source run are excluded as malformed.
2. Grouping (duplicates): findings with the same module, analysis type and title are ONE indicator
   group; repeated copies raise `occurrence_count` but add no points.
3. Independence families: each Phase 6 and Phase 8 analyzer category is one family; ALL Phase 7
   outputs form a single `writing_style` family because they derive from the same text sample.
4. Reliability: direct technical observations (Phase 6/8) start HIGH, evaluated model outputs MODERATE,
   heuristic rule indicators LOW; documented conditions downgrade one level.
5. Points: group points = SEVERITY_POINTS x RELIABILITY_MULTIPLIER. A family scores its strongest group
   plus EXTRA_GROUP_FACTOR of its other groups (0 for writing_style), capped at FAMILY_CAP_FACTOR x top.
6. Corroboration: Phase 10 corroborating correlations add points once per distinct family pair,
   capped at CORROBORATION_CAP.
7. Gates: High needs a medium+ family with at least moderate reliability; Critical needs a high-severity
   high-reliability finding directly linked, by a strong or moderate (never weak) Phase 10 correlation, to
   a finding in a different family whose evidence is also high reliability. Otherwise the score is capped.
8. Confidence (separate from risk): coverage, integrity, evidence reliability and text-model status.
9. Insufficient Evidence (no score): primary file-type module not completed; text-only scan without an
   evaluated model result or reliable indicator; or confidence below INSUFFICIENT_CONFIDENCE.
"""

from typing import Any

METHODOLOGY_VERSION = "risk-method-1"
SCORE_LABEL = (
    "Rule-based evidence risk index (0–100). Not a probability of fraud, forgery or AI generation."
)

SEVERITY_POINTS = {"info": 0.0, "low": 8.0, "medium": 18.0, "high": 30.0}
SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3}
RELIABILITY_LEVELS = ("low", "moderate", "high")
RELIABILITY_MULTIPLIER = {"high": 1.0, "moderate": 0.75, "low": 0.5}
EXTRA_GROUP_FACTOR = 0.25
FAMILY_CAP_FACTOR = 1.5
CORROBORATION_POINTS = {"strong": 6.0, "moderate": 3.0, "weak": 1.0}
CORROBORATION_CAP = 15.0
CORROBORATING_RELATIONS = frozenset({"co_located_text", "overlapping_region", "same_page", "same_file"})
# Co-location on a page is not independent confirmation: same-page links always count as weak.
WEAK_ONLY_RELATIONS = frozenset({"same_page"})
QUALIFYING_RELATIONS = frozenset({"input_dependency"})

RISK_LEVELS = (  # (minimum score, level)
    (75, "Critical"),
    (50, "High"),
    (25, "Moderate"),
    (0, "Low"),
)
INSUFFICIENT = "Insufficient Evidence"
HIGH_GATE_CAP = 49
CRITICAL_GATE_CAP = 74
INSUFFICIENT_CONFIDENCE = 30
CONFIDENCE_LEVELS = ((75, "High"), (50, "Moderate"), (30, "Low"), (0, "Insufficient"))

MODULES = {
    "document_forensics": "Document Forensics (Phase 6)",
    "ai_text_detection": "Text Detection (Phase 7)",
    "image_forensics": "Image Forensics (Phase 8)",
}
FINDING_SECTIONS = {
    "document_forensics": "document_forensics",
    "text_detection": "ai_text_detection",
    "image_forensics": "image_forensics",
}
WRITING_STYLE_FAMILY = "ai_text_detection:writing_style"

WHY_IT_MATTERS = {
    "metadata": "Metadata records how and when a file was created or changed; inconsistencies can indicate later editing.",
    "font": "Font changes inside a line or paragraph can indicate text inserted or replaced after the document was produced.",
    "layout": "Overlapping, duplicated or misaligned text can indicate content placed over the original layout.",
    "revision": "Incremental revisions show the file was modified after its first save.",
    "signature": "Signature state shows whether signed content is still intact and trusted.",
    "hidden_content": "Hidden or invisible content means the file carries text a reader does not see.",
    "ocr_comparison": "Disagreement between visible (OCR) and embedded text means the two layers describe different content.",
    "ela": "Uneven JPEG error levels can indicate regions saved at different times or pasted from another image.",
    "noise_residual": "Inconsistent sensor noise can indicate regions that came from a different source.",
    "copy_move": "Duplicated regions can indicate content cloned to hide or repeat parts of the image.",
    "resampling": "Resampling traces can indicate scaled, rotated or spliced regions.",
    "writing_style": "Writing-style signals describe statistical patterns in the text; they are context, not proof of authorship.",
}


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _downgrade(level: str) -> str:
    idx = RELIABILITY_LEVELS.index(level)
    return RELIABILITY_LEVELS[max(0, idx - 1)]


def risk_level_for(score: int) -> str:
    for minimum, level in RISK_LEVELS:
        if score >= minimum:
            return level
    return "Low"


def confidence_level_for(score: int) -> str:
    for minimum, level in CONFIDENCE_LEVELS:
        if score >= minimum:
            return level
    return "Insufficient"


def validate_findings(report: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return `(valid_findings, malformed)`; malformed findings never contribute to the score."""
    valid: list[dict[str, Any]] = []
    malformed: list[dict[str, Any]] = []
    findings = report.get("findings") if isinstance(report.get("findings"), dict) else {}
    for section, module in FINDING_SECTIONS.items():
        items = findings.get(section) or []
        if not isinstance(items, list):
            malformed.append({"finding_id": None, "module": module, "reason": "Findings list is not a list."})
            continue
        for item in items:
            if not isinstance(item, dict):
                malformed.append({"finding_id": None, "module": module, "reason": "Finding is not an object."})
                continue
            fid = item.get("finding_id")
            problems = []
            if not fid or not isinstance(fid, str):
                problems.append("missing finding_id")
            if item.get("module") != module:
                problems.append("module does not match its section")
            if item.get("severity") not in SEVERITY_POINTS:
                problems.append("unknown severity")
            if not item.get("source_run_id"):
                problems.append("missing source_run_id")
            if not item.get("analysis_type") or not item.get("title"):
                problems.append("missing analysis_type or title")
            if problems:
                malformed.append({"finding_id": fid if isinstance(fid, str) else None, "module": module,
                                  "reason": "; ".join(problems) + "."})
            else:
                valid.append(item)
    return valid, malformed


def _family_id(finding: dict[str, Any]) -> str:
    if finding["module"] == "ai_text_detection":
        return WRITING_STYLE_FAMILY
    return f"{finding['module']}:{finding['analysis_type']}"


def _base_reliability(finding: dict[str, Any]) -> tuple[str, str, str]:
    """Return `(level, evidence_kind, basis)` from the finding's statement type."""
    statement = finding.get("statement_type")
    if statement == "direct_observation":
        return "high", "direct_technical", "Direct technical measurement of the file by a forensic analyzer."
    if statement == "model_output":
        return "moderate", "derived_indicator", "Output of an evaluated statistical model; describes resemblance, not fact."
    return "low", "derived_indicator", "Heuristic rule applied to measured features; weakest form of evidence."


def _module_summaries(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m.get("module"): m for m in report.get("module_summaries") or [] if isinstance(m, dict)}


def _text_conflicts(valid: list[dict[str, Any]], report: dict[str, Any]) -> list[dict[str, Any]]:
    conflicts = []
    indicators = [f for f in valid if f["module"] == "ai_text_detection" and f["analysis_type"] == "rule_indicator"]
    ai_like = [f for f in indicators if "ai_like" in str(f.get("interpretation") or "")]
    human_like = [f for f in indicators if "human_like" in str(f.get("interpretation") or "")]
    if ai_like and human_like:
        conflicts.append(
            {
                "conflict_id": "X-STYLE",
                "kind": "conflicting_indicators",
                "description": "Phase 7 measured both AI-like and human-like writing indicators in the same text.",
                "finding_ids": [f["finding_id"] for f in ai_like + human_like],
                "correlation_ids": [],
                "effect": "Writing-style evidence downgraded one reliability level.",
                "affected_family": WRITING_STYLE_FAMILY,
            }
        )
    for c in report.get("correlations") or []:
        if isinstance(c, dict) and c.get("relation_type") in QUALIFYING_RELATIONS:
            conflicts.append(
                {
                    "conflict_id": f"X-{c.get('correlation_id')}",
                    "kind": "input_quality",
                    "description": f"{c.get('rule_name')}: {c.get('why_linked')}",
                    "finding_ids": list(c.get("linked_finding_ids") or []),
                    "correlation_ids": [c.get("correlation_id")],
                    "effect": "Writing-style evidence downgraded one reliability level (the analyzed text may not match the visible document).",
                    "affected_family": WRITING_STYLE_FAMILY,
                }
            )
    return conflicts


def build_evidence_families(report: dict[str, Any], valid: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Group findings into duplicate-free indicator groups and independent families with reliability."""
    summaries = _module_summaries(report)
    integrity = report.get("integrity") or {}
    run_unchanged = {
        h.get("module"): h.get("original_file_unchanged_during_run")
        for h in integrity.get("run_hashes") or []
        if isinstance(h, dict)
    }
    conflicts = _text_conflicts(valid, report)
    text_downgrades = len({c["kind"] for c in conflicts})

    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    for f in valid:
        key = (f["module"], f["analysis_type"], f["title"].strip().casefold())
        g = groups.get(key)
        if g is None:
            level, kind, basis = _base_reliability(f)
            adjustments = []
            if f["module"] in ("document_forensics", "image_forensics"):
                if integrity.get("status") == "mismatch" or run_unchanged.get(f["module"]) is False:
                    level = _downgrade(level)
                    adjustments.append("File integrity could not be confirmed for this run (downgraded).")
            elif f["module"] == "ai_text_detection":
                for _ in range(text_downgrades):
                    level = _downgrade(level)
                if text_downgrades:
                    adjustments.append("Conflicting or input-quality issues affect the analyzed text (downgraded).")
            g = groups[key] = {
                "group_id": f"G-{f['finding_id']}",
                "family_id": _family_id(f),
                "module": f["module"],
                "analysis_type": f["analysis_type"],
                "title": f["title"],
                "severity": f["severity"],
                "occurrence_count": 0,
                "finding_ids": [],
                "evidence_ids": [],
                "pages": [],
                "reliability": level,
                "evidence_kind": kind,
                "reliability_basis": " ".join([basis] + adjustments),
                "limitations": f.get("limitations"),
                "representative": f,
            }
        g["occurrence_count"] += 1
        g["finding_ids"].append(f["finding_id"])
        if f.get("evidence_id"):
            g["evidence_ids"].append(f["evidence_id"])
        page = (f.get("location") or {}).get("page_number")
        if isinstance(page, int) and page not in g["pages"]:
            g["pages"].append(page)
        if SEVERITY_RANK[f["severity"]] > SEVERITY_RANK[g["severity"]]:
            g["severity"] = f["severity"]
            g["representative"] = f
            g["limitations"] = f.get("limitations")

    for g in groups.values():
        g["points"] = round(SEVERITY_POINTS[g["severity"]] * RELIABILITY_MULTIPLIER[g["reliability"]], 2)

    families: dict[str, dict[str, Any]] = {}
    for g in sorted(groups.values(), key=lambda x: (-x["points"], x["group_id"])):
        fam = families.setdefault(
            g["family_id"],
            {
                "family_id": g["family_id"],
                "module": g["module"],
                "module_label": MODULES[g["module"]],
                "category": "writing_style" if g["family_id"] == WRITING_STYLE_FAMILY else g["analysis_type"],
                "groups": [],
            },
        )
        fam["groups"].append(g)

    out = []
    for fam in families.values():
        top = fam["groups"][0]
        extra_factor = 0.0 if fam["family_id"] == WRITING_STYLE_FAMILY else EXTRA_GROUP_FACTOR
        extras = sum(g["points"] for g in fam["groups"][1:]) * extra_factor
        points = min(top["points"] + extras, top["points"] * FAMILY_CAP_FACTOR)
        fam.update(
            top_severity=top["severity"],
            reliability=top["reliability"],
            evidence_kind=top["evidence_kind"],
            points=round(points, 2),
            finding_count=sum(g["occurrence_count"] for g in fam["groups"]),
            duplicate_copies=sum(g["occurrence_count"] - 1 for g in fam["groups"]),
            corroborated_by=[],
        )
        out.append(fam)
    out.sort(key=lambda f: (-f["points"], f["family_id"]))
    # Only modules that actually completed count; summaries confirm provenance.
    for fam in out:
        fam["source_run_id"] = (summaries.get(fam["module"]) or {}).get("run_id")
    return out, conflicts


def assess_corroboration(report: dict[str, Any], families: list[dict[str, Any]], valid: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float]:
    """Award corroboration once per distinct pair of independent families, strongest link first."""
    family_of = {f["finding_id"]: _family_id(f) for f in valid}
    contributing = {f["family_id"] for f in families if f["points"] > 0}
    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    rank = {"strong": 0, "moderate": 1, "weak": 2}
    for c in report.get("correlations") or []:
        if not isinstance(c, dict) or c.get("relation_type") not in CORROBORATING_RELATIONS:
            continue
        fams = sorted({family_of[i] for i in c.get("linked_finding_ids") or [] if i in family_of} & contributing)
        strength = "weak" if c.get("relation_type") in WEAK_ONLY_RELATIONS else c.get("link_strength")
        if len(fams) < 2 or strength not in CORROBORATION_POINTS:
            continue
        for i, a in enumerate(fams):
            for b in fams[i + 1:]:
                existing = pairs.get((a, b))
                if existing is None or rank[strength] < rank[existing["link_strength"]]:
                    pairs[(a, b)] = {"families": [a, b], "link_strength": strength, "correlation_ids": [], "rule_ids": []}
                entry = pairs[(a, b)]
                entry["correlation_ids"].append(c.get("correlation_id"))
                if c.get("rule_id") not in entry["rule_ids"]:
                    entry["rule_ids"].append(c.get("rule_id"))
    items = []
    total = 0.0
    for (a, b), entry in sorted(pairs.items(), key=lambda kv: (rank[kv[1]["link_strength"]], kv[0])):
        points = CORROBORATION_POINTS[entry["link_strength"]]
        awarded = min(points, max(0.0, CORROBORATION_CAP - total))
        total += awarded
        entry.update(points_awarded=round(awarded, 2), independent=True,
                     note=f"{len(entry['correlation_ids'])} correlation(s) between these families counted once.")
        items.append(entry)
        for fam in families:
            if fam["family_id"] == a and b not in fam["corroborated_by"]:
                fam["corroborated_by"].append(b)
            if fam["family_id"] == b and a not in fam["corroborated_by"]:
                fam["corroborated_by"].append(a)
    return items, round(total, 2)


def compute_confidence(report: dict[str, Any], families: list[dict[str, Any]]) -> dict[str, Any]:
    summaries = [m for m in report.get("module_summaries") or [] if isinstance(m, dict)]
    applicable = [m for m in summaries if m.get("applicable")]
    completed = [m for m in applicable if m.get("status") == "completed"]
    coverage = (len(completed) / len(applicable)) if applicable else 0.0
    components = [
        {"name": "Module coverage", "points": round(50 * coverage, 1), "max": 50,
         "basis": f"{len(completed)} of {len(applicable)} applicable forensic modules completed."}
    ]
    integrity = (report.get("integrity") or {}).get("status")
    integ_points = {"verified": 15, "not_verifiable": 5}.get(integrity, 0)
    components.append({"name": "File integrity", "points": integ_points, "max": 15,
                       "basis": f"SHA-256 integrity status: {integrity or 'unknown'}."})
    contributing = [f for f in families if f["points"] > 0]
    if contributing:
        mean_rel = sum(RELIABILITY_MULTIPLIER[f["reliability"]] for f in contributing) / len(contributing)
        rel_points = round(25 * mean_rel, 1)
        rel_basis = f"Mean reliability multiplier {mean_rel:.2f} across {len(contributing)} contributing evidence families."
    else:
        rel_points = round(25 * coverage, 1)
        rel_basis = "No contributing indicators; completed modules provide evidence of absence in proportion to coverage."
    components.append({"name": "Evidence reliability", "points": rel_points, "max": 25, "basis": rel_basis})
    text = next((m for m in summaries if m.get("module") == "ai_text_detection"), None)
    if not text or not text.get("applicable"):
        text_points, text_basis = 10, "Text detection not applicable."
    elif text.get("status") != "completed":
        text_points, text_basis = 0, "Text detection has not completed."
    elif text.get("interpretation_statement_type") == "model_output":
        text_points, text_basis = 10, "Text detection used an evaluated model."
    else:
        text_points, text_basis = 4, f"No evaluated model result ('{text.get('interpretation')}'); only heuristic indicators."
    components.append({"name": "Text model availability", "points": text_points, "max": 10, "basis": text_basis})
    score = int(round(_clamp(sum(c["points"] for c in components))))
    return {"score": score, "level": confidence_level_for(score), "components": components,
            "label": "Evidence confidence: how complete and reliable the available evidence is. Independent of the risk score."}


def insufficiency_reasons(report: dict[str, Any], families: list[dict[str, Any]], confidence: dict[str, Any]) -> list[str]:
    """Documented conditions under which no meaningful risk index can be given."""
    reasons: list[str] = []
    summaries = _module_summaries(report)
    primary = next(
        (summaries[m] for m in ("document_forensics", "image_forensics") if (summaries.get(m) or {}).get("applicable")),
        None,
    )
    if primary is not None:
        if primary.get("status") != "completed":
            reasons.append(
                f"{primary.get('label')} — the primary forensic analysis for this file type — is "
                f"{primary.get('status')}; writing-style evidence alone cannot assess a file."
            )
    else:
        text = summaries.get("ai_text_detection") or {}
        reliable = any(f["points"] > 0 and f["reliability"] in ("moderate", "high") for f in families)
        if text.get("status") != "completed":
            reasons.append("Text detection, the only applicable analysis for this scan, has not completed.")
        elif text.get("interpretation_statement_type") != "model_output" and not reliable:
            reasons.append(
                f"No evaluated text-model result ('{text.get('interpretation')}') and no reliable indicators for a text-only scan."
            )
    if confidence["score"] < INSUFFICIENT_CONFIDENCE:
        reasons.append(f"Evidence confidence {confidence['score']}/100 is below the minimum of {INSUFFICIENT_CONFIDENCE}.")
    return reasons


def has_critical_corroboration(report: dict[str, Any], families: list[dict[str, Any]], valid: list[dict[str, Any]]) -> bool:
    """True only when a high-severity, high-reliability finding is directly linked by a strong or moderate
    corroborating correlation to a finding in a different family whose group is also high reliability.

    Weak links (same page, same file) and partners of moderate/low reliability (model outputs, heuristics,
    downgraded evidence) never qualify, nor does corroboration between families unrelated to the
    high-severity finding.
    """
    group_of = {fid: g for fam in families for g in fam["groups"] for fid in g["finding_ids"]}
    severity_of = {f["finding_id"]: f["severity"] for f in valid}
    for c in report.get("correlations") or []:
        if not isinstance(c, dict) or c.get("relation_type") not in CORROBORATING_RELATIONS:
            continue
        strength = "weak" if c.get("relation_type") in WEAK_ONLY_RELATIONS else c.get("link_strength")
        if strength not in ("strong", "moderate"):
            continue
        linked = [i for i in c.get("linked_finding_ids") or [] if i in group_of]
        for anchor in linked:
            ga = group_of[anchor]
            if severity_of[anchor] != "high" or ga["reliability"] != "high":
                continue
            for other in linked:
                go = group_of[other]
                if (go["family_id"] != ga["family_id"] and go["reliability"] == "high"
                        and SEVERITY_RANK[severity_of[other]] >= 1):
                    return True
    return False


def apply_gates(raw: float, families: list[dict[str, Any]], critical_corroborated: bool) -> tuple[int, list[dict[str, Any]]]:
    score = int(round(_clamp(raw)))
    gates = []
    qualifies_high = any(SEVERITY_RANK[f["top_severity"]] >= 2 and f["reliability"] in ("moderate", "high") for f in families)
    if score > HIGH_GATE_CAP and not qualifies_high:
        gates.append({"gate": "high_requires_reliable_medium_evidence", "capped_from": score, "capped_to": HIGH_GATE_CAP,
                      "reason": "High or Critical requires at least one medium/high-severity indicator with moderate or high reliability."})
        score = HIGH_GATE_CAP
    strong_high = any(f["top_severity"] == "high" and f["reliability"] == "high" for f in families)
    if score > CRITICAL_GATE_CAP and not (strong_high and critical_corroborated):
        gates.append({"gate": "critical_requires_corroborated_high_evidence", "capped_from": score, "capped_to": CRITICAL_GATE_CAP,
                      "reason": "Critical requires a high-severity, high-reliability indicator directly corroborated (strong or moderate link) by high-reliability evidence from an independent family."})
        score = CRITICAL_GATE_CAP
    return score, gates


def score_report(report: dict[str, Any]) -> dict[str, Any]:
    """Pure scoring step: returns score, level, confidence, families, corroboration, conflicts, malformed."""
    valid, malformed = validate_findings(report)
    families, conflicts = build_evidence_families(report, valid)
    corroboration, corroboration_points = assess_corroboration(report, families, valid)
    family_points = round(sum(f["points"] for f in families), 2)
    raw_total = round(family_points + corroboration_points, 2)
    confidence = compute_confidence(report, families)
    reasons = insufficiency_reasons(report, families, confidence)
    if reasons:
        score, level, gates = None, INSUFFICIENT, []
    else:
        score, gates = apply_gates(raw_total, families, has_critical_corroboration(report, families, valid))
        level = risk_level_for(score)
    return {
        "risk_score": score,
        "risk_level": level,
        "breakdown": {
            "family_points": family_points,
            "corroboration_points": corroboration_points,
            "raw_total": raw_total,
            "bounded_total": int(round(_clamp(raw_total))),
            "gates_applied": gates,
            "final_score": score,
        },
        "confidence": confidence,
        "families": families,
        "corroboration": corroboration,
        "conflicts": conflicts,
        "malformed_evidence": malformed,
        "insufficiency_reasons": reasons,
        "valid_findings": valid,
    }


def methodology_description() -> dict[str, Any]:
    return {
        "version": METHODOLOGY_VERSION,
        "score_label": SCORE_LABEL,
        "levels": [
            {"level": "Low", "min": 0, "max": 24},
            {"level": "Moderate", "min": 25, "max": 49},
            {"level": "High", "min": 50, "max": 74},
            {"level": "Critical", "min": 75, "max": 100},
            {"level": INSUFFICIENT, "min": None, "max": None},
        ],
        "severity_points": SEVERITY_POINTS,
        "reliability_multipliers": RELIABILITY_MULTIPLIER,
        "extra_group_factor": EXTRA_GROUP_FACTOR,
        "family_cap_factor": FAMILY_CAP_FACTOR,
        "corroboration_points": CORROBORATION_POINTS,
        "corroboration_cap": CORROBORATION_CAP,
        "insufficient_confidence_below": INSUFFICIENT_CONFIDENCE,
        "rules": [
            "Findings with the same module, analysis type and title are one indicator group; repeated copies add no points.",
            "Each Phase 6/8 analyzer category is an independent family; all Phase 7 outputs form one writing-style family.",
            "Direct technical observations start at high reliability, evaluated model outputs at moderate, heuristic indicators at low; integrity problems, conflicting indicators and input-quality correlations downgrade one level.",
            "A family scores its strongest group plus 25% of its other groups (writing style: strongest only), capped at 1.5x the strongest.",
            "Corroborating Phase 10 correlations add points once per distinct pair of families (strong 6, moderate 3, weak 1; at most 15). Same-page links always count as weak.",
            "High requires a medium+ indicator with at least moderate reliability (otherwise capped at 49). Critical requires a high-severity, high-reliability indicator directly corroborated by a strong or moderate link to high-reliability evidence in a different family; weak links (same page, same file), model outputs and heuristic indicators never qualify (otherwise capped at 74).",
            "Evidence confidence (coverage 50, integrity 15, reliability 25, text model 10) is reported separately from risk.",
            "Insufficient Evidence (no score) when: the primary forensic module for the file type (document forensics for PDF/DOCX, image forensics for JPG/PNG) has not completed; or a text-only scan has no evaluated model result and no reliable indicator; or evidence confidence is below 30.",
        ],
    }
