"""Wrapper around Tesseract 5 (`pytesseract`) for Bangla, English, and Mixed printed OCR."""

from collections import OrderedDict
import shlex
import time

from PIL import Image
import pytesseract
from pytesseract import Output

from app.config import Settings, get_settings
from app.services.ocr.engine_status import (
    OCREngineUnavailableError,
    get_tesseract_version,
    inspect_tessdata_models,
    resolve_tesseract_binary,
)
from app.services.ocr.text_normalizer import (
    count_words,
    detect_script_distribution,
    normalize_ocr_text,
)

LANGUAGE_MAP: dict[str, tuple[str, tuple[str, ...]]] = {
    "auto": ("ben+eng", ("ben", "eng")),
    "mixed": ("ben+eng", ("ben", "eng")),
    "ben+eng": ("ben+eng", ("ben", "eng")),
    "bn": ("ben", ("ben",)),
    "ben": ("ben", ("ben",)),
    "bangla": ("ben", ("ben",)),
    "en": ("eng", ("eng",)),
    "eng": ("eng", ("eng",)),
    "english": ("eng", ("eng",)),
}


def classify_confidence_band(mean_confidence: float | None) -> str | None:
    """Translate raw Tesseract word confidence into a non-probabilistic quality band."""
    if mean_confidence is None:
        return None
    if mean_confidence >= 80.0:
        return "Higher OCR confidence"
    if mean_confidence >= 60.0:
        return "Moderate OCR confidence"
    return "Low OCR confidence"


def resolve_tesseract_language(language_option: str) -> tuple[str, tuple[str, ...]]:
    """Map user language choice (`auto`, `bn`, `en`) to Tesseract language string and required files."""
    normalized = (language_option or "auto").strip().lower()
    if normalized not in LANGUAGE_MAP:
        raise ValueError(
            f"Unsupported OCR language '{language_option}'. Choose 'auto', 'bn' (Bangla), or 'en' (English)."
        )
    return LANGUAGE_MAP[normalized]


