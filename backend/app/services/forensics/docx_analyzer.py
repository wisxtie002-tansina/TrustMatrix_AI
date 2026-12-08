"""Orchestrator for read-only in-memory DOCX (OOXML ZIP) forensic inspection."""

from io import BytesIO
from pathlib import Path, PurePosixPath
import zipfile

import docx
from lxml import etree

from app.services.forensics.font_analyzer import analyze_docx_fonts
from app.services.forensics.hidden_content_analyzer import analyze_docx_hidden_content
from app.services.forensics.layout_analyzer import analyze_docx_layout
from app.services.forensics.metadata_analyzer import SAFE_XML_PARSER, analyze_docx_metadata
from app.services.forensics.pdf_analyzer import CorruptedDocumentError

MAX_DOCX_ENTRIES = 2000
MAX_DOCX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024

INSPECTED_OOXML_PARTS = (
    "[Content_Types].xml",
    "word/document.xml",
    "word/styles.xml",
    "word/settings.xml",
    "word/comments.xml",
    "word/numbering.xml",
    "word/_rels/document.xml.rels",
    "docProps/core.xml",
    "docProps/app.xml",
    "docProps/custom.xml",
)


def _verify_in_memory_docx_package(archive: zipfile.ZipFile) -> list[str]:
    """Verify ZIP structure, entry bounds, and XML well-formedness in memory without disk extraction."""
    infos = archive.infolist()
    if not infos:
        raise CorruptedDocumentError("Malformed DOCX package: ZIP archive is empty.")
    if len(infos) > MAX_DOCX_ENTRIES:
        raise CorruptedDocumentError(
            f"DOCX rejected: archive entry count exceeds safe limit ({MAX_DOCX_ENTRIES})."
        )

    total_uncompressed = 0
    names: set[str] = set()
    for info in infos:
        norm = PurePosixPath(info.filename)
        if (
            info.filename.startswith(("/", "\\"))
            or ".." in norm.parts
            or "\\" in info.filename
        ):
            raise CorruptedDocumentError("Malformed DOCX package: unsafe archive entry path.")
        total_uncompressed += info.file_size
        if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
            raise CorruptedDocumentError(
                "DOCX rejected: uncompressed archive size exceeds safety limit."
            )
        names.add(info.filename)

    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
        raise CorruptedDocumentError(
            "Malformed DOCX package: missing required [Content_Types].xml or word/document.xml."
        )

    if "word/vbaProject.bin" in names:
        raise CorruptedDocumentError(
            "Macro-enabled Word packages (vbaProject.bin) are blocked for security."
        )

    present_inspected_parts: list[str] = []
    for part in INSPECTED_OOXML_PARTS:
        if part in names:
            present_inspected_parts.append(part)
            raw_xml = archive.read(part)
            head_upper = raw_xml[:4096].upper()
            if b"<!ENTITY" in head_upper or b"<!DOCTYPE" in head_upper:
                raise CorruptedDocumentError(
                    f"DOCX rejected: unsafe XML DOCTYPE/ENTITY declaration in {part}."
                )
            try:
                etree.fromstring(raw_xml, parser=SAFE_XML_PARSER)
            except etree.XMLSyntaxError as exc:
                raise CorruptedDocumentError(
                    f"Malformed XML inside DOCX part '{part}'."
                ) from exc

    return present_inspected_parts


