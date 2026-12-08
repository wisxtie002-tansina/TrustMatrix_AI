"""Pydantic schemas for Phase 9 knowledge-base endpoints (explicit allow-lists: no internal paths)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

KnowledgeLanguageFilter = Literal["bn", "en", "bn+en", "unknown"]


class KnowledgeSearchRequest(BaseModel):
    """Bilingual knowledge search request."""

    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=100)
    language: KnowledgeLanguageFilter | None = None
    source_ids: list[str] | None = Field(default=None, max_length=50)


class KnowledgeSourceReference(BaseModel):
    """Public reference to the trusted source a chunk came from."""

    source_id: str
    title: str | None = None
    filename: str | None = None
    source_format: str | None = None
    sha256: str | None = None
    version: int | None = None
    ingested_at: datetime | None = None
    document_metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeChunkProvenance(BaseModel):
    """How the excerpt was produced and retrieved."""

    source_sha256: str | None = None
    ingestion_id: str | None = None
    content_sha256: str | None = None
    chunking: dict[str, Any] | None = None
    overlap_prefix_chars: int = 0
    retrieval_method: str


class KnowledgeSearchResult(BaseModel):
    """One ranked knowledge excerpt."""

    rank: int
    chunk_id: str
    source_id: str
    chunk_index: int
    content: str
    section: str | None = None
    section_path: list[str] = Field(default_factory=list)
    page_start: int | None = None
    page_end: int | None = None
    language: str | None = None
    score: float
    relative_score: float
    matched_terms: list[str] = Field(default_factory=list)
    source: KnowledgeSourceReference
    provenance: KnowledgeChunkProvenance


class KnowledgeSearchResponse(BaseModel):
    """Search response envelope."""

    query: str
    query_terms: list[str] = Field(default_factory=list)
    top_k: int
    language_filter: str | None = None
    retrieval_method: str
    retrieval_type: str
    score_label: str
    result_count: int
    results: list[KnowledgeSearchResult] = Field(default_factory=list)
    notice: str


class KnowledgeHealthResponse(BaseModel):
    """Knowledge-base capabilities and corpus size."""

    status: str
    module: str
    retrieval_method: str
    retrieval_type: str
    semantic_search_available: bool
    vector_search_available: bool
    embedding_model: str | None = None
    source_count: int
    chunk_count: int
    languages: list[str] = Field(default_factory=list)
    supported_extensions: list[str]
    chunking: dict[str, Any]
    max_top_k: int
    ingestion_mode: str
    notice: str
