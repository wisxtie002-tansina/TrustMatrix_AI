"""REST API endpoints for the Phase 9 knowledge base (read-only; ingestion is CLI-only)."""

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database

from app.config import get_settings
from app.database import get_database
from app.schemas.knowledge import (
    KnowledgeHealthResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
)
from app.services.knowledge import get_knowledge_health, search_knowledge

router = APIRouter(prefix="/api/v1/knowledge", tags=["Knowledge Base"])


@router.get("/health", response_model=KnowledgeHealthResponse)
def knowledge_health_endpoint(db: Database = Depends(get_database)) -> dict:
    """Return retrieval capabilities and corpus size (no filesystem paths)."""
    return get_knowledge_health(db, settings=get_settings())


@router.post("/search", response_model=KnowledgeSearchResponse)
def knowledge_search_endpoint(
    payload: KnowledgeSearchRequest,
    db: Database = Depends(get_database),
) -> dict:
    """Bilingual lexical (BM25) search over curated knowledge sources with citations."""
    try:
        return search_knowledge(
            db,
            payload.query,
            top_k=payload.top_k,
            language=payload.language,
            source_ids=payload.source_ids,
            settings=get_settings(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
