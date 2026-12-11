"""Central Phase 7 AI Text Detection service persisted non-destructively to MongoDB `trustmatrix`."""

from datetime import datetime, timezone
from io import BytesIO
import logging
from pathlib import Path
import time
from typing import Any
import uuid

import docx
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
import pymupdf
from pymongo import DESCENDING
from pymongo.database import Database

from app.config import Settings, get_settings
from app.services.run_persistence import persist_run
from app.services.ocr.ocr_service import get_stored_ocr_pages
from app.services.file_processing import compute_sha256_bytes, resolve_safe_storage_path
from app.services.text_detection.calibration import (
    build_calibration_details,
    resolve_confidence_band,
)
from app.services.text_detection.explanation_engine import (
    build_standard_limitations,
    generate_explanations,
)
from app.services.text_detection.feature_extractor import extract_all_features
from app.services.text_detection.inference_monitor import (
    INFERENCE_MONITOR,
    SensitiveContentLogFilter,
)
from app.services.text_detection.model_provider import (
    BaseTextDetectionModelProvider,
    get_default_model_provider,
)
from app.services.text_detection.segment_analyzer import (
    analyze_document_segments,
    combine_document_and_segment_results,
)

logger = logging.getLogger(__name__)
if not any(isinstance(flt, SensitiveContentLogFilter) for flt in logger.filters):
    logger.addFilter(SensitiveContentLogFilter())

TEXT_DETECTION_MODULE_NAME = "ai_text_detection"
TEXT_DETECTION_ENGINE_VERSION = "1.0.0"
PROJECTION_NO_ID = {"_id": False}


class ScanNotFoundForTextDetectionError(LookupError):
    """Raised when `scan_id` or `detection_run_id` does not exist in MongoDB."""


class UnsupportedScanForTextDetectionError(ValueError):
    """Raised when AI text detection is requested on an unsupported scan type."""


class EmptyTextForDetectionError(ValueError):
    """Raised when no extractable or submitted text is available for analysis."""


class TextInputTooLargeError(ValueError):
    """Raised when input text exceeds the configured character limit."""


class UnsupportedLanguageTextError(ValueError):
    """Raised when submitted text contains no Bangla or English script or is dominated by unsupported scripts."""


def _extract_readonly_pdf_text(pdf_path: Path, max_pages: int) -> tuple[str, list[int], list[str]]:
    """Read native text streams from a stored PDF without modifying original file bytes."""
    warnings: list[str] = []
    try:
        pdf_bytes = pdf_path.read_bytes()
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise EmptyTextForDetectionError("Stored PDF document is corrupted or unreadable.") from exc

    try:
        if doc.is_encrypted:
            raise EmptyTextForDetectionError(
                "Password-protected PDF files cannot be read for AI text detection."
            )
        if doc.page_count == 0:
            raise EmptyTextForDetectionError("PDF document contains zero pages.")
        if doc.page_count > max_pages:
            raise TextInputTooLargeError(
                f"PDF contains {doc.page_count} pages, exceeding the configured limit of {max_pages} pages."
            )

        parts: list[str] = []
        used_pages: list[int] = []
        for idx in range(doc.page_count):
            page_text = (doc.load_page(idx).get_text("text") or "").strip()
            if page_text:
                parts.append(page_text)
                used_pages.append(idx + 1)

        if not parts:
            raise EmptyTextForDetectionError(
                "PDF contains no native digital text layer. Run OCR first to extract text from scanned pages."
            )
        return "\n\n".join(parts), used_pages, warnings
    finally:
        doc.close()


def _extract_readonly_docx_text(docx_path: Path) -> tuple[str, list[str]]:
    """Read native paragraphs and table cells from a stored DOCX without modifying original file bytes."""
    try:
        raw_bytes = docx_path.read_bytes()
        document = docx.Document(BytesIO(raw_bytes))
    except Exception as exc:
        raise EmptyTextForDetectionError("Stored DOCX document is corrupted or unreadable.") from exc

    blocks: list[str] = []
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, document).text.strip()
            if para:
                blocks.append(para)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, document)
            rows_txt: list[str] = []
            for row in tbl.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    rows_txt.append(" | ".join(cells))
            if rows_txt:
                blocks.append("\n".join(rows_txt))

    joined = "\n\n".join(blocks).strip()
    if not joined:
        raise EmptyTextForDetectionError(
            "DOCX contains no native paragraph or table text. Run OCR first if text is inside embedded images."
        )
    return joined, []


