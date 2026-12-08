"""Phase 7.2 unit & API integration tests: ML inference integrity, reliability, privacy, and telemetry."""

import json
import logging
from pathlib import Path
import shutil

import joblib
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from app.config import PROJECT_ROOT, Settings
from app.database import get_database
from app.routes import scans as scans_route
from app.routes import text_detection as text_detection_route
from app.services import scan_service
from app.services.text_detection import (
    EmptyTextForDetectionError,
    INFERENCE_MONITOR,
    LocalJoblibModelProvider,
    SensitiveContentLogFilter,
    TEXT_DETECTION_MODULE_NAME,
    analyze_raw_text,
    extract_all_features,
    register_trained_model_artifact,
)
from app.services.text_detection.model_registry import compute_artifact_sha256

PROD_MODEL_DIR = PROJECT_ROOT / "backend" / "models" / "text_detection"

SECRET_MARKER = "CONFIDENTIAL_PHASE72_PAYLOAD_99481"
SAMPLE_ENGLISH_PROD = (
    f"Independent forensic text verification requires reproducible measurements ({SECRET_MARKER}). "
    "When analysts inspect an unfamiliar submission, comparing sentence-length dispersion alongside "
    "vocabulary diversity and subword character patterns offers transparent diagnostic signals rather "
    "than opaque claims. However, experienced researchers writing technical abstracts frequently reuse "
    "domain terminology and structured transitions across paragraphs. Therefore, statistical probabilities "
    "must always be bounded, calibrated on held-out validation splits, and interpreted strictly as "
    "supporting indicators rather than proof of human authenticity or machine generation. "
    "Careful human review of surrounding document provenance and contextual evidence remains mandatory "
    "before reaching any institutional conclusion about authorship."
)

SAMPLE_BANGLA_PROD = (
    "বাংলাদেশে ডিজিটাল নিরাপত্তা এবং প্রাতিষ্ঠানিক নথিপত্র যাচাইকরণের গুরুত্ব প্রতিদিন বৃদ্ধি পাচ্ছে। "
    "বিশ্ববিদ্যালয়, ব্যাংক এবং সরকারি দপ্তরে প্রতিদিন অসংখ্য প্রতিবেদন ও আবেদনপত্র জমা পড়ে। "
    "ভাষাগত বৈশিষ্ট্য ও বাক্যের গঠন বিশ্লেষণ করলে পরীক্ষকের জন্য সহায়ক তথ্য পাওয়া যায়, তবে মানুষের পর্যালোচনা অপরিহার্য।"
)


def _copy_model_metadata_dir(dst: Path) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    for name in (
        "model_registry.json",
        "model_manifest.json",
        "evaluation_report.json",
        "english_detector_v1.0.0.joblib",
        "english_detector.joblib",
    ):
        shutil.copyfile(PROD_MODEL_DIR / name, dst / name)
    return dst


