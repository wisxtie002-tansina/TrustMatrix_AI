"""Phase 10 Unified Forensic Intelligence & Evidence Correlation tests.

Isolation: configuration only permits the `trustmatrix` database, so DB-backed tests write records
under unique `phase10test-<hex>` scan IDs into pytest temporary storage and delete exactly those
records (including reports) afterwards. Real scans, files and knowledge sources are never touched.
"""

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from pathlib import Path
import uuid

import pymupdf
from pymongo.collection import Collection
from pymongo.errors import PyMongoError
import pytest

from app.config import PROJECT_ROOT, Settings, get_settings
from app.database import get_database
from app.routes import forensics as forensics_route
from app.routes import intelligence as intelligence_route
from app.routes import scans as scans_route
from app.routes import text_detection as text_detection_route
from app.schemas.intelligence import IntelligenceReport
from app.services import scan_service
from app.services.intelligence import (
    CORRELATION_RULES_VERSION,
    RULES,
    IntelligenceReportError,
    NoAnalysisResultsError,
    build_intelligence_report,
    collect_module_state,
    correlate_findings,
    extract_quoted_snippets,
    generate_intelligence_report,
    normalize_module_findings,
)
from app.services.intelligence import intelligence_service, report_builder
from app.services.knowledge import (
    clear_knowledge_index_cache,
    compute_knowledge_source_id,
    ingest_knowledge_source,
    remove_knowledge_source,
)

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
FLAGGED_SENTENCE = "The quarterly payment was approved by the regional finance committee without delay."
HIDDEN_TEXT = "internal override approval code alpha"
DUP_TEXT = "Total amount payable 45000 taka"
SOURCE_COLLECTIONS = ("scans", "scan_files", "evidence", "detection_results", "page_analyses", "ocr_results")


# ---------------------------------------------------------------- fixtures / seed helpers


@pytest.fixture()
def intel_env(tmp_path, monkeypatch):
    """Temporary storage, patched route settings, unique scan IDs and guaranteed cleanup."""
    storage = tmp_path / "phase10_storage"
    knowledge_dir = tmp_path / "phase10_knowledge"
    storage.mkdir()
    knowledge_dir.mkdir()
    settings = Settings(storage_dir=storage, knowledge_source_dir=knowledge_dir)
    for module in (scans_route, scan_service, forensics_route, text_detection_route, intelligence_route):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    prefix = f"phase10test-{uuid.uuid4().hex[:12]}"
    scan_ids: list[str] = []
    source_ids: list[str] = []
    clear_knowledge_index_cache()
    db = get_database()
    assert db.name == "trustmatrix"
    yield {"db": db, "settings": settings, "storage": storage, "knowledge_dir": knowledge_dir,
           "prefix": prefix, "scan_ids": scan_ids, "source_ids": source_ids}

    db = get_database()  # the TestClient lifespan may have closed the earlier client
    assert db.name == "trustmatrix"
    for sid in scan_ids:
        scan_service.delete_scan(db, sid, storage_root=storage)
    for coll in SOURCE_COLLECTIONS + ("reports",):
        db[coll].delete_many({"scan_id": {"$in": scan_ids}})
        assert db[coll].count_documents({"scan_id": {"$in": scan_ids}}) == 0
    for source_id in source_ids:
        remove_knowledge_source(db, source_id)
        assert db["knowledge_chunks"].count_documents({"source_id": source_id}) == 0
    clear_knowledge_index_cache()
    get_settings.cache_clear()


def _seed_scan(env, *, input_type="document", extension=".pdf", file_bytes=b"%PDF-1.7 phase10 test", **status):
    db = env["db"]
    scan_id = f"{env['prefix']}-{uuid.uuid4().hex[:8]}"
    env["scan_ids"].append(scan_id)
    rel = f"uploads/{scan_id}{extension}"
    (env["storage"] / "uploads").mkdir(exist_ok=True)
    (env["storage"] / rel).write_bytes(file_bytes)
    db["scans"].insert_one(
        {
            "scan_id": scan_id, "input_type": input_type, "original_filename": f"sample{extension}",
            "status": "completed", "risk_score": None, "confidence_level": None,
            "forensics_status": status.get("forensics_status", "not_started"),
            "text_detection_status": status.get("text_detection_status", "not_started"),
            "image_forensics_status": status.get("image_forensics_status", "not_started"),
            "created_at": T0, "updated_at": T0,
        }
    )
    db["scan_files"].insert_one(
        {"file_id": uuid.uuid4().hex, "scan_id": scan_id, "extension": extension,
         "relative_storage_path": rel, "sha256": hashlib.sha256(file_bytes).hexdigest(),
         "size_bytes": len(file_bytes), "created_at": T0}
    )
    return scan_id, hashlib.sha256(file_bytes).hexdigest()


def _doc_evidence(scan_id, run_id, category, severity, title, observed, page=None, minute=0):
    return {
        "evidence_id": str(uuid.uuid4()), "scan_id": scan_id, "run_id": run_id, "category": category,
        "severity": severity, "title": title, "description": f"{title} description.",
        "observed_value": observed, "expected_context": "Expected context.", "page_number": page,
        "location": None, "content_location": None, "reasoning": f"Reasoning for {title}.",
        "limitations": "May have benign causes.", "created_at": T0 + timedelta(minutes=minute),
    }


