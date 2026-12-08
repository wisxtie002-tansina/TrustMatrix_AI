"""Passive PDF trailer and incremental update / revision indicator analyzer."""

import re

import pikepdf

from app.services.forensics.evidence_builder import build_evidence

EOF_PATTERN = re.compile(rb"%%EOF")
PREV_PATTERN = re.compile(rb"/Prev\s+(\d+)")
XREF_PATTERN = re.compile(rb"\bxref\b")


def analyze_pdf_revisions(
    raw_pdf_bytes: bytes,
    pk_pdf: pikepdf.Pdf,
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, list[dict]]:
    """Inspect PDF bytes and trailer structures for incremental update and revision indicators."""
    evidence: list[dict] = []

    eof_offsets = [m.start() for m in EOF_PATTERN.finditer(raw_pdf_bytes)]
    eof_count = len(eof_offsets)
    prev_offsets = [int(m.group(1)) for m in PREV_PATTERN.finditer(raw_pdf_bytes)]
    classic_xref_count = len(XREF_PATTERN.findall(raw_pdf_bytes))
    is_linearized = bool(pk_pdf.is_linearized)

    trailing_bytes_after_last_eof = 0
    if eof_offsets:
        last_end = eof_offsets[-1] + len(b"%%EOF")
        remainder = raw_pdf_bytes[last_end:].strip(b"\r\n \t\x00")
        trailing_bytes_after_last_eof = len(remainder)

    trailer_id_first: str | None = None
    trailer_id_second: str | None = None
    trailer_ids_differ = False
    try:
        if "/ID" in pk_pdf.trailer and len(pk_pdf.trailer["/ID"]) >= 2:
            trailer_id_first = bytes(pk_pdf.trailer["/ID"][0]).hex()
            trailer_id_second = bytes(pk_pdf.trailer["/ID"][1]).hex()
            trailer_ids_differ = trailer_id_first != trailer_id_second
    except Exception:
        pass

    # Linearized PDFs naturally contain 2 %%EOF markers (front-page xref + main xref)
    estimated_incremental_updates = max(
        0, eof_count - (2 if is_linearized and eof_count >= 2 else 1)
    )

    if estimated_incremental_updates > 0 or (len(prev_offsets) > (1 if is_linearized else 0)):
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="revision",
                severity="low",
                title="PDF incremental save / multiple revision markers detected",
                description=(
                    f"Detected {eof_count} %%EOF trailer marker(s) and {len(prev_offsets)} /Prev "
                    f"cross-reference pointer(s) (estimated {max(estimated_incremental_updates, 1)} "
                    "incremental update generation(s) after initial PDF creation)."
                ),
                observed_value=(
                    f"eof_count={eof_count}, eof_offsets={eof_offsets[:10]}, "
                    f"prev_pointers={prev_offsets[:10]}, linearized={is_linearized}"
                ),
                expected_context=(
                    "A single-pass exported PDF normally contains one %%EOF marker (or two when linearized for fast web view)."
                ),
                reasoning=(
                    "Incremental updates append modified or newly added PDF objects to the end of the file, "
                    "showing the PDF was re-saved, annotated, form-filled, or digitally signed after initial creation."
                ),
                limitations=(
                    "Legitimate PDF editors (Adobe Acrobat, macOS Preview), digital signature workflows, "
                    "and browser form saves routinely append incremental updates; an incremental save is NOT "
                    "by itself malicious, and full prior page states cannot always be reconstructed if streams were compressed."
                ),
            )
        )
    elif trailer_ids_differ:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="revision",
                severity="info",
                title="PDF trailer /ID array indicates a subsequent save generation",
                description=(
                    "The permanent file identifier (ID[0]) and modification identifier (ID[1]) in the PDF "
                    "trailer differ, even though the file currently contains a single consolidated cross-reference table."
                ),
                observed_value=f"ID[0]={trailer_id_first} vs ID[1]={trailer_id_second}",
                expected_context="Freshly generated first-generation PDFs frequently write identical ID[0] and ID[1] hashes.",
                reasoning=(
                    "A differing ID[1] value indicates the PDF was modified and re-saved (full rewrite) at least once, "
                    "though previous object revisions are no longer present in the consolidated file."
                ),
                limitations=(
                    "Some PDF libraries intentionally generate distinct random values for ID[0] and ID[1] on initial creation, "
                    "and full-rewrite saves prevent historical revision reconstruction."
                ),
            )
        )

    if trailing_bytes_after_last_eof > 0:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="revision",
                severity="medium",
                title="Unexpected non-whitespace bytes appended after final %%EOF marker",
                description=(
                    f"Found {trailing_bytes_after_last_eof} non-whitespace byte(s) after the final PDF %%EOF trailer."
                ),
                observed_value=f"trailing_bytes={trailing_bytes_after_last_eof} after offset {eof_offsets[-1]}",
                expected_context="Compliant PDF files terminate immediately after %%EOF and optional newline bytes.",
                reasoning="Appended data past %%EOF can indicate truncated incremental edits, appended payloads, or non-standard transport wrappers.",
                limitations="Certain legacy download gateways or print spoolers occasionally pad trailing bytes benignly.",
            )
        )

    summary = {
        "supported": True,
        "eof_marker_count": eof_count,
        "eof_byte_offsets": eof_offsets[:25],
        "prev_pointer_count": len(prev_offsets),
        "prev_byte_offsets": prev_offsets[:25],
        "classic_xref_keyword_count": classic_xref_count,
        "is_linearized": is_linearized,
        "estimated_incremental_updates": estimated_incremental_updates,
        "trailer_id_original": trailer_id_first,
        "trailer_id_modified": trailer_id_second,
        "trailer_ids_differ": trailer_ids_differ,
        "trailing_bytes_after_last_eof": trailing_bytes_after_last_eof,
        "reconstruction_note": (
            "Incremental updates are commonly produced by legitimate PDF editors, form fillers, and "
            "cryptographic signatures. When a PDF is saved via full rewrite ('Save As' / optimization), "
            "prior object revisions cannot be reconstructed from the resulting file."
        ),
    }
    return summary, evidence
