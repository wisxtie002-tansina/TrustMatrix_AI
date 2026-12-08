"""Deterministic assembly of the explainable report sections (no generated conclusions, no probabilities)."""

import logging
from collections import Counter
from typing import Any

from pymongo.database import Database

from app.config import Settings
from app.services.intelligence.correlation_engine import CROSS_MODULE_FILE_TYPE_NOTE
from app.services.intelligence.normalizer import (
    DOCUMENT_MODULE,
    FORENSIC_MODULES,
    IMAGE_MODULE,
    TEXT_MODULE,
    severity_rank,
)
from app.services.knowledge import (
    GROUNDING_NOTICE,
    build_image_forensics_knowledge_query,
    build_knowledge_context,
    build_text_detection_knowledge_query,
)

logger = logging.getLogger(__name__)

KNOWLEDGE_TOP_K_PER_MODULE = 3

NO_PROBABILITY_NOTICE = (
    "This report does not compute a combined fraud probability or overall risk score. Module scores "
    "are reproduced unchanged with their own labels. Technical anomalies alone do not establish that a "
    "document is fraudulent, tampered with or AI-generated."
)

DOCUMENT_CATEGORY_TERMS: dict[str, str] = {
    "metadata": "PDF document metadata creation modification date producer",
    "font": "font inconsistency mixed typeface embedded fonts",
    "layout": "layout overlapping text alignment",
    "revision": "incremental update revision history",
    "signature": "digital signature validation",
    "hidden_content": "hidden text invisible layer",
    "ocr_comparison": "OCR text layer discrepancy",
}

ALTERNATIVE_EXPLANATIONS: dict[tuple[str, str], str] = {
    (DOCUMENT_MODULE, "metadata"): "Metadata changes routinely when a file is re-saved, converted, printed to PDF or processed by document-management software.",
    (DOCUMENT_MODULE, "font"): "Templates, copy-pasted passages, form-filling tools and PDF printers that substitute fonts commonly produce mixed fonts and sizes.",
    (DOCUMENT_MODULE, "layout"): "Layout irregularities arise from PDF optimizers, scanning software, form fields, stamps and multi-source document assembly.",
    (DOCUMENT_MODULE, "revision"): "Incremental saves are created by legitimate annotation, form filling and digital signing workflows.",
    (DOCUMENT_MODULE, "signature"): "Signature validation can fail because of missing trust roots, expired certificates or offline revocation checks rather than tampering.",
    (DOCUMENT_MODULE, "hidden_content"): "Invisible text layers are standard in searchable scanned PDFs and accessibility tagging; DOCX hidden runs often come from templates or tracked edits.",
    (DOCUMENT_MODULE, "ocr_comparison"): "OCR misreadings caused by low resolution, unusual fonts, stamps or Bangla conjuncts create native-vs-OCR differences.",
    (TEXT_MODULE, "document_classification"): "Formal, templated, translated or heavily edited human writing can share statistical patterns with AI-generated text.",
    (TEXT_MODULE, "rule_indicator"): "Structured academic, legal and administrative writing commonly uses uniform sentences, signposting and repeated terminology.",
    (TEXT_MODULE, "segment_classification"): "Short segments carry little stylistic signal; boilerplate clauses and quoted text are frequently marked as uniform.",
    (IMAGE_MODULE, "metadata"): "Phone cameras, messaging apps and social networks strip or rewrite EXIF data and software tags.",
    (IMAGE_MODULE, "ela"): "Repeated JPEG saving, screenshots and platform recompression produce uneven error levels without any edit.",
    (IMAGE_MODULE, "noise_residual"): "Computational photography (HDR, portrait mode, denoising) mixes noise characteristics across regions.",
    (IMAGE_MODULE, "copy_move"): "Repetitive textures, patterns, logos and printed forms contain naturally similar regions.",
    (IMAGE_MODULE, "resampling"): "Resizing, rotation and scanning introduce resampling traces across the whole image.",
}

