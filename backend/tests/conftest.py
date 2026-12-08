"""Pytest configuration and non-destructive cleanup fixtures for TrustMatrix AI."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import get_database  # noqa: E402
from app.main import app  # noqa: E402
from app.services import scan_service  # noqa: E402


@pytest.fixture()
def client():
    """Provide a FastAPI TestClient that runs lifespan startup and shutdown."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def cleanup_scan_ids():
    """Track temporary scan_id values and clean up MongoDB records and stored files."""
    scan_ids: list[str] = []
    yield scan_ids

    if scan_ids:
        db = get_database()
        assert db.name == "trustmatrix"
        for sid in scan_ids:
            scan_service.delete_scan(db, sid)
        db["scans"].delete_many({"scan_id": {"$in": scan_ids}})
        db["scan_files"].delete_many({"scan_id": {"$in": scan_ids}})
        db["ocr_results"].delete_many({"scan_id": {"$in": scan_ids}})
        db["evidence"].delete_many({"scan_id": {"$in": scan_ids}})
        db["page_analyses"].delete_many({"scan_id": {"$in": scan_ids}})
        db["detection_results"].delete_many({"scan_id": {"$in": scan_ids}})
