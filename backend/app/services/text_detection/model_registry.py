"""Phase 7.1 versioned Model Registry with SHA-256 integrity verification and non-overwriting storage."""

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any

import joblib
from sklearn.utils.validation import check_is_fitted

REGISTRY_FILENAME = "model_registry.json"
REGISTRY_SCHEMA_VERSION = "1.0.0"
SUPPORTED_LANGUAGES = frozenset({"english", "bangla", "mixed"})


def compute_artifact_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest of a stored `.joblib` model file."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(65_536):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_confined_registry_path(model_dir: Path, relative_path: str) -> Path:
    """Resolve `relative_path` safely inside `model_dir`, blocking traversal and symlinks."""
    root = model_dir.resolve()
    if not relative_path or ".." in Path(relative_path).parts or relative_path.startswith(("/", "\\")):
        raise ValueError("Unsafe relative artifact path in model registry.")

    candidate = root / relative_path
    # Walk ancestors up to root to reject any symlinked directory or file
    cur = candidate
    while cur != root and cur.parent != cur:
        if cur.is_symlink():
            raise ValueError("Symlinked model registry artifacts are not permitted.")
        cur = cur.parent

    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Model artifact path escapes model directory.")
    return resolved


def load_model_registry(model_dir: Path) -> dict[str, Any]:
    """Load `model_registry.json` from `model_dir` or return a fresh empty registry structure."""
    root = model_dir.resolve()
    reg_path = root / REGISTRY_FILENAME
    if reg_path.is_symlink():
        raise ValueError("Symlinked model registries are not permitted.")
    if reg_path.exists():
        try:
            parsed = json.loads(reg_path.read_text(encoding="utf-8"))
            if (
                isinstance(parsed, dict)
                and isinstance(parsed.get("entries"), list)
                and all(isinstance(entry, dict) for entry in parsed["entries"])
                and isinstance(parsed.get("active_models", {}), dict)
                and isinstance(parsed.get("unavailable_languages", {}), dict)
            ):
                parsed.setdefault("active_models", {})
                parsed.setdefault("unavailable_languages", {})
                return parsed
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid model registry; refusing to replace its version history.") from exc
        raise ValueError("Invalid model registry structure.")

    return {
        "registry_schema_version": REGISTRY_SCHEMA_VERSION,
        "updated_at": None,
        "active_models": {},
        "unavailable_languages": {},
        "entries": [],
    }


def save_model_registry(model_dir: Path, registry: dict[str, Any]) -> Path:
    """Persist `model_registry.json` inside `model_dir`."""
    root = model_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    registry["updated_at"] = datetime.now(timezone.utc).isoformat()
    reg_path = root / REGISTRY_FILENAME
    if reg_path.is_symlink():
        raise ValueError("Symlinked model registries are not permitted.")
    content = json.dumps(registry, indent=2, ensure_ascii=False, allow_nan=False)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, suffix=".tmp", delete=False) as handle:
            temp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temp_path.replace(reg_path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return reg_path


def build_versioned_artifact_relpath(language: str, model_version: str) -> str:
    """Construct a safe flat versioned filename `<language>_detector_v<version>.joblib`."""
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported model language.")
    safe_ver = "".join(
        ch if (ch.isalnum() or ch in "._-") else "_" for ch in model_version.strip()
    )
    if not safe_ver:
        raise ValueError("model_version cannot be empty.")
    return f"{language}_detector_v{safe_ver}.joblib"


def validate_evaluation_metrics(metrics: dict[str, Any], entry: dict[str, Any]) -> None:
    """Require independent, internally consistent metrics bound to this exact artifact."""
    if not isinstance(metrics, dict) or metrics.get("status") != "evaluated":
        raise ValueError("Evaluation status must be evaluated.")
    for key, expected in (
        ("language", entry["supported_language"]),
        ("model_version", entry["model_version"]),
        ("dataset_version", entry["dataset_version"]),
        ("artifact_sha256", entry["sha256_checksum"]),
    ):
        if metrics.get(key) != expected:
            raise ValueError(f"Evaluation {key} does not match the registered artifact.")
    if metrics.get("independent_evaluation") is not True:
        raise ValueError("Evaluation must verify independent held-out data.")
    matrix = metrics.get("confusion_matrix", {})
    if not isinstance(matrix, dict):
        raise ValueError("Evaluation confusion matrix must be a mapping.")
    counts = [matrix.get(key) for key in ("tn", "fp", "fn", "tp")]
    if not all(type(value) is int and value >= 0 for value in counts):
        raise ValueError("Evaluation confusion matrix must contain nonnegative counts.")
    tn, fp, fn, tp = counts
    if not (tn + fp > 0 and fn + tp > 0):
        raise ValueError("Independent evaluation requires both human and AI labels.")
    if metrics.get("test_sample_count") != sum(counts):
        raise ValueError("Evaluation sample count does not match the confusion matrix.")
    for key in ("accuracy", "precision", "recall", "f1_score", "roc_auc", "false_positive_rate", "false_negative_rate", "brier_score"):
        value = metrics.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"Evaluation {key} must be a finite value between zero and one.")
    expected_rates = {
        "accuracy": (tn + tp) / sum(counts),
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn),
        "f1_score": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
        "false_positive_rate": fp / (tn + fp),
        "false_negative_rate": fn / (fn + tp),
    }
    for key, expected in expected_rates.items():
        if abs(metrics[key] - expected) > 0.000051:
            raise ValueError(f"Evaluation {key} does not agree with its confusion matrix.")
    if not isinstance(metrics.get("calibration"), dict):
        raise ValueError("Evaluation must include calibration diagnostics.")