def analyze_docx_document(
    *,
    docx_path: Path,
    scan_id: str,
    run_id: str,
) -> dict:
    """Run all DOCX forensic analyzers strictly in memory without writing temporary files."""
    try:
        raw_bytes = docx_path.read_bytes()
    except OSError as exc:
        raise CorruptedDocumentError("Unable to read stored DOCX file bytes.") from exc

    if len(raw_bytes) < 4 or not raw_bytes.startswith(b"PK\x03\x04"):
        raise CorruptedDocumentError(
            "Malformed DOCX file: header is not a valid ZIP OOXML signature."
        )

    try:
        with zipfile.ZipFile(BytesIO(raw_bytes), mode="r") as archive:
            present_parts = _verify_in_memory_docx_package(archive)

            # Verify python-docx object model readability as well
            try:
                parsed_doc = docx.Document(BytesIO(raw_bytes))
                docx_paragraph_count = len(parsed_doc.paragraphs)
                docx_table_count = len(parsed_doc.tables)
            except Exception as exc:
                raise CorruptedDocumentError(
                    "Malformed DOCX structure rejected by python-docx parser."
                ) from exc

            evidence_items: list[dict] = []
            warnings: list[str] = [
                "DOCX documents use reflowable OOXML structure without fixed page coordinates; "
                "all findings report stable Paragraph, Run, Table, or XML part locations instead of fabricated page numbers."
            ]

            metadata_summary, meta_ev = analyze_docx_metadata(
                archive, scan_id=scan_id, run_id=run_id
            )
            metadata_summary["ooxml_parts_inspected"] = present_parts
            metadata_summary["archive_entry_count"] = len(archive.namelist())
            evidence_items.extend(meta_ev)

            font_summary, font_ev = analyze_docx_fonts(
                archive, scan_id=scan_id, run_id=run_id
            )
            evidence_items.extend(font_ev)

            layout_summary, layout_ev = analyze_docx_layout(
                archive, scan_id=scan_id, run_id=run_id
            )
            layout_summary["python_docx_paragraphs"] = docx_paragraph_count
            layout_summary["python_docx_tables"] = docx_table_count
            evidence_items.extend(layout_ev)

            hidden_summary, hidden_ev = analyze_docx_hidden_content(
                archive, scan_id=scan_id, run_id=run_id
            )
            evidence_items.extend(hidden_ev)

            revision_summary = {
                "supported": True,
                "document_format": "docx",
                "ooxml_revision_property": metadata_summary.get("revision_count"),
                "track_revisions_enabled": hidden_summary.get("track_revisions_setting_enabled", False),
                "tracked_insertion_count": hidden_summary.get("tracked_insertion_count", 0),
                "tracked_deletion_count": hidden_summary.get("tracked_deletion_count", 0),
                "formatting_revision_count": hidden_summary.get("formatting_revision_count", 0),
                "reconstruction_note": (
                    "DOCX revision history is derived from unaccepted OOXML tracked-change tags "
                    "(w:ins, w:del, w:rPrChange) and core.xml properties. Accepted edits and 'Save As' "
                    "operations permanently consolidate text without retaining prior XML states."
                ),
            }

            signature_summary = {
                "supported": False,
                "document_format": "docx",
                "signature_field_count": sum(
                    1 for name in archive.namelist() if name.startswith("_xmlsignatures/")
                ),
                "signed_field_count": sum(
                    1 for name in archive.namelist() if name.startswith("_xmlsignatures/sig")
                ),
                "unsigned_field_count": 0,
                "has_invalid_signature": False,
                "has_trusted_signature": False,
                "has_verified_integrity": False,
                "signatures": [],
                "signature_interpretation_note": (
                    "Cryptographic PDF CMS verification applies to PDF files. For DOCX packages, "
                    "TrustMatrix reports whether OOXML _xmlsignatures parts exist without altering package bytes."
                ),
            }

            ocr_comparison_summary = {
                "available": False,
                "status": "not_applicable_for_docx",
                "message": "OCR vs. native PDF stream comparison applies specifically to PDF documents.",
                "compared_page_count": 0,
                "average_character_similarity": None,
                "pages": [],
                "limitation_note": (
                    "DOCX files store direct UTF-8 XML text streams in word/document.xml rather than "
                    "dual PDF vector/OCR layers."
                ),
            }

            # Store one structural unit summary in `page_analyses` with `page_number: None` (never inventing DOCX pages)
            structural_unit = {
                "scan_id": scan_id,
                "run_id": run_id,
                "module": "document_forensics",
                "document_type": "docx",
                "page_number": None,
                "unit_label": "OOXML Document Package (Flow Layout — Unpaginated)",
                "layout": layout_summary,
                "fonts": {
                    "span_count": font_summary.get("total_spans_inspected", 0),
                    "dominant_body_font": font_summary.get("dominant_font_family"),
                    "dominant_body_size": font_summary.get("dominant_font_size"),
                    "fonts": [
                        {"font_name": item["font_name"], "char_count": item["char_count"]}
                        for item in font_summary.get("font_inventory", [])
                    ],
                    "font_families": [
                        item["font_family"] for item in font_summary.get("font_inventory", [])
                    ],
                    "font_sizes": font_summary.get("unique_font_sizes", []),
                },
                "hidden_content": {
                    "tracked_insertion_count": hidden_summary["tracked_insertion_count"],
                    "tracked_deletion_count": hidden_summary["tracked_deletion_count"],
                    "comment_count": hidden_summary["comment_count"],
                    "hidden_text_run_count": hidden_summary["hidden_text_run_count"],
                    "external_relationship_count": hidden_summary["external_relationship_count"],
                },
                "ocr_comparison": None,
                "finding_count": len(evidence_items),
                "findings_preview": [
                    {
                        "evidence_id": e["evidence_id"],
                        "category": e["category"],
                        "severity": e["severity"],
                        "title": e["title"],
                        "location": e["location"],
                        "content_location": e["content_location"],
                    }
                    for e in evidence_items
                ],
            }

            return {
                "document_type": "docx",
                "page_count": None,
                "metadata_summary": metadata_summary,
                "font_summary": font_summary,
                "layout_summary": layout_summary,
                "hidden_content_summary": hidden_summary,
                "revision_summary": revision_summary,
                "signature_summary": signature_summary,
                "ocr_comparison_summary": ocr_comparison_summary,
                "page_analyses": [structural_unit],
                "evidence": evidence_items,
                "warnings": warnings,
            }
    except CorruptedDocumentError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, KeyError, RuntimeError, ValueError) as exc:
        raise CorruptedDocumentError(
            "Malformed or corrupted DOCX archive could not be parsed safely."
        ) from exc
