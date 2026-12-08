"""Passive hidden-content, annotation, form, tracked-change, comment, and action analyzer."""

import zipfile

from lxml import etree
import pikepdf
import pymupdf

from app.services.forensics.evidence_builder import build_evidence
from app.services.forensics.metadata_analyzer import _safe_parse_zip_xml

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_MAP = {"w": W_NS, "rel": REL_NS}


def _collect_dark_filled_rects(page: pymupdf.Page) -> list[dict[str, float]]:
    """Collect dark-filled vector drawing bounding boxes so white text on dark banners isn't false-flagged."""
    dark_rects: list[dict[str, float]] = []
    try:
        for drawing in page.get_drawings():
            fill = drawing.get("fill")
            rect = drawing.get("rect")
            if fill and rect and len(fill) >= 3:
                # PyMuPDF drawing fill components are floats in [0.0, 1.0]
                luminance = 0.299 * float(fill[0]) + 0.587 * float(fill[1]) + 0.114 * float(fill[2])
                if luminance < 0.68:
                    dark_rects.append(
                        {
                            "x0": float(rect.x0),
                            "y0": float(rect.y0),
                            "x1": float(rect.x1),
                            "y1": float(rect.y1),
                        }
                    )
    except Exception:
        pass
    return dark_rects


def _span_over_dark_background(span_bbox: dict[str, float], dark_rects: list[dict[str, float]]) -> bool:
    cx = (span_bbox["x0"] + span_bbox["x1"]) / 2.0
    cy = (span_bbox["y0"] + span_bbox["y1"]) / 2.0
    for dr in dark_rects:
        if (dr["x0"] - 2.0) <= cx <= (dr["x1"] + 2.0) and (dr["y0"] - 2.0) <= cy <= (dr["y1"] + 2.0):
            return True
    return False


def _inspect_pdf_actions_passively(pk_pdf: pikepdf.Pdf) -> list[dict]:
    """Passively inspect PDF object graph for /JS, /JavaScript, /Launch, /OpenAction, /AA without executing."""
    indicators: list[dict] = []
    suspicious_keys = ("/JS", "/JavaScript", "/Launch", "/SubmitForm", "/ImportData", "/RichMedia")

    try:
        root = pk_pdf.Root
        if "/OpenAction" in root:
            indicators.append(
                {
                    "kind": "OpenAction",
                    "location": "Catalog /Root /OpenAction",
                    "detail": "Document defines an automatic action triggered upon opening.",
                    "high_risk": True,
                }
            )
        if "/AA" in root:
            indicators.append(
                {
                    "kind": "AdditionalActions",
                    "location": "Catalog /Root /AA",
                    "detail": "Catalog defines document-level additional trigger actions (/AA).",
                    "high_risk": True,
                }
            )
        if "/Names" in root and isinstance(root["/Names"], pikepdf.Dictionary):
            names_dict = root["/Names"]
            if "/JavaScript" in names_dict:
                indicators.append(
                    {
                        "kind": "NamedJavaScript",
                        "location": "Catalog /Root /Names /JavaScript",
                        "detail": "Document contains a named JavaScript tree.",
                        "high_risk": True,
                    }
                )
    except Exception:
        pass

    checked_objects = 0
    for obj in pk_pdf.objects:
        checked_objects += 1
        if checked_objects > 8000 or len(indicators) >= 20:
            break
        if not isinstance(obj, pikepdf.Dictionary):
            continue
        for key in suspicious_keys:
            if key in obj:
                objgen = getattr(obj, "objgen", (0, 0))
                indicators.append(
                    {
                        "kind": key.lstrip("/"),
                        "location": f"PDF Object {objgen[0]} {objgen[1]} R",
                        "detail": f"Dictionary contains passive action/script key {key}.",
                        "high_risk": key in {"/JS", "/JavaScript", "/Launch"},
                    }
                )
        if "/S" in obj:
            subtype = str(obj.get("/S"))
            if subtype in {"/JavaScript", "/Launch", "/SubmitForm", "/ImportData"}:
                objgen = getattr(obj, "objgen", (0, 0))
                indicators.append(
                    {
                        "kind": subtype.lstrip("/"),
                        "location": f"PDF Action Object {objgen[0]} {objgen[1]} R",
                        "detail": f"Action dictionary specifies action subtype {subtype}.",
                        "high_risk": subtype in {"/JavaScript", "/Launch"},
                    }
                )

    # Deduplicate by (kind, location)
    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for item in indicators:
        sig = (item["kind"], item["location"])
        if sig not in seen:
            seen.add(sig)
            unique.append(item)
    return unique


