"""Pluggable model-provider interface and safe confined `joblib` model loader.

Clearly distinguishes:
- `trained_and_evaluated`: Model trained, loaded, SHA-256 verified, and evaluated on a held-out test set.
- `loaded_evaluation_incomplete`: Model artifact loaded, but held-out evaluation report is missing/incomplete (ML predictions withheld).
- `model_unavailable`: No trained/verified model artifact exists for the target language.
"""

from abc import ABC, abstractmethod
import hashlib
import json
import logging
from pathlib import Path
import time
from typing import Any

import joblib
from sklearn.utils.validation import check_is_fitted

from app.config import Settings, get_settings
from app.services.text_detection.classifier import (
    DEFAULT_MODEL_VERSION,
    MODEL_ARCHITECTURE_NAME,
    SUPPORTED_MODEL_LANGUAGES,
    predict_with_bundle,
)
from app.services.text_detection.model_registry import (
    REGISTRY_FILENAME as REGISTRY_FILENAME,
    load_model_registry,
    resolve_confined_registry_path,
    validate_evaluation_metrics,
)

logger = logging.getLogger(__name__)

ARTIFACT_FILENAMES: dict[str, str] = {
    "english": "english_detector.joblib",
    "bangla": "bangla_detector.joblib",
    "mixed": "mixed_detector.joblib",
}
MANIFEST_FILENAME = "model_manifest.json"
EVALUATION_FILENAME = "evaluation_report.json"


class BaseTextDetectionModelProvider(ABC):
    """Pluggable interface for AI text detection model providers."""

    @abstractmethod
    def get_language_status(self, language: str) -> dict[str, Any]:
        """Return availability, training, and evaluation metadata for `language`."""

    @abstractmethod
    def get_health_summary(self) -> dict[str, Any]:
        """Return aggregate health across all supported languages."""

    @abstractmethod
    def predict(
        self,
        language: str,
        normalized_text: str,
        *,
        include_contributions: bool = True,
    ) -> dict[str, Any] | None:
        """Run inference ONLY when `language` has a verified, trained, and evaluated model."""


