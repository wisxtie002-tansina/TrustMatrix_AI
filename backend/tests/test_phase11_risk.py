"""Phase 11 Risk Intelligence & Decision Engine tests.

Pure scoring tests use synthetic Phase 10 report dictionaries (no database). API/persistence tests reuse
the isolated Phase 10 fixture: unique `phase10test-` scan IDs, temporary storage, guaranteed cleanup of
every record (including reports and assessments) and no access to real user data.
"""

import copy
from datetime import datetime, timezone
from pathlib import Path
import random
import uuid

from pymongo.collection import Collection
from pymongo.errors import PyMongoError
import pytest

from app.config import PROJECT_ROOT
from app.routes import risk as risk_route
from app.schemas.risk import RiskAssessment
from app.services import scan_service
from app.services.risk import (
    INSUFFICIENT,
    METHODOLOGY_VERSION,
    build_risk_assessment,
    generate_risk_assessment,
    risk_level_for,
    score_report,
)
from tests import test_phase10_intelligence as _phase10
from tests.test_phase10_intelligence import (
    _rich_document_scan,
    _seed_scan,
    _seed_text_run,
    _snapshot,
)

# Re-export the isolated Phase 10 database fixture so pytest discovers it in this module.
intel_env = _phase10.intel_env

T = datetime(2026, 2, 1, tzinfo=timezone.utc)
FORBIDDEN_CLAIMS = ("is fraudulent", "fraud detected", "is forged", "was forged", "proves", "guilty",
                    "is ai-generated", "was ai-generated", "confirmed fraud", "definitely")


@pytest.fixture(autouse=True)
def _patch_risk_settings(monkeypatch, request):
    if "intel_env" in request.fixturenames:
        env = request.getfixturevalue("intel_env")
        monkeypatch.setattr(risk_route, "get_settings", lambda: env["settings"])


# ---------------------------------------------------------------- synthetic report helpers

_counter = {"n": 0}


def _f(module, analysis_type, severity, *, title=None, statement="direct_observation", page=None, interp=None):
    _counter["n"] += 1
    prefix = {"document_forensics": "DOC", "ai_text_detection": "TXT", "image_forensics": "IMG"}[module]
    return {
        "finding_id": f"{prefix}-{_counter['n']:03d}", "module": module, "module_label": module,
        "analysis_type": analysis_type, "statement_type": statement,
        "title": title or f"{analysis_type} indicator", "description": "d", "severity": severity,
        "severity_basis": "b", "evidence_id": str(uuid.uuid4()), "reference_id": None,
        "source_run_id": f"run-{module}", "location": {"page_number": page},
        "observed_value": "v", "interpretation": interp, "limitations": "May have benign causes.", "created_at": T,
    }


def _module(module, status="completed", applicable=True, statement="rule_based_interpretation", interp="x"):
    return {"module": module, "label": module, "applicable": applicable, "status": status,
            "run_id": f"run-{module}" if status == "completed" else None,
            "interpretation": interp, "interpretation_statement_type": statement}


def _report(doc=(), txt=(), img=(), *, correlations=(), modules=None, integrity="verified", run_unchanged=True):
    if modules is None:
        modules = [_module("document_forensics"), _module("ai_text_detection", statement="model_output"),
                   _module("image_forensics", status="not_applicable", applicable=False)]
    return {
        "report_id": str(uuid.uuid4()), "scan_id": "phase11-synthetic", "generated_at": T,
        "source_runs": {"document_forensics": "run-document_forensics", "ai_text_detection": "run-ai_text_detection",
                        "image_forensics": None},
        "module_summaries": modules,
        "integrity": {"status": integrity, "run_hashes": [
            {"module": "document_forensics", "original_file_unchanged_during_run": run_unchanged}]},
        "findings": {"document_forensics": list(doc), "text_detection": list(txt), "image_forensics": list(img)},
        "correlations": list(correlations), "knowledge": {"status": "available"},
    }


IMAGE_MODULES = [_module("document_forensics", status="not_applicable", applicable=False),
                 _module("ai_text_detection", statement="model_output"), _module("image_forensics")]


def _corr(cid, ids, relation="co_located_text", strength="strong", rule="DOC_TEXT_SPAN_OVERLAP"):
    return {"correlation_id": cid, "rule_id": rule, "rule_name": rule, "relation_type": relation,
            "link_strength": strength, "linked_finding_ids": ids, "why_linked": "w"}


