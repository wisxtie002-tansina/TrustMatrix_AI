"""Bilingual (Bangla/English) lexical knowledge retrieval.

This is LEXICAL retrieval (Okapi BM25 over Unicode word tokens). It is not vector, embedding or
semantic search. A `KnowledgeRetriever` protocol keeps the interface open for a future vector or
hybrid retriever once a verified embedding model is approved.

Bangla inflection handling: Bangla query terms of at least 4 code points also match indexed terms
that differ only by a short suffix (<= 4 code points, e.g. -র, -এর, -টি, -গুলো), at a reduced weight.
"""

from collections import Counter
from dataclasses import dataclass, field
import math
import re
import threading
from typing import Any, Protocol
import unicodedata

from pymongo.database import Database

RETRIEVAL_METHOD = "bm25_lexical"
RETRIEVAL_TYPE = "lexical"
SCORE_LABEL = "BM25 lexical relevance score: not a probability and not semantic similarity."
BANGLA_VARIANT_WEIGHT = 0.6
BANGLA_MIN_STEM_CHARS = 4
BANGLA_MAX_SUFFIX_CHARS = 4
MAX_INDEXED_CHUNKS = 50_000

_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ɏঀ-৿‌‍]+")
_JOINERS_RE = re.compile(r"[‌‍]")


def _is_bangla(token: str) -> bool:
    return any("ঀ" <= ch <= "৿" for ch in token)


def tokenize(text: str) -> list[str]:
    """NFC-normalize, casefold and split Bangla/English text into word tokens (Bangla marks kept)."""
    normalized = unicodedata.normalize("NFC", text or "").casefold()
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(normalized):
        token = _JOINERS_RE.sub("", raw)
        if len(token) >= 2 or token.isdigit():
            tokens.append(token)
    return tokens


@dataclass
class KnowledgeSearchFilters:
    """Optional retrieval filters."""

    language: str | None = None
    source_ids: list[str] | None = None


@dataclass
class IndexedChunk:
    """A chunk plus its owning source's public provenance."""

    chunk: dict[str, Any]
    source: dict[str, Any]
    term_freqs: Counter = field(default_factory=Counter)
    length: int = 0


class KnowledgeRetriever(Protocol):
    """Retriever interface shared by lexical (current) and future vector/hybrid retrievers."""

    retrieval_method: str
    retrieval_type: str

    def search(
        self, query: str, *, top_k: int, filters: KnowledgeSearchFilters | None = None
    ) -> list[dict[str, Any]]:
        """Return ranked chunk hits with scores and provenance."""
        ...


