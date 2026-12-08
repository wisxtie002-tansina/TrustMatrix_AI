"""PDF geometric layout & embedded-image analyzer and DOCX structural paragraph/table/section analyzer."""

import statistics
import zipfile

import pymupdf

from app.services.forensics.evidence_builder import build_evidence
from app.services.forensics.metadata_analyzer import _safe_parse_zip_xml

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_MAP = {"w": W_NS}


def _bbox_intersection_ratio(a: dict[str, float], b: dict[str, float]) -> float:
    """Return intersection area divided by the area of the smaller bounding box."""
    ix0 = max(a["x0"], b["x0"])
    iy0 = max(a["y0"], b["y0"])
    ix1 = min(a["x1"], b["x1"])
    iy1 = min(a["y1"], b["y1"])
    iw = ix1 - ix0
    ih = iy1 - iy0
    if iw <= 0.5 or ih <= 0.5:
        return 0.0

    inter_area = iw * ih
    area_a = max((a["x1"] - a["x0"]) * (a["y1"] - a["y0"]), 1.0)
    area_b = max((b["x1"] - b["x0"]) * (b["y1"] - b["y0"]), 1.0)
    return inter_area / min(area_a, area_b)


def _union_bbox(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    return {
        "x0": round(min(a["x0"], b["x0"]), 2),
        "y0": round(min(a["y0"], b["y0"]), 2),
        "x1": round(max(a["x1"], b["x1"]), 2),
        "y1": round(max(a["y1"], b["y1"]), 2),
    }


def analyze_pdf_layout(
    doc: pymupdf.Document,
    pages_spans: dict[int, list[dict]],
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, dict[int, dict], list[dict]]:
    """Inspect PDF page geometry, out-of-bounds text, overlaps, baseline shifts, spacing, and image overlays."""
    evidence: list[dict] = []
    per_page_layout: dict[int, dict] = {}

    dimension_signatures: set[tuple[int, int]] = set()
    rotated_pages: list[int] = []
    total_images = 0
    out_of_bounds_count = 0
    overlap_count = 0
    duplicate_span_count = 0
    baseline_shift_count = 0

    for page_idx in range(doc.page_count):
        page_num = page_idx + 1
        page = doc[page_idx]
        rect = page.rect
        pw = round(float(rect.width), 2)
        ph = round(float(rect.height), 2)
        rotation = int(page.rotation or 0)

        dimension_signatures.add((round(pw), round(ph)))
        if rotation != 0:
            rotated_pages.append(page_num)

        spans = pages_spans.get(page_num, [])
        visible_spans = [s for s in spans if s["alpha"] > 0]

        # Inspect embedded images on this page
        image_items: list[dict] = []
        has_full_page_raster = False
        page_area = max(pw * ph, 1.0)

        for img_tuple in page.get_images(full=True):
            xref = int(img_tuple[0])
            img_w = int(img_tuple[2] or 0)
            img_h = int(img_tuple[3] or 0)
            bpc = int(img_tuple[4] or 0)
            colorspace = str(img_tuple[5] or "")
            img_rects = []
            try:
                img_rects = page.get_image_rects(xref)
            except Exception:
                img_rects = []

            for r in img_rects:
                bbox_dict = {
                    "x0": round(float(r.x0), 2),
                    "y0": round(float(r.y0), 2),
                    "x1": round(float(r.x1), 2),
                    "y1": round(float(r.y1), 2),
                }
                coverage = max(0.0, (r.width * r.height) / page_area)
                if coverage >= 0.65:
                    has_full_page_raster = True
                image_items.append(
                    {
                        "xref": xref,
                        "pixel_width": img_w,
                        "pixel_height": img_h,
                        "bpc": bpc,
                        "colorspace": colorspace,
                        "bbox": bbox_dict,
                        "page_coverage_ratio": round(coverage, 3),
                    }
                )
        total_images += len(image_items)

        # Check small/partial raster image patch overlapping native visible text spans (patch/whiteout overlay)
        patch_reported = 0
        if not has_full_page_raster:
            for img_meta in image_items:
                if img_meta["page_coverage_ratio"] >= 0.55 or patch_reported >= 3:
                    continue
                for sp in visible_spans:
                    if _bbox_intersection_ratio(img_meta["bbox"], sp["bbox"]) >= 0.55:
                        patch_reported += 1
                        evidence.append(
                            build_evidence(
                                scan_id=scan_id,
                                run_id=run_id,
                                category="layout",
                                severity="medium",
                                title="Partial raster image overlaps native PDF text region",
                                description=(
                                    f"An embedded raster image (xref {img_meta['xref']}) overlaps "
                                    f"native text on page {page_num}."
                                ),
                                observed_value=(
                                    f"Image {img_meta['pixel_width']}x{img_meta['pixel_height']} px "
                                    f"overlaps text '{sp['stripped_text'][:60]}'"
                                ),
                                expected_context=(
                                    "Standard native PDFs place figures beside text rather than layering "
                                    "small raster patches directly over text spans."
                                ),
                                page_number=page_num,
                                location=img_meta["bbox"],
                                reasoning=(
                                    "Pasted image patches or scanned signature/stamp crops placed over existing "
                                    "text can visually mask or replace underlying words."
                                ),
                                limitations=(
                                    "Transparent signature stamps, company seals, or decorative background logos "
                                    "legitimately overlap text."
                                ),
                            )
                        )
                        break

        # 1. Spans extending outside visible page boundaries
        page_oob = 0
        margin_tol = 3.0
        for sp in spans:
            bb = sp["bbox"]
            outside = (
                bb["x0"] < rect.x0 - margin_tol
                or bb["y0"] < rect.y0 - margin_tol
                or bb["x1"] > rect.x1 + margin_tol
                or bb["y1"] > rect.y1 + margin_tol
            )
            if outside:
                out_of_bounds_count += 1
                if page_oob < 4:
                    page_oob += 1
                    evidence.append(
                        build_evidence(
                            scan_id=scan_id,
                            run_id=run_id,
                            category="layout",
                            severity="medium",
                            title="Text positioned outside visible page boundaries",
                            description=(
                                f"A text span on page {page_num} lies partially or wholly outside "
                                f"the {pw}x{ph} pt visible page box."
                            ),
                            observed_value=(
                                f"Span bbox={bb} vs Page rect=(0, 0, {pw}, {ph}) | "
                                f"Text='{sp['stripped_text'][:80]}'"
                            ),
                            expected_context="Visible PDF text spans remain inside the page MediaBox/CropBox.",
                            page_number=page_num,
                            location=bb,
                            reasoning=(
                                "Cropping a PDF without removing clipped objects—or placing off-canvas text—leaves "
                                "extractable text outside the visible page frame."
                            ),
                            limitations=(
                                "Bleed marks, cropped slide exports, and print trim annotations can extend past "
                                "the visible CropBox legitimately."
                            ),
                        )
                    )

        # 2. Pairwise overlapping / duplicate visible text spans & baseline shifts
        page_overlaps_reported = 0
        page_baseline_reported = 0
        cap_spans = visible_spans[:400]  # Bound pairwise geometric check safely

        for idx_a in range(len(cap_spans)):
            sp_a = cap_spans[idx_a]
            bb_a = sp_a["bbox"]
            for idx_b in range(idx_a + 1, len(cap_spans)):
                sp_b = cap_spans[idx_b]
                bb_b = sp_b["bbox"]

                # Quick vertical reject
                if bb_b["y0"] > bb_a["y1"] + 6.0 or bb_a["y0"] > bb_b["y1"] + 6.0:
                    continue

                ratio = _bbox_intersection_ratio(bb_a, bb_b)
                same_line_seq = (
                    sp_a["block_num"] == sp_b["block_num"]
                    and sp_a["line_num"] == sp_b["line_num"]
                )

                if ratio >= 0.48 and (not same_line_seq or bb_b["x0"] < bb_a["x1"] - 3.5):
                    overlap_count += 1
                    norm_a = " ".join(sp_a["stripped_text"].split()).lower()
                    norm_b = " ".join(sp_b["stripped_text"].split()).lower()
                    combined_loc = _union_bbox(bb_a, bb_b)

                    if norm_a == norm_b and len(norm_a) >= 2:
                        duplicate_span_count += 1
                        if page_overlaps_reported < 4:
                            page_overlaps_reported += 1
                            evidence.append(
                                build_evidence(
                                    scan_id=scan_id,
                                    run_id=run_id,
                                    category="layout",
                                    severity="medium",
                                    title="Duplicate overlapping text spans at identical coordinates",
                                    description=(
                                        f"Two distinct PDF text spans render the same text on top of each "
                                        f"other on page {page_num}."
                                    ),
                                    observed_value=f"Duplicated text='{sp_a['stripped_text'][:80]}'",
                                    expected_context="Standard text layout emits each visible word once per coordinates.",
                                    page_number=page_num,
                                    location=combined_loc,
                                    reasoning=(
                                        "Duplicate stacked text layers can result from pasting a second text layer "
                                        "or from faux-bold / drop-shadow PDF rendering tricks."
                                    ),
                                    limitations=(
                                        "Some legacy desktop publishing drivers simulate bold text by drawing the "
                                        "same string twice with a sub-point offset."
                                    ),
                                )
                            )
                    elif len(norm_a) >= 2 and len(norm_b) >= 2:
                        if page_overlaps_reported < 4:
                            page_overlaps_reported += 1
                            evidence.append(
                                build_evidence(
                                    scan_id=scan_id,
                                    run_id=run_id,
                                    category="layout",
                                    severity="high",
                                    title="Conflicting overlapping text spans (suspicious text overlay)",
                                    description=(
                                        f"Two different visible text strings occupy overlapping bounding boxes "
                                        f"on page {page_num}."
                                    ),
                                    observed_value=(
                                        f"Span A='{sp_a['stripped_text'][:60]}' vs "
                                        f"Span B='{sp_b['stripped_text'][:60]}'"
                                    ),
                                    expected_context="Non-overlapping bounding boxes for distinct words on the same page.",
                                    page_number=page_num,
                                    location=combined_loc,
                                    reasoning=(
                                        "Typing new text over an existing PDF line (often with an intervening "
                                        "filled shape) leaves both the old and new strings at the same coordinates."
                                    ),
                                    limitations=(
                                        "Diagonal watermarks (e.g., 'DRAFT' or 'CONFIDENTIAL') or form labels "
                                        "can intersect body text legitimately."
                                    ),
                                )
                            )

                # Baseline misalignment check for horizontally adjacent spans on the same visual row
                elif not same_line_seq and page_baseline_reported < 3:
                    v_overlap = min(bb_a["y1"], bb_b["y1"]) - max(bb_a["y0"], bb_b["y0"])
                    min_h = max(min(bb_a["y1"] - bb_a["y0"], bb_b["y1"] - bb_b["y0"]), 1.0)
                    left_bb, right_bb = (
                        (bb_a, bb_b) if bb_a["x0"] <= bb_b["x0"] else (bb_b, bb_a)
                    )
                    h_gap = right_bb["x0"] - left_bb["x1"]
                    baseline_diff = abs(sp_a["origin_y"] - sp_b["origin_y"])

                    if (
                        (v_overlap / min_h) >= 0.45
                        and 0.0 <= h_gap <= 22.0
                        and abs(sp_a["font_size"] - sp_b["font_size"]) <= 1.0
                        and 1.8 <= baseline_diff <= 6.0
                    ):
                        baseline_shift_count += 1
                        page_baseline_reported += 1
                        evidence.append(
                            build_evidence(
                                scan_id=scan_id,
                                run_id=run_id,
                                category="layout",
                                severity="low",
                                title="Vertical baseline misalignment between adjacent text regions",
                                description=(
                                    f"Horizontally adjacent text spans on page {page_num} sit on baselines "
                                    f"offset by {round(baseline_diff, 2)} pt."
                                ),
                                observed_value=(
                                    f"'{sp_a['stripped_text'][:45]}' (y={sp_a['origin_y']}) vs "
                                    f"'{sp_b['stripped_text'][:45]}' (y={sp_b['origin_y']})"
                                ),
                                expected_context="Words on the same visual text row normally share an exact baseline coordinate.",
                                page_number=page_num,
                                location=_union_bbox(bb_a, bb_b),
                                reasoning=(
                                    "Freehand text boxes added via PDF editors or form fillers often sit slightly "
                                    "above or below the native typeset baseline."
                                ),
                                limitations=(
                                    "Pre-printed PDF forms filled interactively in a viewer routinely show "
                                    "slight baseline offsets between field labels and filled values."
                                ),
                            )
                        )

        # 3. Block line-spacing irregularity check inside multi-line paragraphs
        blocks_lines: dict[int, dict[int, float]] = {}
        blocks_line_bboxes: dict[int, dict[int, dict]] = {}
        for sp in visible_spans:
            bnum = sp["block_num"]
            lnum = sp["line_num"]
            blocks_lines.setdefault(bnum, {})[lnum] = sp["origin_y"]
            blocks_line_bboxes.setdefault(bnum, {})[lnum] = sp["line_bbox"]

        spacing_anomaly_reported = False
        for bnum, line_y_map in blocks_lines.items():
            if len(line_y_map) < 5 or spacing_anomaly_reported:
                continue
            ordered = sorted(line_y_map.items(), key=lambda kv: kv[1])
            gaps = [
                ordered[i + 1][1] - ordered[i][1]
                for i in range(len(ordered) - 1)
                if (ordered[i + 1][1] - ordered[i][1]) > 1.0
            ]
            if len(gaps) >= 4:
                med_gap = statistics.median(gaps)
                if med_gap > 4.0:
                    for idx_g, g in enumerate(gaps):
                        if g > med_gap * 2.75 or g < med_gap * 0.42:
                            spacing_anomaly_reported = True
                            anomaly_lnum = ordered[idx_g + 1][0]
                            loc_bb = blocks_line_bboxes[bnum].get(anomaly_lnum)
                            evidence.append(
                                build_evidence(
                                    scan_id=scan_id,
                                    run_id=run_id,
                                    category="layout",
                                    severity="low",
                                    title="Irregular line spacing inside continuous text block",
                                    description=(
                                        f"Block {bnum} on page {page_num} shows a line pitch of {round(g, 2)} pt "
                                        f"compared with a median block pitch of {round(med_gap, 2)} pt."
                                    ),
                                    observed_value=f"Line gap={round(g, 2)} pt (median={round(med_gap, 2)} pt)",
                                    expected_context="Lines inside a single typeset paragraph maintain uniform leading.",
                                    page_number=page_num,
                                    location=loc_bb,
                                    reasoning="Deleting or inserting a line inside a fixed PDF block can leave abnormal vertical gaps.",
                                    limitations="PyMuPDF sometimes groups a subheading and body paragraph into one text block.",
                                )
                            )
                            break

        per_page_layout[page_num] = {
            "width_pt": pw,
            "height_pt": ph,
            "rotation_degrees": rotation,
            "visible_span_count": len(visible_spans),
            "embedded_image_count": len(image_items),
            "has_full_page_raster": has_full_page_raster,
            "images": image_items[:20],
        }

    if len(dimension_signatures) > 1:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="layout",
                severity="low",
                title="Inconsistent page dimensions across multi-page PDF",
                description="Pages in this PDF do not all share the same physical width and height.",
                observed_value="Distinct page sizes (pt): "
                + ", ".join(f"{w}x{h}" for w, h in sorted(dimension_signatures)),
                expected_context="Single-source PDF exports generally use a uniform page size (e.g., A4 or Letter).",
                reasoning=(
                    "Mixed page sizes frequently indicate that pages from different source documents or "
                    "scanners were merged into one PDF."
                ),
                limitations=(
                    "Appendices, landscape spreadsheets, or scanned attachments legitimately combine "
                    "different page sizes."
                ),
            )
        )

    if rotated_pages:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="layout",
                severity="info",
                title="Non-zero page rotation flag present",
                description="One or more PDF pages define a non-zero /Rotate dictionary attribute.",
                observed_value=f"Rotated pages: {rotated_pages}",
                expected_context="Standard portrait exports have 0° page rotation.",
                reasoning="Scanners and landscape page insertions apply /Rotate metadata.",
                limitations="Page rotation is normal in scanned packets and landscape figures.",
            )
        )

    summary = {
        "document_format": "pdf",
        "page_count": doc.page_count,
        "distinct_page_sizes": [
            {"width_pt": w, "height_pt": h} for w, h in sorted(dimension_signatures)
        ],
        "rotated_pages": rotated_pages,
        "total_embedded_images": total_images,
        "out_of_bounds_span_count": out_of_bounds_count,
        "overlapping_span_pair_count": overlap_count,
        "duplicate_overlapping_span_count": duplicate_span_count,
        "baseline_shift_count": baseline_shift_count,
    }
    return summary, per_page_layout, evidence


