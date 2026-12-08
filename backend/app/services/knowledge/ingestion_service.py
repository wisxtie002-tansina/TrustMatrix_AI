"""Ingestion of trusted knowledge sources into MongoDB `trustmatrix` (`knowledge_sources`/`knowledge_chunks`).

Safety and consistency guarantees:
- Only files inside the dedicated knowledge-source directory are read; that directory must not
  overlap the scan-upload storage directory, so user scan documents are never ingested.
- `source_id` is derived from the normalized relative path, so a changed file keeps its identity.
- Identical content (same SHA-256 and chunking config) is skipped as `unchanged`; content that is
  already active under another path is skipped as `duplicate`.
- Re-ingestion swaps versions atomically from the reader's point of view: new chunks are written
  under a fresh `ingestion_id`, the source document is then pointed at it, and only afterwards are
  the old chunks removed. Search reads only chunks of each source's active `ingestion_id`.
- On failure the new, unreferenced chunks are deleted and the previous version stays active.
"""

from datetime import datetime, timezone
import hashlib
import logging
from pathlib import Path
from typing import Any
import uuid

from pymongo.database import Database

from app.config import Settings, get_settings
from app.services.knowledge.chunker import ChunkingConfig, chunk_document_units
from app.services.knowledge.document_loader import (
    EmptyKnowledgeSourceError,
    KnowledgeSourceError,
    discover_knowledge_sources,
    load_knowledge_document,
    normalize_relative_source_path,
)
from app.services.ocr.text_normalizer import detect_script_distribution

logger = logging.getLogger(__name__)

KNOWLEDGE_SOURCE_NAMESPACE = uuid.UUID("5d3c0f9e-8a4b-5c1e-9f2a-7b6d4e3c2a19")
SOURCE_TYPE_TRUSTED_REFERENCE = "trusted_reference"


class KnowledgeIngestionError(RuntimeError):
    """Raised when persistence fails; carries only a safe message."""


def _ensure_trustmatrix(db: Database) -> None:
    if db.name != "trustmatrix":
        raise ValueError("Knowledge base access is restricted to the 'trustmatrix' database.")


def compute_knowledge_source_id(relative_path: str) -> str:
    """Stable source identifier derived from the normalized relative path."""
    return str(uuid.uuid5(KNOWLEDGE_SOURCE_NAMESPACE, normalize_relative_source_path(relative_path)))


def chunking_config_from_settings(cfg: Settings) -> ChunkingConfig:
    return ChunkingConfig(
        chunk_size=cfg.knowledge_chunk_size_chars,
        overlap=cfg.knowledge_chunk_overlap_chars,
    )


def resolve_knowledge_source_dir(cfg: Settings, source_dir: Path | None = None) -> Path:
    """Return the knowledge directory, refusing any overlap with scan-upload storage."""
    directory = (source_dir if source_dir is not None else cfg.knowledge_source_dir).expanduser().resolve()
    storage = cfg.storage_dir.expanduser().resolve()
    if directory == storage or directory.is_relative_to(storage) or storage.is_relative_to(directory):
        raise KnowledgeSourceError(
            "The knowledge-source directory must not overlap the scan upload storage directory."
        )
    return directory


def _deterministic_chunk_id(source_id: str, sha256: str, signature: str, index: int) -> str:
    raw = f"{source_id}|{sha256}|{signature}|{index}"
    return f"kc_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]}"


