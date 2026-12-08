"""Comprehensive Phase 4 tests: uploads, signatures, ZIP bombs, OpenCV preprocessing, text, rollback, and deletion."""

import hashlib
from io import BytesIO
import zipfile

import cv2
import numpy as np
from PIL import Image
import pytest
from pymongo.errors import PyMongoError

from app.config import Settings, get_settings
from app.database import get_database
from app.main import app
from app.routes import scans as scans_route
from app.services import scan_service
from app.services.file_processing import resolve_safe_storage_path


def _make_valid_pdf_bytes() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
        b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
    )


def _make_valid_docx_bytes(extra_entries: dict[str, bytes] | None = None) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>TrustMatrix Test Document</w:t></w:r></w:p></w:body>"
            "</w:document>",
        )
        if extra_entries:
            for name, content in extra_entries.items():
                zf.writestr(name, content)
    return buf.getvalue()


def _make_image_bytes(fmt: str = "PNG", size: tuple[int, int] = (240, 180)) -> bytes:
    img = Image.new("RGB", size, color=(32, 40, 68))
    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _make_camera_document_png() -> bytes:
    """Synthesize a dark frame containing a crisp 4-corner white document card."""
    canvas = np.full((500, 600, 3), 20, dtype=np.uint8)
    quad = np.array([[90, 70], [510, 85], [495, 420], [105, 410]], dtype=np.int32)
    cv2.fillConvexPoly(canvas, quad, (240, 240, 240))
    ok, encoded = cv2.imencode(".png", canvas)
    assert ok
    return encoded.tobytes()


@pytest.fixture()
def isolated_storage(tmp_path, monkeypatch):
    """Redirect backend file storage to an isolated pytest tmp_path directory."""
    test_storage = tmp_path / "storage"
    custom_settings = Settings(storage_dir=test_storage)
    monkeypatch.setattr(scans_route, "get_settings", lambda: custom_settings)
    monkeypatch.setattr(scan_service, "get_settings", lambda: custom_settings)
    yield test_storage
    get_settings.cache_clear()


def test_1_valid_pdf_upload_and_mongodb_records(
    client, isolated_storage, cleanup_scan_ids
):
    pdf_bytes = _make_valid_pdf_bytes()
    expected_hash = hashlib.sha256(pdf_bytes).hexdigest()

    resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("invoice_sample.pdf", pdf_bytes, "application/pdf")},
        data={"source": "upload"},
    )
    assert resp.status_code == 201
    body = resp.json()
    scan_id = body["scan_id"]
    cleanup_scan_ids.append(scan_id)

    assert body["input_type"] == "document"
    assert body["original_filename"] == "invoice_sample.pdf"
    assert body["extension"] == ".pdf"
    assert body["detected_content_type"] == "application/pdf"
    assert body["size_bytes"] == len(pdf_bytes)
    assert body["sha256"] == expected_hash
    assert body["status"] == "queued"
    assert body["preprocessing_status"] == "not_applicable"
    assert "relative_storage_path" not in body
    assert "stored_filename" not in body

    db = get_database()
    scan_doc = db["scans"].find_one({"scan_id": scan_id})
    file_doc = db["scan_files"].find_one({"scan_id": scan_id})
    assert scan_doc is not None
    assert file_doc is not None
    assert file_doc["stored_filename"] != "invoice_sample.pdf"
    stored_path = isolated_storage / file_doc["relative_storage_path"]
    assert stored_path.exists()
    assert stored_path.read_bytes() == pdf_bytes


def test_2_valid_docx_upload(client, isolated_storage, cleanup_scan_ids):
    docx_bytes = _make_valid_docx_bytes()
    resp = client.post(
        "/api/v1/scans/upload",
        files={
            "file": (
                "statement.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"source": "upload"},
    )
    assert resp.status_code == 201
    body = resp.json()
    cleanup_scan_ids.append(body["scan_id"])
    assert body["input_type"] == "document"
    assert body["extension"] == ".docx"
    assert body["sha256"] == hashlib.sha256(docx_bytes).hexdigest()


def test_3_valid_jpeg_upload_and_safe_previews(
    client, isolated_storage, cleanup_scan_ids
):
    jpeg_bytes = _make_image_bytes("JPEG")
    resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("evidence.jpg", jpeg_bytes, "image/jpeg")},
        data={"source": "upload"},
    )
    assert resp.status_code == 201
    body = resp.json()
    scan_id = body["scan_id"]
    cleanup_scan_ids.append(scan_id)

    assert body["input_type"] == "image"
    assert body["preprocessing_status"] == "completed"
    assert body["has_original_preview"] is True
    assert body["has_processed_preview"] is True

    # Verify original file on disk was NOT altered
    db = get_database()
    file_doc = db["scan_files"].find_one({"scan_id": scan_id})
    orig_disk = isolated_storage / file_doc["relative_storage_path"]
    assert orig_disk.read_bytes() == jpeg_bytes

    # Verify preview endpoints stream safely without exposing paths
    orig_prev = client.get(f"/api/v1/scans/{scan_id}/preview/original")
    proc_prev = client.get(f"/api/v1/scans/{scan_id}/preview/processed")
    assert orig_prev.status_code == 200
    assert proc_prev.status_code == 200
    assert orig_prev.headers.get("x-content-type-options") == "nosniff"

    # Verify safe /files metadata endpoint
    files_meta = client.get(f"/api/v1/scans/{scan_id}/files")
    assert files_meta.status_code == 200
    meta_item = files_meta.json()[0]
    assert "relative_storage_path" not in meta_item
    assert "stored_filename" not in meta_item