def _stable(assessment):
    out = copy.deepcopy(assessment)
    for key in ("assessment_id", "report_id", "generated_at"):
        out.pop(key, None)
    return out


# ---------------------------------------------------------------- pure scoring tests


def test_1_scoring_is_deterministic_and_order_independent():
    doc = [_f("document_forensics", "font", "medium", page=1), _f("document_forensics", "layout", "high", page=1),
           _f("document_forensics", "metadata", "low")]
    txt = [_f("ai_text_detection", "segment_classification", "medium", statement="model_output")]
    report = _report(doc, txt, correlations=[_corr("C1", [doc[0]["finding_id"], txt[0]["finding_id"]])])
    a = build_risk_assessment(report, generated_at=T)
    b = build_risk_assessment(copy.deepcopy(report), generated_at=T)
    assert _stable(a) == _stable(b)
    shuffled = copy.deepcopy(report)
    random.Random(7).shuffle(shuffled["findings"]["document_forensics"])
    assert score_report(shuffled)["risk_score"] == a["risk_score"]
    assert a["methodology_version"] == METHODOLOGY_VERSION
    assert "not a probability" in a["score_label"].lower()
    RiskAssessment.model_validate(a)


def test_2_classification_boundaries_and_gates():
    expected = {0: "Low", 24: "Low", 25: "Moderate", 49: "Moderate", 50: "High", 74: "High", 75: "Critical", 100: "Critical"}
    for score, level in expected.items():
        assert risk_level_for(score) == level

    # Critical: high-severity direct evidence corroborated by an independent high-reliability method
    img = [_f("image_forensics", c, "high") for c in ("ela", "noise_residual", "copy_move")]
    crit = score_report(_report(img=img, modules=IMAGE_MODULES, correlations=[
        _corr("C1", [img[0]["finding_id"], img[1]["finding_id"]], relation="overlapping_region", rule="IMAGE_MULTI_METHOD_REGION")]))
    assert crit["risk_level"] == "Critical" and crit["risk_score"] >= 75 and not crit["breakdown"]["gates_applied"]

    # Same evidence without corroboration -> Critical gate caps at 74
    doc = [_f("document_forensics", c, "high", page=1) for c in ("font", "layout", "hidden_content")]
    txt = [_f("ai_text_detection", "segment_classification", "medium", statement="model_output")]
    capped = score_report(_report(doc, txt))
    assert capped["risk_score"] == 74 and capped["risk_level"] == "High"
    assert capped["breakdown"]["gates_applied"][0]["gate"] == "critical_requires_corroborated_high_evidence"

    # Lots of medium but low-reliability heuristic evidence can never exceed Moderate (High gate -> 49)
    weak_doc = [_f("document_forensics", c, "medium", statement="rule_based_interpretation")
                for c in ("font", "layout", "metadata", "revision", "signature", "hidden_content", "ocr_comparison")]
    weak = score_report(_report(weak_doc))
    assert weak["breakdown"]["bounded_total"] == 63
    assert weak["breakdown"]["gates_applied"][0]["gate"] == "high_requires_reliable_medium_evidence"
    assert weak["risk_score"] == 49 and weak["risk_level"] == "Moderate"

    # Score is always bounded 0..100
    many = [_f("image_forensics", c, "high") for c in ("ela", "noise_residual", "copy_move", "resampling", "metadata")]
    big = score_report(_report(img=many, modules=IMAGE_MODULES, correlations=[
        _corr(f"C{i}", [many[i]["finding_id"], many[i + 1]["finding_id"]], relation="overlapping_region",
              rule="IMAGE_MULTI_METHOD_REGION") for i in range(4)]))
    assert big["breakdown"]["raw_total"] > 100 and big["risk_score"] == 100


