"""PDF and DOCX font family, font size, micro-text, and intra-line consistency analyzer."""

from collections import Counter
import re
import zipfile

from lxml import etree
import pymupdf

from app.services.forensics.evidence_builder import build_evidence
from app.services.forensics.metadata_analyzer import _safe_parse_zip_xml

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_MAP = {"w": W_NS}

SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")
STYLE_SUFFIX_RE = re.compile(
    r"[-,](BoldItalic|BoldOblique|Bold|Italic|Oblique|Regular|Roman|Medium|Light|Semibold|SemiBold|PSMT|MT)+$",
    re.IGNORECASE,
)
PURE_PUNCT_OR_BULLET_RE = re.compile(r"^[\W_•·▪◦–—\-:;,.()/\\|]+$", re.UNICODE)


def normalize_font_family(raw_font: str | None) -> str:
    """Normalize a PDF/DOCX font name into its base family (removing subset tag & style suffix)."""
    if not raw_font:
        return "Unknown"
    cleaned = SUBSET_PREFIX_RE.sub("", raw_font.strip())
    cleaned = STYLE_SUFFIX_RE.sub("", cleaned)
    cleaned = STYLE_SUFFIX_RE.sub("", cleaned)
    return cleaned.strip() or raw_font.strip()


def int_color_to_hex(color_int: int | None) -> tuple[str, tuple[int, int, int]]:
    """Convert PyMuPDF 24-bit integer sRGB color into `('#RRGGBB', (r, g, b))`."""
    val = int(color_int or 0) & 0xFFFFFF
    r = (val >> 16) & 0xFF
    g = (val >> 8) & 0xFF
    b = val & 0xFF
    return f"#{r:02X}{g:02X}{b:02X}", (r, g, b)


def extract_pdf_page_spans(page: pymupdf.Page, page_number: int) -> list[dict]:
    """Extract rich text span dictionaries for a single PDF page."""
    # Disable MediaBox clipping so text placed partly or fully outside the visible
    # page is still extracted (otherwise off-canvas hidden text is silently dropped
    # and overhanging spans are truncated).
    unclipped_flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_MEDIABOX_CLIP
    text_dict = page.get_text(
        "dict", flags=unclipped_flags, clip=pymupdf.INFINITE_RECT()
    )
    spans_out: list[dict] = []

    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        block_num = int(block.get("number", 0))
        lines = block.get("lines", [])
        block_line_count = len(lines)

        for line_idx, line in enumerate(lines):
            line_bbox = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
            for span_idx, span in enumerate(line.get("spans", [])):
                raw_text = span.get("text", "")
                if not raw_text or not raw_text.strip():
                    continue
                font_name = str(span.get("font") or "Unknown")
                font_size = round(float(span.get("size") or 0.0), 2)
                flags = int(span.get("flags") or 0)
                alpha = int(span.get("alpha", 255))
                color_hex, rgb = int_color_to_hex(span.get("color", 0))
                bbox_tuple = tuple(round(float(v), 2) for v in span.get("bbox", (0, 0, 0, 0)))
                origin = span.get("origin", (bbox_tuple[0], bbox_tuple[3]))

                spans_out.append(
                    {
                        "page_number": page_number,
                        "block_num": block_num,
                        "block_line_count": block_line_count,
                        "line_num": line_idx,
                        "span_num": span_idx,
                        "font_name": font_name,
                        "font_family": normalize_font_family(font_name),
                        "font_size": font_size,
                        "flags": flags,
                        "color_hex": color_hex,
                        "rgb": rgb,
                        "alpha": alpha,
                        "bbox": {
                            "x0": bbox_tuple[0],
                            "y0": bbox_tuple[1],
                            "x1": bbox_tuple[2],
                            "y1": bbox_tuple[3],
                        },
                        "line_bbox": {
                            "x0": round(float(line_bbox[0]), 2),
                            "y0": round(float(line_bbox[1]), 2),
                            "x1": round(float(line_bbox[2]), 2),
                            "y1": round(float(line_bbox[3]), 2),
                        },
                        "origin_y": round(float(origin[1]), 2),
                        "text": raw_text,
                        "stripped_text": raw_text.strip(),
                        "char_count": len(raw_text.strip()),
                    }
                )

    return spans_out


