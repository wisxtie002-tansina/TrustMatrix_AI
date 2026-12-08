"""PDF (Document Info + XMP) and DOCX (core, app, custom OOXML) metadata forensic analysis."""

from datetime import datetime, timedelta, timezone
import re
import zipfile

from lxml import etree
import pikepdf
import pymupdf

from app.services.forensics.evidence_builder import build_evidence

SAFE_XML_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    dtd_validation=False,
    load_dtd=False,
    recover=False,
)

PDF_DATE_RE = re.compile(
    r"^(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?"
    r"(?:([Zz])(?:\d{2}'?\d{2}'?)?|([+-])(\d{2})'?(\d{2})?'?)?$"
)

POST_PROCESSING_PRODUCER_KEYWORDS = (
    "pikepdf",
    "qpdf",
    "pypdf",
    "pymupdf",
    "mupdf",
    "itext",
    "pdfbox",
    "pdftk",
    "sejda",
    "ilovepdf",
    "smallpdf",
    "pdf24",
    "foxit phantompdf",
    "nitro",
    "canva",
    "photoshop",
    "gimp",
)

AUTHORING_CREATOR_KEYWORDS = (
    "microsoft",
    "word",
    "excel",
    "powerpoint",
    "libreoffice",
    "openoffice",
    "writer",
    "indesign",
    "latex",
    "tex",
    "pages",
    "google docs",
)


def parse_pdf_date(raw_value: str | None) -> tuple[datetime | None, bool]:
    """Parse a PDF date (`D:YYYYMMDDHHmmSSOHH'mm'`) or ISO-8601 string into UTC `(dt, is_valid)`."""
    if not raw_value or not raw_value.strip():
        return None, True

    cleaned = raw_value.strip()
    iso_dt = parse_iso_datetime(cleaned)
    if iso_dt is not None:
        return iso_dt, True

    match = PDF_DATE_RE.match(cleaned)
    if not match:
        return None, False

    year = int(match.group(1))
    month = int(match.group(2) or 1)
    day = int(match.group(3) or 1)
    hour = int(match.group(4) or 0)
    minute = int(match.group(5) or 0)
    second = int(match.group(6) or 0)
    z_flag = match.group(7)
    tz_sign = match.group(8)
    tz_h = int(match.group(9) or 0)
    tz_m = int(match.group(10) or 0)

    try:
        if z_flag or tz_sign is None:
            tz = timezone.utc
        else:
            offset = timedelta(hours=tz_h, minutes=tz_m)
            if tz_sign == "-":
                offset = -offset
            tz = timezone(offset)
        dt = datetime(year, month, day, hour, minute, second, tzinfo=tz)
        return dt.astimezone(timezone.utc), True
    except ValueError:
        return None, False


def parse_iso_datetime(raw_value: str | None) -> datetime | None:
    """Parse an ISO-8601 / XMP / OOXML timestamp into a timezone-aware UTC datetime."""
    if not raw_value or not raw_value.strip():
        return None
    candidate = raw_value.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def _clean_str(val: object) -> str | None:
    if val is None:
        return None
    text = str(val).strip()
    return text if text else None