def test_3_evidence_reliability_rules():
    doc = [_f("document_forensics", "font", "medium")]
    model = [_f("ai_text_detection", "document_classification", "medium", statement="model_output")]
    rule = [_f("ai_text_detection", "rule_indicator", "low", statement="rule_based_interpretation",
               interp="Direction: ai_like_indicator")]
    fams = {f["family_id"]: f for f in score_report(_report(doc, model + rule))["families"]}
    assert fams["document_forensics:font"]["reliability"] == "high"
    assert fams["document_forensics:font"]["evidence_kind"] == "direct_technical"
    assert fams["ai_text_detection:writing_style"]["reliability"] == "moderate"  # strongest group: model output
    assert fams["ai_text_detection:writing_style"]["evidence_kind"] == "derived_indicator"

    # Integrity mismatch downgrades direct technical evidence
    mism = {f["family_id"]: f for f in score_report(_report(doc, integrity="mismatch"))["families"]}
    assert mism["document_forensics:font"]["reliability"] == "moderate"
    assert "integrity" in mism["document_forensics:font"]["groups"][0]["reliability_basis"].lower()
    # Run-level "file changed during run" also downgrades
    changed = {f["family_id"]: f for f in score_report(_report(doc, run_unchanged=False))["families"]}
    assert changed["document_forensics:font"]["reliability"] == "moderate"

    # An input-quality correlation (Phase 10 input_dependency) downgrades the text family
    qual = score_report(_report(doc, model, correlations=[_corr("C1", [doc[0]["finding_id"], model[0]["finding_id"]],
                                                                 relation="input_dependency", strength="moderate",
                                                                 rule="DOC_OCR_DISCREPANCY_TEXT_INPUT")]))
    text = next(f for f in qual["families"] if f["family_id"] == "ai_text_detection:writing_style")
    assert text["reliability"] == "low" and qual["conflicts"][0]["kind"] == "input_quality"
    assert qual["corroboration"] == [], "input dependencies qualify evidence; they never corroborate it"


def test_4_duplicate_evidence_is_not_double_counted():
    one = score_report(_report([_f("document_forensics", "font", "medium", title="Mixed fonts in line", page=1)]))
    copies = [_f("document_forensics", "font", "medium", title="Mixed fonts in line", page=p) for p in range(1, 21)]
    many = score_report(_report(copies))
    assert many["breakdown"]["family_points"] == one["breakdown"]["family_points"] == 18.0
    fam = many["families"][0]
    assert fam["groups"][0]["occurrence_count"] == 20 and fam["duplicate_copies"] == 19
    assert len(fam["groups"][0]["pages"]) == 20

    # Different indicators in one family get only diminishing credit, capped at 1.5x the strongest
    varied = [_f("document_forensics", "font", "medium", title=f"Font issue {i}") for i in range(10)]
    fam_points = score_report(_report(varied))["families"][0]["points"]
    assert fam_points == 27.0  # 18 + 0.25*162 = 58.5 -> capped at 1.5 * 18

    # All Phase 7 outputs derive from one text: one family, strongest group only
    txt = [_f("ai_text_detection", t, "medium", statement="model_output", title=f"t{i}")
           for i, t in enumerate(["document_classification", "segment_classification", "explanation", "segment_classification"])]
    style = score_report(_report([], txt))["families"]
    assert len(style) == 1 and style[0]["points"] == pytest.approx(18 * 0.75)