def _seed_document_run(env, scan_id, sha, evidence, *, minute=10, score=42):
    run_id = str(uuid.uuid4())
    for ev in evidence:
        ev["run_id"] = run_id
    if evidence:
        env["db"]["evidence"].insert_many(copy.deepcopy(evidence))
    env["db"]["detection_results"].insert_one(
        {"run_id": run_id, "scan_id": scan_id, "module": "document_forensics", "file_sha256": sha,
         "original_file_unchanged": True, "document_type": "pdf", "forensics_status": "completed",
         "overall_interpretation": "Some technical anomalies detected.", "anomaly_score": score,
         "anomaly_score_label": "Rule-based anomaly score — not a probability of fraud.",
         "reliability_notice": "Phase 6 reliability notice.", "evidence_count": len(evidence),
         "completed_at": T0 + timedelta(minutes=minute), "created_at": T0 + timedelta(minutes=minute)}
    )
    env["db"]["scans"].update_one({"scan_id": scan_id}, {"$set": {"forensics_status": "completed"}})
    return run_id


def _segment(seg_id, seg_type, index, text, flagged):
    return {"segment_id": seg_id, "segment_type": seg_type, "index": index, "original_text": text,
            "word_count": len(text.split()), "sufficient_text": True, "raw_model_score": 0.9 if flagged else -0.4,
            "classification": "AI-like writing patterns" if flagged else "Human-like writing patterns",
            "potentially_ai_like": flagged, "explanation": "Segment explanation.", "limitations": "Segment limits."}


def _seed_text_run(env, scan_id, *, segments, indicators=(), source="native_pdf_text", pages=(1,),
                   classification="Mixed writing patterns", model_score=0.3, minute=20, explanations=()):
    run_id = str(uuid.uuid4())
    ev = [
        {"evidence_id": str(uuid.uuid4()), "scan_id": scan_id, "run_id": run_id, "detection_run_id": run_id,
         "module": "ai_text_detection", "category": "ai_text_detection", "severity": sev, "title": title,
         "description": "Explanation.", "observed_value": "value", "expected_context": "context",
         "reasoning": "Explanation.", "limitations": "Limitation.", "created_at": T0 + timedelta(minutes=minute)}
        for title, sev in explanations
    ]
    if ev:
        env["db"]["evidence"].insert_many(ev)
    env["db"]["detection_results"].insert_one(
        {"detection_run_id": run_id, "run_id": run_id, "scan_id": scan_id, "module": "ai_text_detection",
         "detection_status": "completed", "text_source": source, "selected_ocr_pages": list(pages),
         "source_sha256": "a" * 64, "language": "english", "overall_classification": classification,
         "raw_model_score": model_score, "calibrated_probability": 0.6 if model_score is not None else None,
         "confidence_band": "Low", "confidence_note": "Note.", "evaluation_status": "evaluated",
         "rule_based_indicators": list(indicators), "segment_results": segments,
         "limitations": ["Text-only analysis cannot determine authorship."], "evidence_count": len(ev),
         "created_at": T0 + timedelta(minutes=minute)}
    )
    env["db"]["scans"].update_one({"scan_id": scan_id}, {"$set": {"text_detection_status": "completed"}})
    return run_id


def _image_evidence(scan_id, category, severity, region, title=None):
    return {
        "evidence_id": str(uuid.uuid4()), "scan_id": scan_id, "run_id": None, "module": "image_forensics",
        "category": category, "severity": severity, "title": title or f"{category} indicator",
        "description": "Image description.", "observed_value": "value", "expected_context": "context",
        "region": region, "content_location": "Localized block", "reasoning": "Image reasoning.",
        "limitations": "Image limitation.", "created_at": T0 + timedelta(minutes=30),
    }


def _seed_image_run(env, scan_id, sha, evidence):
    run_id = str(uuid.uuid4())
    for position, ev in enumerate(evidence):
        ev["run_id"] = run_id
        ev["created_at"] = T0 + timedelta(minutes=30, seconds=position)
    if evidence:
        env["db"]["evidence"].insert_many(copy.deepcopy(evidence))
    env["db"]["detection_results"].insert_one(
        {"run_id": run_id, "scan_id": scan_id, "module": "image_forensics", "file_sha256": sha,
         "original_file_unchanged": True, "image_forensics_status": "completed",
         "overall_interpretation": "Multiple suspicious technical indicators detected.", "anomaly_score": 55,
         "anomaly_score_label": "Technical anomaly index — not a probability of manipulation.",
         "category_counts": {"ela": 1, "noise_residual": 1}, "reliability_notice": "Phase 8 notice.",
         "evidence_count": len(evidence), "completed_at": T0 + timedelta(minutes=30),
         "created_at": T0 + timedelta(minutes=30)}
    )
    env["db"]["scans"].update_one({"scan_id": scan_id}, {"$set": {"image_forensics_status": "completed"}})
    return run_id


def _snapshot(db, scan_id):
    return {c: sorted((str(d) for d in db[c].find({"scan_id": scan_id}, {"_id": False})), key=str)
            for c in SOURCE_COLLECTIONS}