GLOBAL_LIMITATIONS = [
    "Correlations are produced by fixed, documented rules (version shown in the report). They link findings only on exact text matches, shared pages, overlapping regions or the same analyzed file; absence of a correlation is not evidence of authenticity.",
    CROSS_MODULE_FILE_TYPE_NOTE,
    "Phase 7 text segments are not mapped to PDF coordinates or DOCX run positions, so document findings can be linked to text only when they quote the same words.",
    "Knowledge Base references come from lexical (BM25 keyword) retrieval over curated documents. They provide method background only and are not evidence about this scan.",
    "This report summarizes stored results; it does not re-run any analysis and reflects only the runs listed under source runs.",
]


def _knowledge_signature(db: Database) -> list[list[str]]:
    return [
        [str(s["source_id"]), str(s.get("ingestion_id") or "")]
        for s in db["knowledge_sources"]
        .find({"status": "active"}, {"_id": False, "source_id": True, "ingestion_id": True})
        .sort("source_id", 1)
    ]


def knowledge_corpus_signature(db: Database) -> list[list[str]]:
    """Active knowledge corpus identity, used to detect when a report's references could change."""
    return _knowledge_signature(db)


def _document_query(findings: list[dict[str, Any]]) -> str:
    cats: list[str] = []
    for threshold in (2, 1):
        for f in findings:
            if severity_rank(f["severity"]) >= threshold and f["analysis_type"] not in cats:
                cats.append(f["analysis_type"])
        if cats:
            break
    if not cats:
        return ""
    words: list[str] = []
    for part in ["document forensics"] + [DOCUMENT_CATEGORY_TERMS.get(c, c) for c in cats]:
        for w in part.split():
            if w not in words:
                words.append(w)
    return " ".join(words[:40])