def test_4_valid_png_and_camera_perspective_preprocessing(
    client, isolated_storage, cleanup_scan_ids
):
    cam_png = _make_camera_document_png()
    resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("camera_doc.png", cam_png, "image/png")},
        data={"source": "camera"},
    )
    assert resp.status_code == 201
    body = resp.json()
    cleanup_scan_ids.append(body["scan_id"])

    assert body["source"] == "camera"
    assert body["preprocessing_status"] == "completed"
    assert body["preprocessing_details"]["perspective_corrected"] is True


def test_5_invalid_extension_and_legacy_doc_rejected(client, isolated_storage):
    exe_resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert exe_resp.status_code == 415

    doc_resp = client.post(
        "/api/v1/scans/upload",
        files={
            "file": (
                "legacy_report.doc",
                b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1test",
                "application/msword",
            )
        },
    )
    assert doc_resp.status_code == 415
    assert ".docx" in doc_resp.json()["detail"]


def test_6_invalid_file_signature_and_corrupted_pdf_rejected(
    client, isolated_storage
):
    fake_pdf = client.post(
        "/api/v1/scans/upload",
        files={"file": ("spoofed.pdf", b"not a real pdf at all", "application/pdf")},
    )
    assert fake_pdf.status_code == 400

    truncated_pdf = client.post(
        "/api/v1/scans/upload",
        files={
            "file": (
                "truncated.pdf",
                b"%PDF-1.4\n1 0 obj\nbroken stream without end marker",
                "application/pdf",
            )
        },
    )
    assert truncated_pdf.status_code == 400

    fake_png = client.post(
        "/api/v1/scans/upload",
        files={"file": ("spoofed.png", b"plain text bytes", "image/png")},
    )
    assert fake_png.status_code == 400


def test_7_mime_mismatch_rejected(client, isolated_storage):
    pdf_bytes = _make_valid_pdf_bytes()
    resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("document.pdf", pdf_bytes, "image/png")},
    )
    assert resp.status_code == 415
    assert "MIME type mismatch" in resp.json()["detail"]


def test_8_oversized_upload_rejected(tmp_path, monkeypatch, client):
    tiny_storage = tmp_path / "tiny_storage"
    small_limit_settings = Settings(storage_dir=tiny_storage, max_upload_size_mb=1)
    monkeypatch.setattr(scans_route, "get_settings", lambda: small_limit_settings)

    oversized_payload = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 2048))
    resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("huge.pdf", oversized_payload, "application/pdf")},
    )
    assert resp.status_code == 413
    uploads_dir = tiny_storage / "uploads"
    assert not uploads_dir.exists() or list(uploads_dir.iterdir()) == []


