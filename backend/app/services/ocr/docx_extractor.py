"""Native DOCX paragraph & table extraction (`python-docx`) with optional embedded image OCR."""

from io import BytesIO
from pathlib import Path
import time

import docx
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image

from app.config import Settings, get_settings
from app.services.ocr.engine_status import OCREngineUnavailableError
from app.services.ocr.image_ocr import OCRInputError, run_ocr_on_pil_image
from app.services.ocr.text_normalizer import (
    count_words,
    detect_script_distribution,
    normalize_ocr_text,
)

MAX_EMBEDDED_DOCX_IMAGES = 10


def _iter_docx_blocks(document: docx.document.Document):
    """Yield Paragraph and Table elements in document reading order."""
    body = document.element.body
    for child in body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield Table(child, document)


def extract_docx_file(
    docx_path: Path,
    language: str = "auto",
    force_ocr: bool = False,
    settings: Settings | None = None,
) -> list[dict]:
    """Extract native paragraph and table text from a DOCX file without inventing page numbers."""
    cfg = settings if settings is not None else get_settings()
    started = time.perf_counter()

    try:
        raw_bytes = docx_path.read_bytes()
        document = docx.Document(BytesIO(raw_bytes))
    except Exception as exc:
        raise OCRInputError("Corrupted or unreadable DOCX document.") from exc

    segments: list[str] = []
    for block in _iter_docx_blocks(document):
        if isinstance(block, Paragraph):
            para_text = block.text.strip()
            if para_text:
                segments.append(para_text)
        elif isinstance(block, Table):
            table_lines: list[str] = []
            for row in block.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    table_lines.append(" | ".join(cells))
            if table_lines:
                segments.append("\n".join(table_lines))

    extracted_text = normalize_ocr_text("\n\n".join(segments))
    elapsed_ms = int(round((time.perf_counter() - started) * 1000))

    # Inspect embedded raster images safely
    embedded_image_blobs: list[bytes] = []
    for rel in document.part.rels.values():
        if "image" in rel.reltype and not rel.is_external:
            content_type = getattr(rel.target_part, "content_type", "")
            if content_type in {"image/png", "image/jpeg", "image/jpg"}:
                embedded_image_blobs.append(rel.target_part.blob)

    warnings: list[str] = [
        "DOCX is a reflowable format without fixed page boundaries; text is presented as a single logical document unit."
    ]
    if embedded_image_blobs and not force_ocr and extracted_text:
        warnings.append(
            f"DOCX contains {len(embedded_image_blobs)} embedded image(s). Enable 'Force OCR on Embedded Images' to run OCR on embedded graphics."
        )

    script_info = detect_script_distribution(extracted_text)
    docx_version = getattr(docx, "__version__", "1.x")

    results: list[dict] = [
        {
            "page_number": 1,
            "extraction_method": "native_docx_text",
            "engine": "python-docx",
            "engine_version": str(docx_version),
            "language_requested": language,
            "language_detected": script_info["code"],
            "script_label": script_info["label"],
            "extracted_text": extracted_text,
            "word_count": count_words(extracted_text),
            "mean_word_confidence": None,
            "confidence_band": None,
            "confidence_type": None,
            "blocks": [],
            "low_quality_lines": [],
            "page_width": None,
            "page_height": None,
            "processing_time_ms": elapsed_ms,
            "warnings": warnings,
        }
    ]

    # Run safe OCR on embedded images when requested or when DOCX holds only scanned images
    should_ocr_embedded = bool(embedded_image_blobs) and (
        force_ocr or not extracted_text
    )
    if should_ocr_embedded:
        for idx, blob in enumerate(
            embedded_image_blobs[:MAX_EMBEDDED_DOCX_IMAGES], start=2
        ):
            try:
                with Image.open(BytesIO(blob)) as img:
                    img_ocr = run_ocr_on_pil_image(
                        pil_img=img,
                        page_number=idx,
                        language=language,
                        settings=cfg,
                    )
                    img_ocr["warnings"].insert(
                        0,
                        f"Extracted from embedded DOCX image #{idx - 1} via Tesseract OCR.",
                    )
                    results.append(img_ocr)
            except OCREngineUnavailableError:
                raise
            except Exception:
                warnings.append(
                    f"OCR failed for embedded DOCX image #{idx - 1}; its text is unavailable."
                )

    return results