def _is_header_or_footer(span: dict, page_height: float) -> bool:
    if page_height <= 0:
        return False
    y0 = span["bbox"]["y0"]
    y1 = span["bbox"]["y1"]
    return y1 <= page_height * 0.08 or y0 >= page_height * 0.92


def _is_superscript_or_symbol(span: dict, reference_size: float) -> bool:
    txt = span["stripped_text"]
    if PURE_PUNCT_OR_BULLET_RE.match(txt):
        return True
    if len(txt) <= 3 and span["font_size"] < reference_size * 0.8:
        return True
    return False


def analyze_pdf_fonts(
    pages_spans: dict[int, list[dict]],
    page_dimensions: dict[int, tuple[float, float]],
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, dict[int, dict], list[dict]]:
    """Analyze PDF font inventory, mid-line font/size changes, outlier body fonts, and micro-text."""
    evidence: list[dict] = []
    per_page_font_summary: dict[int, dict] = {}

    global_font_counter: Counter[str] = Counter()
    global_family_counter: Counter[str] = Counter()
    global_size_counter: Counter[float] = Counter()
    font_pages_map: dict[str, set[int]] = {}
    total_spans = 0

    for page_num, spans in sorted(pages_spans.items()):
        _pw, ph = page_dimensions.get(page_num, (595.0, 842.0))
        visible_spans = [s for s in spans if s["alpha"] > 0]
        total_spans += len(spans)

        page_fonts: Counter[str] = Counter()
        page_families: Counter[str] = Counter()
        page_sizes: Counter[float] = Counter()

        for sp in spans:
            chars = max(sp["char_count"], 1)
            page_fonts[sp["font_name"]] += chars
            page_families[sp["font_family"]] += chars
            page_sizes[sp["font_size"]] += chars

            global_font_counter[sp["font_name"]] += chars
            global_family_counter[sp["font_family"]] += chars
            global_size_counter[sp["font_size"]] += chars
            font_pages_map.setdefault(sp["font_name"], set()).add(page_num)

        # Determine dominant body font size and family (excluding header/footer zones)
        body_candidates = [s for s in visible_spans if not _is_header_or_footer(s, ph)]
        body_size_counter: Counter[float] = Counter()
        body_family_counter: Counter[str] = Counter()
        for sp in body_candidates:
            body_size_counter[sp["font_size"]] += sp["char_count"]
            body_family_counter[sp["font_family"]] += sp["char_count"]

        dominant_body_size = (
            body_size_counter.most_common(1)[0][0] if body_size_counter else None
        )
        dominant_body_family = (
            body_family_counter.most_common(1)[0][0] if body_family_counter else None
        )
        total_body_chars = sum(body_family_counter.values())

        # 1. Check intra-line unexpected font-family or font-size switches
        lines_grouped: dict[tuple[int, int], list[dict]] = {}
        for sp in visible_spans:
            lines_grouped.setdefault((sp["block_num"], sp["line_num"]), []).append(sp)

        midline_findings_on_page = 0
        for (_bnum, _lnum), line_spans in lines_grouped.items():
            if len(line_spans) < 2 or midline_findings_on_page >= 6:
                continue

            # Ignore table-like multi-column rows where spans have large horizontal gaps (> 35 pt)
            sorted_ls = sorted(line_spans, key=lambda item: item["bbox"]["x0"])
            max_gap = max(
                sorted_ls[i + 1]["bbox"]["x0"] - sorted_ls[i]["bbox"]["x1"]
                for i in range(len(sorted_ls) - 1)
            )
            if max_gap > 35.0:
                continue

            ref_size = max(s["font_size"] for s in sorted_ls)
            substantive = [
                s for s in sorted_ls if not _is_superscript_or_symbol(s, ref_size)
            ]
            if len(substantive) < 2:
                continue

            distinct_families = list(
                dict.fromkeys(s["font_family"] for s in substantive)
            )
            if len(distinct_families) > 1:
                minority_span = substantive[-1]
                line_preview = " ".join(s["stripped_text"] for s in sorted_ls)[:120]
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="font",
                        severity="medium",
                        title="Unexpected font-family change within a single text line",
                        description=(
                            f"Page {page_num} mixes multiple base font families inside the same continuous line."
                        ),
                        observed_value=(
                            f"Families={distinct_families} | Line='{line_preview}'"
                        ),
                        expected_context=(
                            "Continuous prose lines generally retain a single base font family "
                            "(even when bold or italic emphasis is applied)."
                        ),
                        page_number=page_num,
                        location=minority_span["bbox"],
                        reasoning=(
                            "Post-creation text patching often introduces a substitute font when the "
                            "original embedded font subset lacks the replacement characters."
                        ),
                        limitations=(
                            "Inline code snippets, bilingual script fallback (e.g., Latin + Bangla fonts), "
                            "or mathematical symbols can legitimately switch font families mid-line."
                        ),
                    )
                )
                midline_findings_on_page += 1

            distinct_sizes = sorted({s["font_size"] for s in substantive})
            if len(distinct_sizes) > 1 and (distinct_sizes[-1] - distinct_sizes[0]) >= 1.5:
                target_span = min(substantive, key=lambda s: abs(s["font_size"] - distinct_sizes[-1]))
                line_preview = " ".join(s["stripped_text"] for s in sorted_ls)[:120]
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="font",
                        severity="medium",
                        title="Unexpected font-size variation within a single text line",
                        description=(
                            f"Text spans on the same continuous line on page {page_num} differ by "
                            f"{round(distinct_sizes[-1] - distinct_sizes[0], 2)} pt."
                        ),
                        observed_value=(
                            f"Sizes={distinct_sizes} pt | Line='{line_preview}'"
                        ),
                        expected_context="Adjacent words on the same non-heading line normally share an identical point size.",
                        page_number=page_num,
                        location=target_span["bbox"],
                        reasoning=(
                            "Inserted or overwritten figures/dates sometimes fail to match the exact "
                            "fractional point size of surrounding text."
                        ),
                        limitations=(
                            "Drop caps, stylized forms, or inline badges may intentionally mix font sizes."
                        ),
                    )
                )
                midline_findings_on_page += 1

        # 2. Outlier font family on body lines (excluding headings, headers, footers)
        if (
            dominant_body_family
            and dominant_body_size
            and total_body_chars >= 40
            and (body_family_counter[dominant_body_family] / total_body_chars) >= 0.75
        ):
            reported_outlier_families: set[str] = set()
            for sp in body_candidates:
                fam = sp["font_family"]
                if (
                    fam == dominant_body_family
                    or fam in reported_outlier_families
                    or PURE_PUNCT_OR_BULLET_RE.match(sp["stripped_text"])
                ):
                    continue
                # Exclude clear headings (single-line block with noticeably larger font size)
                if sp["block_line_count"] == 1 and sp["font_size"] >= dominant_body_size + 2.0:
                    continue
                fam_share = body_family_counter[fam] / total_body_chars
                if fam_share <= 0.12 and sp["char_count"] >= 2:
                    reported_outlier_families.add(fam)
                    evidence.append(
                        build_evidence(
                            scan_id=scan_id,
                            run_id=run_id,
                            category="font",
                            severity="low",
                            title="Minority outlier font family in body region",
                            description=(
                                f"A small text region on page {page_num} uses '{fam}' ({round(fam_share * 100, 1)}% "
                                f"of body text) while the dominant body font is '{dominant_body_family}'."
                            ),
                            observed_value=(
                                f"Font='{sp['font_name']}' ({sp['font_size']} pt) | Text='{sp['stripped_text'][:80]}'"
                            ),
                            expected_context=f"Dominant page body font: '{dominant_body_family}' ({dominant_body_size} pt).",
                            page_number=page_num,
                            location=sp["bbox"],
                            reasoning=(
                                "Isolated spans rendered in a minority font can indicate later form filling "
                                "or selective text replacement."
                            ),
                            limitations=(
                                "Stamps, callout boxes, watermarks, or secondary-script words often legitimately "
                                "use a distinct typeface."
                            ),
                        )
                    )

        # 3. Extremely small micro-text (< 4.0 pt) & unusual character spacing
        micro_reported = 0
        spacing_reported = 0
        for sp in visible_spans:
            if 0 < sp["font_size"] < 4.0 and micro_reported < 4:
                micro_reported += 1
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="font",
                        severity="medium",
                        title="Extremely small micro-text detected",
                        description=(
                            f"Page {page_num} contains text rendered at {sp['font_size']} pt, "
                            "below normal human-readable print thresholds."
                        ),
                        observed_value=f"Size={sp['font_size']} pt | Text='{sp['stripped_text'][:80]}'",
                        expected_context="Standard document body and footnote text typically ranges between 7 pt and 14 pt.",
                        page_number=page_num,
                        location=sp["bbox"],
                        reasoning=(
                            "Micro-text can be used to embed hidden keywords/prompts or may represent "
                            "security microprinting on certificates."
                        ),
                        limitations=(
                            "Vector diagrams, architectural drawings, or microprint borders legitimately "
                            "contain sub-4 pt labels."
                        ),
                    )
                )

            # Measurable character spacing check on single continuous tokens
            txt = sp["stripped_text"]
            if (
                spacing_reported < 3
                and len(txt) >= 6
                and " " not in txt
                and "\t" not in txt
                and sp["font_size"] >= 6.0
            ):
                span_width = sp["bbox"]["x1"] - sp["bbox"]["x0"]
                avg_advance = span_width / max(len(txt), 1)
                if avg_advance > sp["font_size"] * 1.65:
                    spacing_reported += 1
                    evidence.append(
                        build_evidence(
                            scan_id=scan_id,
                            run_id=run_id,
                            category="font",
                            severity="low",
                            title="Unusually wide character spacing in text span",
                            description=(
                                f"A continuous token on page {page_num} has an average horizontal character "
                                f"advance of {round(avg_advance, 2)} pt at {sp['font_size']} pt font size."
                            ),
                            observed_value=f"Token='{txt[:60]}' | Width={round(span_width, 2)} pt",
                            expected_context="Typical proportional glyph widths average 0.45x to 0.9x the nominal point size.",
                            page_number=page_num,
                            location=sp["bbox"],
                            reasoning="Stretched character tracking may occur when fitted text overlays a fixed-width form box.",
                            limitations="Letter-spaced titles, comb-box form fields, and artistic headers use wide tracking intentionally.",
                        )
                    )

        per_page_font_summary[page_num] = {
            "span_count": len(spans),
            "dominant_body_font": dominant_body_family,
            "dominant_body_size": dominant_body_size,
            "fonts": [
                {"font_name": fn, "char_count": cnt}
                for fn, cnt in page_fonts.most_common()
            ],
            "font_families": list(page_families.keys()),
            "font_sizes": sorted(page_sizes.keys()),
        }

    inventory = [
        {
            "font_name": fn,
            "font_family": normalize_font_family(fn),
            "char_count": cnt,
            "pages": sorted(font_pages_map.get(fn, set())),
        }
        for fn, cnt in global_font_counter.most_common()
    ]

    summary = {
        "document_format": "pdf",
        "total_spans_inspected": total_spans,
        "unique_font_count": len(global_font_counter),
        "unique_font_family_count": len(global_family_counter),
        "unique_font_sizes": sorted(global_size_counter.keys()),
        "dominant_font_family": (
            global_family_counter.most_common(1)[0][0] if global_family_counter else None
        ),
        "dominant_font_size": (
            global_size_counter.most_common(1)[0][0] if global_size_counter else None
        ),
        "font_inventory": inventory,
    }
    return summary, per_page_font_summary, evidence


