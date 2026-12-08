"""Comprehensive Phase 5 OCR & native text extraction tests (all 23 required coverage areas)."""

from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import unicodedata

import docx
from PIL import Image
import pymupdf
import pytest

from app.config import Settings, get_settings
from app.database import get_database
from app.routes import ocr as ocr_route
from app.routes import scans as scans_route
from app.services import scan_service
from app.services.ocr import engine_status
from app.services.ocr.tesseract_provider import classify_confidence_band


def _render_printed_png(tmp_path: Path, filename: str, text: str, font: str) -> bytes:
    """Render properly shaped Bangla/English text into a clean PNG via pango-view."""
    out_file = tmp_path / filename
    pango_bin = shutil.which("pango-view")
    assert pango_bin, "pango-view must be installed to render Bangla test fixtures"
    subprocess.run(
        [
            pango_bin,
            "--no-display",
            "--background=white",
            "--foreground=black",
            "--margin=32",
            "--dpi=200",
            f"--font={font}",
            "-t",
            text,
            "-o",
            str(out_file),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return out_file.read_bytes()


def _make_digital_pdf(pages_text: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page(width=595, height=842)
        page.insert_text((60, 90), text, fontsize=14)
    data = doc.tobytes()
    doc.close()
    return data


def _make_hybrid_two_page_pdf(page1_digital_text: str, page2_png_bytes: bytes) -> bytes:
    """Build a 2-page PDF: Page 1 digital text, Page 2 image-only scanned page."""
    doc = pymupdf.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((60, 90), page1_digital_text, fontsize=14)

    p2 = doc.new_page(width=595, height=842)
    p2.insert_image(pymupdf.Rect(40, 80, 555, 240), stream=page2_png_bytes)

    data = doc.tobytes()
    doc.close()
    return data


def _make_docx_with_paragraphs_and_table() -> bytes:
    document = docx.Document()
    document.add_paragraph("TrustMatrix AI Native DOCX Extraction Heading")
    document.add_paragraph("বাংলাদেশে ডিজিটাল নিরাপত্তা যাচাইকরণ প্রতিবেদন।")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Field"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Reference"
    table.cell(1, 1).text = "TM-2026-05"
    buf = BytesIO()
    document.save(buf)
    return buf.getvalue()


@pytest.fixture()
def isolated_ocr_storage(tmp_path, monkeypatch):
    """Redirect storage to pytest tmp_path while using real tessdata_best models."""
    test_storage = tmp_path / "storage"
    custom_settings = Settings(storage_dir=test_storage)
    monkeypatch.setattr(scans_route, "get_settings", lambda: custom_settings)
    monkeypatch.setattr(scan_service, "get_settings", lambda: custom_settings)
    monkeypatch.setattr(ocr_route, "get_settings", lambda: custom_settings)
    yield test_storage
    get_settings.cache_clear()


def test_1_tesseract_models_and_handwriting_health(client):
    """Covers #1 Tesseract availability, #2 ben model, #3 eng model, #23 handwriting unavailable."""
    resp = client.get("/api/v1/ocr/health")
    assert resp.status_code == 200
    data = resp.json()

    assert data["ready"] is True
    assert data["tesseract_available"] is True
    assert data["tesseract_version"] is not None
    assert data["bengali_model_available"] is True
    assert data["english_model_available"] is True
    assert "ben" in data["supported_languages"]
    assert "eng" in data["supported_languages"]

    hw = data["handwriting"]
    assert hw["enabled"] is False
    assert hw["available"] is False
    assert hw["experimental"] is True
    assert hw["message"] == "Handwriting OCR is experimental and not configured."


def test_2_printed_bangla_image_ocr_and_unicode_preservation(
    client, isolated_ocr_storage, cleanup_scan_ids, tmp_path
):
    """Covers #4 Bangla image OCR, #11 bounding boxes, #12 confidence, #13 Unicode NFC preservation."""
    bangla_text = "বাংলাদেশে ডিজিটাল নিরাপত্তা এবং পরীক্ষা ১২৩৪৫"
    png_bytes = _render_printed_png(tmp_path, "bn_sample.png", bangla_text, "Kohinoor Bangla 22")

    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("bangla_notice.png", png_bytes, "image/png")},
        data={"source": "upload"},
    )
    assert up.status_code == 201
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    ocr_resp = client.post(
        f"/api/v1/scans/{scan_id}/ocr",
        json={"language": "bn", "force_ocr": False, "include_handwriting": False},
    )
    assert ocr_resp.status_code == 200
    body = ocr_resp.json()

    assert body["ocr_status"] == "completed"
    assert body["page_count"] == 1
    assert body["language_detected"] == "bn"
    page = body["pages"][0]
    assert page["extraction_method"] == "tesseract_ocr"
    assert page["language_requested"] == "ben"
    assert page["mean_word_confidence"] is not None
    assert page["mean_word_confidence"] > 50.0
    assert page["confidence_type"] == "raw_tesseract_word_confidence"
    assert page["confidence_band"] in {
        "Higher OCR confidence",
        "Moderate OCR confidence",
        "Low OCR confidence",
    }
    assert len(page["blocks"]) >= 4
    for blk in page["blocks"]:
        assert blk["bbox"]["x"] >= 0
        assert blk["bbox"]["y"] >= 0
        assert blk["bbox"]["width"] > 0
        assert blk["bbox"]["height"] > 0

    extracted = page["extracted_text"]
    assert extracted == unicodedata.normalize("NFC", extracted)
    assert "বাংলাদেশে" in extracted
    assert "নিরাপত্তা" in extracted
    assert "১২৩৪৫" in extracted


def test_3_printed_english_image_ocr(
    client, isolated_ocr_storage, cleanup_scan_ids, tmp_path
):
    """Covers #5 English image OCR and bounding boxes."""
    eng_text = "TrustMatrix AI verifies documents using transparent evidence."
    png_bytes = _render_printed_png(tmp_path, "en_sample.png", eng_text, "Helvetica 22")

    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("english_scan.png", png_bytes, "image/png")},
    )
    assert up.status_code == 201
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    ocr_resp = client.post(f"/api/v1/scans/{scan_id}/ocr", json={"language": "en"})
    assert ocr_resp.status_code == 200
    body = ocr_resp.json()

    assert body["language_detected"] == "en"
    page = body["pages"][0]
    assert "TrustMatrix" in page["extracted_text"]
    assert "transparent" in page["extracted_text"]
    assert page["word_count"] >= 6
    assert len(page["blocks"]) >= 6


