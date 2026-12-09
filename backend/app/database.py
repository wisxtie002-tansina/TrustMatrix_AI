"""Reusable synchronous PyMongo connection, collection setup, and indexing."""

import logging

import certifi
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.config import get_settings

logger = logging.getLogger(__name__)

REQUIRED_COLLECTIONS: tuple[str, ...] = (
    "scans",
    "scan_files",
    "page_analyses",
    "ocr_results",
    "evidence",
    "detection_results",
    "qr_analyses",
    "barcode_analyses",
    "reports",
    "knowledge_sources",
    "knowledge_chunks",
)

_client: MongoClient | None = None
_db: Database | None = None


def _ensure_safe_db_name(db_name: str) -> str:
    """Double-check the single permitted application database before selecting it."""
    cleaned = db_name.strip()
    if cleaned != "trustmatrix":
        raise ValueError("MongoDB access is restricted to 'trustmatrix'.")
    return cleaned


def _get_or_create_client() -> MongoClient:
    """Create a single shared synchronous MongoClient instance with timeouts and tz_aware."""
    global _client
    if _client is None:
        settings = get_settings()
        uri_lower = settings.mongodb_uri.lower()
        client_kwargs: dict[str, object] = {
            "serverSelectionTimeoutMS": settings.mongo_server_selection_timeout_ms,
            "connectTimeoutMS": settings.mongo_connect_timeout_ms,
            "socketTimeoutMS": settings.mongo_socket_timeout_ms,
            "tz_aware": True,
        }
        if (
            uri_lower.startswith("mongodb+srv://")
            or "tls=true" in uri_lower
            or "ssl=true" in uri_lower
        ):
            client_kwargs["tlsCAFile"] = certifi.where()

        _client = MongoClient(settings.mongodb_uri, **client_kwargs)
    return _client


