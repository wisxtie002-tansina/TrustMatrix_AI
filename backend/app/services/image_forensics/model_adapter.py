"""Optional pretrained forensic ONNX model adapter and verified candidate investigation registry.

Fails closed (`available=False`) when no verified, permissively licensed, SHA-256-checked,
and locally validated forensic model bundle is installed under `backend/models/image_forensics/`.
Never downloads unverified third-party weights at runtime and never claims unvalidated accuracy.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT, Settings, get_settings
from app.services.image_forensics.evidence_builder import build_image_evidence

DEFAULT_IMAGE_MODEL_DIR = PROJECT_ROOT / "backend" / "models" / "image_forensics"
MANIFEST_FILENAME = "model_manifest.json"

AUDITED_PRETRAINED_CANDIDATES: tuple[dict[str, Any], ...] = (
    {
        "candidate_id": "trufor_noiseprint_pp",
        "source": "alastorid/TruFor-* / grip-unina/TruFor (CVPR 2023)",
        "license": "Non-commercial research license (LICENSE_CMX.txt / custom terms)",
        "runtime_compatible": False,
        "evaluation_evidence": "Published on CASIA/IMD2020/Columbia benchmarks, but license restricts commercial/general integration and official weights lack verified ONNX exports.",
        "decision": "excluded_license_and_runtime",
    },
    {
        "candidate_id": "community_forensics_vit_onnx",
        "source": "buildborderless/CommunityForensics-DeepfakeDet-ViT (arXiv:2411.04125) via Red-had1911/deepfake-detector-onnx",
        "license": "MIT",
        "runtime_compatible": True,
        "evaluation_evidence": "Evaluated upstream on synthetic AI-image vs real photo benchmarks (CLIP 384x384 input); no pixel-level tamper localization and not locally validated on TrustMatrix document/camera/screenshot uploads.",
        "decision": "deferred_pending_local_domain_validation",
    },
    {
        "candidate_id": "haywoodsloan_ai_image_detector_swinv2_onnx",
        "source": "SoldadoXara/ai-image-detector-deploy-ONNX (base: haywoodsloan/ai-image-detector-deploy)",
        "license": "Apache-2.0",
        "runtime_compatible": True,
        "evaluation_evidence": "393 MB FP16 SwinV2 binary AI-vs-real classifier; targets general AI photography/art and lacks document/receipt splice localization or TrustMatrix calibration validation.",
        "decision": "deferred_large_artifact_and_domain_mismatch",
    },
    {
        "candidate_id": "deepfake_detector_v2_vit_onnx",
        "source": "onnx-community/Deep-Fake-Detector-v2-Model-ONNX / Vrunda113/deepfake-detector-onnx",
        "license": "Apache-2.0",
        "runtime_compatible": True,
        "evaluation_evidence": "Narrow portrait deepfake ViT classifier; upstream cards lack held-out confusion matrices/calibration diagnostics and report accuracy collapse under INT8 quantization.",
        "decision": "deferred_insufficient_validation_and_narrow_scope",
    },
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65_536):
            h.update(chunk)
    return h.hexdigest()


def get_pretrained_model_status(settings: Settings | None = None) -> dict[str, Any]:
    """Return transparent runtime, license, and SHA-256 verification status for pretrained image models."""
    cfg = settings if settings is not None else get_settings()
    try:
        import onnxruntime

        ort_available = True
        ort_version = str(getattr(onnxruntime, "__version__", "unknown"))
    except ImportError:  # pragma: no cover
        ort_available = False
        ort_version = None

    model_dir = DEFAULT_IMAGE_MODEL_DIR.resolve()
    manifest_path = model_dir / MANIFEST_FILENAME

    if not manifest_path.is_file() or manifest_path.is_symlink():
        return {
            "enabled": False,
            "available": False,
            "status": "deferred_no_verified_local_model",
            "onnxruntime_available": ort_available,
            "onnxruntime_version": ort_version,
            "model_id": None,
            "license": None,
            "sha256_verified": False,
            "audited_candidates": list(AUDITED_PRETRAINED_CANDIDATES),
            "message": (
                "No verified, locally validated pretrained image forensic ONNX model is installed. "
                "DSP analyzers (EXIF, ELA, noise residuals, copy-move, resampling) remain active without fabricated ML scores."
            ),
        }

    # If a local manifest is explicitly provisioned in the future, verify schema, license, eval, and SHA-256 strictly.
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        weights_rel = str(manifest.get("weights_file") or "")
        expected_sha = str(manifest.get("sha256") or "")
        weights_path = (model_dir / weights_rel).resolve()
        if (
            not weights_rel
            or not expected_sha
            or not weights_path.is_relative_to(model_dir)
            or weights_path.is_symlink()
            or not weights_path.is_file()
            or not manifest.get("evaluation_verified")
            or _sha256_file(weights_path) != expected_sha
        ):
            raise ValueError("Manifest integrity or local validation check incomplete.")
    except Exception:
        return {
            "enabled": False,
            "available": False,
            "status": "verification_failed",
            "onnxruntime_available": ort_available,
            "onnxruntime_version": ort_version,
            "model_id": None,
            "license": None,
            "sha256_verified": False,
            "audited_candidates": list(AUDITED_PRETRAINED_CANDIDATES),
            "message": "Local pretrained forensic manifest failed integrity or evaluation validation checks.",
        }

    # A verified manifest alone is not enough: no inference/pre-processing pipeline is wired into
    # `evaluate_pretrained_model_adapter`, so the adapter must stay fail-closed and never advertise
    # a usable model (or produce scores) until that pipeline and its validation exist.
    return {
        "enabled": False,
        "available": False,
        "status": "verified_manifest_inference_not_integrated",
        "onnxruntime_available": ort_available,
        "onnxruntime_version": ort_version,
        "model_id": manifest.get("model_id"),
        "license": manifest.get("license"),
        "sha256_verified": True,
        "audited_candidates": list(AUDITED_PRETRAINED_CANDIDATES),
        "message": (
            "A SHA-256-verified local model manifest is present, but no inference pipeline is integrated; "
            "no pretrained model scores are produced."
        ),
    }


def evaluate_pretrained_model_adapter(
    *,
    raw_bytes: bytes,  # noqa: ARG001 — preserved for pluggable future inference
    scan_id: str,
    run_id: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Check pretrained forensic model readiness and emit honest limitation evidence when unavailable."""
    status = get_pretrained_model_status(settings)
    ev = build_image_evidence(
        scan_id=scan_id,
        run_id=run_id,
        category="pretrained_model",
        severity="info",
        title="Pretrained deep forensic model deferred (not installed)",
        description=status["message"],
        observed_value=(
            f"status={status['status']}, onnxruntime={'yes' if status['onnxruntime_available'] else 'no'}, "
            f"audited_candidates={len(AUDITED_PRETRAINED_CANDIDATES)}"
        ),
        expected_context=(
            "Pretrained image classifiers are enabled only after permissive license audit, SHA-256 pinning, "
            "and held-out calibration/validation on target domains."
        ),
        reasoning=(
            "Withholding unvalidated external neural scores prevents misleading manipulation probabilities across "
            "camera captures, screenshots, and document photos."
        ),
        limitations=(
            "Classical DSP indicators (EXIF, ELA, noise, copy-move, resampling) analyze signal artifacts directly "
            "without learned neural semantic features."
        ),
        content_location="Model adapter registry",
    )
    return {"summary": status, "evidence": [ev]}