def _extract_docx_default_font(styles_root: etree._Element | None) -> tuple[str, float]:
    """Read default run font family and size (pt) from `word/styles.xml`."""
    default_font = "Calibri"
    default_size = 11.0
    if styles_root is None:
        return default_font, default_size

    rfonts = styles_root.xpath(
        "//w:docDefaults/w:rPrDefault/w:rPr/w:rFonts", namespaces=NS_MAP
    )
    if rfonts:
        el = rfonts[0]
        cand = el.get(f"{{{W_NS}}}ascii") or el.get(f"{{{W_NS}}}hAnsi")
        if cand:
            default_font = cand

    sz_nodes = styles_root.xpath(
        "//w:docDefaults/w:rPrDefault/w:rPr/w:sz", namespaces=NS_MAP
    )
    if sz_nodes:
        val = sz_nodes[0].get(f"{{{W_NS}}}val")
        if val and val.isdigit():
            default_size = round(int(val) / 2.0, 2)

    return default_font, default_size


def _extract_docx_style_fonts(styles_root: etree._Element | None) -> dict[str, tuple[str | None, float | None, str]]:
    """Map `styleId -> (font_name, font_size_pt, style_name_lower)` from `word/styles.xml`."""
    mapping: dict[str, tuple[str | None, float | None, str]] = {}
    if styles_root is None:
        return mapping

    for st in styles_root.xpath("//w:style", namespaces=NS_MAP):
        style_id = st.get(f"{{{W_NS}}}styleId")
        if not style_id:
            continue
        name_el = st.find("w:name", namespaces=NS_MAP)
        style_name = (name_el.get(f"{{{W_NS}}}val") if name_el is not None else style_id) or style_id

        font_name = None
        font_size = None
        rpr = st.find("w:rPr", namespaces=NS_MAP)
        if rpr is not None:
            rf = rpr.find("w:rFonts", namespaces=NS_MAP)
            if rf is not None:
                font_name = rf.get(f"{{{W_NS}}}ascii") or rf.get(f"{{{W_NS}}}hAnsi")
            sz = rpr.find("w:sz", namespaces=NS_MAP)
            if sz is not None:
                raw_sz = sz.get(f"{{{W_NS}}}val")
                if raw_sz and raw_sz.isdigit():
                    font_size = round(int(raw_sz) / 2.0, 2)

        mapping[style_id] = (font_name, font_size, style_name.lower())

    return mapping


