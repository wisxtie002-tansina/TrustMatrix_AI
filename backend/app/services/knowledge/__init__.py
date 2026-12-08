"""Phase 9 Knowledge Base & RAG foundation: trusted-source ingestion, chunking and lexical retrieval."""

from app.services.knowledge.chunker import CHUNKER_VERSION, ChunkingConfig, chunk_document_units
from app.services.knowledge.context_builder import (
    GROUNDING_NOTICE,
    build_image_forensics_knowledge_query,
    build_knowledge_context,
    build_text_detection_knowledge_query,
)
from app.services.knowledge.document_loader import (
    SUPPORTED_KNOWLEDGE_EXTENSIONS,
    CorruptedKnowledgeSourceError,
    EmptyKnowledgeSourceError,
    InvalidKnowledgeSourceError,
    KnowledgeSourceError,
    discover_knowledge_sources,
    load_knowledge_document,
    resolve_knowledge_source_path,
)
from app.services.knowledge.ingestion_service import (
    KnowledgeIngestionError,
    compute_knowledge_source_id,
    ingest_knowledge_directory,
    ingest_knowledge_source,
    list_knowledge_sources,
    remove_knowledge_source,
    resolve_knowledge_source_dir,
)
from app.services.knowledge.knowledge_service import (
    KNOWLEDGE_MODULE_NAME,
    SUPPORTED_LANGUAGE_FILTERS,
    get_knowledge_health,
    search_knowledge,
)
from app.services.knowledge.retriever import (
    RETRIEVAL_METHOD,
    RETRIEVAL_TYPE,
    BM25Index,
    KnowledgeRetriever,
    KnowledgeSearchFilters,
    LexicalKnowledgeRetriever,
    clear_knowledge_index_cache,
    tokenize,
)

__all__ = [
    "BM25Index",
    "CHUNKER_VERSION",
    "ChunkingConfig",
    "CorruptedKnowledgeSourceError",
    "EmptyKnowledgeSourceError",
    "GROUNDING_NOTICE",
    "InvalidKnowledgeSourceError",
    "KNOWLEDGE_MODULE_NAME",
    "KnowledgeIngestionError",
    "KnowledgeRetriever",
    "KnowledgeSearchFilters",
    "KnowledgeSourceError",
    "LexicalKnowledgeRetriever",
    "RETRIEVAL_METHOD",
    "RETRIEVAL_TYPE",
    "SUPPORTED_KNOWLEDGE_EXTENSIONS",
    "SUPPORTED_LANGUAGE_FILTERS",
    "build_image_forensics_knowledge_query",
    "build_knowledge_context",
    "build_text_detection_knowledge_query",
    "chunk_document_units",
    "clear_knowledge_index_cache",
    "compute_knowledge_source_id",
    "discover_knowledge_sources",
    "get_knowledge_health",
    "ingest_knowledge_directory",
    "ingest_knowledge_source",
    "list_knowledge_sources",
    "load_knowledge_document",
    "remove_knowledge_source",
    "resolve_knowledge_source_dir",
    "resolve_knowledge_source_path",
    "search_knowledge",
    "tokenize",
]
