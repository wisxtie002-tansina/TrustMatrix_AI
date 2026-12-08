"""Experimental handwriting OCR adapter interface (evaluated candidate: mhabrar/Orus-OCR-V0)."""

from pathlib import Path

from app.config import Settings, get_settings

CANDIDATE_MODEL_ID = "mhabrar/Orus-OCR-V0"
CANDIDATE_LICENSE = (
    "MIT License (Non-Commercial); upstream line detector (datalab-to/indra-ocr) "
    "uses modified OpenRAIL-M (research/non-commercial only)."
)
REQUIRED_ORUS_FILES: tuple[str, ...] = ("det.onnx", "orus_rec.onnx")


class HandwritingNotConfiguredError(RuntimeError):
    """Raised when experimental handwriting OCR is requested while disabled or unconfigured."""


def get_handwriting_provider_status(settings: Settings | None = None) -> dict:
    """Return accurate configuration and licensing status for the experimental handwriting adapter."""
    cfg = settings if settings is not None else get_settings()

    if not cfg.handwriting_ocr_enabled:
        return {
            "enabled": False,
            "available": False,
            "experimental": True,
            "provider": "orus_ocr_v0_adapter",
            "candidate_model": CANDIDATE_MODEL_ID,
            "license": CANDIDATE_LICENSE,
            "status": "not_configured",
            "message": "Handwriting OCR is experimental and not configured.",
        }

    model_dir: Path = cfg.handwriting_model_dir
    missing_files = [
        fname for fname in REQUIRED_ORUS_FILES if not (model_dir / fname).is_file()
    ]
    if missing_files:
        return {
            "enabled": True,
            "available": False,
            "experimental": True,
            "provider": "orus_ocr_v0_adapter",
            "candidate_model": CANDIDATE_MODEL_ID,
            "license": CANDIDATE_LICENSE,
            "status": "missing_models",
            "message": "Handwriting OCR is experimental and not configured.",
        }

    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return {
            "enabled": True,
            "available": False,
            "experimental": True,
            "provider": "orus_ocr_v0_adapter",
            "candidate_model": CANDIDATE_MODEL_ID,
            "license": CANDIDATE_LICENSE,
            "status": "missing_dependencies",
            "message": "Handwriting OCR is experimental and not configured.",
        }

    return {
        "enabled": True,
        "available": True,
        "experimental": True,
        "provider": "orus_ocr_v0_adapter",
        "candidate_model": CANDIDATE_MODEL_ID,
        "license": CANDIDATE_LICENSE,
        "status": "experimental_ready",
        "message": "Experimental handwriting adapter is enabled (non-commercial research use only).",
    }


def run_experimental_handwriting_ocr(
    _image_bytes: bytes, settings: Settings | None = None
) -> dict:
    """Guard experimental handwriting recognition so Tesseract is never misrepresented as handwriting OCR."""
    status = get_handwriting_provider_status(settings)
    if not status["available"]:
        raise HandwritingNotConfiguredError(
            "Handwriting OCR is experimental and not configured."
        )
    raise HandwritingNotConfiguredError(
        "Handwriting OCR is experimental and not configured."
    )