def resolve_scan_text_for_detection(
    db: Database,
    scan_id: str,
    *,
    text_source: str = "auto",
    ocr_page_numbers: list[int] | None = None,
    storage_root: Path,
    settings: Settings,
) -> dict[str, Any]:
    """Resolve exact preserved text for `scan_id` from pasted UTF-8 text, stored OCR, or native PDF/DOCX."""
    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForTextDetectionError(f"Scan '{scan_id}' not found.")

    input_type = scan.get("input_type")
    if input_type not in {"text", "document", "image"}:
        raise UnsupportedScanForTextDetectionError(
            f"AI text detection does not support scan input_type '{input_type}'."
        )

    file_doc = db["scan_files"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    warnings: list[str] = []

    # 1. Pasted / direct UTF-8 text scan
    if input_type == "text":
        if text_source not in {"auto", "stored_text"}:
            raise UnsupportedScanForTextDetectionError(
                f"Text source '{text_source}' is not applicable to a direct text scan."
            )
        if file_doc is None or not file_doc.get("relative_storage_path"):
            raise ScanNotFoundForTextDetectionError(
                f"No stored text record found for scan '{scan_id}'."
            )
        try:
            txt_path = resolve_safe_storage_path(
                storage_root, str(file_doc["relative_storage_path"])
            )
        except ValueError as exc:
            raise ScanNotFoundForTextDetectionError("Stored text path is invalid.") from exc
        if not txt_path.is_file():
            raise ScanNotFoundForTextDetectionError("Stored text file could not be found.")

        raw_bytes = txt_path.read_bytes()
        actual_sha = compute_sha256_bytes(raw_bytes)
        expected_sha = file_doc.get("sha256")
        if expected_sha and actual_sha != expected_sha:
            warnings.append("Warning: Stored UTF-8 file SHA-256 differed from initial intake digest.")

        raw_text = raw_bytes.decode("utf-8", errors="replace")
        return {
            "text": raw_text,
            "resolved_source": "stored_text",
            "selected_ocr_pages": [],
            "source_sha256": actual_sha,
            "warnings": warnings,
        }

    # 2. Document (PDF/DOCX) or Image scan: inspect stored `ocr_results` first when appropriate
    ocr_pages = get_stored_ocr_pages(db, scan_id, scan)

    if text_source == "ocr_results" or (text_source == "auto" and len(ocr_pages) > 0):
        if not ocr_pages:
            raise EmptyTextForDetectionError(
                "No stored OCR results exist for this scan. Run OCR first before selecting OCR output."
            )
        filtered_pages = ocr_pages
        if ocr_page_numbers:
            wanted = set(ocr_page_numbers)
            filtered_pages = [p for p in ocr_pages if int(p.get("page_number", 0)) in wanted]
            if not filtered_pages:
                raise EmptyTextForDetectionError(
                    "None of the requested OCR page numbers were found in stored OCR results."
                )

        text_chunks = [
            str(p.get("extracted_text", "")).strip()
            for p in filtered_pages
            if str(p.get("extracted_text", "")).strip()
        ]
        used_pages = [
            int(p["page_number"])
            for p in filtered_pages
            if str(p.get("extracted_text", "")).strip()
        ]
        if not text_chunks:
            raise EmptyTextForDetectionError(
                "Stored OCR pages contain no recognized text for AI text analysis."
            )

        methods = {str(p.get("extraction_method", "")) for p in filtered_pages}
        if methods == {"native_pdf_text"}:
            resolved_src = "native_pdf_text"
        elif methods == {"native_docx_text"}:
            resolved_src = "native_docx_text"
        else:
            resolved_src = "ocr_results"

        combined = "\n\n".join(text_chunks)
        return {
            "text": combined,
            "resolved_source": resolved_src,
            "selected_ocr_pages": used_pages,
            "source_sha256": compute_sha256_bytes(combined.encode("utf-8")),
            "warnings": warnings,
        }

    # 3. Direct native read-only extraction for PDF / DOCX when OCR has not been executed yet
    if input_type == "document" and file_doc is not None and text_source in {"auto", "native_document"}:
        ext = str(file_doc.get("extension") or "").lower()
        rel_path = str(file_doc.get("relative_storage_path") or "")
        try:
            doc_path = resolve_safe_storage_path(storage_root, rel_path)
        except ValueError as exc:
            raise ScanNotFoundForTextDetectionError("Stored document path is invalid.") from exc
        if not doc_path.is_file():
            raise ScanNotFoundForTextDetectionError("Stored document file could not be found.")

        if ext == ".pdf":
            pdf_text, pages_used, pdf_warns = _extract_readonly_pdf_text(
                doc_path, max_pages=settings.pdf_max_pages
            )
            return {
                "text": pdf_text,
                "resolved_source": "native_pdf_text",
                "selected_ocr_pages": pages_used,
                "source_sha256": compute_sha256_bytes(pdf_text.encode("utf-8")),
                "warnings": warnings + pdf_warns,
            }
        if ext == ".docx":
            docx_text, docx_warns = _extract_readonly_docx_text(doc_path)
            return {
                "text": docx_text,
                "resolved_source": "native_docx_text",
                "selected_ocr_pages": [1],
                "source_sha256": compute_sha256_bytes(docx_text.encode("utf-8")),
                "warnings": warnings + docx_warns,
            }

    raise EmptyTextForDetectionError(
        "No extractable text is available for this scan yet. Run OCR first to extract text."
    )


def analyze_raw_text(
    raw_text: str,
    *,
    text_source: str = "stored_text",
    model_provider: BaseTextDetectionModelProvider | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run complete language detection, NLP feature extraction, ML inference, segments, and XAI on `raw_text`.

    Never mutates or rewrites `raw_text`, and never fabricates model scores when untrained.
    """
    cfg = settings if settings is not None else get_settings()
    provider = (
        model_provider
        if model_provider is not None
        else get_default_model_provider(settings=cfg)
    )

    if raw_text is None or not isinstance(raw_text, str) or "\x00" in raw_text:
        INFERENCE_MONITOR.record_rejected_input()
        raise EmptyTextForDetectionError("Text input is empty or contains invalid null bytes.")

    try:
        raw_text.encode("utf-8")
    except UnicodeEncodeError as exc:
        INFERENCE_MONITOR.record_rejected_input()
        raise EmptyTextForDetectionError(
            "Text input contains invalid UTF-8 surrogate code points."
        ) from exc

    if len(raw_text) > cfg.max_text_chars:
        INFERENCE_MONITOR.record_rejected_input()
        raise TextInputTooLargeError(
            f"Text exceeds the maximum allowed limit of {cfg.max_text_chars:,} characters."
        )

    if not raw_text.strip():
        INFERENCE_MONITOR.record_rejected_input()
        raise EmptyTextForDetectionError("Text input cannot be empty or whitespace only.")

    t0 = time.perf_counter()
    extracted = extract_all_features(raw_text)
    if not extracted["preprocessed"]["normalized_text"]:
        INFERENCE_MONITOR.record_rejected_input()
        raise EmptyTextForDetectionError(
            "Text input cannot be empty or contain only invisible control characters."
        )

    lang_info = extracted["language_info"]
    detected_language = lang_info["language"]
    word_count = extracted["preprocessed"]["word_count"]

    if detected_language == "unknown" or word_count == 0:
        INFERENCE_MONITOR.record_rejected_input()
        if lang_info.get("has_unsupported_script"):
            raise UnsupportedLanguageTextError(
                "Unsupported script or language detected. TrustMatrix Phase 7 supports Bangla, English, and Mixed Bangla-English text only."
            )
        raise UnsupportedLanguageTextError(
            "Text does not contain recognizable Bangla or English lexical words."
        )

    lang_model_status = provider.get_language_status(detected_language)

    # Short-text check: return honest Insufficient text state without running unreliable classification
    if word_count < cfg.text_detection_min_words:
        segment_results, segment_summary, seg_warnings = analyze_document_segments(
            segmented=extracted["segmented"],
            document_language=detected_language,
            model_provider=provider,
            min_paragraph_words=cfg.text_detection_min_paragraph_words,
            min_sentence_words=cfg.text_detection_min_sentence_words,
            allow_ml_scoring=False,
        )
        overall_classification = "Insufficient text"
        evaluation_status = "insufficient_evidence"
        explanations = generate_explanations(
            linguistic_features=extracted["linguistic_features"],
            prediction=None,
            overall_classification=overall_classification,
            evaluation_status=evaluation_status,
            language=detected_language,
        )
        limitations = build_standard_limitations(
            language=detected_language,
            overall_classification=overall_classification,
            evaluation_status=lang_model_status["evaluation_status"],
            word_count=word_count,
            recommended_words=cfg.text_detection_recommended_words,
            text_source=text_source,
        )
        cal_details = build_calibration_details(
            raw_model_score=None,
            calibrated_probability=None,
            is_calibrated=False,
            calibration_method=None,
            confidence_band=None,
            evaluation_status=evaluation_status,
        )
        elapsed_float = (time.perf_counter() - t0) * 1000.0
        elapsed_ms = max(1, int(round(elapsed_float)))
        INFERENCE_MONITOR.record_analysis_outcome(
            language=detected_language,
            outcome_kind="insufficient_text",
            pipeline_latency_ms=elapsed_float,
        )
        return {
            "model_name": lang_model_status["model_name"],
            "model_version": lang_model_status["model_version"],
            "dataset_version": lang_model_status.get("dataset_version"),
            "artifact_sha256": lang_model_status.get("sha256_checksum"),
            "language": detected_language,
            "language_distribution": lang_info["language_distribution"],
            "overall_classification": overall_classification,
            "raw_model_score": None,
            "calibrated_probability": None,
            "is_calibrated": False,
            "confidence_band": None,
            "confidence_note": (
                f"Insufficient text ({word_count} words; minimum {cfg.text_detection_min_words} lexical words required)."
            ),
            "calibration_details": cal_details,
            "evaluation_status": evaluation_status,
            "model_training_status": lang_model_status["training_status"],
            "rule_based_indicators": extracted["rule_based_indicators"],
            "linguistic_features": extracted["linguistic_features"],
            "segment_results": segment_results,
            "segment_summary": segment_summary,
            "explanations": explanations,
            "limitations": limitations,
            "warnings": seg_warnings,
            "inference_latency_ms": None,
            "processing_time_ms": elapsed_ms,
        }

    # Sufficient text: query model provider (returns None unless verified, trained, AND evaluated)
    normalized_text = extracted["preprocessed"]["normalized_text"]
    doc_prediction = provider.predict(
        detected_language,
        normalized_text,
        include_contributions=True,
    )

    segment_results, segment_summary, seg_warnings = analyze_document_segments(
        segmented=extracted["segmented"],
        document_language=detected_language,
        model_provider=provider,
        min_paragraph_words=cfg.text_detection_min_paragraph_words,
        min_sentence_words=cfg.text_detection_min_sentence_words,
        allow_ml_scoring=(doc_prediction is not None),
    )

    overall_classification = combine_document_and_segment_results(
        document_prediction=doc_prediction,
        segment_results=segment_results,
        word_count=word_count,
        min_document_words=cfg.text_detection_min_words,
    )

    if doc_prediction is None:
        raw_score = None
        calibrated_prob = None
        is_calibrated = False
        confidence_band = None
        calibration_method = None
        eval_metrics = None
        artifact_sha256 = None
        inference_latency_ms = None
        dataset_version = lang_model_status.get("dataset_version")
        model_name = lang_model_status["model_name"]

        if lang_model_status.get("evaluation_status") == "loaded_evaluation_incomplete":
            evaluation_status = "loaded_evaluation_incomplete"
            model_version = lang_model_status.get("model_version")
            confidence_note = lang_model_status.get("message") or (
                f"Trained '{detected_language}' model is loaded, but independent held-out evaluation is incomplete; "
                "ML predictions are withheld."
            )
            outcome_kind = "evaluation_incomplete_blocked"
        else:
            evaluation_status = "model_unavailable"
            model_version = None
            confidence_note = lang_model_status.get("message") or (
                f"No trained ML model is loaded for '{detected_language}'. "
                "Measured NLP features are reported without fabricated classification scores."
            )
            outcome_kind = (
                "integrity_failure"
                if lang_model_status.get("training_status") == "load_failed"
                else "model_unavailable"
            )
    else:
        evaluation_status = doc_prediction["evaluation_status"]
        raw_score = doc_prediction["raw_model_score"]
        calibrated_prob = doc_prediction["calibrated_probability"]
        is_calibrated = doc_prediction["is_calibrated"]
        calibration_method = doc_prediction.get("calibration_method")
        model_name = doc_prediction["model_name"]
        model_version = doc_prediction["model_version"]
        dataset_version = doc_prediction.get("dataset_version") or lang_model_status.get("dataset_version")
        artifact_sha256 = doc_prediction.get("artifact_sha256") or lang_model_status.get("sha256_checksum")
        eval_metrics = doc_prediction.get("evaluation_metrics") or lang_model_status.get("evaluation_metrics")
        inference_latency_ms = doc_prediction.get("inference_latency_ms")
        confidence_band, confidence_note = resolve_confidence_band(
            calibrated_prob,
            is_calibrated=is_calibrated,
            evaluation_status=evaluation_status,
            word_count=word_count,
            recommended_words=cfg.text_detection_recommended_words,
        )
        outcome_kind = "evaluated_prediction"

    cal_details = build_calibration_details(
        raw_model_score=raw_score,
        calibrated_probability=calibrated_prob,
        is_calibrated=is_calibrated,
        calibration_method=calibration_method,
        confidence_band=confidence_band,
        evaluation_status=evaluation_status,
        evaluation_metrics=eval_metrics,
    )

    explanations = generate_explanations(
        linguistic_features=extracted["linguistic_features"],
        prediction=doc_prediction,
        overall_classification=overall_classification,
        evaluation_status=evaluation_status,
        language=detected_language,
    )
    limitations = build_standard_limitations(
        language=detected_language,
        overall_classification=overall_classification,
        evaluation_status=evaluation_status,
        word_count=word_count,
        recommended_words=cfg.text_detection_recommended_words,
        text_source=text_source,
    )

    elapsed_float = (time.perf_counter() - t0) * 1000.0
    elapsed_ms = max(1, int(round(elapsed_float)))
    INFERENCE_MONITOR.record_analysis_outcome(
        language=detected_language,
        outcome_kind=outcome_kind,
        pipeline_latency_ms=elapsed_float,
        model_inference_latency_ms=inference_latency_ms,
        model_version=model_version,
        dataset_version=dataset_version,
    )
    return {
        "model_name": model_name,
        "model_version": model_version,
        "dataset_version": dataset_version,
        "artifact_sha256": artifact_sha256,
        "language": detected_language,
        "language_distribution": lang_info["language_distribution"],
        "overall_classification": overall_classification,
        "raw_model_score": raw_score,
        "calibrated_probability": calibrated_prob,
        "is_calibrated": is_calibrated,
        "confidence_band": confidence_band,
        "confidence_note": confidence_note,
        "calibration_details": cal_details,
        "evaluation_status": evaluation_status,
        "model_training_status": lang_model_status["training_status"],
        "rule_based_indicators": extracted["rule_based_indicators"],
        "linguistic_features": extracted["linguistic_features"],
        "segment_results": segment_results,
        "segment_summary": segment_summary,
        "explanations": explanations,
        "limitations": limitations,
        "warnings": seg_warnings,
        "inference_latency_ms": inference_latency_ms,
        "processing_time_ms": elapsed_ms,
    }


def _mark_scan_text_detection_state(
    db: Database,
    scan_id: str,
    *,
    detection_status: str,
    detection_run_id: str | None = None,
    detection_error: str | None = None,
    completed: bool = False,
) -> None:
    """Update Phase 7 status fields on `scans` without touching `status`, `ocr_status`, or `forensics_status`."""
    now = datetime.now(timezone.utc)
    updates: dict[str, Any] = {
        "text_detection_status": detection_status,
        "text_detection_error": detection_error,
        "updated_at": now,
    }
    if detection_run_id is not None:
        updates["text_detection_latest_run_id"] = detection_run_id
    if completed:
        updates["text_detection_completed_at"] = now

    db["scans"].update_one({"scan_id": scan_id}, {"$set": updates})


def _build_evidence_records(
    *,
    scan_id: str,
    detection_run_id: str,
    explanations: list[dict[str, Any]],
    language: str,
    model_name: str | None,
    model_version: str | None,
    dataset_version: str | None,
    evaluation_status: str,
    created_at: datetime,
) -> list[dict[str, Any]]:
    """Map explainable AI findings into `trustmatrix.evidence` records linked by `scan_id` and `run_id`."""
    records: list[dict[str, Any]] = []
    for item in explanations:
        direction = item.get("direction", "neutral_observation")
        severity = (
            "medium"
            if direction == "ai_like_indicator"
            else ("low" if direction == "human_like_indicator" else "info")
        )
        records.append(
            {
                "evidence_id": str(uuid.uuid4()),
                "scan_id": scan_id,
                "run_id": detection_run_id,
                "detection_run_id": detection_run_id,
                "module": TEXT_DETECTION_MODULE_NAME,
                "category": "ai_text_detection",
                "severity": severity,
                "language": language,
                "model_name": model_name,
                "model_version": model_version,
                "dataset_version": dataset_version,
                "evaluation_status": evaluation_status,
                "title": item["observed_feature"],
                "description": item["interpretation"],
                "observed_value": item["observed_value"],
                "expected_context": item["comparison_or_contribution"],
                "reasoning": item["interpretation"],
                "limitations": item["limitation"],
                "created_at": created_at,
            }
        )
    return records


def _list_historical_detection_runs(db: Database, scan_id: str) -> list[dict[str, Any]]:
    """Return summary history of all Phase 7 detection runs stored on `scan_id`, newest first."""
    cursor = (
        db["detection_results"]
        .find(
            {"scan_id": scan_id, "module": TEXT_DETECTION_MODULE_NAME},
            {
                "_id": False,
                "detection_run_id": True,
                "text_source": True,
                "model_name": True,
                "model_version": True,
                "language": True,
                "overall_classification": True,
                "raw_model_score": True,
                "calibrated_probability": True,
                "confidence_band": True,
                "evaluation_status": True,
                "processing_time_ms": True,
                "created_at": True,
            },
        )
        .sort("created_at", DESCENDING)
    )
    history: list[dict[str, Any]] = []
    for doc in cursor:
        history.append(
            {
                "detection_run_id": doc["detection_run_id"],
                "text_source": doc.get("text_source", "stored_text"),
                "model_name": doc.get("model_name"),
                "model_version": doc.get("model_version"),
                "language": doc.get("language"),
                "overall_classification": doc.get("overall_classification"),
                "raw_model_score": doc.get("raw_model_score"),
                "calibrated_probability": doc.get("calibrated_probability"),
                "confidence_band": doc.get("confidence_band"),
                "evaluation_status": doc.get("evaluation_status"),
                "processing_time_ms": doc.get("processing_time_ms"),
                "created_at": doc.get("created_at"),
            }
        )
    return history


def _assemble_detection_response(
    *,
    scan_id: str,
    run_record: dict[str, Any] | None,
    previous_runs: list[dict[str, Any]],
    detection_status: str = "completed",
    detection_error: str | None = None,
) -> dict[str, Any]:
    """Assemble a clean API response envelope for latest, new, or historical Phase 7 runs."""
    if run_record is None:
        return {
            "scan_id": scan_id,
            "detection_run_id": None,
            "detection_status": detection_status,
            "detection_error": detection_error,
            "engine_version": TEXT_DETECTION_ENGINE_VERSION,
            "text_source": None,
            "selected_ocr_pages": [],
            "model_name": None,
            "model_version": None,
            "dataset_version": None,
            "language": None,
            "language_distribution": None,
            "overall_classification": None,
            "raw_model_score": None,
            "calibrated_probability": None,
            "is_calibrated": False,
            "confidence_band": None,
            "confidence_note": None,
            "calibration_details": None,
            "evaluation_status": None,
            "model_training_status": None,
            "rule_based_indicators": [],
            "segment_results": [],
            "segment_summary": None,
            "linguistic_features": None,
            "explanations": [],
            "limitations": [],
            "warnings": [],
            "evidence_count": None,
            "inference_latency_ms": None,
            "processing_time_ms": None,
            "created_at": None,
            "previous_runs": previous_runs,
        }

    return {
        "scan_id": scan_id,
        "detection_run_id": run_record["detection_run_id"],
        "detection_status": run_record.get("detection_status", "completed"),
        "detection_error": detection_error,
        "engine_version": run_record.get("engine_version", TEXT_DETECTION_ENGINE_VERSION),
        "text_source": run_record.get("text_source"),
        "selected_ocr_pages": run_record.get("selected_ocr_pages", []),
        "model_name": run_record.get("model_name"),
        "model_version": run_record.get("model_version"),
        "dataset_version": run_record.get("dataset_version"),
        "language": run_record.get("language"),
        "language_distribution": run_record.get("language_distribution"),
        "overall_classification": run_record.get("overall_classification"),
        "raw_model_score": run_record.get("raw_model_score"),
        "calibrated_probability": run_record.get("calibrated_probability"),
        "is_calibrated": bool(run_record.get("is_calibrated", False)),
        "confidence_band": run_record.get("confidence_band"),
        "confidence_note": run_record.get("confidence_note"),
        "calibration_details": run_record.get("calibration_details"),
        "evaluation_status": run_record.get("evaluation_status"),
        "model_training_status": run_record.get("model_training_status"),
        "rule_based_indicators": run_record.get("rule_based_indicators", []),
        "segment_results": run_record.get("segment_results", []),
        "segment_summary": run_record.get("segment_summary"),
        "linguistic_features": run_record.get("linguistic_features"),
        "explanations": run_record.get("explanations", []),
        "limitations": run_record.get("limitations", []),
        "warnings": run_record.get("warnings", []),
        "evidence_count": run_record.get("evidence_count"),
        "inference_latency_ms": run_record.get("inference_latency_ms"),
        "processing_time_ms": run_record.get("processing_time_ms"),
        "created_at": run_record.get("created_at"),
        "previous_runs": previous_runs,
    }


def execute_scan_text_detection(
    db: Database,
    scan_id: str,
    *,
    text_source: str = "auto",
    ocr_page_numbers: list[int] | None = None,
    storage_root: Path | None = None,
    settings: Settings | None = None,
    model_provider: BaseTextDetectionModelProvider | None = None,
) -> dict[str, Any]:
    """Execute Phase 7 AI Text Detection on `scan_id` and persist a new run in `trustmatrix`."""
    if db.name != "trustmatrix":
        raise ValueError("MongoDB writes are restricted exclusively to 'trustmatrix'.")

    cfg = settings if settings is not None else get_settings()
    root = storage_root if storage_root is not None else cfg.storage_dir
    provider = (
        model_provider
        if model_provider is not None
        else get_default_model_provider(settings=cfg)
    )

    resolved = resolve_scan_text_for_detection(
        db=db,
        scan_id=scan_id,
        text_source=text_source,
        ocr_page_numbers=ocr_page_numbers,
        storage_root=root,
        settings=cfg,
    )

    _mark_scan_text_detection_state(
        db,
        scan_id,
        detection_status="processing",
        detection_error=None,
    )

    try:
        analyzed = analyze_raw_text(
            resolved["text"],
            text_source=resolved["resolved_source"],
            model_provider=provider,
            settings=cfg,
        )
    except (
        EmptyTextForDetectionError,
        TextInputTooLargeError,
        UnsupportedLanguageTextError,
        UnsupportedScanForTextDetectionError,
    ) as exc:
        _mark_scan_text_detection_state(
            db,
            scan_id,
            detection_status="failed",
            detection_error=str(exc),
            completed=False,
        )
        raise

    detection_run_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc)
    all_warnings = list(resolved["warnings"]) + list(analyzed["warnings"])

    evidence_records = _build_evidence_records(
        scan_id=scan_id,
        detection_run_id=detection_run_id,
        explanations=analyzed["explanations"],
        language=analyzed["language"],
        model_name=analyzed["model_name"],
        model_version=analyzed["model_version"],
        dataset_version=analyzed.get("dataset_version"),
        evaluation_status=analyzed["evaluation_status"],
        created_at=created_at,
    )
    evidence_ids = [ev["evidence_id"] for ev in evidence_records]
    with persist_run(
        db, scan_id=scan_id, run_id=detection_run_id,
        collections=("evidence", "detection_results"),
        status_field="text_detection_status", error_field="text_detection_error",
    ):
        if evidence_records:
            db["evidence"].insert_many(evidence_records)
            for ev in evidence_records:
                ev.pop("_id", None)

        run_record = {
            "detection_run_id": detection_run_id,
            "run_id": detection_run_id,
            "scan_id": scan_id,
            "module": TEXT_DETECTION_MODULE_NAME,
            "detection_status": "completed",
            "engine_version": TEXT_DETECTION_ENGINE_VERSION,
            "text_source": resolved["resolved_source"],
            "selected_ocr_pages": resolved["selected_ocr_pages"],
            "source_sha256": resolved["source_sha256"],
            "model_name": analyzed["model_name"],
            "model_version": analyzed["model_version"],
            "dataset_version": analyzed.get("dataset_version"),
            "artifact_sha256": analyzed.get("artifact_sha256"),
            "language": analyzed["language"],
            "language_distribution": analyzed["language_distribution"],
            "overall_classification": analyzed["overall_classification"],
            "raw_model_score": analyzed["raw_model_score"],
            "calibrated_probability": analyzed["calibrated_probability"],
            "is_calibrated": analyzed["is_calibrated"],
            "confidence_band": analyzed["confidence_band"],
            "confidence_note": analyzed["confidence_note"],
            "calibration_details": analyzed.get("calibration_details"),
            "rule_based_indicators": analyzed["rule_based_indicators"],
            "segment_results": analyzed["segment_results"],
            "segment_summary": analyzed["segment_summary"],
            "linguistic_features": analyzed["linguistic_features"],
            "explanations": analyzed["explanations"],
            "limitations": analyzed["limitations"],
            "warnings": all_warnings,
            "evaluation_status": analyzed["evaluation_status"],
            "model_training_status": analyzed["model_training_status"],
            "evidence_count": len(evidence_records),
            "evidence_ids": evidence_ids,
            "inference_latency_ms": analyzed.get("inference_latency_ms"),
            "processing_time_ms": analyzed["processing_time_ms"],
            "created_at": created_at,
        }
        db["detection_results"].insert_one(run_record)
        run_record.pop("_id", None)

        logger.info(
            "Completed AI text detection run=%s scan=%s lang=%s status=%s eval=%s version=%s time_ms=%s",
            detection_run_id,
            scan_id,
            analyzed["language"],
            analyzed["overall_classification"],
            analyzed["evaluation_status"],
            analyzed["model_version"] or "none",
            analyzed["processing_time_ms"],
        )

        _mark_scan_text_detection_state(
            db,
            scan_id,
            detection_status="completed",
            detection_run_id=detection_run_id,
            detection_error=None,
            completed=True,
        )

    previous_runs = _list_historical_detection_runs(db, scan_id)
    return _assemble_detection_response(
        scan_id=scan_id,
        run_record=run_record,
        previous_runs=previous_runs,
    )


def get_latest_text_detection(db: Database, scan_id: str) -> dict[str, Any]:
    """Retrieve the latest stored Phase 7 text detection run and history for `scan_id`."""
    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForTextDetectionError(f"Scan '{scan_id}' not found.")

    previous_runs = _list_historical_detection_runs(db, scan_id)
    latest_run = db["detection_results"].find_one(
        {"scan_id": scan_id, "module": TEXT_DETECTION_MODULE_NAME},
        PROJECTION_NO_ID,
        sort=[("created_at", DESCENDING)],
    )

    if latest_run is None:
        return _assemble_detection_response(
            scan_id=scan_id,
            run_record=None,
            previous_runs=[],
            detection_status=str(scan.get("text_detection_status") or "not_started"),
            detection_error=scan.get("text_detection_error"),
        )

    return _assemble_detection_response(
        scan_id=scan_id,
        run_record=latest_run,
        previous_runs=previous_runs,
        detection_error=scan.get("text_detection_error"),
    )


def get_text_detection_run(
    db: Database,
    scan_id: str,
    detection_run_id: str,
) -> dict[str, Any]:
    """Retrieve a specific historical Phase 7 detection run by `detection_run_id`."""
    scan = db["scans"].find_one({"scan_id": scan_id}, PROJECTION_NO_ID)
    if scan is None:
        raise ScanNotFoundForTextDetectionError(f"Scan '{scan_id}' not found.")

    run_record = db["detection_results"].find_one(
        {
            "scan_id": scan_id,
            "detection_run_id": detection_run_id,
            "module": TEXT_DETECTION_MODULE_NAME,
        },
        PROJECTION_NO_ID,
    )
    if run_record is None:
        raise ScanNotFoundForTextDetectionError(
            f"Text detection run '{detection_run_id}' not found for scan '{scan_id}'."
        )

    previous_runs = _list_historical_detection_runs(db, scan_id)
    return _assemble_detection_response(
        scan_id=scan_id,
        run_record=run_record,
        previous_runs=previous_runs,
    )


def get_text_detection_health(
    settings: Settings | None = None,
    model_provider: BaseTextDetectionModelProvider | None = None,
) -> dict[str, Any]:
    """Return honest Phase 7 model availability, training, evaluation, and feature extraction status."""
    cfg = settings if settings is not None else get_settings()
    provider = (
        model_provider
        if model_provider is not None
        else get_default_model_provider(settings=cfg)
    )
    summary = provider.get_health_summary()
    return {
        "engine_version": TEXT_DETECTION_ENGINE_VERSION,
        "model_available": summary["model_available"],
        "architecture": summary["architecture"],
        "model_version": summary["model_version"],
        "dataset_version": summary.get("dataset_version"),
        "registry_entry_count": summary.get("registry_entry_count", 0),
        "registry_healthy": summary.get("registry_healthy", True),
        "manifest_present": summary.get("manifest_present", False),
        "manifest_healthy": summary.get("manifest_healthy", True),
        "integrity_healthy": summary.get("integrity_healthy", True),
        "supported_languages": ["bangla", "english", "mixed"],
        "available_model_languages": summary["available_model_languages"],
        "evaluated_model_languages": summary["evaluated_model_languages"],
        "training_status": summary["training_status"],
        "evaluation_status": summary["evaluation_status"],
        "evaluation_date": summary["evaluation_date"],
        "feature_extraction_status": summary["feature_extraction_status"],
        "thresholds": {
            "min_document_words": cfg.text_detection_min_words,
            "recommended_document_words": cfg.text_detection_recommended_words,
            "min_paragraph_words": cfg.text_detection_min_paragraph_words,
            "min_sentence_words": cfg.text_detection_min_sentence_words,
            "max_text_chars": cfg.max_text_chars,
        },
        "monitoring": INFERENCE_MONITOR.snapshot(),
        "per_language_models": summary["per_language_models"],
    }