def test_4_mixed_bangla_english_ocr(
    client, isolated_ocr_storage, cleanup_scan_ids, tmp_path
):
    """Covers #6 Mixed-language Bangla + English OCR."""
    mixed_text = "FastAPI এবং MongoDB ব্যবহার করে নথি যাচাই সম্পন্ন।"
    png_bytes = _render_printed_png(tmp_path, "mixed.png", mixed_text, "Kohinoor Bangla 22")

    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("mixed_doc.png", png_bytes, "image/png")},
    )
    assert up.status_code == 201
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    ocr_resp = client.post(f"/api/v1/scans/{scan_id}/ocr", json={"language": "auto"})
    assert ocr_resp.status_code == 200
    body = ocr_resp.json()

    assert body["language_detected"] == "bn+en"
    page = body["pages"][0]
    assert page["language_requested"] == "ben+eng"
    assert "MongoDB" in page["extracted_text"]
    assert "নথি" in page["extracted_text"]


def test_5_digital_pdf_native_extraction_vs_force_ocr(
    client, isolated_ocr_storage, cleanup_scan_ids
):
    """Covers #8 Digital PDF native text extraction and optional force_ocr."""
    pdf_bytes = _make_digital_pdf(
        ["TrustMatrix Digital PDF Page One with native text layer for inspection."]
    )
    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("digital_report.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    native_resp = client.post(
        f"/api/v1/scans/{scan_id}/ocr", json={"language": "en", "force_ocr": False}
    )
    assert native_resp.status_code == 200
    native_page = native_resp.json()["pages"][0]
    assert native_page["extraction_method"] == "native_pdf_text"
    assert native_page["engine"] == "pymupdf"
    assert native_page["mean_word_confidence"] is None
    assert native_page["confidence_type"] is None
    assert "TrustMatrix Digital PDF Page One" in native_page["extracted_text"]

    # Force OCR renders the digital page and runs Tesseract
    forced_resp = client.post(
        f"/api/v1/scans/{scan_id}/ocr", json={"language": "en", "force_ocr": True}
    )
    assert forced_resp.status_code == 200
    forced_page = forced_resp.json()["pages"][0]
    assert forced_page["extraction_method"] == "tesseract_ocr"
    assert forced_page["mean_word_confidence"] is not None
    assert "TrustMatrix" in forced_page["extracted_text"]