def _extract_xmp_fields_safely(pk_pdf: pikepdf.Pdf, raw_xmp_xml: str | None) -> dict[str, str]:
    """Extract normalized XMP fields via pikepdf without network or entity expansion."""
    extracted: dict[str, str] = {}
    if not raw_xmp_xml or not raw_xmp_xml.strip():
        return extracted

    key_aliases = {
        "dc:title": "title",
        "dc:creator": "author",
        "dc:description": "subject",
        "xmp:CreatorTool": "creator",
        "xmp:CreateDate": "creation_date",
        "xmp:ModifyDate": "modification_date",
        "xmp:MetadataDate": "metadata_date",
        "pdf:Producer": "producer",
        "pdf:Keywords": "keywords",
        "xmpMM:DocumentID": "document_id",
        "xmpMM:InstanceID": "instance_id",
    }
    try:
        with pk_pdf.open_metadata(
            set_pikepdf_as_editor=False, update_docinfo=False
        ) as meta:
            for xmp_key, friendly_key in key_aliases.items():
                if xmp_key in meta:
                    val = meta.get(xmp_key)
                    if isinstance(val, (list, set, tuple)):
                        joined = ", ".join(str(v).strip() for v in val if str(v).strip())
                        if joined:
                            extracted[friendly_key] = joined
                    else:
                        cleaned = _clean_str(val)
                        if cleaned:
                            extracted[friendly_key] = cleaned
    except Exception:
        # Fallback passive XML scan if XMP packet uses non-standard namespaces
        try:
            xml_bytes = raw_xmp_xml.encode("utf-8", errors="ignore")
            if b"<!ENTITY" not in xml_bytes[:4096].upper():
                root = etree.fromstring(xml_bytes, parser=SAFE_XML_PARSER)
                for elem in root.iter():
                    local = etree.QName(elem).localname if isinstance(elem.tag, str) else ""
                    txt = _clean_str(elem.text)
                    if local == "CreatorTool" and txt:
                        extracted.setdefault("creator", txt)
                    elif local == "Producer" and txt:
                        extracted.setdefault("producer", txt)
                    elif local == "CreateDate" and txt:
                        extracted.setdefault("creation_date", txt)
                    elif local == "ModifyDate" and txt:
                        extracted.setdefault("modification_date", txt)
        except Exception:
            pass

    return extracted


