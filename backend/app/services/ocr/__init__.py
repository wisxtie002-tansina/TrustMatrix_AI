"""Modular Bangla & English OCR and native document text extraction package."""

from app.services.ocr.engine_status import (
    OCREngineUnavailableError,
    get_ocr_engine_health,
    resolve_tesseract_binary,
)
from app.services.ocr.handwriting_provider import (
    HandwritingNotConfiguredError,
    get_handwriting_provider_status,
)
from app.services.ocr.image_ocr import OCRInputError, run_ocr_on_image_file
from app.services.ocr.ocr_service import (
    ScanNotFoundForOCRError,
    UnsupportedScanTypeForOCRError,
    execute_scan_ocr,
    get_scan_ocr_results,
)
from app.services.ocr.pdf_ocr import PDFPageLimitError, process_pdf_file
from app.services.ocr.text_normalizer import (
    count_words,
    detect_script_distribution,
    normalize_ocr_text,
)

__all__ = [
    "HandwritingNotConfiguredError",
    "OCREngineUnavailableError",
    "OCRInputError",
    "PDFPageLimitError",
    "ScanNotFoundForOCRError",
    "UnsupportedScanTypeForOCRError",
    "count_words",
    "detect_script_distribution",
    "execute_scan_ocr",
    "get_handwriting_provider_status",
    "get_ocr_engine_health",
    "get_scan_ocr_results",
    "normalize_ocr_text",
    "process_pdf_file",
    "resolve_tesseract_binary",
    "run_ocr_on_image_file",
]