def analyze_docx_layout(
    archive: zipfile.ZipFile,
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, list[dict]]:
    """Inspect DOCX structural layout: paragraphs, tables, sections, page breaks, and floating text boxes."""
    evidence: list[dict] = []
    doc_root = _safe_parse_zip_xml(archive, "word/document.xml")

    if doc_root is None:
        return {
            "document_format": "docx",
            "paragraph_count": 0,
            "table_count": 0,
            "section_count": 0,
            "explicit_page_break_count": 0,
            "floating_textbox_count": 0,
        }, evidence

    paragraphs = doc_root.xpath("//w:body/w:p", namespaces=NS_MAP)
    tables = doc_root.xpath("//w:body//w:tbl", namespaces=NS_MAP)
    sections = doc_root.xpath("//w:sectPr", namespaces=NS_MAP)
    page_breaks = doc_root.xpath("//w:br[@w:type='page']", namespaces=NS_MAP)
    textboxes = doc_root.xpath("//w:txbxContent", namespaces=NS_MAP)

    alignments: dict[str, int] = {}
    for p_el in paragraphs:
        jc = p_el.xpath("./w:pPr/w:jc/@w:val", namespaces=NS_MAP)
        align_val = str(jc[0]) if jc else "left_or_inherited"
        alignments[align_val] = alignments.get(align_val, 0) + 1

    table_summaries: list[dict] = []
    for t_idx, tbl in enumerate(tables, start=1):
        rows = tbl.findall("w:tr", namespaces=NS_MAP)
        col_counts = [len(r.findall("w:tc", namespaces=NS_MAP)) for r in rows]
        table_summaries.append(
            {
                "table_index": t_idx,
                "row_count": len(rows),
                "min_cols": min(col_counts) if col_counts else 0,
                "max_cols": max(col_counts) if col_counts else 0,
            }
        )

    section_sizes: set[tuple[str, str]] = set()
    for sect in sections:
        pg_sz = sect.find("w:pgSz", namespaces=NS_MAP)
        if pg_sz is not None:
            w_val = pg_sz.get(f"{{{W_NS}}}w") or "auto"
            h_val = pg_sz.get(f"{{{W_NS}}}h") or "auto"
            section_sizes.add((w_val, h_val))

    if len(section_sizes) > 1:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="layout",
                severity="low",
                title="Multiple DOCX sections with differing page geometries",
                description=(
                    f"Document defines {len(sections)} OOXML sections across {len(section_sizes)} "
                    "distinct page dimension settings."
                ),
                observed_value="Section w:pgSz twips: "
                + ", ".join(f"{w}x{h}" for w, h in sorted(section_sizes)),
                expected_context="Single-section Word documents maintain one consistent w:pgSz definition.",
                page_number=None,
                content_location="word/document.xml#w:sectPr",
                reasoning="Mixed section geometries can occur when pages/chapters are pasted from another template.",
                limitations="Landscape table sections inside a portrait report legitimately change w:pgSz.",
            )
        )

    if textboxes:
        samples: list[str] = []
        for idx_tb, tb in enumerate(textboxes[:3], start=1):
            txt = " ".join("".join(tb.itertext()).split())[:70]
            if txt:
                samples.append(f"TextBox {idx_tb}: '{txt}'")
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="layout",
                severity="low",
                title="Floating OOXML drawing text box(es) detected",
                description=(
                    f"Found {len(textboxes)} floating drawing text box container(s) (w:txbxContent) "
                    "positioned independently of normal paragraph flow."
                ),
                observed_value="; ".join(samples) if samples else f"{len(textboxes)} w:txbxContent element(s)",
                expected_context="Standard body text flows sequentially in w:body paragraphs or w:tbl cells.",
                page_number=None,
                content_location="word/document.xml#w:txbxContent",
                reasoning=(
                    "Floating Word text boxes can be positioned over tables or paragraphs to visually "
                    "overlay text outside the main paragraph stream."
                ),
                limitations=(
                    "Sidebars, cover-page callouts, and diagram labels in Word templates routinely use w:txbxContent."
                ),
            )
        )

    summary = {
        "document_format": "docx",
        "paragraph_count": len(paragraphs),
        "table_count": len(tables),
        "tables": table_summaries[:20],
        "section_count": len(sections),
        "explicit_page_break_count": len(page_breaks),
        "floating_textbox_count": len(textboxes),
        "paragraph_alignments": alignments,
        "docx_pagination_note": (
            "OOXML DOCX files are flow documents; exact rendered page numbers depend on the viewing "
            "application and installed fonts, so findings reference stable Paragraph, Run, and Table identifiers."
        ),
    }
    return summary, evidence