def _rich_document_scan(env):
    """Document scan whose findings satisfy every document/text correlation rule."""
    scan_id, sha = _seed_scan(env)
    evidence = [
        _doc_evidence(scan_id, None, "font", "medium", "Unexpected font-family change within a single text line",
                      f"Families=['Helvetica', 'Times'] | Line='{FLAGGED_SENTENCE[:60]}'", page=1, minute=1),
        _doc_evidence(scan_id, None, "layout", "low", "Duplicate overlapping text spans at identical coordinates",
                      f"Duplicated text='{DUP_TEXT}'", page=1, minute=2),
        _doc_evidence(scan_id, None, "ocr_comparison", "medium", "Discrepancy between native PDF text layer and OCR text on page",
                      "similarity=71.0% | missing_in_ocr=['x'] | additional_in_ocr=[]", page=1, minute=3),
        _doc_evidence(scan_id, None, "hidden_content", "medium", "Hidden invisible-mode text detected on native digital page",
                      f"Invisible spans=1 | Sample='{HIDDEN_TEXT}'", page=2, minute=4),
        _doc_evidence(scan_id, None, "metadata", "info", "Sparse or stripped PDF Document Info metadata",
                      "Missing fields: Author", minute=5),
    ]
    doc_run = _seed_document_run(env, scan_id, sha, evidence)
    segments = [
        _segment("p1", "paragraph", 1, f"{FLAGGED_SENTENCE} {DUP_TEXT}. {DUP_TEXT}.", True),
        _segment("p1_s1", "sentence", 1, FLAGGED_SENTENCE, True),
        _segment("p2", "paragraph", 2, f"Appendix note: {HIDDEN_TEXT} applies to page two only.", False),
    ]
    indicators = [{"indicator_id": "elevated_phrase_repetition", "label": "Repeated multi-word phrase patterns",
                   "direction": "ai_like_indicator", "measured_value": "Duplicate trigrams = 9.0%", "note": "Note."}]
    text_run = _seed_text_run(env, scan_id, segments=segments, indicators=indicators,
                              explanations=[("Phrase & n-gram repetition", "medium")])
    return scan_id, sha, doc_run, text_run, evidence


def _by_rule(report):
    out: dict[str, list] = {}
    for c in report["correlations"]:
        out.setdefault(c["rule_id"], []).append(c)
    return out


# ---------------------------------------------------------------- tests


def test_1_document_normalization_preserves_provenance(intel_env):
    scan_id, _sha, doc_run, _text_run, evidence = _rich_document_scan(intel_env)
    db = intel_env["db"]
    scan = db["scans"].find_one({"scan_id": scan_id})
    file_doc = db["scan_files"].find_one({"scan_id": scan_id})
    state = collect_module_state(db, scan, file_doc, "document_forensics")
    assert state["status"] == "completed" and state["run_id"] == doc_run
    findings = normalize_module_findings(state)
    assert [f["finding_id"] for f in findings] == [f"DOC-{i:03d}" for i in range(1, 6)]
    original = {e["title"]: e for e in evidence}
    for f in findings:
        src = original[f["title"]]
        assert f["evidence_id"] == src["evidence_id"]
        assert f["source_run_id"] == doc_run
        assert f["severity"] == src["severity"], "severity must be copied unchanged"
        assert f["analysis_type"] == src["category"]
        assert f["location"]["page_number"] == src["page_number"]
        assert f["statement_type"] == "direct_observation"
        assert f["interpretation"] == src["reasoning"] and f["limitations"] == src["limitations"]
        assert f["module"] == "document_forensics" and f["severity_basis"]


def test_2_text_and_image_normalization(intel_env):
    scan_id, _sha, _doc_run, text_run, _ev = _rich_document_scan(intel_env)
    db = intel_env["db"]
    scan = db["scans"].find_one({"scan_id": scan_id})
    text_state = collect_module_state(db, scan, db["scan_files"].find_one({"scan_id": scan_id}), "ai_text_detection")
    txt = normalize_module_findings(text_state)
    types = [f["analysis_type"] for f in txt]
    assert types[0] == "document_classification" and txt[0]["statement_type"] == "model_output"
    assert txt[0]["severity"] == "low"  # Mixed writing patterns -> low (display rule, classification unchanged)
    assert "rule_indicator" in types and "explanation" in types
    segs = [f for f in txt if f["analysis_type"] == "segment_classification"]
    assert {f["location"]["segment_id"] for f in segs} == {"p1", "p1_s1"}, "only flagged segments become findings"
    assert all(f["source_run_id"] == text_run for f in txt)
    assert any(f["evidence_id"] for f in txt if f["analysis_type"] == "explanation")

    img_scan, img_sha = _seed_scan(intel_env, input_type="image", extension=".jpg", file_bytes=b"\xff\xd8 jpeg")
    region = {"x0": 10.0, "y0": 10.0, "x1": 60.0, "y1": 60.0, "nx0": 0.1, "ny0": 0.1, "nx1": 0.6, "ny1": 0.6}
    img_run = _seed_image_run(intel_env, img_scan, img_sha, [_image_evidence(img_scan, "ela", "high", region)])
    img_state = collect_module_state(db, db["scans"].find_one({"scan_id": img_scan}),
                                     db["scan_files"].find_one({"scan_id": img_scan}), "image_forensics")
    img = normalize_module_findings(img_state)
    assert len(img) == 1 and img[0]["finding_id"] == "IMG-001"
    assert img[0]["location"]["region"] == region and img[0]["source_run_id"] == img_run
    assert img[0]["severity"] == "high" and img[0]["statement_type"] == "direct_observation"
    # Document forensics is not applicable to an image scan
    doc_state = collect_module_state(db, db["scans"].find_one({"scan_id": img_scan}),
                                     db["scan_files"].find_one({"scan_id": img_scan}), "document_forensics")
    assert doc_state["status"] == "not_applicable" and not doc_state["applicable"]