def test_5_corroboration_counted_once_per_family_pair_and_conflicts():
    doc = [_f("document_forensics", "font", "medium", page=1), _f("document_forensics", "layout", "medium", page=1)]
    txt = [_f("ai_text_detection", "segment_classification", "medium", statement="model_output", title=f"s{i}") for i in range(3)]
    corr = [_corr(f"C{i}", [doc[0]["finding_id"], txt[i % 3]["finding_id"]]) for i in range(12)]
    corr.append(_corr("C99", [doc[0]["finding_id"], doc[1]["finding_id"]], relation="same_page", strength="moderate",
                      rule="DOC_SAME_PAGE_CLUSTER"))
    scored = score_report(_report(doc, txt, correlations=corr))
    pairs = {tuple(c["families"]): c for c in scored["corroboration"]}
    cross = pairs[("ai_text_detection:writing_style", "document_forensics:font")]
    assert cross["points_awarded"] == 6.0 and len(cross["correlation_ids"]) == 12, "12 correlations, counted once"
    same_page = pairs[("document_forensics:font", "document_forensics:layout")]
    assert same_page["link_strength"] == "weak" and same_page["points_awarded"] == 1.0
    assert scored["breakdown"]["corroboration_points"] == 7.0

    # Corroboration cap
    fams = [_f("document_forensics", c, "medium") for c in ("font", "layout", "metadata", "revision", "signature", "hidden_content")]
    many_pairs = [_corr(f"K{i}{j}", [fams[i]["finding_id"], fams[j]["finding_id"]], relation="overlapping_region")
                  for i in range(6) for j in range(i + 1, 6)]
    assert score_report(_report(fams, correlations=many_pairs))["breakdown"]["corroboration_points"] == 15.0

    # Conflicting writing-style directions -> conflict + downgrade + recommendation
    conflicting = [
        _f("ai_text_detection", "document_classification", "medium", statement="model_output"),
        _f("ai_text_detection", "rule_indicator", "low", statement="rule_based_interpretation", interp="Direction: ai_like_indicator", title="a"),
        _f("ai_text_detection", "rule_indicator", "info", statement="rule_based_interpretation", interp="Direction: human_like_indicator", title="h"),
    ]
    report = _report([], conflicting)
    scored = score_report(report)
    assert scored["conflicts"][0]["kind"] == "conflicting_indicators"
    assert scored["families"][0]["reliability"] == "low"
    recs = build_risk_assessment(report)["recommendations"]
    assert any("conflicting directions" in r["action"] for r in recs)


def test_6_missing_modules_and_insufficient_evidence():
    # Clean, fully covered scan: Low (0) with high confidence, not "insufficient"
    clean = build_risk_assessment(_report())
    assert clean["risk_level"] == "Low" and clean["risk_score"] == 0 and clean["confidence"]["level"] == "High"

    # Missing document forensics + text with no evaluated model + unverifiable file -> insufficient
    modules = [_module("document_forensics", status="missing"),
               _module("ai_text_detection", statement="rule_based_interpretation", interp="Model unavailable"),
               _module("image_forensics", status="not_applicable", applicable=False)]
    weak = build_risk_assessment(_report([], [_f("ai_text_detection", "rule_indicator", "low", statement="rule_based_interpretation")],
                                         modules=modules, integrity="not_verifiable"))
    assert weak["risk_level"] == INSUFFICIENT and weak["risk_score"] is None
    assert weak["assessment_status"] == "insufficient_evidence"
    assert "primary forensic analysis" in weak["insufficiency_reasons"][0]
    assert weak["score_breakdown"]["final_score"] is None and weak["drivers"][0]["share_of_points"] is None
    actions = " ".join(r["action"] for r in weak["recommendations"])
    assert "manual expert verification" in actions and "Run document_forensics" in actions
    assert {m["item"] for m in weak["missing_evidence"]} >= {"document_forensics", "Evaluated text-detection model result",
                                                               "Verified file integrity"}
    RiskAssessment.model_validate(weak)

    # Primary module complete but text pending: assessed, with reduced coverage/confidence
    partial_mods = [_module("document_forensics"), _module("ai_text_detection", status="pending"),
                    _module("image_forensics", status="not_applicable", applicable=False)]
    partial = build_risk_assessment(_report([_f("document_forensics", "font", "medium")], modules=partial_mods))
    assert partial["risk_score"] == 18 and partial["confidence"]["components"][0]["points"] == 25.0
    assert partial["insufficiency_reasons"] == []
    assert any(m["status"] == "pending" for m in partial["missing_evidence"])

    # Text-only scan: no evaluated model and only heuristic indicators -> insufficient
    text_only = [_module("document_forensics", status="not_applicable", applicable=False),
                 _module("ai_text_detection", statement="rule_based_interpretation", interp="Insufficient text"),
                 _module("image_forensics", status="not_applicable", applicable=False)]
    t = build_risk_assessment(_report([], [_f("ai_text_detection", "rule_indicator", "low", statement="rule_based_interpretation")],
                                      modules=text_only))
    assert t["risk_level"] == INSUFFICIENT and "text-only scan" in t["insufficiency_reasons"][0]
    # ...but a text-only scan with an evaluated model result is assessed
    text_model = [_module("document_forensics", status="not_applicable", applicable=False),
                  _module("ai_text_detection", statement="model_output", interp="AI-like writing patterns"),
                  _module("image_forensics", status="not_applicable", applicable=False)]
    tm = build_risk_assessment(_report([], [_f("ai_text_detection", "document_classification", "medium", statement="model_output")],
                                       modules=text_model))
    assert tm["risk_level"] == "Low" and tm["risk_score"] == 14  # 18 x 0.75 = 13.5 -> 14; style alone stays Low


