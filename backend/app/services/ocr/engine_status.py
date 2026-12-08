"""Tesseract binary discovery, traineddata verification, and OCR engine health reporting."""

from pathlib import Path
import shutil
import subprocess

from app.config import Settings, get_settings
from app.services.ocr.handwriting_provider import get_handwriting_provider_status

MIN_TRAINEDDATA_BYTES = 100_000


class OCREngineUnavailableError(RuntimeError):
    """Raised when the Tesseract binary or required traineddata models are unavailable."""


def resolve_tesseract_binary(settings: Settings | None = None) -> str | None:
    """Resolve the Tesseract executable via TESSERACT_CMD or `shutil.which` without hardcoding paths."""
    cfg = settings if settings is not None else get_settings()
    explicit = cfg.tesseract_cmd.strip()
    if explicit:
        explicit_path = Path(explicit).expanduser()
        if explicit_path.is_file():
            return str(explicit_path)
        return shutil.which(explicit)

    return shutil.which("tesseract")


def get_tesseract_version(binary_path: str) -> str | None:
    """Read the version string from `tesseract --version`."""
    try:
        completed = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if completed.returncode != 0:
            return None
        first_line = (completed.stdout or completed.stderr).strip().splitlines()[0]
        parts = first_line.split()
        return parts[1] if len(parts) >= 2 else first_line
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def inspect_tessdata_models(tessdata_dir: Path) -> dict[str, bool]:
    """Verify whether valid `eng.traineddata`, `ben.traineddata`, and `osd.traineddata` files exist."""
    results: dict[str, bool] = {}
    for code in ("eng", "ben", "osd"):
        model_file = tessdata_dir / f"{code}.traineddata"
        results[code] = (
            model_file.is_file() and model_file.stat().st_size >= MIN_TRAINEDDATA_BYTES
        )
    return results


def get_ocr_engine_health(settings: Settings | None = None) -> dict:
    """Return comprehensive health status for Tesseract, language packs, and handwriting adapter."""
    cfg = settings if settings is not None else get_settings()
    binary_path = resolve_tesseract_binary(cfg)
    tesseract_available = binary_path is not None
    version = get_tesseract_version(binary_path) if binary_path else None

    tessdata_dir = cfg.resolved_tessdata_dir
    models = inspect_tessdata_models(tessdata_dir)
    supported_langs = [code for code in ("ben", "eng", "osd") if models.get(code)]

    handwriting_status = get_handwriting_provider_status(cfg)
    ready = bool(tesseract_available and models["ben"] and models["eng"])

    return {
        "ready": ready,
        "tesseract_available": tesseract_available,
        "tesseract_version": version,
        "bengali_model_available": models["ben"],
        "english_model_available": models["eng"],
        "osd_model_available": models["osd"],
        "supported_languages": supported_langs,
        "tessdata_variant": f"tessdata_{cfg.tessdata_variant}",
        "handwriting": handwriting_status,
    }