def test_3_missing_pending_failed_and_no_results(intel_env, client):
    env = intel_env
    # No completed module at all -> refuse (409) rather than produce an empty report
    empty_scan, _ = _seed_scan(env)
    with pytest.raises(NoAnalysisResultsError):
        build_intelligence_report(env["db"], empty_scan, settings=env["settings"], storage_root=env["storage"])
    resp = client.post(f"/api/v1/scans/{empty_scan}/intelligence-report")
    assert resp.status_code == 409
    latest = client.get(f"/api/v1/scans/{empty_scan}/intelligence-report").json()
    assert latest["report"] is None and latest["readiness"]["can_generate"] is False
    assert latest["readiness"]["overall_status"] == "not_analyzed"
    assert env["db"]["reports"].count_documents({"scan_id": empty_scan}) == 0

    # Document forensics pending (no run); text detection failed but has an earlier completed run
    scan_id, _sha = _seed_scan(env, forensics_status="processing")
    text_run = _seed_text_run(env, scan_id, segments=[], classification="Model unavailable", model_score=None)
    env["db"]["scans"].update_one({"scan_id": scan_id}, {"$set": {"text_detection_status": "failed",
                                                                   "text_detection_error": "secret internal detail"}})
    report = build_intelligence_report(env["db"], scan_id, settings=env["settings"], storage_root=env["storage"])
    mods = {m["module"]: m for m in report["module_summaries"]}
    assert mods["document_forensics"]["status"] == "pending" and mods["document_forensics"]["run_id"] is None
    assert mods["ai_text_detection"]["status"] == "failed" and mods["ai_text_detection"]["run_id"] == text_run
    assert "most recent completed run" in mods["ai_text_detection"]["note"]
    assert mods["image_forensics"]["status"] == "not_applicable"
    assert report["overall_status"] == "partial"
    assert report["findings"]["document_forensics"] == []
    assert "secret internal detail" not in str(report), "raw module error text must not be copied"
    assert any("Document Forensics" in q["question"] for q in report["unresolved_questions"])
    assert any("No evaluated model score" in q["question"] for q in report["unresolved_questions"])
    # Text-only classification without a model score is a rule-based statement, not a model output
    assert report["findings"]["text_detection"][0]["statement_type"] == "rule_based_interpretation"
    IntelligenceReport.model_validate(report)


def test_4_cross_module_correlations_with_explanations(intel_env):
    env = intel_env
    scan_id, _sha, doc_run, text_run, _ev = _rich_document_scan(env)
    report = build_intelligence_report(env["db"], scan_id, settings=env["settings"], storage_root=env["storage"])
    rules = _by_rule(report)
    assert set(rules) == {"DOC_TEXT_SPAN_OVERLAP", "DOC_DUPLICATE_SPANS_TEXT_REPETITION",
                          "DOC_OCR_DISCREPANCY_TEXT_INPUT", "DOC_HIDDEN_TEXT_IN_ANALYZED_TEXT",
                          "DOC_SAME_PAGE_CLUSTER"}
    cluster = rules["DOC_SAME_PAGE_CLUSTER"][0]
    assert cluster["scope"] == "intra_module" and cluster["location"]["page_number"] == 1
    assert len(cluster["linked_finding_ids"]) == 3  # font, layout, ocr_comparison on page 1
    # The hidden-text finding quotes text from an UNflagged segment -> recorded as insufficient, not linked
    assert any(i["finding_ids"] == ["DOC-004"] and i["rule_id"] == "DOC_TEXT_SPAN_OVERLAP"
               for i in report["insufficient_evidence"])
    span = rules["DOC_TEXT_SPAN_OVERLAP"][0]
    assert span["linked_finding_ids"][0] == "DOC-001" and span["link_strength"] == "strong"
    assert span["location"]["segment_id"] == "p1_s1", "most specific (sentence) segment is preferred"
    assert span["scope"] == "cross_module" and span["modules"] == ["ai_text_detection", "document_forensics"]
    assert set(span["source_run_ids"]) == {doc_run, text_run}
    dup = rules["DOC_DUPLICATE_SPANS_TEXT_REPETITION"][0]
    assert dup["link_strength"] == "strong" and "2 times" in dup["why_linked"]
    assert dup["severity"] == "low", "correlation severity is the lowest linked severity"
    assert rules["DOC_OCR_DISCREPANCY_TEXT_INPUT"][0]["location"]["page_number"] == 1
    assert rules["DOC_HIDDEN_TEXT_IN_ANALYZED_TEXT"][0]["link_strength"] == "strong"
    finding_ids = {f["finding_id"] for fs in report["findings"].values() for f in fs}
    for c in report["correlations"]:
        assert c["why_linked"] and c["supporting_evidence"] and c["what_cannot_be_concluded"]
        assert c["statement_type"] == "correlated_evidence"
        assert set(c["linked_finding_ids"]) <= finding_ids, "correlations reference only real findings"
        assert c["severity_basis"].startswith("Lowest severity")
    assert report["correlation_rules_version"] == CORRELATION_RULES_VERSION
    evaluated = {e["rule_id"]: e["outcome"] for e in report["rule_evaluations"]}
    assert set(evaluated) == set(RULES)
    assert evaluated["IMAGE_TEXT_SAME_FILE"] == "not_applicable"
    # The executive summary never contains a combined probability or a fraud verdict
    summary = " ".join([report["executive_summary"]["headline"]]
                       + [st["text"] for st in report["executive_summary"]["statements"]]).lower()
    assert "probability" in report["executive_summary"]["notice"].lower()
    for forbidden in ("is fraudulent", "is forged", "fraud probability:", "ai-generated document"):
        assert forbidden not in summary
    for item in report["alternative_explanations"]:
        assert item["explanation"] and item["applies_to"]