def _compute_file_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(65_536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_confined_artifact(model_dir: Path, filename: str) -> Path:
    """Ensure model artifact lookup never escapes `model_dir` or follows external symlinks."""
    root = model_dir.resolve()
    raw_target = root / filename
    if raw_target.exists() and raw_target.is_symlink():
        raise ValueError("Symlinked model artifacts are not permitted.")
    resolved = raw_target.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Model artifact path escapes configured model directory.")
    return resolved


def _read_json_if_valid(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to parse JSON metadata in %s (%s).", path.name, type(exc).__name__)
        return None


def _read_json_strict(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read an optional JSON file strictly; fail closed if present on disk but malformed."""
    if not path.exists():
        return None, None
    if not path.is_file():
        return None, f"Metadata path '{path.name}' is not a regular file."
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Corrupted JSON metadata in %s (%s).", path.name, type(exc).__name__)
        return None, f"Invalid or corrupted {path.name} metadata."
    if not isinstance(data, dict):
        return None, f"Invalid top-level structure in {path.name}."
    return data, None


def _validate_fitted_bundle(loaded: dict[str, Any], track: str) -> str | None:
    """Verify estimator and optional calibrator inside deserialized bundle are genuinely fitted."""
    if not isinstance(loaded, dict) or "base_pipeline" not in loaded or loaded.get("language") != track:
        return f"Invalid model bundle structure for '{track}'."
    try:
        check_is_fitted(loaded["base_pipeline"])
        if loaded.get("is_calibrated"):
            cal_model = loaded.get("calibrated_model")
            if cal_model is None:
                return f"Calibrated model bundle for '{track}' is missing its calibrator."
            check_is_fitted(cal_model)
    except Exception:
        return f"Model estimator in '{track}' bundle is not fitted."
    return None


class LocalJoblibModelProvider(BaseTextDetectionModelProvider):
    """Loads local CPU-friendly scikit-learn `.joblib` bundles confined to `model_dir`."""

    def __init__(self, model_dir: Path):
        self.model_dir = model_dir.resolve()
        self._bundle_cache: dict[str, tuple[tuple[str, str], dict[str, Any]]] = {}

    def _load_registry(self) -> dict[str, Any]:
        try:
            return load_model_registry(self.model_dir)
        except ValueError as exc:
            return {
                "entries": [],
                "active_models": {},
                "unavailable_languages": {},
                "load_error": str(exc),
            }

    @staticmethod
    def _active_entry(registry: dict[str, Any], language: str) -> dict[str, Any] | None:
        active_id = registry.get("active_models", {}).get(language)
        return next(
            (entry for entry in registry.get("entries", []) if entry.get("entry_id") == active_id),
            None,
        )

    def _load_manifest_checked(self) -> tuple[dict[str, Any] | None, str | None]:
        try:
            path = _resolve_confined_artifact(self.model_dir, MANIFEST_FILENAME)
        except ValueError as exc:
            return None, str(exc)
        return _read_json_strict(path)

    def _load_manifest(self) -> dict[str, Any] | None:
        manifest, _err = self._load_manifest_checked()
        return manifest

    def _load_evaluation_report(self) -> dict[str, Any] | None:
        try:
            path = _resolve_confined_artifact(self.model_dir, EVALUATION_FILENAME)
        except ValueError:
            return None
        return _read_json_if_valid(path)

    def _select_model_track(self, language: str) -> str | None:
        """Map detected language to its dedicated model track."""
        if language in ARTIFACT_FILENAMES:
            return language
        return None

    def load_bundle(self, language: str) -> tuple[dict[str, Any] | None, str | None]:
        """Safely load and validate a `.joblib` bundle for `language`."""
        track = self._select_model_track(language)
        if track is None:
            return None, f"Unsupported language track '{language}'."

        filename = ARTIFACT_FILENAMES[track]
        registry = self._load_registry()
        if registry.get("load_error"):
            return None, registry["load_error"]

        manifest, manifest_error = self._load_manifest_checked()
        if manifest_error:
            return None, manifest_error

        active_reg = self._active_entry(registry, track)
        if track in registry.get("active_models", {}) and active_reg is None:
            return None, "Active model registry entry is missing."
        if track in registry.get("unavailable_languages", {}) and active_reg is None:
            return None, None

        try:
            artifact_path = _resolve_confined_artifact(self.model_dir, filename)
            if active_reg and active_reg.get("relative_artifact_path"):
                artifact_path = resolve_confined_registry_path(
                    self.model_dir, str(active_reg["relative_artifact_path"])
                )
        except ValueError as exc:
            return None, str(exc)

        if not artifact_path.is_file():
            if active_reg is not None:
                return None, f"Registered model artifact file is missing for '{track}'."
            return None, None

        # Cross-verify model_registry.json and model_manifest.json whenever both exist
        manifest_entry: dict[str, Any] | None = None
        if manifest is not None:
            models_map = manifest.get("models")
            if models_map is not None and not isinstance(models_map, dict):
                return None, "Invalid 'models' mapping in model_manifest.json."
            if isinstance(models_map, dict) and track in models_map:
                raw_entry = models_map.get(track)
                if not isinstance(raw_entry, dict):
                    return None, f"Invalid manifest entry for '{track}'."
                manifest_entry = raw_entry

        if active_reg and manifest_entry:
            if (
                manifest_entry.get("sha256") != active_reg.get("sha256_checksum")
                or (
                    manifest_entry.get("model_version")
                    and manifest_entry.get("model_version") != active_reg.get("model_version")
                )
                or (
                    manifest_entry.get("dataset_version")
                    and manifest_entry.get("dataset_version") != active_reg.get("dataset_version")
                )
            ):
                return None, f"Model manifest metadata does not match registry for '{track}'."

        # Mandatory SHA-256 verification before any joblib deserialization
        expected_sha: str | None = None
        if active_reg and active_reg.get("sha256_checksum"):
            expected_sha = str(active_reg["sha256_checksum"])
        elif manifest_entry and manifest_entry.get("sha256"):
            expected_sha = str(manifest_entry["sha256"])

        if not expected_sha:
            return None, f"Model artifact has no trusted SHA-256 checksum for '{track}'."
        try:
            actual_sha = _compute_file_sha256(artifact_path)
            if actual_sha != expected_sha:
                logger.error("Checksum mismatch on %s; refusing to load artifact.", artifact_path.name)
                return None, f"Model artifact integrity check failed for '{track}'."
            # Reject stale/tampered deployment aliases even though the versioned registry file is authoritative.
            alias_path = _resolve_confined_artifact(self.model_dir, filename)
            if (
                active_reg
                and alias_path.is_file()
                and alias_path != artifact_path
                and _compute_file_sha256(alias_path) != expected_sha
            ):
                return None, f"Model deployment alias integrity check failed for '{track}'."
        except (OSError, ValueError):
            return None, f"Model artifact integrity check failed for '{track}'."

        cache_key = (str(artifact_path), actual_sha)
        cached = self._bundle_cache.get(track)
        if cached is not None and cached[0] == cache_key:
            loaded = cached[1]
        else:
            try:
                loaded = joblib.load(artifact_path)
            except Exception as exc:
                logger.error("Failed to load model artifact %s (%s).", filename, type(exc).__name__)
                return None, f"Corrupted or incompatible model artifact for '{track}'."

        fit_error = _validate_fitted_bundle(loaded, track)
        if fit_error:
            return None, fit_error

        if active_reg:
            summary = loaded.get("training_summary") or {}
            calibration = active_reg.get("calibration_status") or {}
            if (
                active_reg.get("supported_language") != track
                or loaded.get("model_version") != active_reg.get("model_version")
                or loaded.get("model_name") != active_reg.get("model_name")
                or summary.get("dataset_version") != active_reg.get("dataset_version")
                or loaded.get("is_calibrated") != calibration.get("is_calibrated")
                or loaded.get("calibration_method") != calibration.get("method")
            ):
                return None, f"Model bundle metadata does not match registry for '{track}'."

        self._bundle_cache[track] = (cache_key, loaded)
        return loaded, None

    def get_language_status(self, language: str) -> dict[str, Any]:
        """Inspect training, registry/manifest integrity, and held-out evaluation status for a language track."""
        bundle, load_error = self.load_bundle(language)
        eval_report = self._load_evaluation_report()
        registry = self._load_registry()
        manifest, manifest_error = self._load_manifest_checked()
        active_reg = self._active_entry(registry, language)
        unavail_info = registry.get("unavailable_languages", {}).get(language)

        if bundle is None:
            gap_reason = (
                unavail_info.get("reason")
                if isinstance(unavail_info, dict) and unavail_info.get("reason")
                else None
            )
            return {
                "language": language,
                "available": False,
                "predict_ready": False,
                "integrity_verified": False,
                "manifest_verified": manifest is not None and manifest_error is None,
                "model_name": f"{MODEL_ARCHITECTURE_NAME}_{language}",
                "model_version": None,
                "dataset_version": (
                    unavail_info.get("dataset_version")
                    if isinstance(unavail_info, dict)
                    else None
                ),
                "training_date": None,
                "sha256_checksum": None,
                "is_calibrated": False,
                "calibration_method": None,
                "calibration_status": {
                    "is_calibrated": False,
                    "method": None,
                    "note": "Model unavailable for this language.",
                },
                "training_status": "untrained" if load_error is None else "load_failed",
                "evaluation_status": "model_unavailable",
                "evaluation_metrics": None,
                "message": (
                    load_error
                    or gap_reason
                    or f"No trained '{language}' classifier artifact is currently installed. "
                    f"AI authorship detection cannot currently be performed for {language}."
                ),
            }

        lang_eval = None
        eval_complete = False
        candidates = []
        if eval_report and isinstance(eval_report.get("languages"), dict):
            candidates.append(eval_report["languages"].get(language))
        if active_reg:
            candidates.append(active_reg.get("evaluation_metrics"))
            for candidate_eval in candidates:
                try:
                    validate_evaluation_metrics(candidate_eval, active_reg)
                except (ValueError, TypeError, KeyError):
                    continue
                lang_eval = candidate_eval
                eval_complete = True
                break

        eval_status = (
            "trained_and_evaluated"
            if eval_complete
            else "loaded_evaluation_incomplete"
        )
        train_summary = bundle.get("training_summary") or {}
        is_cal = bool(bundle.get("is_calibrated"))
        cal_method = bundle.get("calibration_method")
        manifest_has_track = bool(
            manifest
            and isinstance(manifest.get("models"), dict)
            and language in manifest["models"]
        )
        return {
            "language": language,
            "available": True,
            "predict_ready": eval_complete,
            "integrity_verified": True,
            "manifest_verified": manifest_has_track and manifest_error is None,
            "model_name": bundle.get("model_name", f"{MODEL_ARCHITECTURE_NAME}_{language}"),
            "model_version": bundle.get("model_version", DEFAULT_MODEL_VERSION),
            "dataset_version": (
                active_reg.get("dataset_version")
                if active_reg
                else train_summary.get("dataset_version")
            ),
            "training_date": (
                active_reg.get("training_date")
                if active_reg
                else train_summary.get("trained_at")
            ),
            "sha256_checksum": active_reg.get("sha256_checksum") if active_reg else None,
            "is_calibrated": is_cal,
            "calibration_method": cal_method,
            "calibration_status": (
                active_reg.get("calibration_status")
                if active_reg and isinstance(active_reg.get("calibration_status"), dict)
                else {
                    "is_calibrated": is_cal,
                    "method": cal_method,
                    "note": bundle.get("calibration_note"),
                }
            ),
            "training_status": "trained",
            "evaluation_status": eval_status,
            "training_summary": train_summary,
            "evaluation_metrics": lang_eval,
            "message": (
                f"Trained '{language}' model loaded, SHA-256 verified, and validated against held-out test metrics."
                if eval_complete
                else (
                    f"Trained '{language}' model is loaded, but independent held-out evaluation is incomplete; "
                    "ML predictions are withheld until evaluation is verified."
                )
            ),
        }

    def get_health_summary(self) -> dict[str, Any]:
        """Aggregate model readiness across `english`, `bangla`, and `mixed`."""
        per_language = {
            lang: self.get_language_status(lang) for lang in SUPPORTED_MODEL_LANGUAGES
        }
        available_langs = [
            lang for lang, info in per_language.items() if info["available"]
        ]
        evaluated_langs = [
            lang
            for lang, info in per_language.items()
            if info["evaluation_status"] == "trained_and_evaluated"
        ]

        manifest, manifest_error = self._load_manifest_checked()
        eval_report = self._load_evaluation_report()
        registry = self._load_registry()
        integrity_failures = [
            lang
            for lang, info in per_language.items()
            if info.get("training_status") == "load_failed"
        ]

        versions = [
            info["model_version"]
            for info in per_language.values()
            if info.get("model_version")
        ]
        active_version = (
            versions[0]
            if versions
            else (manifest.get("model_version") if manifest else None)
        )
        dataset_versions = [
            info["dataset_version"]
            for info in per_language.values()
            if info.get("dataset_version")
        ]
        active_dataset_version = dataset_versions[0] if dataset_versions else None

        if not available_langs:
            overall_training = "load_failed" if integrity_failures else "untrained"
            overall_eval = "model_unavailable"
        elif len(evaluated_langs) == len(available_langs):
            overall_training = (
                "trained"
                if len(available_langs) == len(SUPPORTED_MODEL_LANGUAGES)
                else "partially_trained"
            )
            overall_eval = "trained_and_evaluated"
        else:
            overall_training = "trained"
            overall_eval = "loaded_evaluation_incomplete"

        return {
            "model_available": len(evaluated_langs) > 0,
            "loaded_artifact_languages": available_langs,
            "architecture": MODEL_ARCHITECTURE_NAME,
            "model_version": active_version,
            "dataset_version": active_dataset_version,
            "registry_entry_count": len(registry.get("entries", [])),
            "registry_healthy": registry.get("load_error") is None,
            "manifest_present": manifest is not None,
            "manifest_healthy": manifest_error is None,
            "integrity_healthy": len(integrity_failures) == 0
            and registry.get("load_error") is None
            and manifest_error is None,
            "supported_languages": list(SUPPORTED_MODEL_LANGUAGES),
            "available_model_languages": evaluated_langs,
            "evaluated_model_languages": evaluated_langs,
            "training_status": overall_training,
            "evaluation_status": overall_eval,
            "evaluation_date": eval_report.get("evaluated_at") if eval_report else None,
            "feature_extraction_status": "ready",
            "per_language_models": per_language,
        }

    def predict(
        self,
        language: str,
        normalized_text: str,
        *,
        include_contributions: bool = True,
    ) -> dict[str, Any] | None:
        """Execute prediction ONLY when `language` is SHA-256 verified, trained, AND evaluated."""
        status_info = self.get_language_status(language)
        if (
            not status_info.get("available")
            or status_info.get("evaluation_status") != "trained_and_evaluated"
        ):
            return None

        bundle, _err = self.load_bundle(language)
        if bundle is None:
            return None

        t0 = time.perf_counter()
        prediction = predict_with_bundle(
            bundle,
            normalized_text,
            include_contributions=include_contributions,
        )
        infer_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        prediction["evaluation_status"] = status_info["evaluation_status"]
        prediction["dataset_version"] = status_info.get("dataset_version")
        prediction["artifact_sha256"] = status_info.get("sha256_checksum")
        prediction["evaluation_metrics"] = status_info.get("evaluation_metrics")
        prediction["inference_latency_ms"] = infer_ms
        return prediction


def get_default_model_provider(
    settings: Settings | None = None,
    model_dir: Path | None = None,
) -> LocalJoblibModelProvider:
    """Instantiate a `LocalJoblibModelProvider` for the configured Phase 7 model directory."""
    cfg = settings if settings is not None else get_settings()
    target_dir = model_dir if model_dir is not None else cfg.resolved_text_detection_model_dir
    return LocalJoblibModelProvider(target_dir)