def analyze_pdf_metadata(
    doc: pymupdf.Document,
    pk_pdf: pikepdf.Pdf,
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, list[dict]]:
    """Extract PDF Document Info + XMP metadata and evaluate technical consistency."""
    evidence: list[dict] = []
    mupdf_meta = doc.metadata or {}

    title = _clean_str(mupdf_meta.get("title"))
    author = _clean_str(mupdf_meta.get("author"))
    subject = _clean_str(mupdf_meta.get("subject"))
    creator = _clean_str(mupdf_meta.get("creator"))
    producer = _clean_str(mupdf_meta.get("producer"))
    keywords = _clean_str(mupdf_meta.get("keywords"))
    raw_creation = _clean_str(mupdf_meta.get("creationDate"))
    raw_mod = _clean_str(mupdf_meta.get("modDate"))
    encryption_algo = _clean_str(mupdf_meta.get("encryption"))

    raw_xmp = None
    try:
        raw_xmp = doc.get_xml_metadata()
    except Exception:
        raw_xmp = None

    xmp_present = bool(raw_xmp and raw_xmp.strip())
    xmp_fields = _extract_xmp_fields_safely(pk_pdf, raw_xmp)

    creation_dt, creation_valid = parse_pdf_date(raw_creation)
    mod_dt, mod_valid = parse_pdf_date(raw_mod)

    trailer_ids: list[str] = []
    try:
        if "/ID" in pk_pdf.trailer:
            id_arr = pk_pdf.trailer["/ID"]
            trailer_ids = [bytes(item).hex() for item in id_arr]
    except Exception:
        trailer_ids = []

    core_fields = {
        "title": title,
        "author": author,
        "creator": creator,
        "producer": producer,
        "creation_date": raw_creation,
        "modification_date": raw_mod,
    }
    missing_fields = [k for k, v in core_fields.items() if not v]

    if len(missing_fields) >= 4:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="info",
                title="Sparse or stripped PDF Document Info metadata",
                description=(
                    "Most standard PDF Document Info fields (such as author, creator, or timestamps) "
                    "are absent or blank."
                ),
                observed_value="Missing fields: " + ", ".join(missing_fields),
                expected_context=(
                    "Standard office exports typically populate Creator, Producer, and CreationDate, "
                    "though privacy filters and programmatic generators frequently omit them."
                ),
                reasoning=(
                    "Missing metadata can result from deliberate metadata scrubbing or from minimal PDF "
                    "generation libraries and print-to-PDF drivers."
                ),
                limitations=(
                    "Missing metadata is never proof of fraud or document tampering, and populated metadata "
                    "can be trivially edited with free PDF utilities."
                ),
            )
        )

    if raw_creation and not creation_valid:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="low",
                title="Malformed PDF CreationDate format",
                description="The PDF CreationDate field does not conform to standard PDF (D:YYYYMMDD...) or ISO date syntax.",
                observed_value=raw_creation,
                expected_context="Valid PDF date string (e.g., D:20260115103000Z) or ISO-8601 timestamp.",
                reasoning="Non-standard date strings may indicate custom PDF writer scripts or manual metadata editing.",
                limitations="Some legacy or open-source PDF writers emit locale-formatted dates benignly.",
            )
        )

    if raw_mod and not mod_valid:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="low",
                title="Malformed PDF ModDate format",
                description="The PDF ModDate field does not conform to standard PDF (D:YYYYMMDD...) or ISO date syntax.",
                observed_value=raw_mod,
                expected_context="Valid PDF date string (e.g., D:20260115103000Z) or ISO-8601 timestamp.",
                reasoning="Non-standard modification dates can arise from manual metadata edits or non-compliant exporters.",
                limitations="Malformed timestamps alone cannot prove content alteration.",
            )
        )

    if creation_dt and mod_dt and creation_dt > (mod_dt + timedelta(seconds=60)):
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="medium",
                title="Creation timestamp is chronologically later than modification timestamp",
                description="The recorded PDF CreationDate occurs after the recorded ModDate.",
                observed_value=(
                    f"CreationDate={creation_dt.isoformat()} vs ModDate={mod_dt.isoformat()}"
                ),
                expected_context="CreationDate should be earlier than or equal to ModDate.",
                reasoning=(
                    "Inverted timestamps indicate either misconfigured system clocks across devices "
                    "or inconsistent manual/programmatic metadata rewriting."
                ),
                limitations=(
                    "Time-zone misconfigurations in older PDF generators can occasionally invert timestamps "
                    "without malicious intent."
                ),
            )
        )

    # Compare Info dictionary against XMP metadata when both exist
    disagreements: list[str] = []
    for field_key, info_val in (
        ("author", author),
        ("creator", creator),
        ("producer", producer),
        ("title", title),
    ):
        xmp_val = xmp_fields.get(field_key)
        if info_val and xmp_val and info_val.strip().lower() != xmp_val.strip().lower():
            disagreements.append(f"{field_key}: Info='{info_val}' vs XMP='{xmp_val}'")

    xmp_mod_dt = parse_iso_datetime(xmp_fields.get("modification_date"))
    if mod_dt and xmp_mod_dt and abs((mod_dt - xmp_mod_dt).total_seconds()) > 300:
        disagreements.append(
            f"modification_date: Info='{mod_dt.isoformat()}' vs XMP='{xmp_mod_dt.isoformat()}'"
        )

    if disagreements:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="medium",
                title="Disagreement between PDF Document Info dictionary and XMP metadata stream",
                description=(
                    "One or more metadata fields differ between the classic PDF Info dictionary "
                    "and the embedded XMP XML packet."
                ),
                observed_value="; ".join(disagreements),
                expected_context=(
                    "Compliant PDF authoring tools update Document Info and XMP streams synchronously."
                ),
                reasoning=(
                    "When a PDF is post-processed or edited by a tool that updates only the Info dictionary "
                    "(or only XMP), stale values from an earlier state remain in the other metadata container."
                ),
                limitations=(
                    "Some legitimate PDF compression, signing, or archival workflows update only one "
                    "metadata structure."
                ),
            )
        )

    # Check Creator vs Producer tool combination
    if creator and producer:
        c_low = creator.lower()
        p_low = producer.lower()
        has_authoring_creator = any(k in c_low for k in AUTHORING_CREATOR_KEYWORDS)
        matched_post_tool = next(
            (k for k in POST_PROCESSING_PRODUCER_KEYWORDS if k in p_low and k not in c_low),
            None,
        )
        if matched_post_tool and (has_authoring_creator or c_low != p_low):
            evidence.append(
                build_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="metadata",
                    severity="low",
                    title="Secondary PDF processing or editing library detected in Producer metadata",
                    description=(
                        "The PDF Producer indicates a post-processing, manipulation, or graphics tool "
                        "distinct from the original authoring Creator."
                    ),
                    observed_value=f"Creator='{creator}' | Producer='{producer}'",
                    expected_context=(
                        "Direct exports from a single office application usually report matching vendor "
                        "Creator and Producer strings."
                    ),
                    reasoning=(
                        "A distinct post-processing Producer suggests the PDF passed through an intermediate "
                        "conversion, merging, compression, or editing tool after initial authoring."
                    ),
                    limitations=(
                        "Enterprise document portals, scanners, and PDF compressors routinely rewrite the "
                        "Producer field during completely legitimate workflows."
                    ),
                )
            )

    summary = {
        "document_format": "pdf",
        "pdf_version": str(pk_pdf.pdf_version),
        "page_count": int(doc.page_count),
        "is_encrypted": bool(doc.is_encrypted),
        "encryption_method": encryption_algo,
        "is_linearized": bool(pk_pdf.is_linearized),
        "title": title,
        "author": author,
        "subject": subject,
        "creator": creator,
        "producer": producer,
        "keywords": keywords,
        "creation_date_raw": raw_creation,
        "creation_date_utc": creation_dt.isoformat() if creation_dt else None,
        "modification_date_raw": raw_mod,
        "modification_date_utc": mod_dt.isoformat() if mod_dt else None,
        "xmp_present": xmp_present,
        "xmp_fields": xmp_fields,
        "trailer_ids": trailer_ids,
        "missing_standard_fields": missing_fields,
        "metadata_disagreements": disagreements,
        "metadata_trust_note": (
            "Metadata fields are editable strings stored inside the file container. "
            "Missing metadata is not proof of fraud, and present metadata is not proof of origin."
        ),
    }
    return summary, evidence


def _safe_parse_zip_xml(archive: zipfile.ZipFile, member_name: str) -> etree._Element | None:
    """Safely parse an XML member inside an in-memory DOCX ZipFile without DTD/XXE risk."""
    if member_name not in archive.namelist():
        return None
    raw = archive.read(member_name)
    upper_head = raw[:4096].upper()
    if b"<!ENTITY" in upper_head or b"<!DOCTYPE" in upper_head:
        raise ValueError(f"Unsafe XML declaration detected in {member_name}.")
    return etree.fromstring(raw, parser=SAFE_XML_PARSER)


def _find_xml_text(root: etree._Element | None, xpath_expr: str, namespaces: dict[str, str]) -> str | None:
    if root is None:
        return None
    nodes = root.xpath(xpath_expr, namespaces=namespaces)
    if not nodes:
        return None
    first = nodes[0]
    if isinstance(first, etree._Element):
        return _clean_str("".join(first.itertext()))
    return _clean_str(first)


def analyze_docx_metadata(
    archive: zipfile.ZipFile,
    *,
    scan_id: str,
    run_id: str,
) -> tuple[dict, list[dict]]:
    """Extract DOCX core, application, and custom XML properties and evaluate consistency."""
    evidence: list[dict] = []

    ns = {
        "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "dc": "http://purl.org/dc/elements/1.1/",
        "dcterms": "http://purl.org/dc/terms/",
        "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
        "cust": "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties",
        "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes",
    }

    core_root = _safe_parse_zip_xml(archive, "docProps/core.xml")
    app_root = _safe_parse_zip_xml(archive, "docProps/app.xml")
    custom_root = _safe_parse_zip_xml(archive, "docProps/custom.xml")

    title = _find_xml_text(core_root, "//dc:title", ns)
    subject = _find_xml_text(core_root, "//dc:subject", ns)
    author = _find_xml_text(core_root, "//dc:creator", ns)
    keywords = _find_xml_text(core_root, "//cp:keywords", ns)
    last_modified_by = _find_xml_text(core_root, "//cp:lastModifiedBy", ns)
    revision_raw = _find_xml_text(core_root, "//cp:revision", ns)
    created_raw = _find_xml_text(core_root, "//dcterms:created", ns)
    modified_raw = _find_xml_text(core_root, "//dcterms:modified", ns)

    application = _find_xml_text(app_root, "//ep:Application", ns)
    app_version = _find_xml_text(app_root, "//ep:AppVersion", ns)
    company = _find_xml_text(app_root, "//ep:Company", ns)
    total_time_raw = _find_xml_text(app_root, "//ep:TotalTime", ns)
    pages_reported = _find_xml_text(app_root, "//ep:Pages", ns)
    words_reported = _find_xml_text(app_root, "//ep:Words", ns)

    revision_count: int | None = None
    revision_valid = True
    if revision_raw is not None:
        try:
            revision_count = int(revision_raw)
        except ValueError:
            revision_valid = False

    total_editing_minutes: int | None = None
    if total_time_raw is not None:
        try:
            total_editing_minutes = int(total_time_raw)
        except ValueError:
            total_editing_minutes = None

    created_dt = parse_iso_datetime(created_raw)
    modified_dt = parse_iso_datetime(modified_raw)

    custom_properties: list[dict[str, str]] = []
    if custom_root is not None:
        for prop in custom_root.xpath("//cust:property", namespaces=ns):
            prop_name = _clean_str(prop.get("name")) or "unnamed_property"
            val_type = "string"
            val_text = ""
            for child in prop:
                val_type = etree.QName(child).localname
                val_text = _clean_str("".join(child.itertext())) or ""
                break
            custom_properties.append(
                {"name": prop_name, "type": val_type, "value": val_text[:300]}
            )

    missing_core = [
        name
        for name, val in (
            ("author", author),
            ("last_modified_by", last_modified_by),
            ("created", created_raw),
            ("modified", modified_raw),
        )
        if not val
    ]

    if core_root is None or len(missing_core) >= 3:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="info",
                title="Sparse or stripped DOCX core metadata",
                description="Several standard OOXML core properties (docProps/core.xml) are absent or empty.",
                observed_value=(
                    "docProps/core.xml missing"
                    if core_root is None
                    else "Missing fields: " + ", ".join(missing_core)
                ),
                expected_context=(
                    "Microsoft Word and LibreOffice usually record creator, lastModifiedBy, and timestamps, "
                    "while programmatic libraries (such as python-docx) or Document Inspector omit personal fields."
                ),
                content_location="docProps/core.xml",
                reasoning="Blank core properties indicate either programmatic document generation or privacy scrubbing.",
                limitations="Missing DOCX metadata is common and never proves fraud or tampering.",
            )
        )

    if created_raw and created_dt is None:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="low",
                title="Malformed DOCX dcterms:created timestamp",
                description="The DOCX created timestamp could not be parsed as a valid ISO-8601 date.",
                observed_value=created_raw,
                expected_context="Valid ISO-8601 UTC timestamp (e.g., 2026-01-15T10:30:00Z).",
                content_location="docProps/core.xml#dcterms:created",
                reasoning="Invalid OOXML timestamps suggest custom XML writing or manual property modification.",
                limitations="Timestamp formatting quirks do not establish content falsification.",
            )
        )

    if modified_raw and modified_dt is None:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="low",
                title="Malformed DOCX dcterms:modified timestamp",
                description="The DOCX modified timestamp could not be parsed as a valid ISO-8601 date.",
                observed_value=modified_raw,
                expected_context="Valid ISO-8601 UTC timestamp (e.g., 2026-01-15T10:30:00Z).",
                content_location="docProps/core.xml#dcterms:modified",
                reasoning="Invalid OOXML timestamps suggest non-standard XML serialization or manual editing.",
                limitations="Timestamp formatting quirks do not establish content falsification.",
            )
        )

    if created_dt and modified_dt and created_dt > (modified_dt + timedelta(seconds=60)):
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="medium",
                title="DOCX created timestamp is later than modified timestamp",
                description="dcterms:created occurs chronologically after dcterms:modified in docProps/core.xml.",
                observed_value=f"created={created_dt.isoformat()} vs modified={modified_dt.isoformat()}",
                expected_context="dcterms:created should precede or match dcterms:modified.",
                content_location="docProps/core.xml",
                reasoning="Inverted timestamps indicate clock skew across editing systems or manual XML metadata edits.",
                limitations="System clock mismatches can invert timestamps during legitimate file transfers.",
            )
        )

    if author and last_modified_by and author.strip().lower() != last_modified_by.strip().lower():
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="low",
                title="DOCX lastModifiedBy differs from original author",
                description="The user account recorded in cp:lastModifiedBy differs from dc:creator.",
                observed_value=f"author='{author}' | lastModifiedBy='{last_modified_by}'",
                expected_context="Single-author documents retain the same creator and lastModifiedBy value.",
                content_location="docProps/core.xml",
                reasoning=(
                    "A different lastModifiedBy user shows the file was saved by another user profile "
                    "or created from someone else's template."
                ),
                limitations=(
                    "Collaborative editing, corporate templates, and departmental review legitimately "
                    "produce different creator and lastModifiedBy names."
                ),
            )
        )

    if not revision_valid and revision_raw:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="low",
                title="Non-integer DOCX revision counter",
                description="cp:revision in docProps/core.xml contains a non-numeric value.",
                observed_value=revision_raw,
                expected_context="Positive integer save counter maintained by Word processors.",
                content_location="docProps/core.xml#cp:revision",
                reasoning="Standard OOXML editors write integer revision counters.",
                limitations="The cp:revision field is trivially editable and does not prove tampering.",
            )
        )
    elif revision_count is not None:
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="info",
                title="DOCX revision counter recorded",
                description="Extracted the cp:revision save counter from docProps/core.xml.",
                observed_value=f"cp:revision={revision_count}",
                expected_context="Save counter incremented by Word on each save session (reset by 'Save As').",
                content_location="docProps/core.xml#cp:revision",
                reasoning="Provides context on whether the file was saved once ('Save As' export) or across multiple sessions.",
                limitations=(
                    "Using 'Save As' resets cp:revision to 1, and XML editors can set any number; "
                    "never treat cp:revision alone as proof of editing history."
                ),
            )
        )

    if custom_properties:
        names_preview = ", ".join(p["name"] for p in custom_properties[:8])
        evidence.append(
            build_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="metadata",
                severity="info",
                title="Custom OOXML document properties present",
                description=f"Found {len(custom_properties)} custom property entry/entries in docProps/custom.xml.",
                observed_value=names_preview,
                expected_context="Document management systems and templates often embed custom metadata tags.",
                content_location="docProps/custom.xml",
                reasoning="Custom properties may identify workflow systems, classification tags, or template origins.",
                limitations="Custom properties are user-editable metadata and do not verify authenticity.",
            )
        )

    summary = {
        "document_format": "docx",
        "title": title,
        "subject": subject,
        "author": author,
        "last_modified_by": last_modified_by,
        "keywords": keywords,
        "created_raw": created_raw,
        "created_utc": created_dt.isoformat() if created_dt else None,
        "modified_raw": modified_raw,
        "modified_utc": modified_dt.isoformat() if modified_dt else None,
        "revision_count": revision_count,
        "application": application,
        "app_version": app_version,
        "company": company,
        "total_editing_minutes": total_editing_minutes,
        "pages_reported_by_app": pages_reported,
        "words_reported_by_app": words_reported,
        "custom_properties": custom_properties,
        "missing_standard_fields": missing_core,
        "metadata_trust_note": (
            "OOXML properties (author, timestamps, cp:revision) can be reset by 'Save As' or edited "
            "directly inside the ZIP package and are never standalone proof of document origin or fraud."
        ),
    }
    return summary, evidence