def build_knowledge_section(
    db: Database,
    findings_by_module: dict[str, list[dict[str, Any]]],
    states: dict[str, dict[str, Any]],
    *,
    settings: Settings,
) -> dict[str, Any]:
    """Retrieve cited background per module via Phase 9 and renumber citations K1..Kn globally."""
    corpus = _knowledge_signature(db)
    section: dict[str, Any] = {
        "status": "empty_corpus" if not corpus else "no_matches",
        "message": None,
        "retrieval_method": "bm25_lexical",
        "retrieval_type": "lexical",
        "statement_type": "external_context",
        "grounding_notice": GROUNDING_NOTICE,
        "queries": [],
        "references": [],
        "citations": [],
        "by_module": {},
    }
    if not corpus:
        section["message"] = (
            "The Knowledge Base is empty, so no supporting references were retrieved. Add trusted "
            "reference documents with the ingestion CLI to enable citations."
        )
        return section

    queries: list[tuple[str, str]] = []
    if findings_by_module.get(DOCUMENT_MODULE):
        queries.append((DOCUMENT_MODULE, _document_query(findings_by_module[DOCUMENT_MODULE])))
    text_run = states[TEXT_MODULE]["run"]
    if text_run is not None:
        queries.append((TEXT_MODULE, build_text_detection_knowledge_query(text_run)))
    image_state = states[IMAGE_MODULE]
    if image_state["run"] is not None:
        queries.append(
            (
                IMAGE_MODULE,
                build_image_forensics_knowledge_query(
                    {"evidence": image_state["evidence"], "category_counts": image_state["run"].get("category_counts")}
                ),
            )
        )

    top_k = max(1, min(KNOWLEDGE_TOP_K_PER_MODULE, settings.knowledge_search_max_top_k))
    by_chunk: dict[str, dict[str, Any]] = {}
    citations: dict[str, dict[str, Any]] = {}
    try:
        for module, query in queries:
            if not query.strip():
                continue
            context = build_knowledge_context(db, query, top_k=top_k, settings=settings)
            section["queries"].append(
                {"module": module, "query": context["query"], "result_count": len(context["retrieved_facts"])}
            )
            module_ids: list[str] = []
            for fact in context["retrieved_facts"]:
                ref = by_chunk.get(fact["chunk_id"])
                if ref is None:
                    ref = {
                        "citation_id": f"K{len(by_chunk) + 1}",
                        "content": fact["content"],
                        "source_id": fact["source_id"],
                        "chunk_id": fact["chunk_id"],
                        "source_title": fact.get("source_title"),
                        "source_filename": fact.get("source_filename"),
                        "section": fact.get("section"),
                        "page_start": fact.get("page_start"),
                        "page_end": fact.get("page_end"),
                        "relevance_score": fact["relevance_score"],
                        "retrieved_for": [],
                        "query": context["query"],
                    }
                    by_chunk[fact["chunk_id"]] = ref
                if module not in ref["retrieved_for"]:
                    ref["retrieved_for"].append(module)
                if ref["citation_id"] not in module_ids:
                    module_ids.append(ref["citation_id"])
                source_meta = next(
                    (c for c in context["citations"] if c["source_id"] == fact["source_id"]), {}
                )
                entry = citations.setdefault(
                    fact["source_id"],
                    {
                        "source_id": fact["source_id"],
                        "title": source_meta.get("title"),
                        "filename": source_meta.get("filename"),
                        "sha256": source_meta.get("sha256"),
                        "version": source_meta.get("version"),
                        "citation_ids": [],
                    },
                )
                if ref["citation_id"] not in entry["citation_ids"]:
                    entry["citation_ids"].append(ref["citation_id"])
            section["by_module"][module] = module_ids
    except Exception as exc:  # knowledge context is supplementary; never fail the report on it
        logger.warning("Knowledge retrieval for intelligence report failed (%s).", type(exc).__name__)
        section.update(
            status="unavailable",
            message="Knowledge Base retrieval was unavailable while generating this report.",
            references=[],
            citations=[],
            by_module={},
        )
        return section

    section["references"] = sorted(by_chunk.values(), key=lambda r: int(r["citation_id"][1:]))
    section["citations"] = list(citations.values())
    if section["references"]:
        section["status"] = "available"
    else:
        section["message"] = "No Knowledge Base excerpts matched the keywords derived from these findings."
    return section


def _counts(findings: list[dict[str, Any]]) -> dict[str, int]:
    counts = Counter(f["severity"] for f in findings)
    return {sev: counts.get(sev, 0) for sev in ("high", "medium", "low", "info")}


def build_module_summary(state: dict[str, Any], findings: list[dict[str, Any]]) -> dict[str, Any]:
    run = state["run"] or {}
    module = state["module"]
    if module == TEXT_MODULE:
        interpretation = run.get("overall_classification")
        interpretation_label = "Phase 7 text classification (writing-style pattern, not authorship or fraud)"
        statement_type = "model_output" if run.get("raw_model_score") is not None else "rule_based_interpretation"
        score, score_label = None, None
    else:
        interpretation = run.get("overall_interpretation")
        interpretation_label = "Rule-based interpretation reproduced from the module"
        statement_type = "rule_based_interpretation"
        score, score_label = run.get("anomaly_score"), run.get("anomaly_score_label")
    return {
        "module": module,
        "label": state["label"],
        "applicable": state["applicable"],
        "status": state["status"],
        "latest_attempt_status": state["latest_attempt_status"],
        "run_id": state["run_id"],
        "run_completed_at": state["run_completed_at"],
        "note": state["note"],
        "interpretation": interpretation,
        "interpretation_label": interpretation_label if interpretation else None,
        "interpretation_statement_type": statement_type,
        "module_score": score,
        "module_score_label": score_label,
        "finding_count": len(findings),
        "severity_counts": _counts(findings),
        "reliability_notice": run.get("reliability_notice"),
    }