def analyze_pdf_hidden_content(
    doc: pymupdf.Document,
    pk_pdf: pikepdf.Pdf,
    pages_spans: dict[int, list[dict]],
    per_page_layout: dict[int, dict],
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, dict[int, dict], list[dict]]:
    """Inspect PDF pages and objects for invisible text, white-on-white text, annotations, forms, files, and JS."""
    evidence: list[dict] = []
    per_page_hidden: dict[int, dict] = {}

    total_invisible_spans = 0
    total_near_white_spans = 0
    total_annotations = 0
    total_form_fields = 0

    for page_idx in range(doc.page_count):
        page_num = page_idx + 1
        page = doc[page_idx]
        spans = pages_spans.get(page_num, [])
        has_full_page_raster = bool(
            per_page_layout.get(page_num, {}).get("has_full_page_raster", False)
        )

        # Check PDF content stream for explicit `3 Tr` (invisible text rendering operator)
        has_tr3_operator = False
        try:
            pk_page = pk_pdf.pages[page_idx]
            for operands, operator in pikepdf.parse_content_stream(pk_page):
                if str(operator) == "Tr" and operands and int(operands[0]) == 3:
                    has_tr3_operator = True
                    break
        except Exception:
            has_tr3_operator = False

        invisible_spans = [s for s in spans if s["alpha"] == 0]
        total_invisible_spans += len(invisible_spans)

        if invisible_spans or has_tr3_operator:
            sample_text = " ".join(s["stripped_text"] for s in invisible_spans[:5])[:120]
            first_bbox = invisible_spans[0]["bbox"] if invisible_spans else None

            if has_full_page_raster:
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="hidden_content",
                        severity="info",
                        title="Invisible text layer detected over full-page raster image (likely OCR/accessibility layer)",
                        description=(
                            f"Page {page_num} contains {len(invisible_spans)} invisible text span(s) "
                            "(PDF rendering mode 3 Tr / alpha 0) paired with a full-page raster image."
                        ),
                        observed_value=(
                            f"Invisible spans={len(invisible_spans)} | Sample='{sample_text or '3 Tr stream operator'}'"
                        ),
                        expected_context=(
                            "Searchable scanned PDFs routinely place an invisible 3 Tr OCR text layer "
                            "over or beneath the scanned page image for search and screen-reader accessibility."
                        ),
                        page_number=page_num,
                        location=first_bbox,
                        reasoning=(
                            "Distinguishes normal searchable-scan OCR layers from hidden text injected into "
                            "purely digital pages, though an altered OCR layer can still differ from the visible scan."
                        ),
                        limitations=(
                            "Use the OCR vs. Native PDF Text Comparison view with Force OCR enabled to verify "
                            "that the invisible text layer matches the visible page image."
                        ),
                    )
                )
            else:
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="hidden_content",
                        severity="medium",
                        title="Hidden invisible-mode text detected on native digital page",
                        description=(
                            f"Page {page_num} contains invisible text (rendering mode 3 Tr / alpha 0) "
                            "without a backing full-page scan image."
                        ),
                        observed_value=(
                            f"Invisible spans={len(invisible_spans)} | Sample='{sample_text or '3 Tr stream operator'}'"
                        ),
                        expected_context=(
                            "Native digital PDFs render readable text visibly (rendering mode 0 Tr) rather "
                            "than hiding invisible text streams."
                        ),
                        page_number=page_num,
                        location=first_bbox,
                        reasoning=(
                            "Invisible text on a digital page is indexed by search/AI parsers while remaining "
                            "unseen by human readers, which can indicate hidden keywords, prompt text, or leftover layers."
                        ),
                        limitations=(
                            "Some accessibility tagging or PDF archival tools emit invisible text markers for "
                            "vector graphics without malicious intent."
                        ),
                    )
                )

        # Near-white / white text on light background
        dark_rects = _collect_dark_filled_rects(page)
        page_white_spans: list[dict] = []
        for sp in spans:
            if sp["alpha"] == 0:
                continue
            r, g, b = sp["rgb"]
            if r >= 240 and g >= 240 and b >= 240:
                if not _span_over_dark_background(sp["bbox"], dark_rects):
                    page_white_spans.append(sp)

        total_near_white_spans += len(page_white_spans)
        if page_white_spans:
            sample_sp = page_white_spans[0]
            preview = " ".join(s["stripped_text"] for s in page_white_spans[:4])[:120]
            evidence.append(
                build_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="hidden_content",
                    severity="medium",
                    title="White or near-white text rendered without dark vector background",
                    description=(
                        f"Page {page_num} contains {len(page_white_spans)} span(s) colored white/near-white "
                        f"({sample_sp['color_hex']}) where no dark vector fill was detected beneath."
                    ),
                    observed_value=f"Color={sample_sp['color_hex']} | Sample='{preview}'",
                    expected_context="Readable body text contrasts against the white PDF canvas unless placed inside a dark banner.",
                    page_number=page_num,
                    location=sample_sp["bbox"],
                    reasoning=(
                        "White-on-white text is invisible to human reviewers on default viewers while remaining "
                        "present in text extraction and search indexes."
                    ),
                    limitations=(
                        "If the page uses a dark raster background image rather than a vector rectangle, "
                        "white foreground text is completely legitimate."
                    ),
                )
            )

        # Annotations inspection
        page_annots: list[dict] = []
        try:
            annot_iter = page.annots() or []
            for annot in annot_iter:
                a_type = annot.type[1] if annot.type and len(annot.type) > 1 else "Unknown"
                a_info = annot.info or {}
                rect = annot.rect
                a_bbox = {
                    "x0": round(float(rect.x0), 2),
                    "y0": round(float(rect.y0), 2),
                    "x1": round(float(rect.x1), 2),
                    "y1": round(float(rect.y1), 2),
                }
                page_annots.append(
                    {
                        "type": a_type,
                        "author": str(a_info.get("title") or "") or None,
                        "contents": str(a_info.get("content") or "")[:160] or None,
                        "mod_date": str(a_info.get("modDate") or "") or None,
                        "flags": int(annot.flags or 0),
                        "bbox": a_bbox,
                    }
                )
        except Exception:
            page_annots = []

        total_annotations += len(page_annots)
        if page_annots:
            masking_types = [
                a for a in page_annots if a["type"] in {"Redact", "FreeText", "Square", "Stamp"}
            ]
            sev = "medium" if masking_types else "info"
            types_summary = ", ".join(sorted({a["type"] for a in page_annots}))
            evidence.append(
                build_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="hidden_content",
                    severity=sev,
                    title=(
                        "Overlay or redaction-style PDF annotations detected"
                        if masking_types
                        else "PDF annotations detected on page"
                    ),
                    description=(
                        f"Page {page_num} contains {len(page_annots)} annotation object(s) "
                        f"of type(s): {types_summary}."
                    ),
                    observed_value=(
                        f"Count={len(page_annots)} | Types={types_summary} | "
                        f"First author={page_annots[0].get('author') or 'unspecified'}"
                    ),
                    expected_context=(
                        "Finalized official documents usually flatten visual edits rather than leaving floating "
                        "FreeText, Square, or unapplied Redact annotations."
                    ),
                    page_number=page_num,
                    location=page_annots[0]["bbox"],
                    reasoning=(
                        "FreeText or filled Square annotations can visually cover original text without "
                        "removing the underlying stream, while comments record editorial notes."
                    ),
                    limitations=(
                        "Review highlights, hyperlinks, and legitimate digital approval stamps are stored "
                        "as standard PDF annotations."
                    ),
                )
            )

        # Interactive form widgets (excluding /Sig fields handled by signature_analyzer)
        page_widgets: list[dict] = []
        try:
            for widget in page.widgets() or []:
                field_type_str = str(widget.field_type_string or "Unknown")
                if field_type_str.lower() == "signature":
                    continue
                rect = widget.rect
                page_widgets.append(
                    {
                        "field_name": str(widget.field_name or "unnamed_field"),
                        "field_type": field_type_str,
                        "value_preview": str(widget.field_value or "")[:80],
                        "bbox": {
                            "x0": round(float(rect.x0), 2),
                            "y0": round(float(rect.y0), 2),
                            "x1": round(float(rect.x1), 2),
                            "y1": round(float(rect.y1), 2),
                        },
                    }
                )
        except Exception:
            page_widgets = []

        total_form_fields += len(page_widgets)
        if page_widgets:
            evidence.append(
                build_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="hidden_content",
                    severity="low",
                    title="Editable interactive AcroForm fields present",
                    description=(
                        f"Page {page_num} contains {len(page_widgets)} editable interactive form widget(s)."
                    ),
                    observed_value=", ".join(
                        f"{w['field_name']} ({w['field_type']})" for w in page_widgets[:6]
                    ),
                    expected_context="Issued certificates and finalized statements are normally flattened so values cannot be edited in a viewer.",
                    page_number=page_num,
                    location=page_widgets[0]["bbox"],
                    reasoning="Unflattened form widgets allow anyone opening the PDF to type new values unless locked by a valid signature.",
                    limitations="Interactive application forms and questionnaires intentionally contain editable AcroForm fields.",
                )
            )

        per_page_hidden[page_num] = {
            "invisible_span_count": len(invisible_spans),
            "has_tr3_operator": has_tr3_operator,
            "near_white_span_count": len(page_white_spans),
            "annotation_count": len(page_annots),
            "annotations": page_annots[:25],
            "form_field_count": len(page_widgets),
            "form_fields": page_widgets[:25],
        }

    # Embedded files / attachments (inspected passively, never extracted or executed)
    embedded_files: list[dict] = []
    try:
        for emb_key in doc.embfile_names():
            info = doc.embfile_info(emb_key) or {}
            embedded_files.append(
                {
                    "name": str(info.get("filename") or emb_key),
                    "size_bytes": int(info.get("size") or 0),
                    "description": str(info.get("desc") or "")[:120] or None,
                }
            )
    except Exception:
        embedded_files = []

    if embedded_files:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="hidden_content",
                severity="medium",
                title="Embedded file attachment(s) inside PDF container",
                description=(
                    f"The PDF embeds {len(embedded_files)} attached file stream(s) (inspected passively without extraction)."
                ),
                observed_value=", ".join(
                    f"{f['name']} ({f['size_bytes']} B)" for f in embedded_files[:6]
                ),
                expected_context="Standard standalone documents rarely carry embedded file attachments.",
                reasoning="Embedded PDF attachments can conceal secondary payloads or carry structured XML invoice data (e.g., Factur-X/ZUGFeRD).",
                limitations="Electronic invoicing standards (Factur-X / ZUGFeRD) legitimately attach machine-readable XML inside PDFs.",
            )
        )

    # Passive JavaScript / automatic action indicators
    action_indicators = _inspect_pdf_actions_passively(pk_pdf)
    for act in action_indicators[:6]:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="hidden_content",
                severity="high" if act["high_risk"] else "medium",
                title=f"Passive PDF {act['kind']} action/script indicator detected",
                description=(
                    f"{act['detail']} Inspected structurally only—no script or action was executed."
                ),
                observed_value=f"{act['kind']} at {act['location']}",
                expected_context="Static business and academic PDFs should not embed executable JavaScript or Launch actions.",
                content_location=act["location"],
                reasoning=(
                    "Embedded PDF JavaScript, OpenAction, or Launch triggers can dynamically alter displayed "
                    "form values at view time or attempt unauthorized viewer actions."
                ),
                limitations=(
                    "Certain legacy dynamic tax or government AcroForms embed field-validation JavaScript legitimately."
                ),
            )
        )

    summary = {
        "document_format": "pdf",
        "total_invisible_spans": total_invisible_spans,
        "total_near_white_spans": total_near_white_spans,
        "total_annotations": total_annotations,
        "total_form_fields": total_form_fields,
        "embedded_files": embedded_files,
        "javascript_or_action_indicators": action_indicators,
        "passive_safety_note": (
            "All embedded files, annotations, URLs, and JavaScript/action entries were inspected "
            "purely as passive data structures; nothing was executed or fetched."
        ),
    }
    return summary, per_page_hidden, evidence


