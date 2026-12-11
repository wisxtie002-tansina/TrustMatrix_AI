"""Multi-page PDF processing: native digital text extraction and scanned-page OCR via PyMuPDF."""

import re
import time
from pathlib import Path

from PIL import Image
import pymupdf

from app.config import Settings, get_settings
from app.services.ocr.image_ocr import OCRInputError, run_ocr_on_pil_image
from app.services.ocr.text_normalizer import (
    count_words,
    detect_script_distribution,
    normalize_ocr_text,
)

MAX_RENDER_DIMENSION_PX = 4200


class PDFPageLimitError(ValueError):
    """Raised when a PDF exceeds the configured maximum page limit."""


def _compute_safe_dpi(page_rect: pymupdf.Rect, requested_dpi: int) -> int:
    """Cap rendering DPI on oversized page dimensions to prevent memory exhaustion."""
    width_pts = max(1.0, float(page_rect.width))
    height_pts = max(1.0, float(page_rect.height))
    max_pts = max(width_pts, height_pts)
    projected_px = (max_pts / 72.0) * requested_dpi
    if projected_px <= MAX_RENDER_DIMENSION_PX:
        return requested_dpi
    safe_dpi = int((MAX_RENDER_DIMENSION_PX * 72.0) / max_pts)
    if safe_dpi < 1:
        raise OCRInputError("PDF page dimensions exceed safe rendering limits.")
    return safe_dpi


def process_pdf_file(
    pdf_path: Path,
    language: str = "auto",
    force_ocr: bool = False,
    settings: Settings | None = None,
) -> list[dict]:
    """Process a PDF page by page using native digital extraction or Tesseract OCR for scanned pages."""
    cfg = settings if settings is not None else get_settings()

    try:
        pdf_bytes = pdf_path.read_bytes()
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise OCRInputError("Corrupted or unreadable PDF document.") from exc

    try:
        if doc.is_encrypted:
            raise OCRInputError(
                "Password-protected PDF files cannot be processed without decryption."
            )

        page_count = doc.page_count
        if page_count == 0:
            raise OCRInputError("PDF document contains zero pages.")

        if page_count > cfg.pdf_max_pages:
            raise PDFPageLimitError(
                f"PDF contains {page_count} pages, which exceeds the configured limit of {cfg.pdf_max_pages} pages."
            )

        pymupdf_version = getattr(pymupdf, "__version__", "2.x")
        results: list[dict] = []

        for page_index in range(page_count):
            page_number = page_index + 1
            started = time.perf_counter()
            page = doc.load_page(page_index)

            raw_native = page.get_text("text") or ""
            native_text = normalize_ocr_text(raw_native)
            non_ws_chars = len(re.sub(r"\s+", "", native_text))
            image_count = len(page.get_images(full=False))

            has_sufficient_native_text = non_ws_chars >= cfg.pdf_native_min_chars or (
                non_ws_chars >= 3 and image_count == 0
            )

            if not force_ocr and has_sufficient_native_text:
                elapsed_ms = int(round((time.perf_counter() - started) * 1000))
                script_info = detect_script_distribution(native_text)
                results.append(
                    {
                        "page_number": page_number,
                        "extraction_method": "native_pdf_text",
                        "engine": "pymupdf",
                        "engine_version": str(pymupdf_version),
                        "language_requested": language,
                        "language_detected": script_info["code"],
                        "script_label": script_info["label"],
                        "extracted_text": native_text,
                        "word_count": count_words(native_text),
                        "mean_word_confidence": None,
                        "confidence_band": None,
                        "confidence_type": None,
                        "blocks": [],
                        "low_quality_lines": [],
                        "page_width": int(round(page.rect.width)),
                        "page_height": int(round(page.rect.height)),
                        "processing_time_ms": elapsed_ms,
                        "warnings": [],
                    }
                )
                continue

            # Scanned / image-backed page (or force_ocr=True): render safely to RGB pixmap
            safe_dpi = _compute_safe_dpi(page.rect, cfg.pdf_ocr_dpi)
            pix = page.get_pixmap(dpi=safe_dpi, alpha=False)
            pil_page = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

            ocr_page = run_ocr_on_pil_image(
                pil_img=pil_page,
                page_number=page_number,
                language=language,
                settings=cfg,
            )

            # Compare with native PDF text when force_ocr ran on a hybrid/digital page
            if non_ws_chars > 0:
                ocr_words = ocr_page["word_count"]
                native_words = count_words(native_text)
                if abs(ocr_words - native_words) >= max(5, int(0.25 * max(native_words, 1))):
                    ocr_page["warnings"].append(
                        f"Text layer difference noted: native PDF text has {native_words} word(s) while rendered page OCR found {ocr_words} word(s)."
                    )

            results.append(ocr_page)

        return results
    finally:
        doc.close()
