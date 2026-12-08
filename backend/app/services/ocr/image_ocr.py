"""Non-destructive OpenCV + Pillow OCR image preparation and Tesseract execution."""

from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import Settings, get_settings
from app.services.ocr.tesseract_provider import run_tesseract_ocr


class OCRInputError(ValueError):
    """Raised when an image or document cannot be decoded for OCR."""


def _estimate_skew_angle(gray: np.ndarray) -> float:
    """Estimate small document skew angle in degrees without aggressive rotation."""
    inverted = cv2.bitwise_not(gray)
    _, thresh = cv2.threshold(
        inverted, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU
    )
    coords = cv2.findNonZero(thresh)
    if coords is None or len(coords) < 150:
        return 0.0

    angle = cv2.minAreaRect(coords)[-1]
    if angle < -45:
        angle = 90 + angle
    elif angle > 45:
        angle = angle - 90

    if 0.5 <= abs(angle) <= 10.0:
        return float(angle)
    return 0.0


def prepare_image_for_ocr(
    pil_img: Image.Image,
) -> tuple[Image.Image, float, float, int, int]:
    """Prepare an in-memory grayscale high-contrast image for LSTM OCR while tracking scale."""
    transposed = ImageOps.exif_transpose(pil_img)
    rgb = transposed.convert("RGB")
    orig_w, orig_h = rgb.size
    if orig_w <= 0 or orig_h <= 0:
        raise OCRInputError("Image has invalid zero dimensions.")

    arr = np.array(rgb)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)

    scale = 1.0
    if min(orig_w, orig_h) < 750 and max(orig_w, orig_h) < 2200:
        scale = 2.0
        gray = cv2.resize(
            gray,
            (int(orig_w * scale), int(orig_h * scale)),
            interpolation=cv2.INTER_CUBIC,
        )

    # Gentle edge-preserving denoise + CLAHE contrast normalization
    # (preserves thin Bangla vowel matras and conjunct strokes for LSTM OCR)
    denoised = cv2.fastNlMeansDenoising(gray, None, h=7, templateWindowSize=7, searchWindowSize=21)
    clahe = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    skew_deg = _estimate_skew_angle(enhanced)
    if abs(skew_deg) >= 0.5:
        h, w = enhanced.shape[:2]
        center = (w // 2, h // 2)
        rot_matrix = cv2.getRotationMatrix2D(center, skew_deg, 1.0)
        enhanced = cv2.warpAffine(
            enhanced,
            rot_matrix,
            (w, h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )

    prepared_pil = Image.fromarray(enhanced)
    return prepared_pil, scale, scale, orig_w, orig_h


def run_ocr_on_pil_image(
    pil_img: Image.Image,
    page_number: int = 1,
    language: str = "auto",
    settings: Settings | None = None,
) -> dict:
    """Preprocess an in-memory PIL image and run Tesseract OCR."""
    prepared_pil, scale_x, scale_y, orig_w, orig_h = prepare_image_for_ocr(pil_img)
    result = run_tesseract_ocr(
        pil_image=prepared_pil,
        language=language,
        scale_x=scale_x,
        scale_y=scale_y,
        original_width=orig_w,
        original_height=orig_h,
        settings=settings,
    )
    result["page_number"] = page_number
    return result


def run_ocr_on_image_file(
    image_path: Path,
    language: str = "auto",
    settings: Settings | None = None,
) -> list[dict]:
    """Load an image file safely from disk without modifying it and return a 1-page OCR list."""
    cfg = settings if settings is not None else get_settings()
    try:
        raw_bytes = image_path.read_bytes()
        with Image.open(BytesIO(raw_bytes)) as img:
            page_result = run_ocr_on_pil_image(
                pil_img=img,
                page_number=1,
                language=language,
                settings=cfg,
            )
            return [page_result]
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise OCRInputError(f"Unable to read image for OCR: {exc}") from exc