def test_5_insufficient_evidence_never_invents_correlations(intel_env):
    env = intel_env
    scan_id, sha = _seed_scan(env)
    _seed_document_run(env, scan_id, sha, [
        _doc_evidence(scan_id, None, "font", "medium", "Minority outlier font family in body region",
                      "Font='Times New Roman Bold' (11 pt) | Text='Completely different words here'", page=1),
        _doc_evidence(scan_id, None, "font", "low", "Unusual DOCX character spacing", "Token='ab' | Width=3 pt", page=1),
        _doc_evidence(scan_id, None, "layout", "medium", "Duplicate overlapping text spans at identical coordinates",
                      f"Duplicated text='{DUP_TEXT}'", page=3),
    ])
    _seed_text_run(env, scan_id, source="ocr_results", pages=(1,),
                   segments=[_segment("p1", "paragraph", 1, f"Times New Roman Bold is a font. {FLAGGED_SENTENCE}", True)],
                   indicators=[{"indicator_id": "elevated_phrase_repetition", "label": "Repeated", "direction": "ai_like_indicator",
                                "measured_value": "x", "note": "n"}])
    report = build_intelligence_report(env["db"], scan_id, settings=env["settings"], storage_root=env["storage"])
    assert report["correlations"] == [], "no correlation without a concrete link condition"
    reasons = {i["rule_id"]: i["reason"] for i in report["insufficient_evidence"]}
    assert "DOC_TEXT_SPAN_OVERLAP" in reasons and "DOC_DUPLICATE_SPANS_TEXT_REPETITION" in reasons
    assert "ocr_results" in reasons["DOC_DUPLICATE_SPANS_TEXT_REPETITION"]
    # Font names, short tokens and placeholders are never treated as quoted text
    assert extract_quoted_snippets("Font='Times New Roman Bold' (11 pt) | Text='Completely different words here'") == [
        "Completely different words here"]
    assert extract_quoted_snippets("Token='ab' | Width=3 pt") == []
    assert extract_quoted_snippets("Invisible spans=2 | Sample='3 Tr stream operator'") == []
    # Pure function: correlation of empty inputs is empty
    empty = correlate_findings({}, text_run=None)
    assert empty["correlations"] == [] and all(e["outcome"] == "not_applicable" for e in empty["rule_evaluations"])


def test_6_image_region_and_same_file_correlations(intel_env):
    env = intel_env
    scan_id, sha = _seed_scan(env, input_type="image", extension=".jpg", file_bytes=b"\xff\xd8 image bytes")
    a = {"x0": 10.0, "y0": 10.0, "x1": 60.0, "y1": 60.0}
    b = {"x0": 40.0, "y0": 40.0, "x1": 90.0, "y1": 90.0}
    far = {"x0": 200.0, "y0": 200.0, "x1": 220.0, "y1": 220.0}
    _seed_image_run(env, scan_id, sha, [
        _image_evidence(scan_id, "ela", "high", a), _image_evidence(scan_id, "noise_residual", "medium", b),
        _image_evidence(scan_id, "copy_move", "low", far), _image_evidence(scan_id, "metadata", "low", None),
    ])
    _seed_text_run(env, scan_id, source="ocr_results", segments=[_segment("p1", "paragraph", 1, FLAGGED_SENTENCE, True)])
    report = build_intelligence_report(env["db"], scan_id, settings=env["settings"], storage_root=env["storage"])
    rules = _by_rule(report)
    region = rules["IMAGE_MULTI_METHOD_REGION"]
    assert len(region) == 1 and region[0]["link_strength"] == "strong"
    assert region[0]["linked_finding_ids"] == ["IMG-001", "IMG-002"] and region[0]["severity"] == "medium"
    same_file = rules["IMAGE_TEXT_SAME_FILE"][0]
    assert same_file["link_strength"] == "weak" and "cannot be determined" in same_file["what_cannot_be_concluded"]
    assert report["integrity"]["status"] == "verified"
    assert any("different file types" in limitation["text"] for limitation in report["limitations"])