def ingest_knowledge_source(
    db: Database,
    relative_path: str,
    *,
    settings: Settings | None = None,
    source_dir: Path | None = None,
) -> dict[str, Any]:
    """Ingest or re-ingest one trusted source. Returns a summary without filesystem paths."""
    _ensure_trustmatrix(db)
    cfg = settings if settings is not None else get_settings()
    directory = resolve_knowledge_source_dir(cfg, source_dir)
    rel = normalize_relative_source_path(relative_path)
    source_id = compute_knowledge_source_id(rel)
    chunking = chunking_config_from_settings(cfg)

    loaded = load_knowledge_document(directory, rel, cfg)
    existing = db["knowledge_sources"].find_one({"source_id": source_id}, {"_id": False})

    if (
        existing
        and existing.get("status") == "active"
        and existing.get("sha256") == loaded.sha256
        and (existing.get("chunking") or {}).get("signature") == chunking.signature
    ):
        return {
            "status": "unchanged",
            "source_id": source_id,
            "filename": loaded.filename,
            "sha256": loaded.sha256,
            "chunk_count": existing.get("chunk_count", 0),
        }

    duplicate = db["knowledge_sources"].find_one(
        {"sha256": loaded.sha256, "status": "active", "source_id": {"$ne": source_id}},
        {"_id": False, "source_id": True, "filename": True},
    )
    if duplicate:
        previous_removed = False
        if existing:
            # The file at this path now duplicates another source: its old content no longer exists.
            previous_removed = remove_knowledge_source(db, source_id)
        return {
            "status": "duplicate",
            "source_id": source_id,
            "filename": loaded.filename,
            "sha256": loaded.sha256,
            "duplicate_of": duplicate["source_id"],
            "previous_version_removed": previous_removed,
            "chunk_count": 0,
        }

    chunks = chunk_document_units(loaded.units, chunking)
    if not chunks:
        raise EmptyKnowledgeSourceError("Knowledge source produced no text chunks.")

    now = datetime.now(timezone.utc)
    ingestion_id = str(uuid.uuid4())
    chunking_info = chunking.as_dict()
    chunk_docs = [
        {
            **chunk,
            "chunk_id": _deterministic_chunk_id(source_id, loaded.sha256, chunking.signature, chunk["chunk_index"]),
            "source_id": source_id,
            "ingestion_id": ingestion_id,
            "source_sha256": loaded.sha256,
            "chunking": chunking_info,
            "created_at": now,
        }
        for chunk in chunks
    ]
    active_ingestion_id = (existing or {}).get("ingestion_id") if (existing or {}).get("status") == "active" else None
    doc_script = detect_script_distribution("\n".join(u["text"] for u in loaded.units))

    source_doc = {
        "source_id": source_id,
        "source_type": SOURCE_TYPE_TRUSTED_REFERENCE,
        "relative_path": rel,  # internal only; never returned by the API
        "filename": loaded.filename,
        "title": loaded.title,
        "source_format": loaded.source_format,
        "extension": loaded.extension,
        "sha256": loaded.sha256,
        "size_bytes": len(loaded.raw_bytes),
        "page_count": loaded.page_count,
        "language": doc_script["code"],
        "document_metadata": loaded.document_metadata,
        "chunk_count": len(chunk_docs),
        "chunking": chunking_info,
        "ingestion_id": ingestion_id,
        "status": "active",
        "version": int((existing or {}).get("version", 0)) + 1,
        "previous_sha256": (existing or {}).get("sha256"),
        "ingested_at": now,
        "created_at": (existing or {}).get("created_at", now),
        "updated_at": now,
    }

    try:
        # Remove stale, never-activated chunks left by an earlier interrupted attempt.
        stale_filter: dict[str, Any] = {"source_id": source_id}
        if active_ingestion_id:
            stale_filter["ingestion_id"] = {"$ne": active_ingestion_id}
        db["knowledge_chunks"].delete_many(stale_filter)

        db["knowledge_chunks"].insert_many(chunk_docs, ordered=True)
        db["knowledge_sources"].replace_one({"source_id": source_id}, source_doc, upsert=True)
    except Exception as exc:
        logger.error(
            "Knowledge ingestion for source %s failed (%s); discarding new chunks.",
            source_id,
            type(exc).__name__,
        )
        try:
            db["knowledge_chunks"].delete_many({"source_id": source_id, "ingestion_id": ingestion_id})
        except Exception as cleanup_exc:  # pragma: no cover - depends on DB availability
            logger.warning(
                "Could not discard new chunks for knowledge source %s (%s).",
                source_id,
                type(cleanup_exc).__name__,
            )
        raise KnowledgeIngestionError(
            f"Knowledge ingestion failed ({type(exc).__name__}); the previous version (if any) remains active."
        ) from exc

    # New version is live. Removing the superseded chunks is housekeeping: if it fails they stay
    # invisible to search (wrong ingestion_id) and are purged on the next ingestion of this source.
    try:
        db["knowledge_chunks"].delete_many({"source_id": source_id, "ingestion_id": {"$ne": ingestion_id}})
    except Exception as exc:  # pragma: no cover - depends on DB availability
        logger.warning(
            "Could not remove superseded chunks for knowledge source %s (%s).",
            source_id,
            type(exc).__name__,
        )

    return {
        "status": "reingested" if existing else "ingested",
        "source_id": source_id,
        "filename": loaded.filename,
        "title": loaded.title,
        "sha256": loaded.sha256,
        "previous_sha256": (existing or {}).get("sha256"),
        "version": source_doc["version"],
        "chunk_count": len(chunk_docs),
    }


def ingest_knowledge_directory(
    db: Database,
    *,
    settings: Settings | None = None,
    source_dir: Path | None = None,
) -> dict[str, Any]:
    """Ingest every supported file in the knowledge directory; per-file failures are isolated."""
    _ensure_trustmatrix(db)
    cfg = settings if settings is not None else get_settings()
    directory = resolve_knowledge_source_dir(cfg, source_dir)
    supported, skipped = discover_knowledge_sources(directory)

    results: list[dict[str, Any]] = []
    for rel in supported:
        try:
            results.append(ingest_knowledge_source(db, rel, settings=cfg, source_dir=directory))
        except (KnowledgeSourceError, KnowledgeIngestionError) as exc:
            results.append({"status": "failed", "relative_path": rel, "error": str(exc)})

    counts: dict[str, int] = {}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {"results": results, "skipped_unsupported": skipped, "counts": counts}


def remove_knowledge_source(db: Database, source_id: str) -> bool:
    """Delete one knowledge source and all of its chunks (never touches scan data)."""
    _ensure_trustmatrix(db)
    db["knowledge_chunks"].delete_many({"source_id": source_id})
    return db["knowledge_sources"].delete_one({"source_id": source_id}).deleted_count == 1


def list_knowledge_sources(db: Database) -> list[dict[str, Any]]:
    """List knowledge sources without internal filesystem paths."""
    _ensure_trustmatrix(db)
    return list(
        db["knowledge_sources"]
        .find({}, {"_id": False, "relative_path": False})
        .sort("source_id", 1)
    )