def analyze_docx_fonts(
    archive: zipfile.ZipFile,
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, list[dict]]:
    """Analyze DOCX run and style font families, sizes, and unusual formatting overrides."""
    evidence: list[dict] = []
    doc_root = _safe_parse_zip_xml(archive, "word/document.xml")
    styles_root = _safe_parse_zip_xml(archive, "word/styles.xml")

    default_font, default_size = _extract_docx_default_font(styles_root)
    style_map = _extract_docx_style_fonts(styles_root)

    font_counter: Counter[str] = Counter()
    family_counter: Counter[str] = Counter()
    size_counter: Counter[float] = Counter()
    total_runs = 0
    mid_para_anomalies = 0
    micro_anomalies = 0
    unusual_fmt_anomalies = 0

    paragraphs = doc_root.xpath("//w:body//w:p", namespaces=NS_MAP) if doc_root is not None else []

    for p_idx, p_el in enumerate(paragraphs, start=1):
        p_style_id = None
        ppr = p_el.find("w:pPr", namespaces=NS_MAP)
        if ppr is not None:
            pst = ppr.find("w:pStyle", namespaces=NS_MAP)
            if pst is not None:
                p_style_id = pst.get(f"{{{W_NS}}}val")

        st_font, st_size, st_name_low = style_map.get(p_style_id or "", (None, None, ""))
        is_heading_para = any(
            kw in st_name_low for kw in ("heading", "title", "subtitle", "header", "footer")
        )

        para_runs_info: list[dict] = []
        for r_idx, r_el in enumerate(p_el.findall("w:r", namespaces=NS_MAP), start=1):
            text = "".join(t.text or "" for t in r_el.findall("w:t", namespaces=NS_MAP))
            if not text or not text.strip():
                continue

            total_runs += 1
            run_font = st_font or default_font
            run_size = st_size if st_size is not None else default_size
            spacing_twips: int | None = None
            scale_pct: int | None = None

            rpr = r_el.find("w:rPr", namespaces=NS_MAP)
            if rpr is not None:
                rf = rpr.find("w:rFonts", namespaces=NS_MAP)
                if rf is not None:
                    explicit_font = (
                        rf.get(f"{{{W_NS}}}ascii")
                        or rf.get(f"{{{W_NS}}}hAnsi")
                        or rf.get(f"{{{W_NS}}}cs")
                    )
                    if explicit_font:
                        run_font = explicit_font
                sz = rpr.find("w:sz", namespaces=NS_MAP)
                if sz is not None:
                    raw_sz = sz.get(f"{{{W_NS}}}val")
                    if raw_sz and raw_sz.isdigit():
                        run_size = round(int(raw_sz) / 2.0, 2)
                sp_node = rpr.find("w:spacing", namespaces=NS_MAP)
                if sp_node is not None:
                    raw_sp = sp_node.get(f"{{{W_NS}}}val")
                    if raw_sp and raw_sp.lstrip("-").isdigit():
                        spacing_twips = int(raw_sp)
                w_node = rpr.find("w:w", namespaces=NS_MAP)
                if w_node is not None:
                    raw_w = w_node.get(f"{{{W_NS}}}val")
                    if raw_w and raw_w.isdigit():
                        scale_pct = int(raw_w)

            fam = normalize_font_family(run_font)
            chars = len(text.strip())
            font_counter[run_font] += chars
            family_counter[fam] += chars
            size_counter[run_size] += chars

            if 0 < run_size < 4.0 and micro_anomalies < 4:
                micro_anomalies += 1
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="font",
                        severity="medium",
                        title="Extremely small micro-text run in DOCX",
                        description=f"Paragraph {p_idx}, Run {r_idx} uses a font size of {run_size} pt.",
                        observed_value=f"Size={run_size} pt | Text='{text.strip()[:80]}'",
                        expected_context="Readable OOXML body text normally uses 8 pt to 14 pt.",
                        page_number=None,
                        content_location=f"Paragraph {p_idx}, Run {r_idx}",
                        reasoning="Sub-4 pt text in Word documents is effectively illegible at normal zoom and can conceal hidden strings.",
                        limitations="Fine-print template spacers sometimes use tiny font sizes to control table row height.",
                    )
                )

            if (
                unusual_fmt_anomalies < 4
                and (
                    (spacing_twips is not None and abs(spacing_twips) >= 80)
                    or (scale_pct is not None and (scale_pct < 60 or scale_pct > 150))
                )
            ):
                unusual_fmt_anomalies += 1
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="font",
                        severity="low",
                        title="Unusual DOCX character spacing or horizontal scaling override",
                        description=f"Paragraph {p_idx}, Run {r_idx} applies non-standard character spacing or scaling.",
                        observed_value=(
                            f"spacing_twips={spacing_twips}, horizontal_scale_pct={scale_pct} | "
                            f"Text='{text.strip()[:80]}'"
                        ),
                        expected_context="Standard prose runs use 0 twips spacing and 100% horizontal glyph scale.",
                        page_number=None,
                        content_location=f"Paragraph {p_idx}, Run {r_idx}",
                        reasoning="Expanded or condensed run metrics can be used to squeeze edited text into a fixed visual line.",
                        limitations="Letterheads and decorative headings sometimes apply expanded character spacing intentionally.",
                    )
                )

            para_runs_info.append(
                {
                    "run_index": r_idx,
                    "font_name": run_font,
                    "font_family": fam,
                    "font_size": run_size,
                    "text": text.strip(),
                    "chars": chars,
                }
            )

        if not is_heading_para and len(para_runs_info) >= 2 and mid_para_anomalies < 6:
            substantive_runs = [
                r for r in para_runs_info if not PURE_PUNCT_OR_BULLET_RE.match(r["text"])
            ]
            fams = list(dict.fromkeys(r["font_family"] for r in substantive_runs))
            sizes = sorted({r["font_size"] for r in substantive_runs})

            if len(fams) > 1:
                mid_para_anomalies += 1
                sample_run = substantive_runs[-1]
                para_preview = " ".join(r["text"] for r in para_runs_info)[:120]
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="font",
                        severity="medium",
                        title="Mixed font families within a single DOCX body paragraph",
                        description=(
                            f"Paragraph {p_idx} switches font families across runs ({', '.join(fams)})."
                        ),
                        observed_value=(
                            f"Paragraph {p_idx}, Run {sample_run['run_index']}: "
                            f"Families={fams} | Text='{para_preview}'"
                        ),
                        expected_context="Runs inside a single body paragraph normally inherit one consistent paragraph typeface.",
                        page_number=None,
                        content_location=f"Paragraph {p_idx}, Run {sample_run['run_index']}",
                        reasoning=(
                            "Pasting text from an external source without matching destination formatting "
                            "commonly leaves direct run-level font overrides (w:rFonts)."
                        ),
                        limitations=(
                            "Inline code identifiers, foreign-script words (e.g. Bangla + English), or "
                            "emphasized terms may legitimately use a second font."
                        ),
                    )
                )
            elif len(sizes) > 1 and (sizes[-1] - sizes[0]) >= 2.0:
                mid_para_anomalies += 1
                sample_run = substantive_runs[-1]
                para_preview = " ".join(r["text"] for r in para_runs_info)[:120]
                evidence.append(
                    build_evidence(
                        scan_id=scan_id,
                        run_id=run_id,
                        category="font",
                        severity="low",
                        title="Font-size override within a single DOCX body paragraph",
                        description=(
                            f"Paragraph {p_idx} contains runs differing by {round(sizes[-1] - sizes[0], 2)} pt."
                        ),
                        observed_value=f"Sizes={sizes} pt | Text='{para_preview}'",
                        expected_context="Body paragraph runs normally maintain uniform font sizing.",
                        page_number=None,
                        content_location=f"Paragraph {p_idx}, Run {sample_run['run_index']}",
                        reasoning="Direct w:sz overrides inside a sentence often originate from unformatted copy-paste edits.",
                        limitations="Superscripts, footnote markers, or lead-in labels can vary run size benignly.",
                    )
                )

    inventory = [
        {
            "font_name": fn,
            "font_family": normalize_font_family(fn),
            "char_count": cnt,
            "pages": [],
        }
        for fn, cnt in font_counter.most_common()
    ]

    summary = {
        "document_format": "docx",
        "default_style_font": default_font,
        "default_style_size": default_size,
        "total_spans_inspected": total_runs,
        "unique_font_count": len(font_counter),
        "unique_font_family_count": len(family_counter),
        "unique_font_sizes": sorted(size_counter.keys()),
        "dominant_font_family": (
            family_counter.most_common(1)[0][0] if family_counter else default_font
        ),
        "dominant_font_size": (
            size_counter.most_common(1)[0][0] if size_counter else default_size
        ),
        "font_inventory": inventory,
    }
    return summary, evidence
