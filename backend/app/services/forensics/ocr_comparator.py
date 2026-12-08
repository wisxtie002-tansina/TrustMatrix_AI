"""Page-wise comparison between native PDF text streams and stored Phase 5 OCR results."""

from collections import Counter
import difflib
import re
import unicodedata

from pymongo import ASCENDING
from pymongo.database import Database
import pymupdf

from app.services.forensics.evidence_builder import build_evidence

OCR_UNAVAILABLE_MESSAGE = "Comparison unavailable: OCR result not found."

PUNCT_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u00a0": " ",
        "\u200b": "",
        "\u200c": "",
        "\u200d": "",
        "\ufeff": "",
    }
)
EDGE_PUNCT_RE = re.compile(r"^[,.;:!?()\[\]{}\"'`]+|[,.;:!?()\[\]{}\"'`]+$")

OCR_LIMITATION_NOTE = (
    "OCR is inherently imperfect. Differences between native PDF text and OCR output frequently "
    "result from poor scan quality, low DPI, font ligatures/rendering, Bangla conjunct shaping, "
    "watermarks, or OCR model errors—and must never be automatically classified as document manipulation."
)


def normalize_for_text_comparison(raw_text: str | None) -> str:
    """Apply Unicode NFC, safe typographic punctuation unification, and whitespace normalization."""
    if not raw_text:
        return ""
    nfc = unicodedata.normalize("NFC", raw_text)
    unified = nfc.translate(PUNCT_TRANSLATION)
    collapsed = re.sub(r"\s+", " ", unified).strip()
    return collapsed


def _tokenize_normalized(norm_text: str) -> list[str]:
    if not norm_text:
        return []
    tokens: list[str] = []
    for raw_tok in norm_text.split(" "):
        cleaned = EDGE_PUNCT_RE.sub("", raw_tok).strip()
        if cleaned:
            tokens.append(cleaned)
    return tokens


