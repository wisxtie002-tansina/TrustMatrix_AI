"""Focused audit regressions; API tests use the configured isolated trustmatrix server."""

from io import BytesIO

import docx
import pymupdf
import pytest
from pymongo.collection import Collection
from pymongo.errors import PyMongoError

from app.config import get_settings
from app.database import get_database
from app.routes import scans, ocr, forensics, text_detection
from app.services import scan_service
from app.services.file_processing.file_validator import FileValidationError, _validate_safe_xml
from app.services.ocr.pdf_ocr import MAX_RENDER_DIMENSION_PX, _compute_safe_dpi


@pytest.fixture()
def audit_storage(tmp_path, monkeypatch):
    settings = get_settings().model_copy(update={"storage_dir": tmp_path})
    for module in (scans, ocr, forensics, text_detection, scan_service):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    return settings


def upload_document(client, cleanup_scan_ids):
    document = docx.Document()
    document.add_paragraph("This is a sample document for reliable analysis and storage.")
    buffer = BytesIO()
    document.save(buffer)
    response = client.post("/api/v1/scans/upload", files={
        "file": ("audit.docx", buffer.getvalue(),
                 "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    })
    assert response.status_code == 201
    scan_id = response.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)
    return scan_id


@pytest.mark.parametrize("module,status_field,collection,method", [
    ("ocr", "ocr_status", "ocr_results", "insert_many"),
    ("forensics", "forensics_status", "page_analyses", "insert_many"),
    ("forensics", "forensics_status", "detection_results", "insert_one"),
    ("text-detection", "text_detection_status", "detection_results", "insert_one"),
])
def test_failed_rerun_preserves_previous_results(
    client, audit_storage, cleanup_scan_ids, monkeypatch, module, status_field, collection, method
):
    scan_id = upload_document(client, cleanup_scan_ids)
    endpoint = f"/api/v1/scans/{scan_id}/{module}"
    first = client.post(endpoint, json={})
    assert first.status_code == 200, first.text
    db = get_database()
    names = ("ocr_results", "evidence", "page_analyses", "detection_results")
    before = {name: list(db[name].find({"scan_id": scan_id})) for name in names}
    original = getattr(Collection, method)

    def fail_write(self, *args, **kwargs):
        if self.name == collection:
            # Simulate a partially successful bulk insert, too.
            if method == "insert_many":
                original(self, args[0][:1], **kwargs)
            raise PyMongoError("injected database write failure")
        return original(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Collection, method, fail_write)
        failed = client.post(endpoint, json={})
    assert failed.status_code == 503
    assert db["scans"].find_one({"scan_id": scan_id})[status_field] == "failed"
    for name in names:
        assert list(db[name].find({"scan_id": scan_id})) == before[name]
    restored = client.get(endpoint)
    assert restored.status_code == 200
    if module == "ocr":
        assert restored.json()["combined_text"] == first.json()["combined_text"]
    else:
        key = "detection_run_id" if module == "text-detection" else "run_id"
        assert restored.json()[key] == first.json()[key]
    assert client.post(endpoint, json={}).status_code == 200


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-32"])
@pytest.mark.parametrize("padding", [0, 5000])
def test_docx_xml_rejects_dtd_in_any_position_or_encoding(encoding, padding):
    xml = ('<?xml version="1.0"?>' + ' ' * padding +
           '<!DOCTYPE root [<!ENTITY value "expanded">]><root>&value;</root>')
    with pytest.raises(FileValidationError):
        _validate_safe_xml(xml.encode(encoding), "document.xml")


@pytest.mark.parametrize("width,height", [(612, 792), (14400, 14400), (1000000, 500)])
def test_pdf_rendering_cap_is_enforced(width, height):
    rect = pymupdf.Rect(0, 0, width, height)
    try:
        dpi = _compute_safe_dpi(rect, 220)
    except ValueError:
        return  # A page too large even at 1 DPI must be rejected before rendering.
    assert max(width, height) * dpi / 72 <= MAX_RENDER_DIMENSION_PX