def test_manifest_and_registry_cross_integrity_guards(tmp_path):
    """1. Verify SHA-256 manifest, registry, and alias cross-checks fail closed on corruption or drift."""
    clean_dir = _copy_model_metadata_dir(tmp_path / "clean")
    clean_provider = LocalJoblibModelProvider(clean_dir)
    clean_health = clean_provider.get_health_summary()
    assert clean_health["integrity_healthy"] is True
    assert clean_health["manifest_healthy"] is True
    assert clean_health["registry_healthy"] is True
    assert clean_health["per_language_models"]["english"]["predict_ready"] is True
    assert clean_health["per_language_models"]["bangla"]["predict_ready"] is False
    assert clean_health["per_language_models"]["mixed"]["predict_ready"] is False

    # Corrupted model_manifest.json fails closed
    bad_manifest_dir = _copy_model_metadata_dir(tmp_path / "bad_manifest")
    (bad_manifest_dir / "model_manifest.json").write_text("{corrupted_json", encoding="utf-8")
    bad_manifest_provider = LocalJoblibModelProvider(bad_manifest_dir)
    bundle, err = bad_manifest_provider.load_bundle("english")
    assert bundle is None and "model_manifest.json" in err
    assert bad_manifest_provider.predict("english", SAMPLE_ENGLISH_PROD) is None
    assert bad_manifest_provider.get_health_summary()["integrity_healthy"] is False

    # Manifest vs registry SHA-256 disagreement fails closed
    drift_dir = _copy_model_metadata_dir(tmp_path / "drift_manifest")
    manifest = json.loads((drift_dir / "model_manifest.json").read_text(encoding="utf-8"))
    manifest["models"]["english"]["sha256"] = "f" * 64
    (drift_dir / "model_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    drift_provider = LocalJoblibModelProvider(drift_dir)
    bundle, err = drift_provider.load_bundle("english")
    assert bundle is None and "manifest metadata does not match registry" in err
    assert drift_provider.predict("english", SAMPLE_ENGLISH_PROD) is None

    # Tampered active deployment alias fails closed even when versioned artifact is intact
    alias_dir = _copy_model_metadata_dir(tmp_path / "tampered_alias")
    (alias_dir / "english_detector.joblib").write_bytes(b"tampered_alias_bytes")
    alias_provider = LocalJoblibModelProvider(alias_dir)
    bundle, err = alias_provider.load_bundle("english")
    assert bundle is None and "alias integrity check failed" in err


def test_unevaluated_models_withhold_ml_predictions(tmp_path):
    """2 & 3. Ensure loaded-but-unevaluated models cannot emit ML predictions and Bangla/Mixed stay unavailable."""
    model_dir = tmp_path / "unevaluated_dir"
    model_dir.mkdir()
    pipeline = Pipeline([("classifier", LogisticRegression())])
    pipeline.fit([[0.0], [1.0], [8.0], [9.0]], [0, 0, 1, 1])
    bundle = {
        "language": "english",
        "model_name": "tfidf_stylometric_logreg_english",
        "model_version": "1.0.0-uneval",
        "base_pipeline": pipeline,
        "is_calibrated": False,
        "calibration_method": None,
        "training_summary": {
            "dataset_version": "fixture_v1",
            "train_human_count": 2,
            "train_ai_count": 2,
        },
    }
    art_path = model_dir / "english_detector_v1.0.0-uneval.joblib"
    joblib.dump(bundle, art_path)
    register_trained_model_artifact(
        model_dir=model_dir,
        model_name=bundle["model_name"],
        model_version=bundle["model_version"],
        supported_language="english",
        dataset_version="fixture_v1",
        training_date="2026-12-07T00:00:00+00:00",
        relative_artifact_path=art_path.name,
        sha256_checksum=compute_artifact_sha256(art_path),
        calibration_status={"is_calibrated": False, "method": None},
    )

    provider = LocalJoblibModelProvider(model_dir)
    status_en = provider.get_language_status("english")
    assert status_en["available"] is True
    assert status_en["predict_ready"] is False
    assert status_en["evaluation_status"] == "loaded_evaluation_incomplete"
    assert provider.predict("english", SAMPLE_ENGLISH_PROD) is None

    res = analyze_raw_text(SAMPLE_ENGLISH_PROD, model_provider=provider)
    assert res["overall_classification"] == "Model unavailable"
    assert res["evaluation_status"] == "loaded_evaluation_incomplete"
    assert res["raw_model_score"] is None
    assert res["calibrated_probability"] is None
    assert res["confidence_band"] is None
    assert all(seg["raw_model_score"] is None for seg in res["segment_results"])

    prod_provider = LocalJoblibModelProvider(PROD_MODEL_DIR)
    bn_res = analyze_raw_text(SAMPLE_BANGLA_PROD, model_provider=prod_provider)
    assert bn_res["overall_classification"] == "Model unavailable"
    assert bn_res["evaluation_status"] == "model_unavailable"
    assert bn_res["raw_model_score"] is None


def test_calibration_reporting_and_non_certainty_explanations():
    """4. Verify calibrated probability bounds, held-out Brier/ECE reference, length cap, and non-certainty notices."""
    provider = LocalJoblibModelProvider(PROD_MODEL_DIR)
    res = analyze_raw_text(SAMPLE_ENGLISH_PROD, model_provider=provider)

    assert res["evaluation_status"] == "trained_and_evaluated"
    assert res["dataset_version"] == "raid_mage_real_en_v1.1"
    assert res["is_calibrated"] is True
    assert 0.01 <= res["calibrated_probability"] <= 0.99
    assert res["inference_latency_ms"] is not None and res["inference_latency_ms"] >= 0.0

    cal = res["calibration_details"]
    assert cal["status"] == "calibrated_and_evaluated"
    assert cal["clamped_probability_bounds"] == [0.01, 0.99]
    assert cal["decision_thresholds"] == {"human_like_max": 0.35, "ai_like_min": 0.65}
    assert cal["held_out_reference"]["brier_score"] == 0.064
    assert cal["held_out_reference"]["expected_calibration_error"] == 0.0413
    assert "never be interpreted as proof" in cal["certainty_disclaimer"]

    exp_ids = {item["explanation_id"] for item in res["explanations"]}
    assert "exp_calibration_and_confidence" in exp_ids
    assert "never" in res["confidence_note"].lower() or "overlap" in res["confidence_note"].lower()

    # Sub-100-word passage must never receive 'High' confidence
    medium_len_text = " ".join(SAMPLE_ENGLISH_PROD.split()[:45])
    short_res = analyze_raw_text(medium_len_text, model_provider=provider)
    assert short_res["confidence_band"] in {"Low", "Medium"}


def test_unicode_malformed_invisible_and_short_text_edge_cases():
    """5. Verify lone surrogates, invisible-only strings, Zalgo combining marks, and sub-threshold short text."""
    provider = LocalJoblibModelProvider(PROD_MODEL_DIR)

    for bad_input in (
        None,
        12345,
        "text with \x00 null",
        "lone surrogate \ud800 sequence",
        "   \u200b\u200c\u200d\ufeff\u2060\u00ad\u200e\n\t  ",
    ):
        with pytest.raises(EmptyTextForDetectionError):
            analyze_raw_text(bad_input, model_provider=provider)  # type: ignore[arg-type]

    # Excessive combining diacritics (Zalgo) bounded cleanly while preserving verbatim original_text
    zalgo_word = "e" + ("\u0301" * 250)
    zalgo_passage = f"{zalgo_word} " + " ".join(["verification"] * 30)
    extracted = extract_all_features(zalgo_passage)
    assert extracted["preprocessed"]["original_text"] == zalgo_passage
    assert len(extracted["preprocessed"]["normalized_text"]) < len(zalgo_passage) - 200

    # 21-word document (< 25 min_document_words, >= 20 min_paragraph_words) must NOT score segments
    sub_doc_text = (
        "Yesterday afternoon two independent reviewers inspected twenty one words inside a brief "
        "fieldwork notebook entry without finding sufficient statistical context today."
    )
    sub_res = analyze_raw_text(sub_doc_text, model_provider=provider)
    assert sub_res["overall_classification"] == "Insufficient text"
    assert sub_res["raw_model_score"] is None
    assert all(seg["raw_model_score"] is None for seg in sub_res["segment_results"])


def test_monitoring_mongodb_persistence_log_privacy_and_api_errors(
    client, tmp_path, monkeypatch, caplog, cleanup_scan_ids
):
    """6, 7, 8, 9. Verify latency/availability monitoring, MongoDB evidence, log redaction, and API error safety."""
    storage_dir = tmp_path / "phase72_storage"
    cfg = Settings(
        storage_dir=storage_dir,
        text_detection_model_dir=str(PROD_MODEL_DIR),
    )
    monkeypatch.setattr(scans_route, "get_settings", lambda: cfg)
    monkeypatch.setattr(scan_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(text_detection_route, "get_settings", lambda: cfg)

    INFERENCE_MONITOR.reset()
    caplog.set_level(logging.INFO)

    # Invisible-only text rejected at POST /api/v1/scans/text with HTTP 400
    inv_resp = client.post("/api/v1/scans/text", json={"text": "\u200b\u200c\ufeff   "})
    assert inv_resp.status_code == 400

    # 422 validation error redacts sensitive user text payloads
    bad_422 = client.post(
        "/api/v1/scans/text",
        json={"text": SAMPLE_ENGLISH_PROD, "unexpected": "blocked"},
    )
    assert bad_422.status_code == 422
    assert SECRET_MARKER not in bad_422.text

    # Submit English scan and run production inference
    create_resp = client.post("/api/v1/scans/text", json={"text": SAMPLE_ENGLISH_PROD})
    assert create_resp.status_code == 201
    scan_id = create_resp.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    det_resp = client.post(f"/api/v1/scans/{scan_id}/text-detection")
    assert det_resp.status_code == 200
    det_body = det_resp.json()
    run_id = det_body["detection_run_id"]
    assert det_body["evaluation_status"] == "trained_and_evaluated"
    assert det_body["dataset_version"] == "raid_mage_real_en_v1.1"
    assert det_body["evidence_count"] == len(det_body["explanations"])
    assert det_body["inference_latency_ms"] is not None

    # Verify MongoDB `trustmatrix` persistence of run + linked evidence
    db = get_database()
    assert db.name == "trustmatrix"
    stored_run = db["detection_results"].find_one(
        {"scan_id": scan_id, "detection_run_id": run_id, "module": TEXT_DETECTION_MODULE_NAME}
    )
    assert stored_run is not None
    assert stored_run["dataset_version"] == "raid_mage_real_en_v1.1"
    assert stored_run["artifact_sha256"]
    assert stored_run["calibration_details"]["status"] == "calibrated_and_evaluated"
    assert len(stored_run["evidence_ids"]) == det_body["evidence_count"]

    ev_count = db["evidence"].count_documents({"scan_id": scan_id, "detection_run_id": run_id})
    assert ev_count == det_body["evidence_count"]

    # Verify monitoring endpoint reports latency & counters and ZERO raw user text
    health_resp = client.get("/api/v1/text-detection/health")
    assert health_resp.status_code == 200
    health_body = health_resp.json()
    assert SECRET_MARKER not in health_resp.text
    assert health_body["integrity_healthy"] is True
    assert health_body["monitoring"]["evaluated_predictions"] >= 1
    assert health_body["monitoring"]["model_inference_latency_ms"]["sample_count"] >= 1
    assert health_body["monitoring"]["model_inference_latency_ms"]["avg_ms"] is not None

    # Verify raw user text and credentials NEVER appear in application logs
    for record in caplog.records:
        assert SECRET_MARKER not in record.getMessage()

    test_logger = logging.getLogger("phase72_privacy_filter_check")
    test_logger.addFilter(SensitiveContentLogFilter())
    test_logger.warning(
        'Simulated failure uri=mongodb+srv://admin:supersecret@cluster0.mongodb.net/trustmatrix payload={"text": "%s"}',
        SECRET_MARKER,
    )
    for record in caplog.records:
        msg = record.getMessage()
        assert SECRET_MARKER not in msg
        assert "supersecret" not in msg

    # Control-character scan_id rejected cleanly with HTTP 400
    ctrl_resp = client.get("/api/v1/scans/bad%00id/text-detection")
    assert ctrl_resp.status_code == 400