def run_tesseract_ocr(
    pil_image: Image.Image,
    language: str = "auto",
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    original_width: int | None = None,
    original_height: int | None = None,
    settings: Settings | None = None,
) -> dict:
    """Execute Tesseract on a PIL image and extract text, bounding boxes, confidences, and warnings."""
    cfg = settings if settings is not None else get_settings()
    tess_lang, required_models = resolve_tesseract_language(language)

    binary_path = resolve_tesseract_binary(cfg)
    if not binary_path:
        raise OCREngineUnavailableError(
            "Tesseract OCR binary is not installed or not found on PATH. Install Tesseract (`brew install tesseract`) or set TESSERACT_CMD."
        )

    tessdata_dir = cfg.resolved_tessdata_dir
    available_models = inspect_tessdata_models(tessdata_dir)
    missing = [code for code in required_models if not available_models.get(code)]
    if missing:
        missing_str = ", ".join(f"{code}.traineddata" for code in missing)
        raise OCREngineUnavailableError(
            f"Required Tesseract language model(s) missing ({missing_str}) in '{tessdata_dir.name}'. Run `./backend/scripts/setup_ocr_models.sh`."
        )

    pytesseract.pytesseract.tesseract_cmd = binary_path
    engine_version = get_tesseract_version(binary_path) or "5.x"

    quoted_dir = shlex.quote(str(tessdata_dir))
    tess_config = f"--tessdata-dir {quoted_dir} --oem 1 --psm 3"

    started = time.perf_counter()
    tsv = pytesseract.image_to_data(
        pil_image,
        lang=tess_lang,
        config=tess_config,
        output_type=Output.DICT,
        timeout=45,
    )
    elapsed_ms = int(round((time.perf_counter() - started) * 1000))

    num_rows = len(tsv.get("text", []))
    paragraphs: OrderedDict[tuple[int, int], OrderedDict[int, list[tuple[str, float]]]] = (
        OrderedDict()
    )
    blocks: list[dict] = []
    confidences: list[float] = []
    truncated_blocks = False
    max_blocks = cfg.ocr_max_blocks_per_page

    page_w = original_width if original_width is not None else pil_image.width
    page_h = original_height if original_height is not None else pil_image.height

    for idx in range(num_rows):
        level = int(tsv["level"][idx])
        raw_word = str(tsv["text"][idx] or "").strip()
        if level != 5 or not raw_word:
            continue

        try:
            conf_val = float(tsv["conf"][idx])
        except (TypeError, ValueError):
            conf_val = -1.0

        word_norm = normalize_ocr_text(raw_word)
        if not word_norm:
            continue

        block_num = int(tsv["block_num"][idx])
        par_num = int(tsv["par_num"][idx])
        line_num = int(tsv["line_num"][idx])

        par_key = (block_num, par_num)
        if par_key not in paragraphs:
            paragraphs[par_key] = OrderedDict()
        if line_num not in paragraphs[par_key]:
            paragraphs[par_key][line_num] = []
        paragraphs[par_key][line_num].append((word_norm, conf_val))

        if conf_val >= 0.0:
            confidences.append(conf_val)

        if len(blocks) < max_blocks:
            left = max(0, int(round(int(tsv["left"][idx]) / scale_x)))
            top = max(0, int(round(int(tsv["top"][idx]) / scale_y)))
            width = max(1, int(round(int(tsv["width"][idx]) / scale_x)))
            height = max(1, int(round(int(tsv["height"][idx]) / scale_y)))
            blocks.append(
                {
                    "text": word_norm,
                    "bbox": {
                        "x": left,
                        "y": top,
                        "width": width,
                        "height": height,
                    },
                    "confidence": round(conf_val, 2) if conf_val >= 0.0 else None,
                    "block_num": block_num,
                    "par_num": par_num,
                    "line_num": line_num,
                }
            )
        else:
            truncated_blocks = True

    paragraph_strings: list[str] = []
    low_quality_lines: list[dict] = []

    for (b_num, p_num), lines_map in paragraphs.items():
        line_strings: list[str] = []
        for l_num, word_items in lines_map.items():
            line_text = " ".join(w for w, _c in word_items)
            line_strings.append(line_text)

            valid_line_confs = [c for _w, c in word_items if c >= 0.0]
            if valid_line_confs:
                line_mean = sum(valid_line_confs) / len(valid_line_confs)
                if line_mean < 60.0 and len(low_quality_lines) < 25:
                    low_quality_lines.append(
                        {
                            "block_num": b_num,
                            "par_num": p_num,
                            "line_num": l_num,
                            "mean_confidence": round(line_mean, 2),
                            "text": line_text[:160],
                        }
                    )
        if line_strings:
            paragraph_strings.append("\n".join(line_strings))

    extracted_text = normalize_ocr_text("\n\n".join(paragraph_strings))
    word_total = count_words(extracted_text)
    mean_conf = (
        round(sum(confidences) / len(confidences), 2) if confidences else None
    )
    conf_band = classify_confidence_band(mean_conf)
    script_info = detect_script_distribution(extracted_text)

    warnings: list[str] = []
    if word_total == 0:
        warnings.append(
            "No readable printed text was detected on this page (page may be blank, low-contrast, or handwritten)."
        )
    elif mean_conf is not None and mean_conf < 60.0:
        warnings.append(
            f"Low OCR confidence ({mean_conf:.1f}): text may be blurry, skewed, low-resolution, or handwritten. Verify extracted text manually."
        )
    elif mean_conf is not None and mean_conf < 75.0:
        warnings.append(
            f"Moderate OCR confidence ({mean_conf:.1f}): review numerals and Bangla conjuncts carefully."
        )

    if low_quality_lines:
        warnings.append(
            f"{len(low_quality_lines)} line(s) returned low word confidence (< 60)."
        )

    if truncated_blocks:
        warnings.append(
            f"Bounding box list capped at {max_blocks} words to keep database records compact."
        )

    return {
        "extraction_method": "tesseract_ocr",
        "engine": "tesseract",
        "engine_version": engine_version,
        "language_requested": tess_lang,
        "language_detected": script_info["code"],
        "script_label": script_info["label"],
        "extracted_text": extracted_text,
        "word_count": word_total,
        "mean_word_confidence": mean_conf,
        "confidence_band": conf_band,
        "confidence_type": "raw_tesseract_word_confidence" if mean_conf is not None else None,
        "blocks": blocks,
        "low_quality_lines": low_quality_lines,
        "page_width": page_w,
        "page_height": page_h,
        "processing_time_ms": elapsed_ms,
        "warnings": warnings,
    }