def test_7_malformed_evidence_is_excluded_and_reported():
    good = _f("document_forensics", "font", "medium")
    bad_sev = {**_f("document_forensics", "layout", "high"), "severity": "catastrophic"}
    no_id = {**_f("document_forensics", "metadata", "high"), "finding_id": None}
    wrong_module = {**_f("image_forensics", "ela", "high"), "module": "image_forensics"}  # placed in document section
    no_run = {**_f("document_forensics", "revision", "high"), "source_run_id": None}
    report = _report([good, bad_sev, no_id, wrong_module, no_run, "not-a-dict"])
    report["findings"]["image_forensics"] = "corrupted"
    assessment = build_risk_assessment(report)
    reasons = " ".join(m["reason"] for m in assessment["malformed_evidence"])
    assert len(assessment["malformed_evidence"]) == 6
    for text in ("unknown severity", "missing finding_id", "module does not match", "missing source_run_id",
                 "not an object", "not a list"):
        assert text in reasons
    assert assessment["score_breakdown"]["family_points"] == 18.0, "only the valid finding contributes"
    RiskAssessment.model_validate(assessment)


def test_8_no_unsupported_fraud_conclusions():
    img = [_f("image_forensics", c, "high") for c in ("ela", "noise_residual", "copy_move", "resampling")]
    txt = [_f("ai_text_detection", "segment_classification", "medium", statement="model_output")]
    a = build_risk_assessment(_report(img=img, txt=txt, modules=IMAGE_MODULES, correlations=[
        _corr("C1", [img[0]["finding_id"], img[1]["finding_id"]], relation="overlapping_region", rule="IMAGE_MULTI_METHOD_REGION")]))
    assert a["risk_level"] == "Critical"
    generated_text = " ".join(
        [a["summary"]] + [d["detected"] + d["why_it_matters"] + d["contribution"] for d in a["drivers"]]
        + [r["action"] + r["rationale"] for r in a["recommendations"]]
    ).lower()
    for claim in FORBIDDEN_CLAIMS:
        assert claim not in generated_text
    assert "fraud" not in generated_text, "drivers, summary and recommendations never mention fraud"
    assert "not a finding of fraud" in a["notice"] and "not a probability" in a["score_label"].lower()
    assert any("not been validated" in item for item in a["limitations"])
    assert any("manual expert review" in r["action"] for r in a["recommendations"])
    for d in a["drivers"]:
        assert d["finding_ids"] and d["reliability_basis"] and d["limitations"]


