"""MongoDB connection, collection, index, and non-destructive CRUD integration tests."""

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.database import (
    REQUIRED_COLLECTIONS,
    _ensure_safe_db_name,
    connect_to_mongodb,
    verify_mongodb_connection,
)
from app.schemas.scan import ConfidenceLevel, InputType, ScanCreate, ScanStatus, ScanUpdate
from app.services import scan_service


def test_settings_protect_mentora_database():
    """Ensure the application strictly refuses to use the existing `mentora` database."""
    settings = get_settings()
    assert settings.mongodb_db_name == "trustmatrix"

    with pytest.raises(ValidationError):
        Settings(mongodb_db_name="mentora")

    with pytest.raises(ValidationError):
        Settings(mongodb_db_name="  MENTORA ")


@pytest.mark.parametrize("name", ["", "other_project", "trustmatrix_test", "TRUSTMATRIX"])
def test_only_trustmatrix_database_is_allowed(name):
    """Reject every alternative database before making any database connection."""
    with pytest.raises(ValidationError):
        Settings(mongodb_db_name=name)
    with pytest.raises(ValueError):
        _ensure_safe_db_name(name)


def test_mongodb_connection_collections_and_indexes():
    """Verify MongoDB connects to `trustmatrix` and creates all 9 collections and indexes."""
    db = connect_to_mongodb()
    assert db.name == "trustmatrix"
    assert verify_mongodb_connection() is True

    assert db.command("ping")["ok"] == 1

    collections = set(db.list_collection_names())
    for required in REQUIRED_COLLECTIONS:
        assert required in collections

    scans_indexes = db["scans"].index_information()
    assert "idx_scans_scan_id_unique" in scans_indexes
    assert scans_indexes["idx_scans_scan_id_unique"].get("unique") is True
    assert "idx_scans_created_at_desc" in scans_indexes
    assert "idx_scans_status" in scans_indexes

    reports_indexes = db["reports"].index_information()
    assert "idx_reports_report_id_unique" in reports_indexes
    assert reports_indexes["idx_reports_report_id_unique"].get("unique") is True
    assert "idx_reports_scan_id" in reports_indexes

    assert "idx_scan_files_scan_id" in db["scan_files"].index_information()
    assert "idx_scan_files_sha256" in db["scan_files"].index_information()
    assert "idx_page_analyses_scan_page" in db["page_analyses"].index_information()
    assert "idx_ocr_results_scan_page" in db["ocr_results"].index_information()
    assert "idx_evidence_scan_id" in db["evidence"].index_information()
    assert "idx_detection_results_scan_module" in db["detection_results"].index_information()
    assert "idx_qr_analyses_scan_id" in db["qr_analyses"].index_information()
    assert "idx_barcode_analyses_scan_id" in db["barcode_analyses"].index_information()


def test_mongodb_scan_crud_lifecycle(cleanup_scan_ids):
    """Verify insert, read, update, delete, and cleanup directly against MongoDB."""
    db = connect_to_mongodb()

    created = scan_service.create_scan(
        db,
        ScanCreate(
            input_type=InputType.document,
            original_filename="phase2_temp_test.pdf",
            status=ScanStatus.queued,
        ),
    )
    scan_id = created["scan_id"]
    cleanup_scan_ids.append(scan_id)

    assert "_id" not in created
    assert created["input_type"] == "document"
    assert created["status"] == "queued"

    fetched = scan_service.get_scan_by_id(db, scan_id)
    assert fetched is not None
    assert fetched["scan_id"] == scan_id
    assert fetched["original_filename"] == "phase2_temp_test.pdf"

    updated = scan_service.update_scan(
        db,
        scan_id,
        ScanUpdate(
            status=ScanStatus.completed,
            risk_score=18.5,
            confidence_level=ConfidenceLevel.medium,
        ),
    )
    assert updated is not None
    assert updated["status"] == "completed"
    assert updated["risk_score"] == 18.5
    assert updated["confidence_level"] == "medium"

    deleted = scan_service.delete_scan(db, scan_id)
    assert deleted is True
    assert scan_service.get_scan_by_id(db, scan_id) is None
