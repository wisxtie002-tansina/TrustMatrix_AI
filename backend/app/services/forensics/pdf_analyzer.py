"""Orchestrator for read-only multi-page PDF forensic inspection."""

from io import BytesIO
from pathlib import Path

import pikepdf
from pymongo.database import Database
import pymupdf

from app.config import Settings
from app.services.forensics.font_analyzer import analyze_pdf_fonts, extract_pdf_page_spans
from app.services.forensics.hidden_content_analyzer import analyze_pdf_hidden_content
from app.services.forensics.layout_analyzer import analyze_pdf_layout
from app.services.forensics.metadata_analyzer import analyze_pdf_metadata
from app.services.forensics.ocr_comparator import compare_pdf_native_with_stored_ocr
from app.services.forensics.revision_analyzer import analyze_pdf_revisions
from app.services.forensics.signature_analyzer import analyze_pdf_signatures


class ForensicsDocumentError(ValueError):
    """Base error for corrupted, encrypted, or unreadable documents during forensic analysis."""


class PasswordProtectedDocumentError(ForensicsDocumentError):
    """Raised when a PDF requires a password to decrypt and inspect streams."""


class CorruptedDocumentError(ForensicsDocumentError):
    """Raised when a PDF or DOCX file is structurally damaged and cannot be parsed."""


class DocumentPageLimitForensicsError(ForensicsDocumentError):
    """Raised when a PDF exceeds the configured maximum page limit."""


def analyze_pdf_document(
    *,
    pdf_path: Path,
    db: Database,
    scan_id: str,
    run_id: str,
    settings: Settings,
) -> dict:
    """Run all PDF forensic analyzers read-only without modifying the stored file."""
    try:
        raw_bytes = pdf_path.read_bytes()
    except OSError as exc:
        raise CorruptedDocumentError("Unable to read stored PDF file bytes.") from exc

    if not raw_bytes.startswith(b"%PDF-"):
        raise CorruptedDocumentError("Invalid PDF file header: missing %PDF- signature.")

    doc: pymupdf.Document | None = None
    pk_pdf: pikepdf.Pdf | None = None

    try:
        try:
            doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
        except Exception as exc:
            raise CorruptedDocumentError(
                "Corrupted or unreadable PDF structure; PyMuPDF could not parse the document."
            ) from exc

        if doc.needs_pass:
            raise PasswordProtectedDocumentError(
                "PDF is password-protected and encrypted. Forensic stream inspection cannot run without decryption."
            )

        try:
            pk_pdf = pikepdf.open(BytesIO(raw_bytes))
        except pikepdf.PasswordError as exc:
            raise PasswordProtectedDocumentError(
                "PDF is password-protected and encrypted. Forensic object inspection requires an unencrypted PDF."
            ) from exc
        except pikepdf.PdfError as exc:
            raise CorruptedDocumentError(
                "Corrupted PDF cross-reference table or object stream rejected by pikepdf."
            ) from exc

        if doc.page_count == 0:
            raise CorruptedDocumentError("PDF contains zero pages.")

        if doc.page_count > settings.pdf_max_pages:
            raise DocumentPageLimitForensicsError(
                f"PDF contains {doc.page_count} pages, exceeding the configured maximum of {settings.pdf_max_pages} pages."
            )

        # Extract PDF object structure summary via pikepdf
        total_objects = 0
        stream_objects = 0
        for obj in pk_pdf.objects:
            total_objects += 1
            if isinstance(obj, pikepdf.Stream):
                stream_objects += 1

        pages_spans: dict[int, list[dict]] = {}
        page_dimensions: dict[int, tuple[float, float]] = {}
        for idx in range(doc.page_count):
            pno = idx + 1
            page = doc[idx]
            page_dimensions[pno] = (float(page.rect.width), float(page.rect.height))
            pages_spans[pno] = extract_pdf_page_spans(page, pno)

        evidence_items: list[dict] = []
        warnings: list[str] = []

        metadata_summary, meta_ev = analyze_pdf_metadata(
            doc, pk_pdf, scan_id=scan_id, run_id=run_id
        )
        metadata_summary["object_structure"] = {
            "total_pdf_objects": total_objects,
            "stream_object_count": stream_objects,
            "is_linearized": bool(pk_pdf.is_linearized),
        }
        evidence_items.extend(meta_ev)

        font_summary, per_page_fonts, font_ev = analyze_pdf_fonts(
            pages_spans, page_dimensions, scan_id=scan_id, run_id=run_id
        )
        evidence_items.extend(font_ev)

        layout_summary, per_page_layout, layout_ev = analyze_pdf_layout(
            doc, pages_spans, scan_id=scan_id, run_id=run_id
        )
        evidence_items.extend(layout_ev)

        hidden_summary, per_page_hidden, hidden_ev = analyze_pdf_hidden_content(
            doc,
            pk_pdf,
            pages_spans,
            per_page_layout,
            scan_id=scan_id,
            run_id=run_id,
        )
        evidence_items.extend(hidden_ev)

        revision_summary, rev_ev = analyze_pdf_revisions(
            raw_bytes, pk_pdf, scan_id=scan_id, run_id=run_id
        )
        evidence_items.extend(rev_ev)

        signature_summary, sig_ev = analyze_pdf_signatures(
            raw_bytes, doc, pk_pdf, scan_id=scan_id, run_id=run_id
        )
        evidence_items.extend(sig_ev)

        ocr_comparison_summary, per_page_ocr_cmp, ocr_ev = compare_pdf_native_with_stored_ocr(
            db, doc, scan_id=scan_id, run_id=run_id
        )
        evidence_items.extend(ocr_ev)

        if not ocr_comparison_summary.get("available"):
            warnings.append(ocr_comparison_summary["message"])

        # Detect scanned image-only PDFs where native text spans are absent across all pages
        if font_summary["total_spans_inspected"] == 0 and layout_summary["total_embedded_images"] > 0:
            warnings.append(
                "This PDF contains raster page images without an embedded native text layer (scanned PDF). "
                "Native font and text-span geometry checks have limited visibility on image-only pages."
            )

        # Build page-wise records for `page_analyses`
        page_analyses: list[dict] = []
        for pno in range(1, doc.page_count + 1):
            page_ev = [e for e in evidence_items if e.get("page_number") == pno]
            page_analyses.append(
                {
                    "scan_id": scan_id,
                    "run_id": run_id,
                    "module": "document_forensics",
                    "document_type": "pdf",
                    "page_number": pno,
                    "unit_label": f"Page {pno}",
                    "layout": per_page_layout.get(pno, {}),
                    "fonts": per_page_fonts.get(pno, {}),
                    "hidden_content": per_page_hidden.get(pno, {}),
                    "ocr_comparison": per_page_ocr_cmp.get(pno),
                    "finding_count": len(page_ev),
                    "findings_preview": [
                        {
                            "evidence_id": e["evidence_id"],
                            "category": e["category"],
                            "severity": e["severity"],
                            "title": e["title"],
                            "location": e["location"],
                        }
                        for e in page_ev
                    ],
                }
            )

        return {
            "document_type": "pdf",
            "page_count": doc.page_count,
            "metadata_summary": metadata_summary,
            "font_summary": font_summary,
            "layout_summary": layout_summary,
            "hidden_content_summary": hidden_summary,
            "revision_summary": revision_summary,
            "signature_summary": signature_summary,
            "ocr_comparison_summary": ocr_comparison_summary,
            "page_analyses": page_analyses,
            "evidence": evidence_items,
            "warnings": warnings,
        }
    finally:
        if pk_pdf is not None:
            try:
                pk_pdf.close()
            except Exception:
                pass
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass
