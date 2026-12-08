"""Comprehensive Phase 6 PDF & DOCX Document Forensics tests covering all 18 fixtures and persistence rules."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
import zipfile

from asn1crypto import keys as asn1_keys
from asn1crypto import x509 as asn1_x509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import docx
from docx.shared import Pt
from lxml import etree
from PIL import Image, ImageDraw
import pikepdf
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
from pyhanko.sign import fields as pyhanko_fields
from pyhanko.sign import signers as pyhanko_signers
from pyhanko_certvalidator.registry import SimpleCertificateStore
import pymupdf

from app.config import get_settings
from app.database import get_database
from app.services.file_processing import compute_sha256_bytes, resolve_safe_storage_path

PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _upload_doc(client, cleanup_scan_ids, filename: str, content: bytes, mime: str) -> dict:
    resp = client.post(
        "/api/v1/scans/upload",
        files={"file": (filename, content, mime)},
        data={"source": "upload"},
    )
    assert resp.status_code == 201, resp.text
    payload = resp.json()
    cleanup_scan_ids.append(payload["scan_id"])
    return payload


def _assert_every_finding_explained(evidence_list: list[dict], is_docx: bool = False) -> None:
    for item in evidence_list:
        assert item["evidence_id"]
        assert item["scan_id"]
        assert item["category"] in {
            "metadata",
            "font",
            "layout",
            "revision",
            "signature",
            "hidden_content",
            "ocr_comparison",
        }
        assert item["severity"] in {"info", "low", "medium", "high"}
        assert item["title"]
        assert item["description"]
        assert item["observed_value"] != ""
        assert item["expected_context"]
        assert item["reasoning"]
        assert item["limitations"]
        assert item["created_at"]
        if is_docx:
            assert item["page_number"] is None, "DOCX findings must never invent page numbers"


# ---------- Fixture Builders ----------


def _build_normal_digital_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    # Normal heading + body lines + footer (must NOT trigger false positives)
    page.insert_text((60, 75), "Quarterly Audit Summary", fontsize=18, fontname="helv")
    page.insert_text(
        (60, 120),
        "All financial ledger entries were reconciled cleanly on schedule.",
        fontsize=12,
        fontname="helv",
    )
    page.insert_text(
        (60, 142),
        "Supporting vouchers match the primary departmental register.",
        fontsize=12,
        fontname="helv",
    )
    page.insert_text((60, 805), "Page 1 of 1", fontsize=9, fontname="helv")
    doc.set_metadata(
        {
            "title": "Quarterly Audit Summary",
            "author": "Finance Office",
            "creator": "ReportExporter",
            "producer": "ReportExporter",
            "creationDate": "D:20260110090000Z",
            "modDate": "D:20260110090500Z",
        }
    )
    raw = doc.tobytes()
    doc.close()
    return raw


def _build_scanned_pdf() -> bytes:
    img = Image.new("RGB", (900, 300), color="white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 90), "SCANNED RECEIPT TOTAL 1250 BDT", fill="black")
    buf = BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(20, 20, 575, 822), stream=png_bytes)
    raw = doc.tobytes()
    doc.close()
    return raw


def _build_mixed_font_and_sizes_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for idx in range(4):
        page.insert_text(
            (60, 100 + idx * 22),
            "Standard institutional body line for consistent typography comparison.",
            fontsize=11,
            fontname="helv",
        )
    # Same horizontal line switching font family AND font size mid-line
    page.insert_text((60, 210), "Approved Disbursement:", fontsize=11, fontname="helv")
    page.insert_text((192, 210), "$99,500.00", fontsize=16, fontname="cour")
    # Isolated outlier font family in body
    page.insert_text((60, 255), "Inserted Times clause", fontsize=11, fontname="tiro")
    # Micro-text (< 4 pt)
    page.insert_text((60, 300), "hidden-micro-clause-ref", fontsize=2.5, fontname="helv")
    raw = doc.tobytes()
    doc.close()
    return raw


def _build_annotations_and_hidden_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)

    # Dark banner with legitimate white text (must NOT be flagged as white-on-white)
    page.draw_rect(pymupdf.Rect(40, 30, 555, 70), color=(0.1, 0.1, 0.2), fill=(0.1, 0.1, 0.2))
    page.insert_text((60, 55), "OFFICIAL HEADER BANNER", fontsize=13, color=(1, 1, 1))

    # Visible body text + conflicting overlapping text overlay
    page.insert_text((60, 130), "Original Payee: Rahim Uddin", fontsize=12, color=(0, 0, 0))
    page.insert_text((62, 130), "Modified Payee: Karim Enterprise", fontsize=12, color=(0, 0, 0))

    # Invisible rendering mode 3 Tr on a digital page (no full-page raster)
    page.insert_text(
        (60, 180),
        "INVISIBLE_RENDER_MODE_3_PAYLOAD",
        fontsize=12,
        render_mode=3,
    )

    # Near-white text on white background (no dark rect beneath)
    page.insert_text(
        (60, 220),
        "WHITE_ON_WHITE_HIDDEN_LINE",
        fontsize=11,
        color=(0.98, 0.98, 0.98),
    )

    # Off-page text extending outside visible 595x842 rect
    page.insert_text((620, 260), "OFF_CANVAS_CLIPPED_TEXT", fontsize=11)

    # Annotation + editable text widget
    annot = page.add_freetext_annot(
        pymupdf.Rect(60, 310, 240, 345),
        "Overlay FreeText Note",
    )
    annot.update()

    widget = pymupdf.Widget()
    widget.field_name = "editable_amount"
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.field_value = "5000"
    widget.rect = pymupdf.Rect(60, 370, 220, 395)
    page.add_widget(widget)

    # Metadata anomaly: CreationDate > ModDate
    doc.set_metadata(
        {
            "author": "InfoAuthor",
            "creator": "Microsoft Word",
            "producer": "pikepdf post-processor",
            "creationDate": "D:20260510120000Z",
            "modDate": "D:20260101080000Z",
        }
    )
    base_bytes = doc.tobytes()
    doc.close()

    # Add XMP disagreement + passive OpenAction JavaScript via pikepdf
    with pikepdf.open(BytesIO(base_bytes)) as pk:
        with pk.open_metadata(
            set_pikepdf_as_editor=False, update_docinfo=False
        ) as xmp:
            xmp["dc:creator"] = ["DifferentXmpAuthor"]
        pk.docinfo["/Author"] = "InfoAuthor"
        pk.Root["/OpenAction"] = pikepdf.Dictionary(
            {"/S": pikepdf.Name("/JavaScript"), "/JS": "app.alert('passive');"}
        )
        out = BytesIO()
        pk.save(out)
        return out.getvalue()


def _build_incremental_update_pdf(tmp_path) -> bytes:
    pdf_file = tmp_path / "inc_sample.pdf"
    pdf_file.write_bytes(_build_normal_digital_pdf())
    doc = pymupdf.open(str(pdf_file))
    doc[0].insert_text((60, 200), "Appended in second incremental save.", fontsize=12)
    doc.saveIncr()
    doc.close()
    return pdf_file.read_bytes()


def _build_unsigned_sig_field_pdf() -> bytes:
    raw = _build_normal_digital_pdf()
    writer = IncrementalPdfFileWriter(BytesIO(raw))
    pyhanko_fields.append_signature_field(
        writer,
        sig_field_spec=pyhanko_fields.SigFieldSpec(
            sig_field_name="UnsignedApprovalSig", box=(60, 500, 260, 555)
        ),
    )
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def _build_cryptographically_signed_pdf() -> bytes:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "TrustMatrix Test Authority")]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    asn1_cert = asn1_x509.Certificate.load(cert.public_bytes(serialization.Encoding.DER))
    asn1_key = asn1_keys.PrivateKeyInfo.load(
        key.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    signer = pyhanko_signers.SimpleSigner(
        signing_cert=asn1_cert,
        signing_key=asn1_key,
        cert_registry=SimpleCertificateStore(),
    )

    raw = _build_normal_digital_pdf()
    writer = IncrementalPdfFileWriter(BytesIO(raw))
    pyhanko_fields.append_signature_field(
        writer,
        sig_field_spec=pyhanko_fields.SigFieldSpec(
            sig_field_name="DigitalSeal1", box=(60, 500, 260, 555)
        ),
    )
    out = pyhanko_signers.sign_pdf(
        writer,
        pyhanko_signers.PdfSignatureMetadata(
            field_name="DigitalSeal1",
            reason="Document Verification Test",
            location="Dhaka",
        ),
        signer=signer,
    )
    return out.getvalue()


def _build_password_protected_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 100), "Confidential Encrypted Content", fontsize=12)
    encrypted = doc.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner-secret",
        user_pw="user-secret",
    )
    doc.close()
    return encrypted


def _build_normal_docx() -> bytes:
    d = docx.Document()
    d.core_properties.author = "Academic Registrar"
    d.core_properties.last_modified_by = "Academic Registrar"
    d.core_properties.title = "Official Transcript Note"
    d.add_heading("Transcript Verification Statement", level=1)
    d.add_paragraph("Student completed all required semester credits cleanly.")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Course"
    tbl.cell(0, 1).text = "Grade"
    tbl.cell(1, 0).text = "CSE-401"
    tbl.cell(1, 1).text = "A"
    buf = BytesIO()
    d.save(buf)
    return buf.getvalue()


def _mutate_docx_zip(base_docx: bytes, replacements: dict[str, bytes]) -> bytes:
    in_mem = BytesIO()
    with zipfile.ZipFile(BytesIO(base_docx), "r") as zin, zipfile.ZipFile(
        in_mem, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        existing_names = set(zin.namelist())
        for item in zin.infolist():
            if item.filename in replacements:
                zout.writestr(item.filename, replacements[item.filename])
            else:
                zout.writestr(item, zin.read(item.filename))
        for new_name, payload in replacements.items():
            if new_name not in existing_names:
                zout.writestr(new_name, payload)
    return in_mem.getvalue()


def _build_docx_with_tracked_changes_comments_hidden_and_ext_rel() -> bytes:
    base = _build_normal_docx()
    with zipfile.ZipFile(BytesIO(base), "r") as zin:
        doc_xml = etree.fromstring(zin.read("word/document.xml"))
        rels_xml = etree.fromstring(zin.read("word/_rels/document.xml.rels"))
        ct_xml = etree.fromstring(zin.read("[Content_Types].xml"))

    body = doc_xml.find(f"{{{W_NS}}}body")
    assert body is not None

    # Paragraph with tracked insertion (w:ins), tracked deletion (w:del), and hidden run (w:vanish)
    p_rev = etree.Element(f"{{{W_NS}}}p")
    ins_el = etree.SubElement(
        p_rev,
        f"{{{W_NS}}}ins",
        {
            f"{{{W_NS}}}id": "10",
            f"{{{W_NS}}}author": "ReviewerOne",
            f"{{{W_NS}}}date": "2026-02-01T10:00:00Z",
        },
    )
    r_ins = etree.SubElement(ins_el, f"{{{W_NS}}}r")
    t_ins = etree.SubElement(r_ins, f"{{{W_NS}}}t")
    t_ins.text = "Inserted scholarship amount BDT 85,000"

    del_el = etree.SubElement(
        p_rev,
        f"{{{W_NS}}}del",
        {
            f"{{{W_NS}}}id": "11",
            f"{{{W_NS}}}author": "OriginalClerk",
            f"{{{W_NS}}}date": "2026-02-01T09:30:00Z",
        },
    )
    r_del = etree.SubElement(del_el, f"{{{W_NS}}}r")
    dt_el = etree.SubElement(r_del, f"{{{W_NS}}}delText")
    dt_el.text = "Original scholarship amount BDT 15,000"

    r_hid = etree.SubElement(p_rev, f"{{{W_NS}}}r")
    rpr_hid = etree.SubElement(r_hid, f"{{{W_NS}}}rPr")
    etree.SubElement(rpr_hid, f"{{{W_NS}}}vanish")
    t_hid = etree.SubElement(r_hid, f"{{{W_NS}}}t")
    t_hid.text = "HIDDEN_OOXML_VANISH_TOKEN"

    body.insert(1, p_rev)

    # Add word/comments.xml
    comments_xml = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b'<w:comment w:id="0" w:author="AuditReviewer" w:date="2026-02-02T12:00:00Z">'
        b"<w:p><w:r><w:t>Verify whether figure was amended after dean sign-off.</w:t></w:r></w:p>"
        b"</w:comment></w:comments>"
    )

    # Add external attachedTemplate relationship (must never be fetched!)
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    etree.SubElement(
        rels_xml,
        f"{{{rel_ns}}}Relationship",
        {
            "Id": "rIdExternal99",
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/attachedTemplate",
            "Target": "https://templates.example.invalid/remote_macro_template.dotm",
            "TargetMode": "External",
        },
    )

    ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    etree.SubElement(
        ct_xml,
        f"{{{ct_ns}}}Override",
        {
            "PartName": "/word/comments.xml",
            "ContentType": "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
        },
    )

    return _mutate_docx_zip(
        base,
        {
            "word/document.xml": etree.tostring(doc_xml, xml_declaration=True, encoding="UTF-8"),
            "word/_rels/document.xml.rels": etree.tostring(
                rels_xml, xml_declaration=True, encoding="UTF-8"
            ),
            "[Content_Types].xml": etree.tostring(ct_xml, xml_declaration=True, encoding="UTF-8"),
            "word/comments.xml": comments_xml,
        },
    )


def _build_docx_with_font_variations_and_image() -> bytes:
    d = docx.Document()
    d.core_properties.author = "CreatorA"
    d.core_properties.last_modified_by = "ModifierB"
    p = d.add_paragraph()
    r1 = p.add_run("Standard contract obligation clause in Calibri ")
    r1.font.name = "Calibri"
    r1.font.size = Pt(11)
    r2 = p.add_run("PATCHED AMOUNT 99000")
    r2.font.name = "Courier New"
    r2.font.size = Pt(15)

    p_micro = d.add_paragraph()
    r3 = p_micro.add_run("tiny-micro-docx-footnote")
    r3.font.name = "Calibri"
    r3.font.size = Pt(2.5)

    img = Image.new("RGB", (60, 40), color=(30, 80, 160))
    img_buf = BytesIO()
    img.save(img_buf, format="PNG")
    img_buf.seek(0)
    d.add_picture(img_buf)

    out = BytesIO()
    d.save(out)
    return out.getvalue()


# ---------- Tests ----------


def test_1_forensics_health_endpoint(client):
    resp = client.get("/api/v1/forensics/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert ".pdf" in body["supported_extensions"]
    assert ".docx" in body["supported_extensions"]
    assert body["dependencies"]["pymupdf"]["available"] is True
    assert body["dependencies"]["pikepdf"]["available"] is True
    assert body["dependencies"]["python_docx"]["available"] is True
    assert body["dependencies"]["lxml"]["available"] is True
    assert body["dependencies"]["pyhanko"]["available"] is True


def test_2_normal_digital_pdf_forensics_and_file_immutability(client, cleanup_scan_ids):
    pdf_bytes = _build_normal_digital_pdf()
    expected_hash = compute_sha256_bytes(pdf_bytes)
    uploaded = _upload_doc(client, cleanup_scan_ids, "clean_audit.pdf", pdf_bytes, PDF_MIME)
    scan_id = uploaded["scan_id"]

    # Before running forensics, GET returns clean `not_started` state
    pre_resp = client.get(f"/api/v1/scans/{scan_id}/forensics")
    assert pre_resp.status_code == 200
    assert pre_resp.json()["forensics_status"] == "not_started"
    assert pre_resp.json()["run_id"] is None

    run_resp = client.post(f"/api/v1/scans/{scan_id}/forensics")
    assert run_resp.status_code == 200, run_resp.text
    result = run_resp.json()

    assert result["forensics_status"] == "completed"
    assert result["document_type"] == "pdf"
    assert result["file_sha256"] == expected_hash
    assert result["original_file_unchanged"] is True
    assert result["overall_interpretation"] == "No significant anomalies detected."
    assert result["anomaly_score"] == 0
    assert (
        result["anomaly_score_label"]
        == "Rule-based anomaly score — not a probability of fraud."
    )
    assert result["metadata_summary"]["author"] == "Finance Office"
    assert result["ocr_comparison_summary"]["available"] is False
    assert (
        result["ocr_comparison_summary"]["message"]
        == "Comparison unavailable: OCR result not found."
    )
    _assert_every_finding_explained(result["evidence"])

    # Confirm overall scan status remains `queued` (not prematurely changed to `completed`)
    scan_resp = client.get(f"/api/v1/scans/{scan_id}")
    assert scan_resp.status_code == 200
    assert scan_resp.json()["status"] == "queued"
    assert scan_resp.json()["forensics_status"] == "completed"
    assert scan_resp.json()["ocr_status"] == "not_started"


def test_3_pdf_mixed_fonts_and_font_sizes_detected(client, cleanup_scan_ids):
    pdf_bytes = _build_mixed_font_and_sizes_pdf()
    uploaded = _upload_doc(client, cleanup_scan_ids, "mixed_fonts.pdf", pdf_bytes, PDF_MIME)
    resp = client.post(f"/api/v1/scans/{uploaded['scan_id']}/forensics")
    assert resp.status_code == 200
    data = resp.json()

    titles = [e["title"] for e in data["evidence"]]
    assert any("font-family change within a single text line" in t for t in titles)
    assert any("font-size variation within a single text line" in t for t in titles)
    assert any("Extremely small micro-text" in t for t in titles)
    assert any("Minority outlier font family" in t for t in titles)

    font_findings = [e for e in data["evidence"] if e["category"] == "font"]
    assert all(e["page_number"] == 1 and e["location"] is not None for e in font_findings)
    _assert_every_finding_explained(data["evidence"])


def test_4_pdf_annotations_hidden_text_layout_xmp_and_passive_js(client, cleanup_scan_ids):
    pdf_bytes = _build_annotations_and_hidden_pdf()
    uploaded = _upload_doc(client, cleanup_scan_ids, "suspicious_layers.pdf", pdf_bytes, PDF_MIME)
    resp = client.post(f"/api/v1/scans/{uploaded['scan_id']}/forensics")
    assert resp.status_code == 200
    data = resp.json()

    assert data["overall_interpretation"] == "Multiple suspicious indicators detected."
    titles = [e["title"] for e in data["evidence"]]

    # Metadata inverted dates + Info vs XMP mismatch + post-processing producer
    assert any("chronologically later than modification" in t for t in titles)
    assert any("Disagreement between PDF Document Info dictionary and XMP" in t for t in titles)
    assert any("Secondary PDF processing" in t for t in titles)

    # Layout overlapping conflicting spans + out-of-bounds text
    assert any("Conflicting overlapping text spans" in t for t in titles)
    assert any("outside visible page boundaries" in t for t in titles)

    # Hidden content: 3 Tr invisible text, white-on-white (only 1 span, not the dark banner!), annotations, form widget, passive JS
    assert any("Hidden invisible-mode text detected" in t for t in titles)
    assert any("White or near-white text rendered without dark vector background" in t for t in titles)
    assert data["hidden_content_summary"]["total_near_white_spans"] == 1
    assert any("annotations detected" in t.lower() for t in titles)
    assert any("Editable interactive AcroForm fields" in t for t in titles)
    assert any("OpenAction" in t or "JavaScript" in t for t in titles)
    _assert_every_finding_explained(data["evidence"])


def test_5_pdf_incremental_updates_detected(client, cleanup_scan_ids, tmp_path):
    pdf_bytes = _build_incremental_update_pdf(tmp_path)
    uploaded = _upload_doc(client, cleanup_scan_ids, "incremental_revision.pdf", pdf_bytes, PDF_MIME)
    resp = client.post(f"/api/v1/scans/{uploaded['scan_id']}/forensics")
    assert resp.status_code == 200
    data = resp.json()

    rev = data["revision_summary"]
    assert rev["eof_marker_count"] >= 2
    assert rev["estimated_incremental_updates"] >= 1
    rev_findings = [e for e in data["evidence"] if e["category"] == "revision"]
    assert len(rev_findings) >= 1
    assert "legitimate pdf editors" in rev_findings[0]["limitations"].lower()
    # Incremental saves alone must stay low severity (never auto-classified as malicious)
    assert all(e["severity"] in {"info", "low"} for e in rev_findings)
    assert data["overall_interpretation"] != "Multiple suspicious indicators detected."


def test_6_pdf_signatures_unsigned_verified_and_tampered_invalid(client, cleanup_scan_ids):
    # A. Unsigned signature placeholder field
    unsigned_pdf = _build_unsigned_sig_field_pdf()
    up_a = _upload_doc(client, cleanup_scan_ids, "unsigned_sig.pdf", unsigned_pdf, PDF_MIME)
    res_a = client.post(f"/api/v1/scans/{up_a['scan_id']}/forensics").json()
    assert res_a["signature_summary"]["signature_field_count"] == 1
    assert (
        res_a["signature_summary"]["signatures"][0]["status_code"]
        == "signature_field_detected"
    )

    # B. Intact cryptographically signed PDF
    signed_pdf = _build_cryptographically_signed_pdf()
    up_b = _upload_doc(client, cleanup_scan_ids, "signed_contract.pdf", signed_pdf, PDF_MIME)
    res_b = client.post(f"/api/v1/scans/{up_b['scan_id']}/forensics").json()
    sig_b = res_b["signature_summary"]["signatures"][0]
    assert sig_b["status_code"] == "cryptographic_integrity_verified"
    assert sig_b["covers_entire_file"] is True
    assert "TrustMatrix Test Authority" in (sig_b["signer_subject"] or "")

    # C. Tamper with signed bytes on disk -> must detect `signature_invalid`
    tampered_bytes = signed_pdf.replace(b"Quarterly Audit", b"Tampered! Audit", 1)
    assert tampered_bytes != signed_pdf
    up_c = _upload_doc(client, cleanup_scan_ids, "tampered_signed.pdf", tampered_bytes, PDF_MIME)
    res_c = client.post(f"/api/v1/scans/{up_c['scan_id']}/forensics").json()
    sig_c = res_c["signature_summary"]["signatures"][0]
    assert sig_c["status_code"] == "signature_invalid"
    assert res_c["overall_interpretation"] == "Multiple suspicious indicators detected."


def test_7_scanned_pdf_ocr_comparison_and_multiple_non_overwriting_runs(
    client, cleanup_scan_ids
):
    # Scanned PDF before OCR -> Inconclusive + OCR unavailable message
    scanned_pdf = _build_scanned_pdf()
    up_scan = _upload_doc(client, cleanup_scan_ids, "scanned_receipt.pdf", scanned_pdf, PDF_MIME)
    sid = up_scan["scan_id"]

    run1 = client.post(f"/api/v1/scans/{sid}/forensics")
    assert run1.status_code == 200
    r1_data = run1.json()
    run1_id = r1_data["run_id"]
    assert r1_data["overall_interpretation"] == "Inconclusive."
    assert r1_data["ocr_comparison_summary"]["available"] is False
    assert (
        r1_data["ocr_comparison_summary"]["message"]
        == "Comparison unavailable: OCR result not found."
    )

    # Execute Phase 5 OCR explicitly, then run forensics a second time
    ocr_resp = client.post(f"/api/v1/scans/{sid}/ocr", json={"language": "eng"})
    assert ocr_resp.status_code == 200

    run2 = client.post(f"/api/v1/scans/{sid}/forensics")
    assert run2.status_code == 200
    r2_data = run2.json()
    run2_id = r2_data["run_id"]
    assert run2_id != run1_id
    assert r2_data["ocr_comparison_summary"]["available"] is True
    assert (
        r2_data["ocr_comparison_summary"]["pages"][0]["comparison_status"]
        == "scanned_page_no_native_text"
    )
    assert len(r2_data["previous_runs"]) == 2

    # Verify Run 1 was NOT overwritten and remains retrievable by run_id
    fetch_r1 = client.get(f"/api/v1/scans/{sid}/forensics/{run1_id}")
    assert fetch_r1.status_code == 200
    assert fetch_r1.json()["run_id"] == run1_id
    assert fetch_r1.json()["ocr_comparison_summary"]["available"] is False

    # Verify MongoDB collections contain both runs and clean up properly on scan delete
    db = get_database()
    assert db["detection_results"].count_documents({"scan_id": sid}) == 2
    assert db["page_analyses"].count_documents({"scan_id": sid}) == 2

    del_resp = client.delete(f"/api/v1/scans/{sid}")
    assert del_resp.status_code == 200
    assert db["detection_results"].count_documents({"scan_id": sid}) == 0
    assert db["page_analyses"].count_documents({"scan_id": sid}) == 0
    assert db["evidence"].count_documents({"scan_id": sid}) == 0


def test_8_ocr_vs_native_pdf_discrepancy_with_hidden_native_stream(client, cleanup_scan_ids):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((60, 100), "Visible Invoice Total 1500 BDT", fontsize=16)
    page.insert_text(
        (60, 200),
        "HIDDEN_STREAM_ONLY_CLAUSE_NOT_VISIBLE_TO_CAMERA_OCR",
        fontsize=14,
        render_mode=3,
    )
    raw_pdf = doc.tobytes()
    doc.close()

    up = _upload_doc(client, cleanup_scan_ids, "dual_layer.pdf", raw_pdf, PDF_MIME)
    sid = up["scan_id"]

    # Force rasterized Tesseract OCR so rendered pixels omit the invisible 3 Tr string
    ocr_res = client.post(
        f"/api/v1/scans/{sid}/ocr",
        json={"language": "eng", "force_ocr": True},
    )
    assert ocr_res.status_code == 200

    forensics_res = client.post(f"/api/v1/scans/{sid}/forensics")
    assert forensics_res.status_code == 200
    cmp_page = forensics_res.json()["ocr_comparison_summary"]["pages"][0]
    assert cmp_page["character_similarity"] < 0.85
    assert any("HIDDEN_STREAM_ONLY" in tok for tok in cmp_page["missing_in_ocr"])


def test_9_docx_normal_and_tracked_changes_comments_hidden_external_rels(
    client, cleanup_scan_ids
):
    # A. Clean normal DOCX
    clean_docx = _build_normal_docx()
    up_clean = _upload_doc(client, cleanup_scan_ids, "clean_note.docx", clean_docx, DOCX_MIME)
    res_clean = client.post(f"/api/v1/scans/{up_clean['scan_id']}/forensics")
    assert res_clean.status_code == 200
    clean_body = res_clean.json()
    assert clean_body["document_type"] == "docx"
    assert clean_body["page_count"] is None
    assert clean_body["overall_interpretation"] == "No significant anomalies detected."
    assert clean_body["layout_summary"]["table_count"] == 1
    _assert_every_finding_explained(clean_body["evidence"], is_docx=True)

    # B. DOCX with tracked changes (w:ins / w:del), comments, hidden text (w:vanish), external attachedTemplate
    rich_docx = _build_docx_with_tracked_changes_comments_hidden_and_ext_rel()
    up_rich = _upload_doc(client, cleanup_scan_ids, "edited_review.docx", rich_docx, DOCX_MIME)
    res_rich = client.post(f"/api/v1/scans/{up_rich['scan_id']}/forensics")
    assert res_rich.status_code == 200
    rich_body = res_rich.json()

    assert rich_body["overall_interpretation"] == "Multiple suspicious indicators detected."
    hid = rich_body["hidden_content_summary"]
    assert hid["tracked_insertion_count"] == 1
    assert hid["tracked_deletion_count"] == 1
    assert hid["comment_count"] == 1
    assert hid["hidden_text_run_count"] == 1
    assert hid["external_relationship_count"] == 1

    titles = [e["title"] for e in rich_body["evidence"]]
    assert any("tracked changes" in t.lower() for t in titles)
    assert any("hidden ooxml text runs" in t.lower() for t in titles)
    assert any("reviewer comments" in t.lower() for t in titles)
    assert any("external non-hyperlink ooxml resource" in t.lower() for t in titles)
    _assert_every_finding_explained(rich_body["evidence"], is_docx=True)


def test_10_docx_font_variations_author_mismatch_and_embedded_images(
    client, cleanup_scan_ids
):
    docx_bytes = _build_docx_with_font_variations_and_image()
    up = _upload_doc(client, cleanup_scan_ids, "styled_contract.docx", docx_bytes, DOCX_MIME)
    res = client.post(f"/api/v1/scans/{up['scan_id']}/forensics")
    assert res.status_code == 200
    body = res.json()

    assert body["hidden_content_summary"]["embedded_media_count"] == 1
    titles = [e["title"] for e in body["evidence"]]
    assert any("lastModifiedBy differs from original author" in t for t in titles)
    assert any("Mixed font families within a single DOCX body paragraph" in t for t in titles)
    assert any("Extremely small micro-text run in DOCX" in t for t in titles)
    _assert_every_finding_explained(body["evidence"], is_docx=True)


def test_11_password_protected_pdf_corrupted_pdf_malformed_docx_and_error_paths(
    client, cleanup_scan_ids
):
    # 1. Password-protected encrypted PDF -> HTTP 422 without exposing server paths
    enc_pdf = _build_password_protected_pdf()
    up_enc = _upload_doc(client, cleanup_scan_ids, "protected.pdf", enc_pdf, PDF_MIME)
    enc_res = client.post(f"/api/v1/scans/{up_enc['scan_id']}/forensics")
    assert enc_res.status_code == 422
    assert "password-protected" in enc_res.json()["detail"].lower()
    assert "/Users/" not in enc_res.json()["detail"]

    # 2. Corrupted stored PDF -> HTTP 400 without exposing server paths
    valid_pdf = _build_normal_digital_pdf()
    up_corrupt_pdf = _upload_doc(
        client, cleanup_scan_ids, "damaged.pdf", valid_pdf, PDF_MIME
    )
    db = get_database()
    settings = get_settings()
    fdoc_pdf = db["scan_files"].find_one({"scan_id": up_corrupt_pdf["scan_id"]})
    pdf_disk_path = resolve_safe_storage_path(
        settings.storage_dir, fdoc_pdf["relative_storage_path"]
    )
    pdf_disk_path.write_bytes(b"%PDF-1.7\nbroken_stream_no_xref_at_all")

    corrupt_pdf_res = client.post(
        f"/api/v1/scans/{up_corrupt_pdf['scan_id']}/forensics"
    )
    assert corrupt_pdf_res.status_code == 400
    assert "/Users/" not in corrupt_pdf_res.json()["detail"]

    # 3. Malformed stored DOCX (corrupted XML inside word/document.xml) -> HTTP 400
    valid_docx = _build_normal_docx()
    up_bad_docx = _upload_doc(
        client, cleanup_scan_ids, "damaged.docx", valid_docx, DOCX_MIME
    )
    fdoc_docx = db["scan_files"].find_one({"scan_id": up_bad_docx["scan_id"]})
    docx_disk_path = resolve_safe_storage_path(
        settings.storage_dir, fdoc_docx["relative_storage_path"]
    )
    broken_docx_bytes = _mutate_docx_zip(
        valid_docx, {"word/document.xml": b"<w:document><unclosed_tag></w:document>"}
    )
    docx_disk_path.write_bytes(broken_docx_bytes)

    bad_docx_res = client.post(f"/api/v1/scans/{up_bad_docx['scan_id']}/forensics")
    assert bad_docx_res.status_code == 400
    assert "/Users/" not in bad_docx_res.json()["detail"]

    # 4. Non-document scan (pasted text) -> HTTP 400
    txt_resp = client.post(
        "/api/v1/scans/text", json={"text": "Plain text scan is not a PDF or DOCX."}
    )
    assert txt_resp.status_code == 201
    txt_sid = txt_resp.json()["scan_id"]
    cleanup_scan_ids.append(txt_sid)
    non_doc_res = client.post(f"/api/v1/scans/{txt_sid}/forensics")
    assert non_doc_res.status_code == 400

    # 5. Unknown scan_id and unknown run_id -> HTTP 404
    assert client.get("/api/v1/scans/00000000-0000-0000-0000-000000000000/forensics").status_code == 404
    assert (
        client.get(
            f"/api/v1/scans/{up_enc['scan_id']}/forensics/00000000-0000-0000-0000-000000000000"
        ).status_code
        == 404
    )