def test_12_critical_requires_independent_high_reliability_corroboration():
    """Regression: Critical must not be unlocked by weak, unrelated or low/moderate-reliability links."""
    gate = "critical_requires_corroborated_high_evidence"
    hi = [_f("document_forensics", c, "high", page=1) for c in ("hidden_content", "revision", "signature")]
    lo = [_f("document_forensics", c, "low", page=2) for c in ("font", "layout")]

    def gated(result):
        return result["risk_score"] == 74 and gate in [g["gate"] for g in result["breakdown"]["gates_applied"]]

    # A weak same-page link between two unrelated low-severity families does not corroborate the high evidence.
    same_page = _corr("C1", [lo[0]["finding_id"], lo[1]["finding_id"]], relation="same_page", strength="moderate",
                      rule="DOC_SAME_PAGE_CLUSTER")
    assert gated(score_report(_report(hi + lo, correlations=[same_page])))
    # A same-page link that does touch the high finding is still weak (sharing a page is not confirmation).
    touching = _corr("C2", [hi[0]["finding_id"], lo[0]["finding_id"]], relation="same_page", strength="moderate",
                     rule="DOC_SAME_PAGE_CLUSTER")
    assert gated(score_report(_report(hi + lo, correlations=[touching])))

    # A model-output writing-style partner (moderate reliability) cannot confirm direct forensic evidence.
    txt = [_f("ai_text_detection", "segment_classification", "medium", statement="model_output")]
    co_located = _corr("C3", [hi[0]["finding_id"], txt[0]["finding_id"]])
    assert gated(score_report(_report(hi, txt, correlations=[co_located])))

    img = [_f("image_forensics", c, "high") for c in ("ela", "noise_residual", "copy_move")]
    overlap = _corr("C4", [img[0]["finding_id"], img[1]["finding_id"]], relation="overlapping_region",
                    rule="IMAGE_MULTI_METHOD_REGION")
    # Image signals linked only to OCR text from the same file (weak) do not qualify.
    img_txt = [_f("ai_text_detection", "segment_classification", "medium", statement="model_output")]
    same_file = _corr("C5", [img[0]["finding_id"], img_txt[0]["finding_id"]], relation="same_file", strength="weak",
                      rule="IMAGE_TEXT_SAME_FILE")
    assert gated(score_report(_report(img=img, txt=img_txt, modules=IMAGE_MODULES, correlations=[same_file])))
    # Downgraded (integrity mismatch) image evidence is no longer high reliability, so the same link cannot unlock Critical.
    mismatch = score_report(_report(img=img + [_f("image_forensics", "resampling", "high")], modules=IMAGE_MODULES,
                                    correlations=[overlap], integrity="mismatch"))
    assert mismatch["risk_score"] <= 74
    # Repeating the same corroborating link (duplicate correlations) is still one pair and adds nothing extra.
    once = score_report(_report(img=img, modules=IMAGE_MODULES, correlations=[overlap]))
    repeated = score_report(_report(img=img, modules=IMAGE_MODULES,
                                    correlations=[dict(overlap, correlation_id=f"R{i}") for i in range(10)]))
    assert once["risk_level"] == repeated["risk_level"] == "Critical"
    assert repeated["breakdown"]["corroboration_points"] == once["breakdown"]["corroboration_points"] == 6.0
    assert repeated["risk_score"] == once["risk_score"]


# ---------------------------------------------------------------- API / persistence (isolated DB)


def test_9_api_persistence_idempotency_and_history(intel_env, client):
    env = intel_env
    scan_id, *_ = _rich_document_scan(env)
    before = _snapshot(env["db"], scan_id)

    empty = client.get(f"/api/v1/scans/{scan_id}/risk-assessment").json()
    assert empty["assessment"] is None and empty["history"] == [] and empty["is_current"] is False

    r1 = client.post(f"/api/v1/scans/{scan_id}/risk-assessment")
    assert r1.status_code == 200, r1.text
    a1 = r1.json()
    RiskAssessment.model_validate(a1)
    assert a1["reused_existing"] is False and a1["assessment_status"] == "assessed"
    assert 0 <= a1["risk_score"] <= 100 and a1["drivers"] and a1["recommendations"]
    a2 = client.post(f"/api/v1/scans/{scan_id}/risk-assessment").json()
    assert a2["reused_existing"] is True and a2["assessment_id"] == a1["assessment_id"]
    db = env["db"]
    assert db["reports"].count_documents({"scan_id": scan_id, "report_type": "risk_assessment"}) == 1
    assert db["reports"].count_documents({"scan_id": scan_id, "report_type": "unified_intelligence"}) == 1
    assert _snapshot(db, scan_id) == before, "source analysis records are only read"

    stored_first = db["reports"].find_one({"assessment_id": a1["assessment_id"]}, {"_id": False})
    _seed_text_run(env, scan_id, segments=[], classification="Human-like writing patterns", minute=50)
    a3 = client.post(f"/api/v1/scans/{scan_id}/risk-assessment").json()
    assert a3["assessment_id"] != a1["assessment_id"] and a3["source_report_id"] != a1["source_report_id"]
    assert db["reports"].find_one({"assessment_id": a1["assessment_id"]}, {"_id": False}) == stored_first

    latest = client.get(f"/api/v1/scans/{scan_id}/risk-assessment").json()
    assert latest["assessment"]["assessment_id"] == a3["assessment_id"] and latest["is_current"] is True
    assert [h["assessment_id"] for h in latest["history"]] == [a3["assessment_id"], a1["assessment_id"]]
    old = client.get(f"/api/v1/scans/{scan_id}/risk-assessments/{a1['assessment_id']}").json()
    assert old["risk_score"] == a1["risk_score"] and old["drivers"] == a1["drivers"]

    # Phase 10 history is unaffected by risk assessment records in the shared collection
    intel_history = client.get(f"/api/v1/scans/{scan_id}/intelligence-reports").json()["reports"]
    assert len(intel_history) == 2 and all(h["report_id"] not in {a1["assessment_id"], a3["assessment_id"]} for h in intel_history)

    # Validation and safe errors
    unknown = f"{env['prefix']}-missing"
    assert client.post(f"/api/v1/scans/{unknown}/risk-assessment").status_code == 404
    assert client.get(f"/api/v1/scans/{unknown}/risk-assessment").status_code == 404
    assert client.get(f"/api/v1/scans/{scan_id}/risk-assessments/{uuid.uuid4()}").status_code == 404
    assert client.post("/api/v1/scans/bad%01id/risk-assessment").status_code == 400
    assert client.post(f"/api/v1/scans/{'x' * 200}/risk-assessment").status_code == 400
    no_results, _ = _seed_scan(env)
    assert client.post(f"/api/v1/scans/{no_results}/risk-assessment").status_code == 409
    body = client.get(f"/api/v1/scans/{scan_id}/risk-assessment").text
    for leak in ("relative_storage_path", str(env["storage"]), "mongodb", '"_id"', "representative"):
        assert leak not in body
    method = client.get("/api/v1/risk-assessment/methodology").json()
    assert method["version"] == METHODOLOGY_VERSION and len(method["levels"]) == 5 and method["rules"]
    assert client.delete(f"/api/v1/scans/{scan_id}/risk-assessment").status_code == 405