def test_7_knowledge_citations_provenance_and_empty_corpus(intel_env, monkeypatch):
    env = intel_env
    scan_id, *_ = _rich_document_scan(env)
    # Empty corpus: report still generated with an explicit empty state and no fabricated citations
    with monkeypatch.context() as m:
        m.setattr(report_builder, "_knowledge_signature", lambda db: [])
        report = build_intelligence_report(env["db"], scan_id, settings=env["settings"], storage_root=env["storage"])
    assert report["knowledge"]["status"] == "empty_corpus" and report["knowledge"]["references"] == []
    assert "empty" in report["knowledge"]["message"]
    assert "Knowledge Base is empty" in str(report["executive_summary"])

    # Retrieval failure: knowledge marked unavailable, report still produced
    def boom(*a, **k):
        raise RuntimeError("index exploded at /secret/path")

    with monkeypatch.context() as m:
        m.setattr(report_builder, "build_knowledge_context", boom)
        m.setattr(report_builder, "_knowledge_signature", lambda db: [["x", "y"]])
        failed = build_intelligence_report(env["db"], scan_id, settings=env["settings"], storage_root=env["storage"])
    assert failed["knowledge"]["status"] == "unavailable" and "/secret/path" not in str(failed["knowledge"])

    # Real Phase 9 ingestion of a trusted reference -> K-citations with exact provenance
    rel = f"{env['prefix']}/font-guide.md"
    target = env["knowledge_dir"] / rel
    target.parent.mkdir(parents=True)
    target.write_text(
        "---\ntitle: Document Font Forensics Guide\n---\n# Fonts\n## Mixed typeface\n"
        "A font inconsistency such as a mixed typeface inside one line can result from copy and paste.\n"
        "## Hidden text\nAn invisible text layer is common in scanned PDF files.\n",
        encoding="utf-8",
    )
    env["source_ids"].append(compute_knowledge_source_id(rel))
    ingest_knowledge_source(env["db"], rel, settings=env["settings"], source_dir=env["knowledge_dir"])
    clear_knowledge_index_cache()
    report = build_intelligence_report(env["db"], scan_id, settings=env["settings"], storage_root=env["storage"])
    kb = report["knowledge"]
    assert kb["status"] == "available" and kb["statement_type"] == "external_context"
    ours = [r for r in kb["references"] if r["source_id"] == compute_knowledge_source_id(rel)]
    assert ours, "the ingested reference must be retrieved for document findings"
    ids = [r["citation_id"] for r in kb["references"]]
    assert ids == [f"K{i}" for i in range(1, len(ids) + 1)], "global K1..Kn numbering"
    source_doc = env["db"]["knowledge_sources"].find_one({"source_id": ours[0]["source_id"]})
    for ref in ours:
        chunk = env["db"]["knowledge_chunks"].find_one({"chunk_id": ref["chunk_id"]})
        assert chunk is not None and ref["content"] == chunk["content"], "excerpt is verbatim"
        assert ref["source_title"] == "Document Font Forensics Guide" and "document_forensics" in ref["retrieved_for"]
    citation = next(c for c in kb["citations"] if c["source_id"] == ours[0]["source_id"])
    assert citation["sha256"] == source_doc["sha256"] and set(r["citation_id"] for r in ours) <= set(citation["citation_ids"])
    # External references are kept apart from observed evidence
    all_findings = str(report["findings"]) + str(report["correlations"])
    assert ours[0]["chunk_id"] not in all_findings and "relative_path" not in str(kb)


def test_8_persistence_reuse_history_and_preservation(intel_env, client):
    env = intel_env
    scan_id, *_ = _rich_document_scan(env)
    first = client.post(f"/api/v1/scans/{scan_id}/intelligence-report")
    assert first.status_code == 200, first.text
    r1 = first.json()
    assert r1["reused_existing"] is False and r1["overall_status"] == "complete"
    again = client.post(f"/api/v1/scans/{scan_id}/intelligence-report").json()
    assert again["reused_existing"] is True and again["report_id"] == r1["report_id"]
    assert env["db"]["reports"].count_documents({"scan_id": scan_id}) == 1, "identical inputs are not duplicated"

    stored_first = env["db"]["reports"].find_one({"report_id": r1["report_id"]}, {"_id": False})
    # A new text detection run changes the inputs -> a new report; the old one is preserved unchanged
    new_text = _seed_text_run(env, scan_id, segments=[], classification="Human-like writing patterns", minute=40)
    r2 = client.post(f"/api/v1/scans/{scan_id}/intelligence-report").json()
    assert r2["report_id"] != r1["report_id"] and r2["source_runs"]["ai_text_detection"] == new_text
    assert env["db"]["reports"].find_one({"report_id": r1["report_id"]}, {"_id": False}) == stored_first

    history = client.get(f"/api/v1/scans/{scan_id}/intelligence-reports").json()["reports"]
    assert [h["report_id"] for h in history] == [r2["report_id"], r1["report_id"]]
    assert history[1]["correlation_count"] == len(r1["correlations"])
    old = client.get(f"/api/v1/scans/{scan_id}/intelligence-reports/{r1['report_id']}").json()
    assert old["report_id"] == r1["report_id"] and old["correlations"] == r1["correlations"]
    latest = client.get(f"/api/v1/scans/{scan_id}/intelligence-report").json()
    assert latest["report"]["report_id"] == r2["report_id"] and len(latest["history"]) == 2
    assert latest["readiness"]["can_generate"] is True

    indexes = env["db"]["reports"].index_information()
    assert indexes["idx_reports_scan_fingerprint_unique"]["unique"] is True
    assert indexes["idx_reports_report_id_unique"]["unique"] is True

    # Deleting the scan removes its reports too (no orphaned report text)
    assert scan_service.delete_scan(env["db"], scan_id, storage_root=env["storage"])
    assert env["db"]["reports"].count_documents({"scan_id": scan_id}) == 0


