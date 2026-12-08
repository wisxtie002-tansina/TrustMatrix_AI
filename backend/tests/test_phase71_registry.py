"""Registry regression tests using tiny numeric fixtures, never production training data."""

import json
import os

import joblib
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from app.services.text_detection.model_provider import LocalJoblibModelProvider
from app.services.text_detection.model_registry import (
    compute_artifact_sha256,
    load_model_registry,
    record_unavailable_language_reason,
    register_trained_model_artifact,
    update_registry_evaluation_metrics,
)


def _artifact(tmp_path, *, fitted=True):
    pipeline = Pipeline([("classifier", LogisticRegression())])
    if fitted:
        pipeline.fit([[0], [1], [8], [9]], [0, 0, 1, 1])
    bundle = {
        "language": "english", "model_name": "numeric_test_fixture", "model_version": "test-1",
        "base_pipeline": pipeline, "is_calibrated": False, "calibration_method": None,
        "training_summary": {"dataset_version": "fixture-1", "train_human_count": 2, "train_ai_count": 2},
    }
    path = tmp_path / "english_detector_vtest-1.joblib"
    joblib.dump(bundle, path)
    return {
        "model_dir": tmp_path, "model_name": bundle["model_name"], "model_version": "test-1",
        "supported_language": "english", "dataset_version": "fixture-1",
        "training_date": "2026-12-07T00:00:00+00:00", "relative_artifact_path": path.name,
        "sha256_checksum": compute_artifact_sha256(path),
        "calibration_status": {"is_calibrated": False, "method": None},
    }


def _metrics(checksum):
    return {
        "language": "english", "model_version": "test-1", "dataset_version": "fixture-1",
        "artifact_sha256": checksum, "independent_evaluation": True, "status": "evaluated",
        "test_sample_count": 4, "confusion_matrix": {"tn": 2, "fp": 0, "fn": 0, "tp": 2},
        "accuracy": 1.0, "precision": 1.0, "recall": 1.0, "f1_score": 1.0, "roc_auc": 1.0,
        "false_positive_rate": 0.0, "false_negative_rate": 0.0, "brier_score": 0.1,
        "calibration": {"brier_score": 0.1, "expected_calibration_error": 0.2},
    }


def test_registration_rejects_unfitted_artifact(tmp_path):
    with pytest.raises(ValueError):
        register_trained_model_artifact(**_artifact(tmp_path, fitted=False))
    assert not (tmp_path / "model_registry.json").exists()


def test_checksum_required_before_deserialization(tmp_path, monkeypatch):
    (tmp_path / "english_detector.joblib").write_bytes(b"untrusted")
    monkeypatch.setattr(joblib, "load", lambda *_: pytest.fail("Unverified artifact deserialized"))
    bundle, error = LocalJoblibModelProvider(tmp_path).load_bundle("english")
    assert bundle is None
    assert "checksum" in error


def test_cache_cannot_mask_tampering_with_preserved_mtime(tmp_path):
    args = _artifact(tmp_path)
    register_trained_model_artifact(**args)
    provider = LocalJoblibModelProvider(tmp_path)
    assert provider.load_bundle("english")[0] is not None
    path = tmp_path / args["relative_artifact_path"]
    stat = path.stat()
    path.write_bytes(b"tampered")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    bundle, error = provider.load_bundle("english")
    assert bundle is None
    assert "integrity" in error


def test_registry_corruption_never_replaces_history(tmp_path):
    path = tmp_path / "model_registry.json"
    path.write_text('{"entries":', encoding="utf-8")
    with pytest.raises(ValueError):
        record_unavailable_language_reason(model_dir=tmp_path, language="english", dataset_version="1", reason="No data")
    assert path.read_text() == '{"entries":'
    status = LocalJoblibModelProvider(tmp_path).get_language_status("english")
    assert status["available"] is False
    assert status["training_status"] == "load_failed"


def test_registration_and_evaluation_bound_to_artifact(tmp_path):
    args = _artifact(tmp_path)
    register_trained_model_artifact(**args)
    provider = LocalJoblibModelProvider(tmp_path)
    assert provider.get_language_status("english")["evaluation_status"] == "loaded_evaluation_incomplete"
    with pytest.raises(FileExistsError):
        register_trained_model_artifact(**args)
    update_args = {"model_dir": tmp_path, "supported_language": "english", "model_version": "test-1"}
    metrics = _metrics("0" * 64)
    with pytest.raises(ValueError, match="artifact_sha256"):
        update_registry_evaluation_metrics(**update_args, evaluation_metrics=metrics)
    metrics = _metrics(args["sha256_checksum"])
    update_registry_evaluation_metrics(**update_args, evaluation_metrics=metrics)
    assert provider.get_language_status("english")["evaluation_status"] == "trained_and_evaluated"
    # A stale external report cannot hide a valid registry evaluation or claim another version.
    metrics["model_version"] = "wrong"
    (tmp_path / "evaluation_report.json").write_text(json.dumps({"languages": {"english": metrics}}))
    assert provider.get_language_status("english")["evaluation_status"] == "trained_and_evaluated"


def test_unavailable_language_deactivates_previous_model(tmp_path):
    args = _artifact(tmp_path)
    register_trained_model_artifact(**args)
    record_unavailable_language_reason(model_dir=tmp_path, language="english", dataset_version="new", reason="Source rights unresolved")
    registry = load_model_registry(tmp_path)
    assert len(registry["entries"]) == 1
    assert registry["active_models"] == {}
    assert LocalJoblibModelProvider(tmp_path).get_language_status("english")["available"] is False


def test_cached_bundle_revalidates_registry_metadata(tmp_path):
    args = _artifact(tmp_path)
    register_trained_model_artifact(**args)
    provider = LocalJoblibModelProvider(tmp_path)
    assert provider.load_bundle("english")[0] is not None
    path = tmp_path / "model_registry.json"
    registry = json.loads(path.read_text())
    registry["entries"][0]["dataset_version"] = "different"
    path.write_text(json.dumps(registry))
    bundle, error = provider.load_bundle("english")
    assert bundle is None
    assert "metadata" in error