def test_10_storage_failure_leaves_no_partial_assessment(intel_env, client, monkeypatch, caplog):
    env = intel_env
    scan_id, *_ = _rich_document_scan(env)
    client.post(f"/api/v1/scans/{scan_id}/intelligence-report")  # report stored first, normally
    before = _snapshot(env["db"], scan_id)
    real_insert = Collection.insert_one

    def failing_insert(self, document, *args, **kwargs):
        if self.name == "reports" and document.get("report_type") == "risk_assessment":
            real_insert(self, document, *args, **kwargs)  # write lands, acknowledgement lost
            raise PyMongoError("timeout mongodb+srv://user:pw@cluster.example/")
        return real_insert(self, document, *args, **kwargs)

    monkeypatch.setattr(Collection, "insert_one", failing_insert)
    resp = client.post(f"/api/v1/scans/{scan_id}/risk-assessment")
    assert resp.status_code == 500 and resp.json()["detail"] == "The risk assessment could not be stored. Please retry."
    assert env["db"]["reports"].count_documents({"scan_id": scan_id, "report_type": "risk_assessment"}) == 0
    assert env["db"]["reports"].count_documents({"scan_id": scan_id, "report_type": "unified_intelligence"}) == 1
    assert "pw@" not in caplog.text and "Traceback" not in caplog.text
    assert _snapshot(env["db"], scan_id) == before


def test_11_database_isolation_and_cascade(intel_env):
    env = intel_env
    db = env["db"]

    class OtherDb:
        name = "mentora"

    with pytest.raises(ValueError):
        generate_risk_assessment(OtherDb(), "x", settings=env["settings"])
    idx = db["reports"].index_information()["idx_reports_risk_source_method_unique"]
    assert idx["unique"] is True and idx["partialFilterExpression"] == {"report_type": "risk_assessment"}
    package = Path(PROJECT_ROOT) / "backend" / "app" / "services" / "risk"
    for path in list(package.glob("*.py")) + [Path(risk_route.__file__)]:
        text = path.read_text(encoding="utf-8").lower()
        for forbidden in ("mentora", "openai", "anthropic", "faiss", "pinecone", "chromadb", "update_one", "delete_many"):
            assert forbidden not in text, f"{forbidden} in {path.name}"

    scan_id, *_ = _rich_document_scan(env)
    a = generate_risk_assessment(db, scan_id, settings=env["settings"], storage_root=env["storage"])
    assert db["reports"].count_documents({"assessment_id": a["assessment_id"]}) == 1
    assert scan_service.delete_scan(db, scan_id, storage_root=env["storage"])
    assert db["reports"].count_documents({"scan_id": scan_id}) == 0, "assessments are removed with their scan"