def overall_status(summaries: list[dict[str, Any]]) -> str:
    applicable = [s for s in summaries if s["applicable"]]
    if not applicable:
        return "not_applicable"
    statuses = {s["status"] for s in applicable}
    if statuses == {"completed"}:
        return "complete"
    if "completed" in statuses or any(s["run_id"] for s in applicable):
        return "partial"
    if "pending" in statuses:
        return "pending"
    return "not_analyzed"


def build_executive_summary(
    summaries: list[dict[str, Any]],
    findings_by_module: dict[str, list[dict[str, Any]]],
    correlation_result: dict[str, Any],
    knowledge: dict[str, Any],
    status: str,
) -> dict[str, Any]:
    statements: list[dict[str, str]] = []
    covered = [s for s in summaries if s["run_id"]]
    applicable = [s for s in summaries if s["applicable"]]
    notable = sum(
        1 for findings in findings_by_module.values() for f in findings if severity_rank(f["severity"]) >= 1
    )
    correlations = correlation_result["correlations"]
    cross = [c for c in correlations if c["scope"] == "cross_module"]

    headline = (
        f"Results from {len(covered)} of {len(applicable)} applicable forensic modules: "
        f"{notable} finding(s) at low severity or above and {len(correlations)} rule-based correlation(s) "
        f"({len(cross)} across modules)."
    )
    for s in summaries:
        if not s["applicable"]:
            continue
        if not s["run_id"]:
            statements.append(
                {"statement_type": "status", "module": s["module"], "text": f"{s['label']}: {s['status']} — {s['note']}"}
            )
            continue
        c = s["severity_counts"]
        statements.append(
            {
                "statement_type": s["interpretation_statement_type"],
                "module": s["module"],
                "text": (
                    f"{s['label']} reported '{s['interpretation']}' with {s['finding_count']} finding(s) "
                    f"(high {c['high']}, medium {c['medium']}, low {c['low']}, info {c['info']})."
                ),
            }
        )
    if correlations:
        strongest = sorted(correlations, key=lambda c: ({"strong": 0, "moderate": 1, "weak": 2}[c["link_strength"]], c["correlation_id"]))[0]
        statements.append(
            {
                "statement_type": "correlated_evidence",
                "module": "correlation",
                "text": f"Most specific correlation: {strongest['correlation_id']} — {strongest['rule_name']} ({strongest['link_strength']} link).",
            }
        )
    else:
        statements.append(
            {
                "statement_type": "correlated_evidence",
                "module": "correlation",
                "text": "No correlation rule's link condition was met; findings are reported per module only.",
            }
        )
    if correlation_result["insufficient_evidence"]:
        statements.append(
            {
                "statement_type": "correlated_evidence",
                "module": "correlation",
                "text": f"{len(correlation_result['insufficient_evidence'])} potential link(s) were not made because the evidence was insufficient.",
            }
        )
    statements.append(
        {
            "statement_type": "external_context",
            "module": "knowledge_base",
            "text": (
                f"{len(knowledge['references'])} Knowledge Base reference(s) attached as background (K-citations)."
                if knowledge["references"]
                else (knowledge.get("message") or "No Knowledge Base references attached.")
            ),
        }
    )
    return {
        "headline": headline,
        "overall_status": status,
        "statements": statements,
        "notice": NO_PROBABILITY_NOTICE,
    }


