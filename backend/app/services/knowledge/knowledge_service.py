"""Knowledge-base health and search orchestration (read-only)."""

from typing import Any

from pymongo.database import Database

from app.config import Settings, get_settings
from app.services.knowledge.chunker import CHUNKER_VERSION
from app.services.knowledge.document_loader import SUPPORTED_KNOWLEDGE_EXTENSIONS
from app.services.knowledge.retriever import (
    RETRIEVAL_METHOD,
    RETRIEVAL_TYPE,
    SCORE_LABEL,
    KnowledgeSearchFilters,
    LexicalKnowledgeRetriever,
    tokenize,
)

KNOWLEDGE_MODULE_NAME = "knowledge_base"
SUPPORTED_LANGUAGE_FILTERS = ("bn", "en", "bn+en", "unknown")


def get_knowledge_health(db: Database, settings: Settings | None = None) -> dict[str, Any]:
    """Report corpus size and retrieval capabilities without exposing filesystem paths."""
    if db.name != "trustmatrix":
        raise ValueError("Knowledge base access is restricted to the 'trustmatrix' database.")
    cfg = settings if settings is not None else get_settings()
    active_ingestions = [
        s["ingestion_id"]
        for s in db["knowledge_sources"].find({"status": "active"}, {"_id": False, "ingestion_id": True})
        if s.get("ingestion_id")
    ]
    source_count = len(active_ingestions)
    chunk_count = (
        db["knowledge_chunks"].count_documents({"ingestion_id": {"$in": active_ingestions}})
        if active_ingestions
        else 0
    )
    languages = sorted(
        str(lang) for lang in db["knowledge_sources"].distinct("language", {"status": "active"}) if lang
    )
    return {
        "status": "ready" if chunk_count else "empty",
        "module": KNOWLEDGE_MODULE_NAME,
        "retrieval_method": RETRIEVAL_METHOD,
        "retrieval_type": RETRIEVAL_TYPE,
        "semantic_search_available": False,
        "vector_search_available": False,
        "embedding_model": None,
        "source_count": source_count,
        "chunk_count": chunk_count,
        "languages": languages,
        "supported_extensions": sorted(SUPPORTED_KNOWLEDGE_EXTENSIONS),
        "chunking": {
            "chunker_version": CHUNKER_VERSION,
            "chunk_size_chars": cfg.knowledge_chunk_size_chars,
            "overlap_chars": cfg.knowledge_chunk_overlap_chars,
        },
        "max_top_k": cfg.knowledge_search_max_top_k,
        "ingestion_mode": "cli_only",
        "notice": (
            "Lexical BM25 keyword retrieval over curated reference documents. "
            "No embedding, vector or semantic model is installed."
        ),
    }


def search_knowledge(
    db: Database,
    query: str,
    *,
    top_k: int = 5,
    language: str | None = None,
    source_ids: list[str] | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run bilingual lexical retrieval and return ranked, cited chunks."""
    cfg = settings if settings is not None else get_settings()
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        raise ValueError("Search query must not be empty.")
    if top_k < 1 or top_k > cfg.knowledge_search_max_top_k:
        raise ValueError(f"top_k must be between 1 and {cfg.knowledge_search_max_top_k}.")
    if language is not None and language not in SUPPORTED_LANGUAGE_FILTERS:
        raise ValueError(f"language must be one of: {', '.join(SUPPORTED_LANGUAGE_FILTERS)}.")

    retriever = LexicalKnowledgeRetriever(db)
    query_terms = tokenize(cleaned_query)
    results = retriever.search(
        cleaned_query,
        top_k=top_k,
        filters=KnowledgeSearchFilters(language=language, source_ids=source_ids or None),
    )
    return {
        "query": cleaned_query,
        "query_terms": query_terms,
        "top_k": top_k,
        "language_filter": language,
        "retrieval_method": retriever.retrieval_method,
        "retrieval_type": retriever.retrieval_type,
        "score_label": SCORE_LABEL,
        "result_count": len(results),
        "results": results,
        "notice": (
            "Results are verbatim excerpts from curated reference documents ranked by keyword "
            "relevance; they are not conclusions about any scanned item."
        )
        if results
        else (
            "No matching knowledge excerpts. Try different or fewer keywords."
            if query_terms
            else "The query contains no searchable words."
        ),
    }