def test_9_malformed_docx_arbitrary_zip_and_macro_rejected(
    client, isolated_storage
):
    # Plain ZIP without [Content_Types].xml and word/document.xml
    plain_zip_buf = BytesIO()
    with zipfile.ZipFile(plain_zip_buf, "w") as zf:
        zf.writestr("hello.txt", "just a normal zip")

    zip_resp = client.post(
        "/api/v1/scans/upload",
        files={
            "file": (
                "not_really_word.docx",
                plain_zip_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert zip_resp.status_code == 400

    # DOCX containing VBA macros
    macro_docx = _make_valid_docx_bytes({"word/vbaProject.bin": b"FAKEVBA"})
    macro_resp = client.post(
        "/api/v1/scans/upload",
        files={
            "file": (
                "macro.docx",
                macro_docx,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert macro_resp.status_code == 400
    assert "macro" in macro_resp.json()["detail"].lower()


def test_10_zip_bomb_protection(client, isolated_storage):
    # Highly compressible 300 KB zero-filled entry achieves >150x compression ratio
    bomb_docx = _make_valid_docx_bytes({"word/media/bomb.bin": b"\x00" * 300_000})
    resp = client.post(
        "/api/v1/scans/upload",
        files={
            "file": (
                "bomb.docx",
                bomb_docx,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert resp.status_code == 400
    assert "compression ratio" in resp.json()["detail"].lower()


def test_11_path_traversal_prevention(client, isolated_storage):
    pdf_bytes = _make_valid_pdf_bytes()
    resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("../../etc/passwd.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 400

    with pytest.raises(ValueError):
        resolve_safe_storage_path(isolated_storage, "../outside_secret.txt")


@pytest.mark.parametrize(
    "sample_text",
    [
        "বাংলাদেশে ডিজিটাল নিরাপত্তা এবং জালিয়াতি প্রতিরোধ অত্যন্ত গুরুত্বপূর্ণ।",
        "Digital forensics verifies document structure without fabricating claims.",
        "TrustMatrix AI বাংলা এবং English দুই ভাষার টেক্সট নিরাপদভাবে সংরক্ষণ করে।",
    ],
)
def test_12_pasted_bangla_english_and_mixed_text(
    client, isolated_storage, cleanup_scan_ids, sample_text
):
    expected_sha = hashlib.sha256(sample_text.encode("utf-8")).hexdigest()
    resp = client.post("/api/v1/scans/text", json={"text": sample_text})
    assert resp.status_code == 201
    body = resp.json()
    scan_id = body["scan_id"]
    cleanup_scan_ids.append(scan_id)

    assert body["input_type"] == "text"
    assert body["status"] == "queued"
    assert body["sha256"] == expected_sha
    assert body["character_count"] == len(sample_text)
    assert body["word_count"] == len(sample_text.strip().split())

    # Confirm private raw text is NOT stored inside MongoDB documents
    db = get_database()
    scan_doc = db["scans"].find_one({"scan_id": scan_id})
    file_doc = db["scan_files"].find_one({"scan_id": scan_id})
    assert sample_text not in str(scan_doc)
    assert sample_text not in str(file_doc)

    # Confirm UTF-8 file on disk preserves exact Bangla/English characters
    disk_file = isolated_storage / file_doc["relative_storage_path"]
    assert disk_file.read_text(encoding="utf-8") == sample_text


def test_13_empty_text_and_length_limit_rejected(tmp_path, monkeypatch, client):
    assert client.post("/api/v1/scans/text", json={"text": "   \n\t  "}).status_code == 400

    short_limit_settings = Settings(
        storage_dir=tmp_path / "text_limit_storage", max_text_chars=50
    )
    monkeypatch.setattr(scans_route, "get_settings", lambda: short_limit_settings)
    too_long = client.post("/api/v1/scans/text", json={"text": "a" * 51})
    assert too_long.status_code == 413


def test_14_file_cleanup_on_mongodb_failure(client, isolated_storage):
    real_db = get_database()
    real_scan_files = real_db["scan_files"]

    class FailingCollectionProxy:
        def insert_one(self, *_args, **_kwargs):
            raise PyMongoError("Simulated scan_files insert failure")

    class DatabaseProxy:
        def __getitem__(self, name: str):
            if name == "scan_files":
                return FailingCollectionProxy()
            return real_db[name]

    app.dependency_overrides[get_database] = lambda: DatabaseProxy()
    try:
        jpeg_bytes = _make_image_bytes("JPEG")
        resp = client.post(
            "/api/v1/scans/upload",
            files={"file": ("rollback_test.jpg", jpeg_bytes, "image/jpeg")},
        )
        assert resp.status_code == 503
    finally:
        app.dependency_overrides.pop(get_database, None)

    # Verify scans doc, uploads/, and processed/ were all rolled back cleanly
    uploads_files = list((isolated_storage / "uploads").glob("*"))
    processed_files = list((isolated_storage / "processed").glob("*"))
    assert uploads_files == []
    assert processed_files == []
    assert real_db["scans"].count_documents({"original_filename": "rollback_test.jpg"}) == 0
    assert real_scan_files.count_documents({"original_filename": "rollback_test.jpg"}) == 0


def test_15_safe_scan_deletion_cleans_files_and_protects_outside_files(
    client, isolated_storage, tmp_path
):
    outside_file = tmp_path / "do_not_delete.txt"
    outside_file.write_text("protected", encoding="utf-8")

    png_bytes = _make_image_bytes("PNG")
    resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("cleanup_check.png", png_bytes, "image/png")},
    )
    assert resp.status_code == 201
    scan_id = resp.json()["scan_id"]

    db = get_database()
    fdoc = db["scan_files"].find_one({"scan_id": scan_id})
    orig_path = isolated_storage / fdoc["relative_storage_path"]
    proc_path = isolated_storage / fdoc["processed_relative_path"]
    assert orig_path.exists()
    assert proc_path.exists()

    # Inject a malicious traversal record as well to verify confinement during delete
    db["scan_files"].insert_one(
        {
            "file_id": "tampered",
            "scan_id": scan_id,
            "relative_storage_path": "../do_not_delete.txt",
            "processed_relative_path": str(outside_file),
        }
    )

    del_resp = client.delete(f"/api/v1/scans/{scan_id}")
    assert del_resp.status_code == 200

    assert not orig_path.exists()
    assert not proc_path.exists()
    assert outside_file.exists()
    assert db["scans"].find_one({"scan_id": scan_id}) is None
    assert db["scan_files"].count_documents({"scan_id": scan_id}) == 0