def test_9_failure_recovery_leaves_no_partial_report(intel_env, client, monkeypatch, caplog):
    env = intel_env
    scan_id, *_ = _rich_document_scan(env)
    before = _snapshot(env["db"], scan_id)
    real_insert, real_delete = Collection.insert_one, Collection.delete_one
    deleted: list[str] = []

    def failing_insert(self, document, *args, **kwargs):
        if self.name == "reports":
            real_insert(self, document, *args, **kwargs)  # simulate a write whose acknowledgement is lost
            raise PyMongoError("connection reset mongodb+srv://user:pw@cluster.example/")
        return real_insert(self, document, *args, **kwargs)

    def tracking_delete(self, flt, *args, **kwargs):
        if self.name == "reports":
            deleted.append(flt.get("report_id"))
        return real_delete(self, flt, *args, **kwargs)

    monkeypatch.setattr(Collection, "insert_one", failing_insert)
    monkeypatch.setattr(Collection, "delete_one", tracking_delete)
    caplog.set_level(logging.INFO)
    resp = client.post(f"/api/v1/scans/{scan_id}/intelligence-report")
    assert resp.status_code == 500
    assert resp.json()["detail"] == "The intelligence report could not be stored. Please retry."
    assert deleted, "the possibly-written report is cleaned up"
    assert env["db"]["reports"].count_documents({"scan_id": scan_id}) == 0
    assert "mongodb" not in caplog.text and "pw@" not in caplog.text and "Traceback" not in caplog.text
    monkeypatch.setattr(Collection, "insert_one", real_insert)
    monkeypatch.setattr(Collection, "delete_one", real_delete)

    # Schema validation failure -> nothing stored
    real_build = intelligence_service.build_intelligence_report

    def broken_build(*a, **k):
        report = real_build(*a, **k)
        report["executive_summary"] = None
        return report

    monkeypatch.setattr(intelligence_service, "build_intelligence_report", broken_build)
    with pytest.raises(IntelligenceReportError):
        generate_intelligence_report(env["db"], scan_id, settings=env["settings"], storage_root=env["storage"])
    assert env["db"]["reports"].count_documents({"scan_id": scan_id}) == 0
    assert _snapshot(env["db"], scan_id) == before, "source analysis records untouched by failures"


def test_10_source_results_and_original_file_never_modified(intel_env, client):
    env = intel_env
    scan_id, sha, *_ = _rich_document_scan(env)
    db = env["db"]
    before = _snapshot(db, scan_id)
    file_path = env["storage"] / db["scan_files"].find_one({"scan_id": scan_id})["relative_storage_path"]
    bytes_before = file_path.read_bytes()
    resp = client.post(f"/api/v1/scans/{scan_id}/intelligence-report")
    assert resp.status_code == 200
    report = resp.json()
    assert _snapshot(db, scan_id) == before
    assert file_path.read_bytes() == bytes_before
    integ = report["integrity"]
    assert integ["status"] == "verified" and integ["intake_sha256"] == integ["current_sha256"] == sha
    assert integ["run_hashes"][0]["matches_intake"] is True
    mods = {m["module"]: m for m in report["module_summaries"]}
    assert mods["document_forensics"]["module_score"] == 42, "module scores are reproduced unchanged"
    assert "not a probability" in mods["document_forensics"]["module_score_label"]

    # Tampered file on disk -> integrity mismatch is reported (file is not repaired or rewritten)
    file_path.write_bytes(b"tampered")
    tampered = build_intelligence_report(db, scan_id, settings=env["settings"], storage_root=env["storage"])
    assert tampered["integrity"]["status"] == "mismatch"
    assert file_path.read_bytes() == b"tampered"