def initialize_collections_and_indexes(db: Database) -> None:
    """Create required collections and indexes idempotently without modifying existing data."""
    existing_collections = set(db.list_collection_names())
    for collection_name in REQUIRED_COLLECTIONS:
        if collection_name not in existing_collections:
            db.create_collection(collection_name)

    db["scans"].create_index([("scan_id", ASCENDING)], unique=True, name="idx_scans_scan_id_unique")
    db["scans"].create_index([("created_at", DESCENDING)], name="idx_scans_created_at_desc")
    db["scans"].create_index([("status", ASCENDING)], name="idx_scans_status")

    db["scan_files"].create_index([("scan_id", ASCENDING)], name="idx_scan_files_scan_id")
    db["scan_files"].create_index([("sha256", ASCENDING)], name="idx_scan_files_sha256")

    db["page_analyses"].create_index(
        [("scan_id", ASCENDING), ("page_number", ASCENDING)],
        name="idx_page_analyses_scan_page",
    )
    db["page_analyses"].create_index(
        [("scan_id", ASCENDING), ("run_id", ASCENDING)],
        name="idx_page_analyses_scan_run",
    )

    db["ocr_results"].create_index(
        [("scan_id", ASCENDING), ("page_number", ASCENDING)],
        name="idx_ocr_results_scan_page",
    )

    db["evidence"].create_index([("scan_id", ASCENDING)], name="idx_evidence_scan_id")
    db["evidence"].create_index(
        [("scan_id", ASCENDING), ("run_id", ASCENDING)],
        name="idx_evidence_scan_run",
    )
    db["evidence"].create_index([("category", ASCENDING)], name="idx_evidence_category")
    db["evidence"].create_index([("severity", ASCENDING)], name="idx_evidence_severity")

    db["detection_results"].create_index(
        [("scan_id", ASCENDING), ("module", ASCENDING)],
        name="idx_detection_results_scan_module",
    )
    db["detection_results"].create_index(
        [("scan_id", ASCENDING), ("run_id", ASCENDING)],
        name="idx_detection_results_scan_run",
    )
    db["detection_results"].create_index(
        [("scan_id", ASCENDING), ("detection_run_id", ASCENDING)],
        name="idx_detection_results_scan_det_run",
    )

    db["qr_analyses"].create_index([("scan_id", ASCENDING)], name="idx_qr_analyses_scan_id")
    # Phase 13 QR analyses: unique ids, duplicate-result prevention and history ordering.
    # Partial filters make the unique indexes ignore any document without these fields.
    db["qr_analyses"].create_index(
        [("analysis_id", ASCENDING)],
        unique=True,
        partialFilterExpression={"analysis_id": {"$type": "string"}},
        name="idx_qr_analyses_analysis_id_unique",
    )
    db["qr_analyses"].create_index(
        [("scan_id", ASCENDING), ("result_fingerprint", ASCENDING)],
        unique=True,
        partialFilterExpression={"result_fingerprint": {"$type": "string"}},
        name="idx_qr_analyses_scan_fingerprint_unique",
    )
    db["qr_analyses"].create_index(
        [("scan_id", ASCENDING), ("created_at", DESCENDING)],
        name="idx_qr_analyses_scan_created_desc",
    )
    db["qr_analyses"].create_index([("created_at", DESCENDING)], name="idx_qr_analyses_created_desc")
    db["barcode_analyses"].create_index(
        [("scan_id", ASCENDING)], name="idx_barcode_analyses_scan_id"
    )
    # Phase 12 barcode analyses: unique ids, duplicate-result prevention and history ordering.
    # Partial filters make the unique indexes ignore any document without these fields.
    db["barcode_analyses"].create_index(
        [("analysis_id", ASCENDING)],
        unique=True,
        partialFilterExpression={"analysis_id": {"$type": "string"}},
        name="idx_barcode_analyses_analysis_id_unique",
    )
    db["barcode_analyses"].create_index(
        [("scan_id", ASCENDING), ("result_fingerprint", ASCENDING)],
        unique=True,
        partialFilterExpression={"result_fingerprint": {"$type": "string"}},
        name="idx_barcode_analyses_scan_fingerprint_unique",
    )
    db["barcode_analyses"].create_index(
        [("scan_id", ASCENDING), ("created_at", DESCENDING)],
        name="idx_barcode_analyses_scan_created_desc",
    )
    db["barcode_analyses"].create_index(
        [("created_at", DESCENDING)], name="idx_barcode_analyses_created_desc"
    )

    db["reports"].create_index([("scan_id", ASCENDING)], name="idx_reports_scan_id")
    db["reports"].create_index(
        [("report_id", ASCENDING)], unique=True, name="idx_reports_report_id_unique"
    )
    # Phase 10 unified intelligence reports: history lookup and duplicate-input prevention
    db["reports"].create_index(
        [("scan_id", ASCENDING), ("generated_at", DESCENDING)],
        name="idx_reports_scan_generated_desc",
    )
    db["reports"].create_index(
        [("scan_id", ASCENDING), ("input_fingerprint", ASCENDING)],
        unique=True,
        partialFilterExpression={"report_type": "unified_intelligence"},
        name="idx_reports_scan_fingerprint_unique",
    )
    # Phase 11 risk assessments (stored as report_type "risk_assessment"): one per source report + methodology
    db["reports"].create_index(
        [("scan_id", ASCENDING), ("source_report_id", ASCENDING), ("methodology_version", ASCENDING)],
        unique=True,
        partialFilterExpression={"report_type": "risk_assessment"},
        name="idx_reports_risk_source_method_unique",
    )

    # Phase 9 knowledge base (trusted reference documents; never user scan uploads)
    db["knowledge_sources"].create_index(
        [("source_id", ASCENDING)], unique=True, name="idx_knowledge_sources_source_id_unique"
    )
    db["knowledge_sources"].create_index(
        [("sha256", ASCENDING)], name="idx_knowledge_sources_sha256"
    )
    db["knowledge_sources"].create_index(
        [("status", ASCENDING)], name="idx_knowledge_sources_status"
    )
    db["knowledge_chunks"].create_index(
        [("chunk_id", ASCENDING)], unique=True, name="idx_knowledge_chunks_chunk_id_unique"
    )
    db["knowledge_chunks"].create_index(
        [("source_id", ASCENDING), ("ingestion_id", ASCENDING), ("chunk_index", ASCENDING)],
        unique=True,
        name="idx_knowledge_chunks_source_ingestion_order_unique",
    )
    db["knowledge_chunks"].create_index(
        [("ingestion_id", ASCENDING)], name="idx_knowledge_chunks_ingestion_id"
    )


def connect_to_mongodb() -> Database:
    """Connect to MongoDB, verify connectivity with ping, and initialize collections/indexes."""
    global _db
    settings = get_settings()
    db_name = _ensure_safe_db_name(settings.mongodb_db_name)
    client = _get_or_create_client()

    database = client[db_name]
    database.command("ping")
    initialize_collections_and_indexes(database)
    _db = database
    logger.info("Connected to MongoDB database '%s'.", db_name)
    return _db


def get_database() -> Database:
    """Return the active reusable MongoDB database instance."""
    if _db is None:
        return connect_to_mongodb()
    return _db


def verify_mongodb_connection() -> bool:
    """Ping MongoDB to verify live connectivity without logging sensitive URI strings."""
    try:
        client = _get_or_create_client()
        db_name = _ensure_safe_db_name(get_settings().mongodb_db_name)
        client[db_name].command("ping")
        return True
    except PyMongoError as exc:
        logger.warning("MongoDB connectivity check failed (%s).", type(exc).__name__)
        return False


def close_mongodb_connection() -> None:
    """Close the shared MongoClient during application shutdown."""
    global _client, _db
    if _client is not None:
        _client.close()
        _client = None
        _db = None
        logger.info("MongoDB client connection closed.")