def build_alternative_explanations(
    findings_by_module: dict[str, list[dict[str, Any]]], correlations: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for module in FORENSIC_MODULES:
        by_type: dict[str, list[str]] = {}
        for f in findings_by_module.get(module, []):
            if severity_rank(f["severity"]) >= 1:
                by_type.setdefault(f["analysis_type"], []).append(f["finding_id"])
        for analysis_type, ids in by_type.items():
            text = ALTERNATIVE_EXPLANATIONS.get((module, analysis_type))
            if text:
                items.append(
                    {"applies_to": ids[:20], "module": module, "analysis_type": analysis_type, "explanation": text}
                )
    for c in correlations:
        items.append(
            {
                "applies_to": [c["correlation_id"]],
                "module": "correlation",
                "analysis_type": c["rule_id"],
                "explanation": c["what_cannot_be_concluded"],
            }
        )
    return items


def build_limitations(summaries: list[dict[str, Any]], states: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    items = [{"source": "report", "text": text} for text in GLOBAL_LIMITATIONS]
    for s in summaries:
        if s.get("reliability_notice"):
            items.append({"source": s["module"], "text": s["reliability_notice"]})
    text_run = states[TEXT_MODULE]["run"] or {}
    for lim in (text_run.get("limitations") or [])[:8]:
        text = lim if isinstance(lim, str) else (lim.get("text") or lim.get("description") or lim.get("limitation"))
        if text:
            items.append({"source": TEXT_MODULE, "text": str(text)})
    return items


def build_unresolved_questions(
    summaries: list[dict[str, Any]],
    findings_by_module: dict[str, list[dict[str, Any]]],
    correlation_result: dict[str, Any],
    states: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    questions: list[dict[str, Any]] = []
    for s in summaries:
        if s["applicable"] and s["status"] in {"missing", "failed", "pending"}:
            questions.append(
                {
                    "question": f"What would {s['label']} show? It is {s['status']} for this scan.",
                    "related_ids": [s["module"]],
                    "how_to_resolve": f"Run {s['label']} and regenerate this report.",
                }
            )
    text_run = states[TEXT_MODULE]["run"]
    if text_run and text_run.get("raw_model_score") is None:
        questions.append(
            {
                "question": "Is the writing style consistent with AI generation? No evaluated model score was available.",
                "related_ids": [TEXT_MODULE],
                "how_to_resolve": "Re-run text detection once an evaluated model for this language is available, or with more text.",
            }
        )
    by_rule: dict[str, list[dict[str, Any]]] = {}
    for c in correlation_result["correlations"]:
        by_rule.setdefault(c["rule_id"], []).append(c)
    for group in by_rule.values():
        ids = [c["correlation_id"] for c in group]
        questions.append(
            {
                "question": (
                    f"What caused the findings linked by '{group[0]['rule_name']}' "
                    f"({', '.join(ids[:10])}{' …' if len(ids) > 10 else ''})?"
                ),
                "related_ids": ids,
                "how_to_resolve": "Compare against an original copy from the issuer or author; file-level evidence cannot establish cause or intent.",
            }
        )
    correlated = {fid for c in correlation_result["correlations"] for fid in c["linked_finding_ids"]}
    for module in (DOCUMENT_MODULE, IMAGE_MODULE):
        for f in findings_by_module.get(module, []):
            if f["severity"] == "high" and f["finding_id"] not in correlated:
                questions.append(
                    {
                        "question": f"Is high-severity finding {f['finding_id']} ({f['title']}) corroborated by any other evidence?",
                        "related_ids": [f["finding_id"]],
                        "how_to_resolve": "No other module or rule corroborates it; manual expert review of the original file is needed.",
                    }
                )
    return questions[:50]


def build_timeline(
    scan: dict[str, Any], summaries: list[dict[str, Any]], generated_at: Any
) -> list[dict[str, Any]]:
    events = []
    if scan.get("created_at"):
        events.append({"timestamp": scan["created_at"], "event": "Scan created and file stored", "module": "intake", "run_id": None})
    for s in summaries:
        if s["run_id"] and s["run_completed_at"]:
            events.append(
                {"timestamp": s["run_completed_at"], "event": f"{s['label']} run completed", "module": s["module"], "run_id": s["run_id"]}
            )
    events.append({"timestamp": generated_at, "event": "Unified intelligence report generated", "module": "intelligence", "run_id": None})
    return sorted(events, key=lambda e: e["timestamp"])