def test_11_api_validation_and_no_internal_leaks(intel_env, client):
    env = intel_env
    unknown = f"{env['prefix']}-missing"
    assert client.post(f"/api/v1/scans/{unknown}/intelligence-report").status_code == 404
    assert client.get(f"/api/v1/scans/{unknown}/intelligence-report").status_code == 404
    assert client.get(f"/api/v1/scans/{unknown}/intelligence-reports").status_code == 404
    assert client.post(f"/api/v1/scans/{'x' * 200}/intelligence-report").status_code == 400
    assert client.post("/api/v1/scans/bad%01id/intelligence-report").status_code == 400
    scan_id, *_ = _rich_document_scan(env)
    assert client.get(f"/api/v1/scans/{scan_id}/intelligence-reports/{uuid.uuid4()}").status_code == 404

    body = client.post(f"/api/v1/scans/{scan_id}/intelligence-report").text
    for leak in ("relative_storage_path", str(env["storage"]), "uploads/", "mongodb", '"_id"'):
        assert leak not in body
    IntelligenceReport.model_validate_json(body)

    health = client.get("/api/v1/intelligence/health").json()
    assert health["uses_llm"] is False and health["uses_vector_search"] is False
    assert health["computes_fraud_probability"] is False
    assert {r["rule_id"] for r in health["rules"]} == set(RULES)
    # No unauthenticated delete/update route for reports exists
    assert client.delete(f"/api/v1/scans/{scan_id}/intelligence-report").status_code == 405


def test_12_database_isolation_and_safeguards(intel_env):
    db = intel_env["db"]
    assert db.name == "trustmatrix"

    class OtherDb:
        name = "mentora"

    with pytest.raises(ValueError):
        generate_intelligence_report(OtherDb(), "x", settings=intel_env["settings"])
    with pytest.raises(ValueError):
        Settings(mongodb_db_name="mentora")
    indexes = db["reports"].index_information()
    assert {"idx_reports_scan_generated_desc", "idx_reports_scan_fingerprint_unique"} <= set(indexes)
    assert indexes["idx_reports_scan_fingerprint_unique"]["partialFilterExpression"] == {"report_type": "unified_intelligence"}
    package = Path(PROJECT_ROOT) / "backend" / "app" / "services" / "intelligence"
    for path in list(package.glob("*.py")) + [Path(intelligence_route.__file__)]:
        text = path.read_text(encoding="utf-8").lower()
        assert "mentora" not in text
        for forbidden in ("openai", "anthropic", "faiss", "pinecone", "chromadb", "sentence_transformers", "update_one", "delete_many"):
            assert forbidden not in text, f"{forbidden} found in {path.name}"


def _mixed_font_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    body = (
        "The regional office reviewed the vendor contract and confirmed that every invoice matched the "
        "approved purchase order. Payments were scheduled across three months to keep the budget balanced. "
        "Each department submitted its own report and the auditors compared the totals carefully. "
        "No missing documents were found during the review and the committee recorded its decision."
    )
    page.insert_textbox(pymupdf.Rect(60, 60, 540, 400), body, fontsize=11, fontname="helv")
    page.insert_text((60, 450), "Approved amount:", fontsize=11, fontname="helv")
    page.insert_text((160, 450), "ninety thousand taka only", fontsize=11, fontname="tiro")
    data = doc.tobytes()
    doc.close()
    return data


def test_13_end_to_end_with_real_phase6_and_phase7(intel_env, client):
    env = intel_env
    pdf = _mixed_font_pdf()
    up = client.post("/api/v1/scans/upload", files={"file": ("contract.pdf", pdf, "application/pdf")},
                     data={"source": "upload"})
    assert up.status_code == 201, up.text
    scan_id = up.json()["scan_id"]
    env["scan_ids"].append(scan_id)
    forensics = client.post(f"/api/v1/scans/{scan_id}/forensics")
    assert forensics.status_code == 200, forensics.text
    text = client.post(f"/api/v1/scans/{scan_id}/text-detection", json={"text_source": "auto"})
    assert text.status_code == 200, text.text
    before = _snapshot(env["db"], scan_id)

    resp = client.post(f"/api/v1/scans/{scan_id}/intelligence-report")
    assert resp.status_code == 200, resp.text
    report = resp.json()
    f_run, t_run = forensics.json(), text.json()
    assert report["source_runs"] == {"document_forensics": f_run["run_id"],
                                     "ai_text_detection": t_run["detection_run_id"], "image_forensics": None}
    assert report["overall_status"] == "complete"
    mods = {m["module"]: m for m in report["module_summaries"]}
    assert mods["document_forensics"]["interpretation"] == f_run["overall_interpretation"]
    assert mods["document_forensics"]["module_score"] == f_run["anomaly_score"]
    assert mods["ai_text_detection"]["interpretation"] == t_run["overall_classification"]
    assert mods["image_forensics"]["status"] == "not_applicable"
    assert len(report["findings"]["document_forensics"]) == f_run["evidence_count"]
    assert {f["evidence_id"] for f in report["findings"]["document_forensics"]} == {e["evidence_id"] for e in f_run["evidence"]}
    assert report["integrity"]["status"] == "verified"
    assert report["integrity"]["intake_sha256"] == hashlib.sha256(pdf).hexdigest()
    assert _snapshot(env["db"], scan_id) == before, "report generation is read-only for analysis results"
    # Module results are unchanged when re-fetched through their own endpoints
    assert client.get(f"/api/v1/scans/{scan_id}/forensics").json()["anomaly_score"] == f_run["anomaly_score"]
    assert client.get(f"/api/v1/scans/{scan_id}/text-detection").json()["overall_classification"] == t_run["overall_classification"]
    for section in ("executive_summary", "findings", "correlations", "knowledge", "alternative_explanations",
                    "limitations", "unresolved_questions", "timeline"):
        assert section in report