def compare_pdf_native_with_stored_ocr(
    db: Database,
    doc: pymupdf.Document,
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, dict[int, dict], list[dict]]:
    """Compare native PDF page text against existing Phase 5 `ocr_results` without re-running OCR."""
    evidence: list[dict] = []
    per_page_comparison: dict[int, dict] = {}

    stored_ocr_pages = list(
        db["ocr_results"]
        .find({"scan_id": scan_id}, {"_id": False})
        .sort("page_number", ASCENDING)
    )

    if not stored_ocr_pages:
        return (
            {
                "available": False,
                "status": "unavailable",
                "message": OCR_UNAVAILABLE_MESSAGE,
                "compared_page_count": 0,
                "average_character_similarity": None,
                "pages": [],
                "limitation_note": OCR_LIMITATION_NOTE,
            },
            per_page_comparison,
            evidence,
        )

    ocr_by_page = {int(p.get("page_number", 0)): p for p in stored_ocr_pages}
    page_reports: list[dict] = []
    similarities: list[float] = []

    for page_idx in range(doc.page_count):
        page_num = page_idx + 1
        native_raw = doc[page_idx].get_text("text") or ""
        ocr_doc = ocr_by_page.get(page_num)

        if ocr_doc is None:
            report = {
                "page_number": page_num,
                "comparison_status": "ocr_page_missing",
                "ocr_extraction_method": None,
                "native_char_count": len(native_raw.strip()),
                "ocr_char_count": 0,
                "native_word_count": len(native_raw.split()),
                "ocr_word_count": 0,
                "character_similarity": None,
                "character_difference_count": None,
                "text_order_similarity": None,
                "missing_in_ocr": [],
                "additional_in_ocr": [],
                "note": "Stored OCR record was not found for this page number.",
            }
            page_reports.append(report)
            per_page_comparison[page_num] = report
            continue

        ocr_raw = str(ocr_doc.get("extracted_text") or "")
        ocr_method = str(ocr_doc.get("extraction_method") or "unknown")
        ocr_conf = ocr_doc.get("mean_word_confidence")

        norm_native = normalize_for_text_comparison(native_raw)
        norm_ocr = normalize_for_text_comparison(ocr_raw)

        native_tokens = _tokenize_normalized(norm_native)
        ocr_tokens = _tokenize_normalized(norm_ocr)

        if not norm_native and norm_ocr:
            char_sim = 0.0
            char_diff = len(norm_ocr)
            order_sim = None
            comp_status = "scanned_page_no_native_text"
            note = (
                "Page contains no embedded native PDF text stream; stored text came purely from image OCR "
                "(expected for non-searchable scanned PDFs)."
            )
        elif not norm_native and not norm_ocr:
            char_sim = 1.0
            char_diff = 0
            order_sim = 1.0
            comp_status = "empty_both"
            note = "Neither native PDF extraction nor stored OCR found text on this page."
        else:
            matcher = difflib.SequenceMatcher(None, norm_native.lower(), norm_ocr.lower())
            char_sim = round(matcher.ratio(), 4)
            matching_chars = sum(block.size for block in matcher.get_matching_blocks())
            char_diff = max(len(norm_native), len(norm_ocr)) - matching_chars
            similarities.append(char_sim)

            native_lower = [t.lower() for t in native_tokens]
            ocr_lower = [t.lower() for t in ocr_tokens]
            shared_vocab = set(native_lower) & set(ocr_lower)
            if shared_vocab:
                seq_n = [t for t in native_lower if t in shared_vocab]
                seq_o = [t for t in ocr_lower if t in shared_vocab]
                order_sim = round(difflib.SequenceMatcher(None, seq_n, seq_o).ratio(), 4)
            else:
                order_sim = 0.0

            if ocr_method == "pdf_native_text" and char_sim >= 0.97:
                comp_status = "native_extraction_reused"
                note = (
                    "Stored Phase 5 record used native PDF extraction rather than rasterized Tesseract OCR. "
                    "Re-run OCR with 'Force OCR on digital PDF/DOCX' to compare rendered pixels against the native stream."
                )
            elif char_sim >= 0.90:
                comp_status = "consistent"
                note = "Native PDF text stream closely aligns with stored OCR text."
            elif char_sim >= 0.70:
                comp_status = "minor_ocr_variance"
                note = "Moderate character/token differences observed (common with OCR recognition noise or layout columns)."
            else:
                comp_status = "notable_discrepancy"
                note = (
                    "Substantial text discrepancy between the embedded native PDF stream and stored OCR output."
                )

        native_counts = Counter(t.lower() for t in native_tokens)
        ocr_counts = Counter(t.lower() for t in ocr_tokens)

        missing_in_ocr: list[str] = []
        for tok in native_tokens:
            low = tok.lower()
            if native_counts[low] > ocr_counts[low] and tok not in missing_in_ocr:
                missing_in_ocr.append(tok)
                native_counts[low] -= 1
            if len(missing_in_ocr) >= 20:
                break

        # Reset counters for additional_in_ocr calculation
        native_counts = Counter(t.lower() for t in native_tokens)
        ocr_counts = Counter(t.lower() for t in ocr_tokens)
        additional_in_ocr: list[str] = []
        for tok in ocr_tokens:
            low = tok.lower()
            if ocr_counts[low] > native_counts[low] and tok not in additional_in_ocr:
                additional_in_ocr.append(tok)
                ocr_counts[low] -= 1
            if len(additional_in_ocr) >= 20:
                break

        report = {
            "page_number": page_num,
            "comparison_status": comp_status,
            "ocr_extraction_method": ocr_method,
            "ocr_mean_confidence": ocr_conf,
            "native_char_count": len(norm_native),
            "ocr_char_count": len(norm_ocr),
            "native_word_count": len(native_tokens),
            "ocr_word_count": len(ocr_tokens),
            "character_similarity": char_sim,
            "character_difference_count": char_diff,
            "text_order_similarity": order_sim,
            "missing_in_ocr": missing_in_ocr,
            "additional_in_ocr": additional_in_ocr,
            "native_excerpt": norm_native[:240],
            "ocr_excerpt": norm_ocr[:240],
            "note": note,
        }
        page_reports.append(report)
        per_page_comparison[page_num] = report

        if comp_status == "notable_discrepancy":
            high_conf_ocr = (
                ocr_method == "tesseract_ocr"
                and ocr_conf is not None
                and float(ocr_conf) >= 75.0
            )
            evidence.append(
                build_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="ocr_comparison",
                    severity="medium" if high_conf_ocr else "low",
                    title="Discrepancy between native PDF text layer and OCR text on page",
                    description=(
                        f"Page {page_num} shows a character similarity of {round(char_sim * 100, 1)}% "
                        f"({char_diff} differing characters) between the native PDF stream and stored OCR text."
                    ),
                    observed_value=(
                        f"similarity={round(char_sim * 100, 1)}% | "
                        f"missing_in_ocr={missing_in_ocr[:6]} | additional_in_ocr={additional_in_ocr[:6]}"
                    ),
                    expected_context=(
                        "On clean digital or accurately OCR'd pages, visible rendered words and native PDF "
                        "text streams generally align closely."
                    ),
                    page_number=page_num,
                    location=None,
                    reasoning=(
                        "Words present in native PDF text but absent in rendered OCR may be hidden/masked, "
                        "while words visible in OCR but absent from the native stream may belong to embedded images."
                    ),
                    limitations=OCR_LIMITATION_NOTE,
                )
            )
        elif comp_status == "minor_ocr_variance":
            evidence.append(
                build_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="ocr_comparison",
                    severity="info",
                    title="Minor variance between native PDF text and stored OCR output",
                    description=(
                        f"Page {page_num} has {round(char_sim * 100, 1)}% similarity between native text and OCR."
                    ),
                    observed_value=(
                        f"similarity={round(char_sim * 100, 1)}%, order_similarity="
                        f"{round((order_sim or 0.0) * 100, 1)}%"
                    ),
                    expected_context="Minor character substitutions and multi-column reading-order shifts are normal in OCR.",
                    page_number=page_num,
                    location=None,
                    reasoning="Logged for completeness when reviewing native stream vs. OCR alignment.",
                    limitations=OCR_LIMITATION_NOTE,
                )
            )

    avg_sim = round(sum(similarities) / len(similarities), 4) if similarities else None

    summary = {
        "available": True,
        "status": "completed",
        "message": f"Compared native PDF text against stored Phase 5 results across {len(page_reports)} page(s).",
        "compared_page_count": len(page_reports),
        "average_character_similarity": avg_sim,
        "pages": page_reports,
        "limitation_note": OCR_LIMITATION_NOTE,
    }
    return summary, per_page_comparison, evidence