def test_6_multipage_hybrid_and_scanned_pdf_ocr_and_retry_idempotency(
    client, isolated_ocr_storage, cleanup_scan_ids, tmp_path
):
    """Covers #7 multi-page PDF, #9 scanned PDF OCR, #19 MongoDB persistence, #20 retry without duplicates."""
    scanned_png = _render_printed_png(
        tmp_path,
        "page2_scan.png",
        "Scanned Page Two বাংলা নথি যাচাইকরণ",
        "Kohinoor Bangla 22",
    )
    hybrid_pdf = _make_hybrid_two_page_pdf(
        "Digital Page One contains machine readable English text.",
        scanned_png,
    )

    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("hybrid_multipage.pdf", hybrid_pdf, "application/pdf")},
    )
    assert up.status_code == 201
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    first = client.post(f"/api/v1/scans/{scan_id}/ocr", json={"language": "auto"})
    assert first.status_code == 200
    data = first.json()
    assert data["page_count"] == 2
    assert data["pages"][0]["page_number"] == 1
    assert data["pages"][0]["extraction_method"] == "native_pdf_text"
    assert data["pages"][1]["page_number"] == 2
    assert data["pages"][1]["extraction_method"] == "tesseract_ocr"
    assert "Scanned" in data["pages"][1]["extracted_text"]
    assert "বাংলা" in data["pages"][1]["extracted_text"]

    # Retry OCR on same scan and ensure NO duplicate documents exist in MongoDB ocr_results
    second = client.post(f"/api/v1/scans/{scan_id}/ocr", json={"language": "auto"})
    assert second.status_code == 200

    db = get_database()
    assert db["ocr_results"].count_documents({"scan_id": scan_id}) == 2

    # Overall scan AI status remains `queued` while `ocr_status` is `completed`
    scan_doc = db["scans"].find_one({"scan_id": scan_id})
    assert scan_doc["status"] == "queued"
    assert scan_doc["ocr_status"] == "completed"
    assert scan_doc["ocr_completed_at"] is not None

    # GET endpoint retrieves stored page-wise results without exposing disk paths
    fetched = client.get(f"/api/v1/scans/{scan_id}/ocr")
    assert fetched.status_code == 200
    fetched_json = fetched.json()
    assert fetched_json["page_count"] == 2
    assert "relative_storage_path" not in str(fetched_json)


def test_7_docx_native_extraction(client, isolated_ocr_storage, cleanup_scan_ids):
    """Covers #10 DOCX native paragraph and table text extraction."""
    docx_bytes = _make_docx_with_paragraphs_and_table()
    up = client.post(
        "/api/v1/scans/upload",
        files={
            "file": (
                "native_doc.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    resp = client.post(f"/api/v1/scans/{scan_id}/ocr", json={"language": "auto"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["page_count"] == 1
    page = body["pages"][0]
    assert page["extraction_method"] == "native_docx_text"
    assert page["engine"] == "python-docx"
    assert page["mean_word_confidence"] is None
    assert "TrustMatrix AI Native DOCX Extraction Heading" in page["extracted_text"]
    assert "বাংলাদেশে ডিজিটাল নিরাপত্তা" in page["extracted_text"]
    assert "TM-2026-05" in page["extracted_text"]


def test_8_empty_image_and_confidence_band_helpers(
    client, isolated_ocr_storage, cleanup_scan_ids
):
    """Covers #12 confidence bands and #14 empty blank image handling."""
    assert classify_confidence_band(91.0) == "Higher OCR confidence"
    assert classify_confidence_band(70.0) == "Moderate OCR confidence"
    assert classify_confidence_band(42.0) == "Low OCR confidence"
    assert classify_confidence_band(None) is None

    blank = Image.new("RGB", (300, 180), (255, 255, 255))
    buf = BytesIO()
    blank.save(buf, format="PNG")

    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("blank_page.png", buf.getvalue(), "image/png")},
    )
    assert up.status_code == 201
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    resp = client.post(f"/api/v1/scans/{scan_id}/ocr", json={"language": "auto"})
    assert resp.status_code == 200
    page = resp.json()["pages"][0]
    assert page["word_count"] == 0
    assert page["mean_word_confidence"] is None
    assert len(page["warnings"]) >= 1


def test_9_corrupted_pdf_and_page_limit_and_failure_status(
    client, isolated_ocr_storage, cleanup_scan_ids, monkeypatch
):
    """Covers #15 corrupted PDF, #16 PDF page limit, and #21 OCR failure status."""
    # 1. Corrupted PDF on disk marks ocr_status='failed'
    valid_pdf = _make_digital_pdf(["Valid PDF before simulated storage corruption."])
    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("will_corrupt.pdf", valid_pdf, "application/pdf")},
    )
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    db = get_database()
    fdoc = db["scan_files"].find_one({"scan_id": scan_id})
    (isolated_ocr_storage / fdoc["relative_storage_path"]).write_bytes(b"corrupted_bytes")

    corrupt_resp = client.post(f"/api/v1/scans/{scan_id}/ocr", json={"language": "en"})
    assert corrupt_resp.status_code == 400
    scan_after = db["scans"].find_one({"scan_id": scan_id})
    assert scan_after["ocr_status"] == "failed"
    assert scan_after["ocr_error"]
    assert scan_after["status"] == "queued"

    # 2. Page limit enforcement (3-page PDF with limit=2)
    three_page_pdf = _make_digital_pdf(["Page 1 text", "Page 2 text", "Page 3 text"])
    up2 = client.post(
        "/api/v1/scans/upload",
        files={"file": ("three_pages.pdf", three_page_pdf, "application/pdf")},
    )
    scan_id_2 = up2.json()["scan_id"]
    cleanup_scan_ids.append(scan_id_2)

    limit_settings = Settings(storage_dir=isolated_ocr_storage, pdf_max_pages=2)
    monkeypatch.setattr(ocr_route, "get_settings", lambda: limit_settings)

    limit_resp = client.post(f"/api/v1/scans/{scan_id_2}/ocr", json={"language": "en"})
    assert limit_resp.status_code == 413
    assert db["scans"].find_one({"scan_id": scan_id_2})["ocr_status"] == "failed"