def register_trained_model_artifact(
    *,
    model_dir: Path,
    model_name: str,
    model_version: str,
    supported_language: str,
    dataset_version: str,
    training_date: str,
    relative_artifact_path: str,
    sha256_checksum: str,
    calibration_status: dict[str, Any],
    training_summary: dict[str, Any] | None = None,
    evaluation_metrics: dict[str, Any] | None = None,
    activate: bool = True,
    allow_same_version_overwrite: bool = False,
) -> dict[str, Any]:
    """Register a versioned model entry in `model_registry.json` without overwriting prior versions."""
    if supported_language not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported model language.")
    if not all(isinstance(value, str) and value.strip() for value in (model_name, model_version, dataset_version, training_date)):
        raise ValueError("Model name, model/dataset versions and training date are required.")
    try:
        datetime.fromisoformat(training_date.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Training date must be ISO 8601.") from exc
    if not isinstance(calibration_status, dict) or type(calibration_status.get("is_calibrated")) is not bool:
        raise ValueError("Explicit calibration status is required.")
    artifact_path = resolve_confined_registry_path(model_dir, relative_artifact_path)
    if not artifact_path.is_file():
        raise FileNotFoundError(f"Cannot register missing model artifact: {artifact_path.name}")

    actual_sha = compute_artifact_sha256(artifact_path)
    if actual_sha != sha256_checksum:
        raise ValueError("Artifact SHA-256 mismatch during model registry registration.")

    bundle = joblib.load(artifact_path)
    if not isinstance(bundle, dict) or bundle.get("language") != supported_language or bundle.get("model_version") != model_version or bundle.get("model_name") != model_name:
        raise ValueError("Artifact language, model name or version does not match registration.")
    summary = bundle.get("training_summary") or {}
    if summary.get("dataset_version") != dataset_version:
        raise ValueError("Artifact dataset version does not match registration.")
    if not all(isinstance(summary.get(key), int) and summary[key] > 0 for key in ("train_human_count", "train_ai_count")):
        raise ValueError("Artifact must have successfully trained on both labels.")
    check_is_fitted(bundle.get("base_pipeline"))
    if bundle.get("is_calibrated") != calibration_status["is_calibrated"] or bundle.get("calibration_method") != calibration_status.get("method"):
        raise ValueError("Artifact calibration metadata does not match registration.")
    if calibration_status["is_calibrated"] and bundle.get("calibrated_model") is None:
        raise ValueError("Calibrated artifact has no fitted calibrator.")

    registry = load_model_registry(model_dir)
    entry_id = f"{supported_language}::v{model_version}"

    existing_idx: int | None = None
    for idx, item in enumerate(registry["entries"]):
        if (
            item.get("supported_language") == supported_language
            and item.get("model_version") == model_version
        ):
            existing_idx = idx
            break

    if existing_idx is not None and not allow_same_version_overwrite:
        raise FileExistsError(
            f"Model registry already contains '{supported_language}' v{model_version}. "
            "Increment model_version to preserve version history without overwriting."
        )

    entry = {
        "entry_id": entry_id,
        "model_name": model_name,
        "model_version": model_version,
        "supported_language": supported_language,
        "dataset_version": dataset_version,
        "training_date": training_date,
        "relative_artifact_path": relative_artifact_path,
        "sha256_checksum": sha256_checksum,
        "calibration_status": calibration_status,
        "training_summary": training_summary if training_summary is not None else summary,
        "evaluation_metrics": evaluation_metrics,
    }
    if evaluation_metrics is not None:
        validate_evaluation_metrics(evaluation_metrics, entry)

    if existing_idx is not None:
        registry["entries"][existing_idx] = entry
    else:
        registry["entries"].append(entry)

    if activate:
        registry["active_models"][supported_language] = entry_id
        registry.get("unavailable_languages", {}).pop(supported_language, None)

    save_model_registry(model_dir, registry)
    return entry


def record_unavailable_language_reason(
    *,
    model_dir: Path,
    language: str,
    dataset_version: str,
    reason: str,
) -> None:
    """Record an honest explanation in `model_registry.json` when a language lacks sufficient verified data."""
    if language not in SUPPORTED_LANGUAGES or not reason.strip() or not dataset_version.strip():
        raise ValueError("Unavailable language requires supported language, version and reason.")
    registry = load_model_registry(model_dir)
    registry["active_models"].pop(language, None)
    registry.setdefault("unavailable_languages", {})[language] = {
        "language": language,
        "status": "unavailable_insufficient_verified_data",
        "dataset_version": dataset_version,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
    }
    save_model_registry(model_dir, registry)


def update_registry_evaluation_metrics(
    *,
    model_dir: Path,
    supported_language: str,
    model_version: str,
    evaluation_metrics: dict[str, Any],
) -> bool:
    """Attach independent held-out `evaluation_metrics` to the matching versioned registry entry."""
    registry = load_model_registry(model_dir)
    updated = False
    for entry in registry.get("entries", []):
        if (
            entry.get("supported_language") == supported_language
            and entry.get("model_version") == model_version
        ):
            validate_evaluation_metrics(evaluation_metrics, entry)
            entry["evaluation_metrics"] = evaluation_metrics
            updated = True
    if updated:
        save_model_registry(model_dir, registry)
    return updated


def get_active_registry_entry(model_dir: Path, language: str) -> dict[str, Any] | None:
    """Return the active registry entry for `language`, or None if none is registered."""
    registry = load_model_registry(model_dir)
    active_id = registry.get("active_models", {}).get(language)
    if not active_id:
        return None
    for entry in registry.get("entries", []):
        if entry.get("entry_id") == active_id:
            return entry
    return None