def _is_ooxml_flag_enabled(el: etree._Element | None) -> bool:
    """Return True if an OOXML boolean property tag (like `<w:vanish/>`) is active."""
    if el is None:
        return False
    val = el.get(f"{{{W_NS}}}val")
    if val is None:
        return True
    return val.strip().lower() not in {"0", "false", "off"}


def analyze_docx_hidden_content(
    archive: zipfile.ZipFile,
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, list[dict]]:
    """Inspect DOCX tracked changes (`w:ins`/`w:del`), comments, hidden text (`w:vanish`), media, and `.rels`."""
    evidence: list[dict] = []
    doc_root = _safe_parse_zip_xml(archive, "word/document.xml")
    comments_root = _safe_parse_zip_xml(archive, "word/comments.xml")
    settings_root = _safe_parse_zip_xml(archive, "word/settings.xml")

    tracked_insertions: list[dict] = []
    tracked_deletions: list[dict] = []
    formatting_revisions_count = 0
    hidden_text_runs: list[dict] = []

    if doc_root is not None:
        paragraphs = doc_root.xpath("//w:body//w:p", namespaces=NS_MAP)
        for p_idx, p_el in enumerate(paragraphs, start=1):
            for ins_el in p_el.xpath(".//w:ins", namespaces=NS_MAP):
                txt = "".join(ins_el.xpath(".//w:t/text()", namespaces=NS_MAP)).strip()
                tracked_insertions.append(
                    {
                        "paragraph": p_idx,
                        "author": ins_el.get(f"{{{W_NS}}}author") or "Unknown",
                        "date": ins_el.get(f"{{{W_NS}}}date"),
                        "text": txt[:160],
                    }
                )

            for del_el in p_el.xpath(".//w:del", namespaces=NS_MAP):
                txt = "".join(
                    del_el.xpath(".//w:delText/text() | .//w:t/text()", namespaces=NS_MAP)
                ).strip()
                tracked_deletions.append(
                    {
                        "paragraph": p_idx,
                        "author": del_el.get(f"{{{W_NS}}}author") or "Unknown",
                        "date": del_el.get(f"{{{W_NS}}}date"),
                        "text": txt[:160],
                    }
                )

            formatting_revisions_count += len(
                p_el.xpath(".//w:rPrChange | .//w:pPrChange", namespaces=NS_MAP)
            )

            for r_idx, r_el in enumerate(p_el.findall("w:r", namespaces=NS_MAP), start=1):
                rpr = r_el.find("w:rPr", namespaces=NS_MAP)
                if rpr is None:
                    continue
                vanish = rpr.find("w:vanish", namespaces=NS_MAP)
                web_hidden = rpr.find("w:webHidden", namespaces=NS_MAP)
                if _is_ooxml_flag_enabled(vanish) or _is_ooxml_flag_enabled(web_hidden):
                    txt = "".join(
                        t.text or "" for t in r_el.findall("w:t", namespaces=NS_MAP)
                    ).strip()
                    if txt:
                        hidden_text_runs.append(
                            {
                                "location": f"Paragraph {p_idx}, Run {r_idx}",
                                "property": "w:vanish" if _is_ooxml_flag_enabled(vanish) else "w:webHidden",
                                "text": txt[:160],
                            }
                        )

    if tracked_insertions or tracked_deletions or formatting_revisions_count > 0:
        authors = sorted(
            {
                item["author"]
                for item in (tracked_insertions + tracked_deletions)
                if item.get("author")
            }
        )
        first_loc = (
            f"Paragraph {tracked_insertions[0]['paragraph']}"
            if tracked_insertions
            else (
                f"Paragraph {tracked_deletions[0]['paragraph']}"
                if tracked_deletions
                else "word/document.xml"
            )
        )
        del_preview = (
            f" | Sample deletion='{tracked_deletions[0]['text'][:70]}'"
            if tracked_deletions and tracked_deletions[0]["text"]
            else ""
        )
        ins_preview = (
            f" | Sample insertion='{tracked_insertions[0]['text'][:70]}'"
            if tracked_insertions and tracked_insertions[0]["text"]
            else ""
        )
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="hidden_content",
                severity="medium",
                title="Unaccepted OOXML tracked changes (w:ins / w:del) present",
                description=(
                    f"Detected {len(tracked_insertions)} tracked insertion(s), "
                    f"{len(tracked_deletions)} tracked deletion(s), and "
                    f"{formatting_revisions_count} formatting revision tag(s) in word/document.xml."
                ),
                observed_value=(
                    f"Insertions={len(tracked_insertions)}, Deletions={len(tracked_deletions)}, "
                    f"Authors={authors or ['unspecified']}{ins_preview}{del_preview}"
                ),
                expected_context=(
                    "Finalized distributed documents normally have all tracked revisions accepted, "
                    "whereas unaccepted w:del tags retain deleted text inside the XML."
                ),
                page_number=None,
                content_location=first_loc,
                reasoning=(
                    "Viewers configured to 'Simple/No Markup' hide deleted w:del strings visually even though "
                    "the deleted text remains readable inside the DOCX XML."
                ),
                limitations=(
                    "Draft contracts and collaborative manuscripts intentionally preserve tracked changes "
                    "during legitimate review cycles."
                ),
            )
        )

    if hidden_text_runs:
        sample = hidden_text_runs[0]
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="hidden_content",
                severity="medium",
                title="Hidden OOXML text runs (w:vanish / w:webHidden) detected",
                description=(
                    f"Detected {len(hidden_text_runs)} text run(s) marked hidden via OOXML run properties."
                ),
                observed_value=f"{sample['location']} ({sample['property']}): '{sample['text'][:100]}'",
                expected_context="Standard visible DOCX content does not set w:vanish on text runs.",
                page_number=None,
                content_location=sample["location"],
                reasoning=(
                    "Runs styled with w:vanish are hidden by default in Microsoft Word and LibreOffice "
                    "but remain present in the underlying XML and automated text extractors."
                ),
                limitations=(
                    "Instructional form templates and index/TOC field codes occasionally use hidden text runs legitimately."
                ),
            )
        )

    # Reviewer comments (`word/comments.xml`)
    comments_list: list[dict] = []
    if comments_root is not None:
        for c_el in comments_root.xpath("//w:comment", namespaces=NS_MAP):
            cid = c_el.get(f"{{{W_NS}}}id") or "?"
            c_author = c_el.get(f"{{{W_NS}}}author") or "Unknown"
            c_date = c_el.get(f"{{{W_NS}}}date")
            c_text = " ".join("".join(c_el.itertext()).split())
            comments_list.append(
                {
                    "comment_id": cid,
                    "author": c_author,
                    "date": c_date,
                    "text": c_text[:180],
                }
            )

    if comments_list:
        first_c = comments_list[0]
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="hidden_content",
                severity="low",
                title="Embedded reviewer comments present in word/comments.xml",
                description=f"The DOCX package contains {len(comments_list)} reviewer comment entry/entries.",
                observed_value=(
                    f"Count={len(comments_list)} | Comment #{first_c['comment_id']} by "
                    f"'{first_c['author']}': '{first_c['text'][:90]}'"
                ),
                expected_context="Published documents normally strip internal reviewer comments before distribution.",
                page_number=None,
                content_location=f"word/comments.xml#comment-{first_c['comment_id']}",
                reasoning="Residual comments expose reviewer identities, timestamps, and editorial discussions.",
                limitations="Working drafts and peer-reviewed submissions legitimately contain reviewer comments.",
            )
        )

    # Inspect archive entries for embedded media and OLE/ActiveX objects (never extracted/executed)
    names = archive.namelist()
    media_files: list[dict] = []
    embedded_objects: list[dict] = []
    for entry in names:
        info = archive.getinfo(entry)
        if entry.startswith("word/media/") and not entry.endswith("/"):
            media_files.append({"path": entry, "size_bytes": info.file_size})
        elif (
            entry.startswith(("word/embeddings/", "word/activeX/"))
            and not entry.endswith("/")
        ):
            embedded_objects.append({"path": entry, "size_bytes": info.file_size})

    if embedded_objects:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="hidden_content",
                severity="high",
                title="Embedded OLE or ActiveX binary object(s) inside DOCX package",
                description=(
                    f"Found {len(embedded_objects)} embedded binary object package(s) under word/embeddings or word/activeX "
                    "(inspected passively without execution)."
                ),
                observed_value=", ".join(
                    f"{o['path']} ({o['size_bytes']} B)" for o in embedded_objects[:5]
                ),
                expected_context="Plain Word documents contain XML and standard images rather than embedded OLE binaries.",
                page_number=None,
                content_location=embedded_objects[0]["path"],
                reasoning="Embedded OLE packages can encapsulate external spreadsheets, binaries, or scripts inside a DOCX container.",
                limitations="Embedded Excel charts or Equation Editor objects in academic papers are also stored under word/embeddings.",
            )
        )

    # Inspect `.rels` files passively for external relationships (never fetched!)
    external_relationships: list[dict] = []
    hyperlinks: list[dict] = []
    for rel_member in [n for n in names if n.endswith(".rels")]:
        rel_root = _safe_parse_zip_xml(archive, rel_member)
        if rel_root is None:
            continue
        for rel_el in rel_root:
            if not isinstance(rel_el.tag, str) or not rel_el.tag.endswith("Relationship"):
                continue
            target_mode = (rel_el.get("TargetMode") or "").strip()
            rel_type = (rel_el.get("Type") or "").strip()
            target = (rel_el.get("Target") or "").strip()
            rel_id = (rel_el.get("Id") or "").strip()
            short_type = rel_type.rsplit("/", 1)[-1] if rel_type else "unknown"

            if target_mode.lower() == "external":
                item = {
                    "rels_file": rel_member,
                    "id": rel_id,
                    "type": short_type,
                    "target": target[:240],
                }
                if short_type.lower() == "hyperlink":
                    hyperlinks.append(item)
                else:
                    external_relationships.append(item)

    if external_relationships:
        first_ext = external_relationships[0]
        is_remote_template_or_frame = any(
            r["type"].lower() in {"attachedtemplate", "frame", "oleobject", "subdocument"}
            for r in external_relationships
        )
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="hidden_content",
                severity="high" if is_remote_template_or_frame else "medium",
                title="External non-hyperlink OOXML resource relationship detected",
                description=(
                    f"Detected {len(external_relationships)} external resource reference(s) "
                    f"(types: {', '.join(sorted({r['type'] for r in external_relationships}))}) "
                    "in package relationship files. No external URL was fetched."
                ),
                observed_value=(
                    f"{first_ext['rels_file']} ({first_ext['type']}): Target='{first_ext['target']}'"
                ),
                expected_context="Self-contained DOCX files bundle templates, frames, and images internally rather than linking remote targets.",
                page_number=None,
                content_location=f"{first_ext['rels_file']}#{first_ext['id']}",
                reasoning=(
                    "External attachedTemplate, frame, or linked-image relationships cause Office clients "
                    "to contact remote servers upon document open (tracking beacons or remote template injection)."
                ),
                limitations=(
                    "Corporate network templates stored on intranet shares sometimes leave an external attachedTemplate path."
                ),
            )
        )

    track_revisions_enabled = False
    if settings_root is not None:
        tr_nodes = settings_root.xpath("//w:trackRevisions", namespaces=NS_MAP)
        if tr_nodes and _is_ooxml_flag_enabled(tr_nodes[0]):
            track_revisions_enabled = True

    summary = {
        "document_format": "docx",
        "track_revisions_setting_enabled": track_revisions_enabled,
        "tracked_insertion_count": len(tracked_insertions),
        "tracked_deletion_count": len(tracked_deletions),
        "formatting_revision_count": formatting_revisions_count,
        "tracked_insertions": tracked_insertions[:25],
        "tracked_deletions": tracked_deletions[:25],
        "comment_count": len(comments_list),
        "comments": comments_list[:25],
        "hidden_text_run_count": len(hidden_text_runs),
        "hidden_text_runs": hidden_text_runs[:25],
        "embedded_media_count": len(media_files),
        "embedded_media": media_files[:30],
        "embedded_object_count": len(embedded_objects),
        "embedded_objects": embedded_objects[:20],
        "hyperlink_count": len(hyperlinks),
        "hyperlinks": hyperlinks[:30],
        "external_relationship_count": len(external_relationships),
        "external_relationships": external_relationships[:25],
        "passive_safety_note": (
            "DOCX XML and relationship entries were inspected strictly in memory; "
            "no files were extracted to disk, no macros/objects were run, and no external URLs were contacted."
        ),
    }
    return summary, evidence