def test_10_missing_language_model_and_missing_binary_unit_tests(
    client, isolated_ocr_storage, cleanup_scan_ids, tmp_path, monkeypatch
):
    """Covers #17 missing traineddata model and #18 missing Tesseract binary."""
    img = Image.new("RGB", (200, 100), (255, 255, 255))
    buf = BytesIO()
    img.save(buf, format="PNG")
    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("unit_check.png", buf.getvalue(), "image/png")},
    )
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    # Missing language models (empty tessdata dir)
    empty_tessdata = tmp_path / "empty_tessdata"
    empty_tessdata.mkdir()
    missing_model_settings = Settings(
        storage_dir=isolated_ocr_storage, tessdata_dir=str(empty_tessdata)
    )
    monkeypatch.setattr(ocr_route, "get_settings", lambda: missing_model_settings)
    resp_missing_lang = client.post(
        f"/api/v1/scans/{scan_id}/ocr", json={"language": "bn"}
    )
    assert resp_missing_lang.status_code == 503
    assert "ben.traineddata" in resp_missing_lang.json()["detail"]

    # Missing Tesseract binary
    monkeypatch.setattr(engine_status.shutil, "which", lambda _cmd: None)
    no_bin_settings = Settings(storage_dir=isolated_ocr_storage, tesseract_cmd="")
    monkeypatch.setattr(ocr_route, "get_settings", lambda: no_bin_settings)
    resp_missing_bin = client.post(
        f"/api/v1/scans/{scan_id}/ocr", json={"language": "en"}
    )
    assert resp_missing_bin.status_code == 503
    assert "tesseract" in resp_missing_bin.json()["detail"].lower()


def test_11_unknown_scan_pasted_text_path_confinement_and_handwriting_warning(
    client, isolated_ocr_storage, cleanup_scan_ids, tmp_path
):
    """Covers #22 unauthorized/invalid scan & path checks and #23 handwriting experimental warning."""
    assert (
        client.post(
            "/api/v1/scans/00000000-0000-0000-0000-000000000000/ocr", json={}
        ).status_code
        == 404
    )
    assert (
        client.get(
            "/api/v1/scans/00000000-0000-0000-0000-000000000000/ocr"
        ).status_code
        == 404
    )

    # Pasted text scan rejects OCR cleanly
    text_resp = client.post(
        "/api/v1/scans/text", json={"text": "Already plain text input."}
    )
    text_scan_id = text_resp.json()["scan_id"]
    cleanup_scan_ids.append(text_scan_id)
    assert (
        client.post(f"/api/v1/scans/{text_scan_id}/ocr", json={}).status_code == 400
    )

    # Path traversal stored in scan_files is blocked (404)
    img = Image.new("RGB", (200, 100), (240, 240, 240))
    buf = BytesIO()
    img.save(buf, format="PNG")
    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("hw_warn_test.png", buf.getvalue(), "image/png")},
    )
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    hw_resp = client.post(
        f"/api/v1/scans/{scan_id}/ocr",
        json={"language": "auto", "include_handwriting": True},
    )
    assert hw_resp.status_code == 200
    warnings = hw_resp.json()["pages"][0]["warnings"]
    assert any("Handwriting OCR is experimental and not configured" in w for w in warnings)

    # Tamper path outside storage root and confirm access is blocked
    db = get_database()
    db["scan_files"].update_one(
        {"scan_id": scan_id}, {"$set": {"relative_storage_path": "../outside.png"}}
    )
    assert client.post(f"/api/v1/scans/{scan_id}/ocr", json={}).status_code == 404