class BM25Index:
    """In-memory Okapi BM25 index (Lucene-style non-negative IDF)."""

    def __init__(self, docs: list[IndexedChunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.docs = docs
        self.k1 = k1
        self.b = b
        self.doc_freq: Counter = Counter()
        for doc in docs:
            self.doc_freq.update(doc.term_freqs.keys())
        self.avg_len = (sum(d.length for d in docs) / len(docs)) if docs else 0.0
        self.bangla_vocab = sorted(t for t in self.doc_freq if _is_bangla(t))

    def idf(self, term: str) -> float:
        n = len(self.docs)
        df = self.doc_freq.get(term, 0)
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    def _variants(self, query_term: str) -> dict[str, float]:
        variants = {query_term: 1.0} if query_term in self.doc_freq else {}
        if _is_bangla(query_term) and len(query_term) >= BANGLA_MIN_STEM_CHARS:
            for term in self.bangla_vocab:
                if term == query_term:
                    continue
                longer, shorter = (term, query_term) if len(term) > len(query_term) else (query_term, term)
                if (
                    len(shorter) >= BANGLA_MIN_STEM_CHARS
                    and longer.startswith(shorter)
                    and len(longer) - len(shorter) <= BANGLA_MAX_SUFFIX_CHARS
                ):
                    variants.setdefault(term, BANGLA_VARIANT_WEIGHT)
        return variants

    def score(self, query_terms: list[str], candidates: list[int]) -> dict[int, tuple[float, list[str]]]:
        """Score candidate docs; each unique query term contributes its best-matching variant."""
        results: dict[int, tuple[float, list[str]]] = {}
        variant_map = {qt: self._variants(qt) for qt in dict.fromkeys(query_terms)}
        for idx in candidates:
            doc = self.docs[idx]
            norm = self.k1 * (1 - self.b + self.b * (doc.length / self.avg_len if self.avg_len else 0))
            total = 0.0
            matched: list[str] = []
            for variants in variant_map.values():
                best, best_term = 0.0, None
                for term, weight in variants.items():
                    tf = doc.term_freqs.get(term, 0)
                    if not tf:
                        continue
                    value = weight * self.idf(term) * (tf * (self.k1 + 1)) / (tf + norm)
                    if value > best:
                        best, best_term = value, term
                if best_term is not None:
                    total += best
                    matched.append(best_term)
            if total > 0:
                results[idx] = (total, matched)
        return results


_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: dict[str, Any] = {"signature": None, "index": None}


def _load_active_corpus(db: Database) -> tuple[tuple, list[IndexedChunk]]:
    """Load chunks belonging only to each source's ACTIVE ingestion (stale versions are invisible)."""
    sources = list(
        db["knowledge_sources"].find(
            {"status": "active"},
            {"_id": False, "relative_path": False},
        ).sort("source_id", 1)
    )
    signature = tuple((s["source_id"], s.get("ingestion_id")) for s in sources)
    by_ingestion = {s.get("ingestion_id"): s for s in sources if s.get("ingestion_id")}
    docs: list[IndexedChunk] = []
    if by_ingestion:
        cursor = (
            db["knowledge_chunks"]
            .find({"ingestion_id": {"$in": list(by_ingestion)}}, {"_id": False})
            .sort([("source_id", 1), ("chunk_index", 1)])
            .limit(MAX_INDEXED_CHUNKS)
        )
        for chunk in cursor:
            source = by_ingestion.get(chunk.get("ingestion_id"))
            if source is None or chunk.get("source_id") != source["source_id"]:
                continue
            searchable = " ".join(chunk.get("section_path") or []) + "\n" + chunk.get("content", "")
            tokens = tokenize(searchable)
            docs.append(IndexedChunk(chunk=chunk, source=source, term_freqs=Counter(tokens), length=len(tokens)))
    return signature, docs


def _public_source(source: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_id": source["source_id"],
        "title": source.get("title"),
        "filename": source.get("filename"),
        "source_format": source.get("source_format"),
        "sha256": source.get("sha256"),
        "version": source.get("version"),
        "ingested_at": source.get("ingested_at"),
        "document_metadata": source.get("document_metadata") or {},
    }


class LexicalKnowledgeRetriever:
    """BM25 lexical retriever over the active MongoDB knowledge corpus (index cached per corpus version)."""

    retrieval_method = RETRIEVAL_METHOD
    retrieval_type = RETRIEVAL_TYPE

    def __init__(self, db: Database) -> None:
        if db.name != "trustmatrix":
            raise ValueError("Knowledge retrieval is restricted to the 'trustmatrix' database.")
        self.db = db

    def _get_index(self) -> BM25Index:
        with _CACHE_LOCK:
            current_sig = tuple(
                (s["source_id"], s.get("ingestion_id"))
                for s in self.db["knowledge_sources"]
                .find({"status": "active"}, {"_id": False, "source_id": True, "ingestion_id": True})
                .sort("source_id", 1)
            )
            if _INDEX_CACHE["signature"] == current_sig and _INDEX_CACHE["index"] is not None:
                return _INDEX_CACHE["index"]
            signature, docs = _load_active_corpus(self.db)
            index = BM25Index(docs)
            _INDEX_CACHE["signature"] = signature
            _INDEX_CACHE["index"] = index
            return index

    def search(
        self, query: str, *, top_k: int, filters: KnowledgeSearchFilters | None = None
    ) -> list[dict[str, Any]]:
        query_terms = tokenize(query)
        if not query_terms:
            return []
        index = self._get_index()
        flt = filters or KnowledgeSearchFilters()
        allowed_sources = set(flt.source_ids) if flt.source_ids else None
        candidates = [
            i
            for i, doc in enumerate(index.docs)
            if (allowed_sources is None or doc.chunk["source_id"] in allowed_sources)
            and (flt.language is None or doc.chunk.get("language") == flt.language)
        ]
        scored = index.score(query_terms, candidates)
        # Deterministic ordering: score desc, then source and chunk order.
        ranked = sorted(
            scored.items(),
            key=lambda item: (-item[1][0], item[0]),
        )[:top_k]
        if not ranked:
            return []
        top_score = ranked[0][1][0]
        hits: list[dict[str, Any]] = []
        for rank, (idx, (score, matched)) in enumerate(ranked, start=1):
            doc = index.docs[idx]
            chunk = doc.chunk
            hits.append(
                {
                    "rank": rank,
                    "chunk_id": chunk["chunk_id"],
                    "source_id": chunk["source_id"],
                    "chunk_index": chunk["chunk_index"],
                    "content": chunk["content"],
                    "section": chunk.get("section"),
                    "section_path": chunk.get("section_path") or [],
                    "page_start": chunk.get("page_start"),
                    "page_end": chunk.get("page_end"),
                    "language": chunk.get("language"),
                    "score": round(score, 6),
                    "relative_score": round(score / top_score, 6) if top_score else 0.0,
                    "matched_terms": sorted(set(matched)),
                    "source": _public_source(doc.source),
                    "provenance": {
                        "source_sha256": doc.source.get("sha256"),
                        "ingestion_id": chunk.get("ingestion_id"),
                        "content_sha256": chunk.get("content_sha256"),
                        "chunking": chunk.get("chunking"),
                        "overlap_prefix_chars": chunk.get("overlap_prefix_chars", 0),
                        "retrieval_method": RETRIEVAL_METHOD,
                    },
                }
            )
        return hits


def clear_knowledge_index_cache() -> None:
    """Drop the cached in-memory index (the cache also self-invalidates on corpus changes)."""
    with _CACHE_LOCK:
        _INDEX_CACHE["signature"] = None
        _INDEX_CACHE["index"] = None
