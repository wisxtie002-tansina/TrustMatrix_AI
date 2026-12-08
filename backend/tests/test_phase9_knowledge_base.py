"""Phase 9 Knowledge Base & RAG foundation tests.

Isolation: application config only permits the `trustmatrix` database, so DB-backed tests write to
it under unique, randomly prefixed source paths (so `source_id`s never collide with real sources)
and delete exactly those sources afterwards. All files live in pytest temporary directories.
"""

from collections import Counter
import copy
from io import BytesIO
import json
import os
import uuid

import docx
import pymupdf
from pydantic import ValidationError
from pymongo.collection import Collection
from pymongo.errors import PyMongoError
import pytest

from app.config import PROJECT_ROOT, Settings
from app.database import get_database
from app.routes import knowledge as knowledge_route
from app.services.knowledge import (
    GROUNDING_NOTICE,
    BM25Index,
    ChunkingConfig,
    CorruptedKnowledgeSourceError,
    EmptyKnowledgeSourceError,
    InvalidKnowledgeSourceError,
    KnowledgeIngestionError,
    KnowledgeSourceError,
    LexicalKnowledgeRetriever,
    build_image_forensics_knowledge_query,
    build_knowledge_context,
    build_text_detection_knowledge_query,
    chunk_document_units,
    clear_knowledge_index_cache,
    compute_knowledge_source_id,
    discover_knowledge_sources,
    ingest_knowledge_source,
    load_knowledge_document,
    remove_knowledge_source,
    resolve_knowledge_source_dir,
    search_knowledge,
    tokenize,
)
from app.services.knowledge.retriever import IndexedChunk

ELA_DOC = """---
title: Error Level Analysis Guide
author: TrustMatrix Test Suite
---

# Image Forensics Reference

## Error Level Analysis

Error level analysis (ELA) re-saves a JPEG at a known quality and measures the difference per region.
Regions that were pasted from another JPEG often show a different error level than their surroundings.
ELA is not applicable to PNG files because PNG compression is lossless.

## Copy-Move Detection

Copy-move forgery duplicates a region inside the same image to hide or repeat content.
Keypoint matching with geometric verification can reveal cloned regions.
"""

BANGLA_DOC = """# জাল নথি শনাক্তকরণ

## মেটাডেটা বিশ্লেষণ

নথির মেটাডেটা থেকে সম্পাদনা সফটওয়্যারের চিহ্ন পাওয়া যেতে পারে। তবে মেটাডেটা না থাকাও স্বাভাবিক হতে পারে।

## জালিয়াতি প্রতিরোধ

জালিয়াতি প্রতিরোধে উৎস যাচাই এবং ডিজিটাল স্বাক্ষর পরীক্ষা গুরুত্বপূর্ণ। ELA heatmap এবং noise residual একসাথে বিবেচনা করা উচিত।
"""


# ---------------------------------------------------------------- fixtures / helpers


@pytest.fixture()
def kb_env(tmp_path, monkeypatch):
    """Temporary knowledge dir + storage dir, unique path prefix, and guaranteed DB cleanup."""
    knowledge_dir = tmp_path / "knowledge_sources"
    storage_dir = tmp_path / "scan_storage"
    knowledge_dir.mkdir()
    storage_dir.mkdir()
    settings = Settings(
        storage_dir=storage_dir,
        knowledge_source_dir=knowledge_dir,
        knowledge_chunk_size_chars=400,
        knowledge_chunk_overlap_chars=80,
    )
    monkeypatch.setattr(knowledge_route, "get_settings", lambda: settings)
    prefix = f"phase9test-{uuid.uuid4().hex[:12]}"
    created: list[str] = []
    clear_knowledge_index_cache()

    def write(rel: str, content: str | bytes) -> str:
        full_rel = f"{prefix}/{rel}"
        target = knowledge_dir / full_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
        created.append(compute_knowledge_source_id(full_rel))
        return full_rel

    env = {"dir": knowledge_dir, "storage": storage_dir, "settings": settings, "write": write}
    yield env

    db = get_database()
    assert db.name == "trustmatrix"
    for source_id in set(created):
        remove_knowledge_source(db, source_id)
        assert db["knowledge_chunks"].count_documents({"source_id": source_id}) == 0
        assert db["knowledge_sources"].count_documents({"source_id": source_id}) == 0
    clear_knowledge_index_cache()


def _ingest(env, rel):
    return ingest_knowledge_source(get_database(), rel, settings=env["settings"], source_dir=env["dir"])


def _make_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(72, 72, 540, 760), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def _make_docx() -> bytes:
    document = docx.Document()
    document.core_properties.title = "Signature Verification Handbook"
    document.core_properties.author = "TrustMatrix Test Suite"
    document.add_heading("Signature Verification Handbook", 0)
    document.add_heading("Digital Signatures", 1)
    document.add_paragraph("A valid digital signature binds the signer certificate to the exact signed bytes.")
    document.add_heading("Incremental Updates", 2)
    document.add_paragraph("Incremental updates appended after signing can change visible content.")
    buf = BytesIO()
    document.save(buf)
    return buf.getvalue()


def _index_from_texts(texts: list[str]) -> BM25Index:
    docs = []
    for i, text in enumerate(texts):
        tokens = tokenize(text)
        docs.append(
            IndexedChunk(
                chunk={"chunk_id": f"c{i}", "source_id": "s", "chunk_index": i, "content": text},
                source={"source_id": "s"},
                term_freqs=Counter(tokens),
                length=len(tokens),
            )
        )
    return BM25Index(docs)


# ---------------------------------------------------------------- chunking


def test_1_chunking_bangla_english_sections_pages_and_determinism():
    units = [
        {"page_number": 1, "text": "# Guide\n\n## ELA\n\nError level analysis compares JPEG regions."},
        {"page_number": 2, "text": BANGLA_DOC},
    ]
    cfg = ChunkingConfig(chunk_size=300, overlap=60)
    chunks = chunk_document_units(units, cfg)

    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert chunks[0]["section_path"] == ["Guide", "ELA"]
    assert chunks[0]["page_start"] == chunks[0]["page_end"] == 1
    assert chunks[0]["language"] == "en"

    bangla = [c for c in chunks if c["section_path"][:1] == ["জাল নথি শনাক্তকরণ"]]
    assert bangla and all(c["page_start"] == 2 for c in bangla)
    sections = {c["section"] for c in bangla}
    assert "জাল নথি শনাক্তকরণ > মেটাডেটা বিশ্লেষণ" in sections
    assert "জাল নথি শনাক্তকরণ > জালিয়াতি প্রতিরোধ" in sections
    # Bangla text (incl. vowel signs, conjuncts and danda) is preserved verbatim
    assert any("সম্পাদনা সফটওয়্যারের চিহ্ন পাওয়া যেতে পারে।" in c["content"] for c in bangla)
    assert any(c["language"] == "bn+en" for c in bangla)  # mixed-language paragraph
    assert all(c["language"] in {"bn", "bn+en"} for c in bangla)
    # Headings are kept as section metadata, not duplicated into content
    assert all(not c["content"].startswith("#") for c in chunks)

    # Deterministic: identical input and config -> identical chunks
    assert chunk_document_units(copy.deepcopy(units), cfg) == chunks
    assert ChunkingConfig(chunk_size=300, overlap=60).signature == cfg.signature
    assert ChunkingConfig(chunk_size=301, overlap=60).signature != cfg.signature


def test_2_chunk_overlap_size_limits_and_no_content_loss():
    sentences_en = [f"Sentence number {i} explains forensic indicator {i} in detail." for i in range(40)]
    sentences_bn = [f"বাক্য {i} জাল নথির একটি বৈশিষ্ট্য বর্ণনা করে।" for i in range(30)]
    text = "## English\n\n" + " ".join(sentences_en) + "\n\n## বাংলা\n\n" + " ".join(sentences_bn)
    cfg = ChunkingConfig(chunk_size=250, overlap=70)
    chunks = chunk_document_units([{"page_number": None, "text": text}], cfg)

    assert len(chunks) > 4
    assert all(c["char_count"] <= cfg.chunk_size for c in chunks)
    joined = "\n".join(c["content"] for c in chunks)
    for sentence in sentences_en + sentences_bn:
        assert sentence in joined, sentence  # no sentence lost or cut

    for prev, cur in zip(chunks, chunks[1:]):
        if prev["section"] == cur["section"]:
            # continuation chunks start with the tail of the previous chunk
            assert 0 < cur["overlap_prefix_chars"] <= cfg.overlap
            overlap_text = cur["content"][: cur["overlap_prefix_chars"]]
            assert overlap_text in prev["content"]
        else:
            assert cur["overlap_prefix_chars"] == 0  # never overlap across sections

    # Over-long single paragraph without sentence punctuation is split at word boundaries
    long_words = " ".join(["শব্দ"] * 300)
    word_chunks = chunk_document_units([{"page_number": 3, "text": long_words}], cfg)
    assert all(c["char_count"] <= cfg.chunk_size for c in word_chunks)
    assert all(set(c["content"].split()) == {"শব্দ"} for c in word_chunks)

    with pytest.raises(ValueError):
        ChunkingConfig(chunk_size=200, overlap=100)
    with pytest.raises(ValidationError):
        Settings(knowledge_chunk_size_chars=400, knowledge_chunk_overlap_chars=300)


# ---------------------------------------------------------------- tokenization & ranking


def test_3_tokenizer_preserves_bangla_and_ranking_is_bm25():
    tokens = tokenize("জালিয়াতির নথি। ELA Heatmap-এর র‍্যাব")
    assert tokens == ["জালিয়াতির", "নথি", "ela", "heatmap", "এর", "র্যাব"]
    assert "।" not in "".join(tokens)

    index = _index_from_texts(
        [
            "error level analysis error level analysis JPEG recompression",
            "error level mentioned once among many other unrelated words about cameras and lenses",
            "copy move cloning keypoints",
        ]
    )
    scores = index.score(tokenize("error level analysis"), list(range(3)))
    assert scores[0][0] > scores[1][0] > 0
    assert 2 not in scores

    bangla_index = _index_from_texts(["জালিয়াতি প্রতিরোধ গুরুত্বপূর্ণ", "মেটাডেটা বিশ্লেষণ"])
    # Inflected query form (-র suffix) still matches the base form, at reduced weight
    suffix_scores = bangla_index.score(tokenize("জালিয়াতির"), [0, 1])
    exact_scores = bangla_index.score(tokenize("জালিয়াতি"), [0, 1])
    assert list(suffix_scores) == [0] and list(exact_scores) == [0]
    assert suffix_scores[0][0] < exact_scores[0][0]
    assert suffix_scores[0][1] == ["জালিয়াতি"]


# ---------------------------------------------------------------- loading & path safety


def test_4_loader_supports_markdown_text_docx_and_pdf(kb_env):
    md_rel = kb_env["write"]("guides/ela.md", ELA_DOC)
    md = load_knowledge_document(kb_env["dir"], md_rel, kb_env["settings"])
    assert md.title == "Error Level Analysis Guide"
    assert md.document_metadata["author"] == "TrustMatrix Test Suite"
    assert "title:" not in md.units[0]["text"]  # front matter stripped from content

    txt = load_knowledge_document(kb_env["dir"], kb_env["write"]("notes.txt", "﻿" + BANGLA_DOC), kb_env["settings"])
    assert txt.source_format == "text" and txt.units[0]["text"].startswith("# জাল নথি")

    docx_doc = load_knowledge_document(kb_env["dir"], kb_env["write"]("sig.docx", _make_docx()), kb_env["settings"])
    assert docx_doc.title == "Signature Verification Handbook"
    assert "## Incremental Updates" in docx_doc.units[0]["text"]
    docx_chunks = chunk_document_units(docx_doc.units, ChunkingConfig(400, 80))
    assert any(c["section_path"][-1] == "Incremental Updates" for c in docx_chunks)

    pdf_bytes = _make_pdf(
        [
            "Page one explains PDF incremental updates and the cross reference table in detail.",
            "Page two explains digital signature byte ranges and certificate chains in detail.",
        ]
    )
    pdf = load_knowledge_document(kb_env["dir"], kb_env["write"]("pdf/sig.pdf", pdf_bytes), kb_env["settings"])
    assert pdf.page_count == 2
    assert [u["page_number"] for u in pdf.units] == [1, 2]
    pdf_chunks = chunk_document_units(pdf.units, ChunkingConfig(1000, 100))
    assert pdf_chunks[0]["page_start"] == 1 and pdf_chunks[-1]["page_end"] == 2


def test_5_path_traversal_symlinks_invalid_empty_corrupted_and_oversized(kb_env, tmp_path):
    settings, root = kb_env["settings"], kb_env["dir"]
    outside = tmp_path / "outside_secret.md"
    outside.write_text("# Secret\n\nmust never be ingested", encoding="utf-8")

    for bad in ("../outside_secret.md", "/etc/hosts", "", ".hidden/x.md", "a/../../outside_secret.md"):
        with pytest.raises(InvalidKnowledgeSourceError):
            load_knowledge_document(root, bad, settings)

    prefix = kb_env["write"]("ok.md", "# Ok\n\nfine").split("/")[0]
    (root / prefix / "link.md").symlink_to(outside)
    with pytest.raises(InvalidKnowledgeSourceError):
        load_knowledge_document(root, f"{prefix}/link.md", settings)
    inside_target = root / prefix / "ok.md"
    (root / prefix / "inner_link.md").symlink_to(inside_target)
    with pytest.raises(InvalidKnowledgeSourceError):
        load_knowledge_document(root, f"{prefix}/inner_link.md", settings)
    (root / prefix / "linkdir").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(InvalidKnowledgeSourceError):
        load_knowledge_document(root, f"{prefix}/linkdir/outside_secret.md", settings)

    with pytest.raises(InvalidKnowledgeSourceError):
        load_knowledge_document(root, kb_env["write"]("malware.exe", b"MZ\x90\x00"), settings)
    with pytest.raises(EmptyKnowledgeSourceError):
        load_knowledge_document(root, kb_env["write"]("empty.md", b""), settings)
    with pytest.raises(EmptyKnowledgeSourceError):
        load_knowledge_document(root, kb_env["write"]("blank.txt", "  \n\n \t\n"), settings)
    with pytest.raises(CorruptedKnowledgeSourceError):
        load_knowledge_document(root, kb_env["write"]("latin1.txt", "caf\xe9".encode("latin-1")), settings)
    with pytest.raises(CorruptedKnowledgeSourceError):
        load_knowledge_document(root, kb_env["write"]("nul.md", b"# a\x00b"), settings)
    with pytest.raises(CorruptedKnowledgeSourceError):
        load_knowledge_document(root, kb_env["write"]("bad.pdf", b"%PDF-1.7 truncated garbage"), settings)
    with pytest.raises(CorruptedKnowledgeSourceError):
        load_knowledge_document(root, kb_env["write"]("bad.docx", b"PK\x03\x04 not a docx"), settings)

    small = Settings(storage_dir=kb_env["storage"], knowledge_source_dir=root, knowledge_max_source_size_mb=1)
    with pytest.raises(InvalidKnowledgeSourceError):
        load_knowledge_document(root, kb_env["write"]("huge.txt", "a " * 600_000), small)

    supported, skipped = discover_knowledge_sources(root)
    assert f"{prefix}/ok.md" in supported
    assert all("link" not in rel for rel in supported)
    assert f"{prefix}/malware.exe" in skipped

    # Error messages never contain absolute filesystem paths
    try:
        load_knowledge_document(root, "../outside_secret.md", settings)
    except KnowledgeSourceError as exc:
        assert str(tmp_path) not in str(exc)

    # The knowledge directory may never overlap scan-upload storage
    for overlapping in (kb_env["storage"], kb_env["storage"] / "uploads", tmp_path):
        with pytest.raises(KnowledgeSourceError):
            resolve_knowledge_source_dir(settings, overlapping)


# ---------------------------------------------------------------- ingestion lifecycle (MongoDB)


def test_6_duplicate_unchanged_and_changed_source_reingestion(kb_env):
    db = get_database()
    rel = kb_env["write"]("ela.md", ELA_DOC)
    first = _ingest(kb_env, rel)
    assert first["status"] == "ingested" and first["version"] == 1 and first["chunk_count"] >= 1
    source_id = first["source_id"]
    assert source_id == compute_knowledge_source_id(rel)

    stored = db["knowledge_sources"].find_one({"source_id": source_id})
    assert stored["sha256"] == first["sha256"] and stored["status"] == "active"
    assert stored["title"] == "Error Level Analysis Guide" and stored["filename"] == "ela.md"
    first_ingestion = stored["ingestion_id"]

    assert _ingest(kb_env, rel)["status"] == "unchanged"
    dup_rel = kb_env["write"]("copy_of_ela.md", ELA_DOC)
    dup = _ingest(kb_env, dup_rel)
    assert dup["status"] == "duplicate" and dup["duplicate_of"] == source_id
    assert db["knowledge_sources"].count_documents({"source_id": dup["source_id"]}) == 0

    (kb_env["dir"] / rel).write_text(ELA_DOC + "\n## Resampling\n\nUpscaling leaves periodic interpolation traces.\n", encoding="utf-8")
    second = _ingest(kb_env, rel)
    assert second["status"] == "reingested" and second["version"] == 2
    assert second["previous_sha256"] == first["sha256"] and second["sha256"] != first["sha256"]

    stored = db["knowledge_sources"].find_one({"source_id": source_id})
    chunks = list(db["knowledge_chunks"].find({"source_id": source_id}))
    assert len(chunks) == stored["chunk_count"] == second["chunk_count"]
    assert {c["ingestion_id"] for c in chunks} == {stored["ingestion_id"]} != {first_ingestion}
    assert sorted(c["chunk_index"] for c in chunks) == list(range(len(chunks)))
    hits = search_knowledge(db, "interpolation upscaling", top_k=3, source_ids=[source_id], settings=kb_env["settings"])
    assert hits["results"] and "interpolation" in hits["results"][0]["content"]


def test_7_failed_reingestion_rolls_back_and_keeps_previous_version(kb_env, monkeypatch):
    db = get_database()
    rel = kb_env["write"]("policy.md", ELA_DOC)
    first = _ingest(kb_env, rel)
    source_id = first["source_id"]
    before = db["knowledge_sources"].find_one({"source_id": source_id}, {"_id": False})
    chunk_ids_before = sorted(db["knowledge_chunks"].distinct("chunk_id", {"source_id": source_id}))

    (kb_env["dir"] / rel).write_text(ELA_DOC + "\n## Zebra\n\nzebrastripe unique marker text.\n", encoding="utf-8")
    real_replace = Collection.replace_one

    def failing_replace(self, *args, **kwargs):
        if self.name == "knowledge_sources":
            raise PyMongoError("injected failure mongodb+srv://u:p@host /secret/path")
        return real_replace(self, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Collection, "replace_one", failing_replace)
        with pytest.raises(KnowledgeIngestionError) as exc_info:
            _ingest(kb_env, rel)
    assert "mongodb+srv" not in str(exc_info.value) and "/secret/path" not in str(exc_info.value)

    after = db["knowledge_sources"].find_one({"source_id": source_id}, {"_id": False})
    assert after == before  # previous version still active and untouched
    assert sorted(db["knowledge_chunks"].distinct("chunk_id", {"source_id": source_id})) == chunk_ids_before
    assert db["knowledge_chunks"].count_documents({"source_id": source_id, "content": {"$regex": "zebrastripe"}}) == 0
    assert not search_knowledge(db, "zebrastripe", top_k=3, source_ids=[source_id], settings=kb_env["settings"])["results"]

    # Retry after the transient failure succeeds normally
    assert _ingest(kb_env, rel)["status"] == "reingested"
    assert search_knowledge(db, "zebrastripe", top_k=3, source_ids=[source_id], settings=kb_env["settings"])["results"]

    # Empty / corrupted sources never create records
    for bad_rel in (kb_env["write"]("empty.md", b""), kb_env["write"]("bad.pdf", b"%PDF-broken")):
        with pytest.raises(KnowledgeSourceError):
            _ingest(kb_env, bad_rel)
        assert db["knowledge_sources"].count_documents({"source_id": compute_knowledge_source_id(bad_rel)}) == 0
        assert db["knowledge_chunks"].count_documents({"source_id": compute_knowledge_source_id(bad_rel)}) == 0


def test_8_search_ranking_mixed_language_and_retrieval_isolation(kb_env):
    db = get_database()
    ela = _ingest(kb_env, kb_env["write"]("ela.md", ELA_DOC))
    bn = _ingest(kb_env, kb_env["write"]("bn.md", BANGLA_DOC))
    ids = [ela["source_id"], bn["source_id"]]
    cfg = kb_env["settings"]

    res = search_knowledge(db, "error level analysis JPEG", top_k=5, source_ids=ids, settings=cfg)
    assert res["retrieval_type"] == "lexical" and res["retrieval_method"] == "bm25_lexical"
    scores = [r["score"] for r in res["results"]]
    assert scores == sorted(scores, reverse=True) and res["results"][0]["relative_score"] == 1.0
    assert res["results"][0]["source_id"] == ela["source_id"]
    assert res["results"][0]["section"] == "Image Forensics Reference > Error Level Analysis"

    bangla = search_knowledge(db, "জালিয়াতির প্রতিরোধ", top_k=3, source_ids=ids, settings=cfg)
    assert bangla["results"][0]["source_id"] == bn["source_id"]
    assert "জালিয়াতি প্রতিরোধ" in bangla["results"][0]["section"]

    mixed = search_knowledge(db, "ELA heatmap এবং noise residual", top_k=3, source_ids=ids, settings=cfg)
    top = mixed["results"][0]
    assert top["source_id"] == bn["source_id"] and top["language"] == "bn+en"
    assert {"heatmap", "residual"} <= set(top["matched_terms"])

    assert search_knowledge(db, "মেটাডেটা", top_k=3, language="en", source_ids=ids, settings=cfg)["results"] == []
    assert search_knowledge(db, "!!! ???", top_k=3, source_ids=ids, settings=cfg)["result_count"] == 0
    with pytest.raises(ValueError):
        search_knowledge(db, "ela", top_k=cfg.knowledge_search_max_top_k + 1, settings=cfg)

    # Removing a source makes it invisible to retrieval immediately
    remove_knowledge_source(db, ela["source_id"])
    after = search_knowledge(db, "error level analysis", top_k=5, source_ids=ids, settings=cfg)
    assert all(r["source_id"] != ela["source_id"] for r in after["results"])


# ---------------------------------------------------------------- API


def test_9_api_health_search_validation_and_no_path_leaks(client, kb_env):
    ela = _ingest(kb_env, kb_env["write"]("api/ela.md", ELA_DOC))
    pdf_rel = kb_env["write"]("api/sig.pdf", _make_pdf(["Page one covers PDF incremental update forensics thoroughly.", "Page two covers signature byte range coverage thoroughly."]))
    pdf = _ingest(kb_env, pdf_rel)

    health = client.get("/api/v1/knowledge/health")
    assert health.status_code == 200
    hb = health.json()
    assert hb["retrieval_type"] == "lexical" and hb["semantic_search_available"] is False
    assert hb["vector_search_available"] is False and hb["embedding_model"] is None
    assert hb["ingestion_mode"] == "cli_only" and hb["source_count"] >= 2 and hb["chunk_count"] >= 2

    resp = client.post(
        "/api/v1/knowledge/search",
        json={"query": "signature byte range", "top_k": 3, "source_ids": [ela["source_id"], pdf["source_id"]]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    top = body["results"][0]
    assert top["source_id"] == pdf["source_id"]
    assert top["source"]["filename"] == "sig.pdf" and top["source"]["sha256"] == pdf["sha256"]
    # Both short pages fit in one chunk of the same section: the citation spans pages 1-2.
    assert top["page_start"] == 1 and top["page_end"] == 2
    assert "signature byte range" in top["content"]
    assert top["provenance"]["retrieval_method"] == "bm25_lexical"
    assert top["provenance"]["source_sha256"] == pdf["sha256"]
    assert top["provenance"]["chunking"]["chunker_version"]
    assert "not a probability" in body["score_label"]

    for text in (health.text, resp.text):
        assert str(kb_env["dir"]) not in text and str(PROJECT_ROOT) not in text
        assert "relative_path" not in text and "phase9test-" not in text and "mongodb" not in text.lower()

    bn_resp = client.post("/api/v1/knowledge/search", json={"query": "ত্রুটি", "top_k": 2})
    assert bn_resp.status_code == 200 and bn_resp.json()["query"] == "ত্রুটি"

    assert client.post("/api/v1/knowledge/search", json={"query": ""}).status_code == 422
    assert client.post("/api/v1/knowledge/search", json={"query": "x" * 501}).status_code == 422
    assert client.post("/api/v1/knowledge/search", json={"query": "ela", "language": "fr"}).status_code == 422
    assert client.post("/api/v1/knowledge/search", json={"query": "ela", "top_k": 50}).status_code == 400
    # There is intentionally no public ingestion endpoint
    assert client.post("/api/v1/knowledge/ingest", json={"path": "x.md"}).status_code in {404, 405}
    assert client.get("/api/v1/knowledge/sources").status_code in {404, 405}


# ---------------------------------------------------------------- context builder


def test_10_context_builder_separates_facts_from_conclusions(kb_env):
    db = get_database()
    ela = _ingest(kb_env, kb_env["write"]("ctx/ela.md", ELA_DOC))
    ctx = build_knowledge_context(db, "copy-move cloned regions", top_k=2, source_ids=[ela["source_id"]], settings=kb_env["settings"])
    assert ctx["has_context"] is True
    assert ctx["generated_conclusions"] == [] and ctx["grounding_notice"] == GROUNDING_NOTICE
    fact = ctx["retrieved_facts"][0]
    assert fact["citation_id"] == "K1" and "Copy-move" in fact["content"]
    assert fact["source_title"] == "Error Level Analysis Guide" and fact["section"].endswith("Copy-Move Detection")
    assert ctx["citations"][0]["source_id"] == ela["source_id"] and "K1" in ctx["citations"][0]["citation_ids"]

    empty = build_knowledge_context(db, "zzzunmatchedterm", source_ids=[ela["source_id"]], settings=kb_env["settings"])
    assert empty["has_context"] is False and empty["retrieved_facts"] == []

    image_result = {
        "anomaly_score": 42,
        "evidence": [{"category": "ela", "severity": "medium"}, {"category": "metadata", "severity": "info"}],
        "category_counts": {"ela": 1, "metadata": 1},
    }
    text_result = {
        "language": "bn",
        "calibrated_probability": 0.7,
        "rule_based_indicators": [{"indicator_id": "low_burstiness", "label": "Low burstiness"}],
    }
    snapshots = (copy.deepcopy(image_result), copy.deepcopy(text_result))
    image_query = build_image_forensics_knowledge_query(image_result)
    text_query = build_text_detection_knowledge_query(text_result)
    assert "error level analysis" in image_query and "EXIF" not in image_query
    assert "Low burstiness" in text_query and "0.7" not in text_query
    assert (image_result, text_result) == snapshots  # inputs (incl. scores) never modified
    grounded = build_knowledge_context(db, image_query, top_k=2, source_ids=[ela["source_id"]], settings=kb_env["settings"])
    assert grounded["has_context"] and "Error level analysis" in grounded["retrieved_facts"][0]["content"]


# ---------------------------------------------------------------- isolation & CLI


def test_11_database_isolation_and_index_initialization():
    db = get_database()
    assert db.name == "trustmatrix"
    names = set(db.list_collection_names())
    assert {"knowledge_sources", "knowledge_chunks"} <= names
    assert "idx_knowledge_sources_source_id_unique" in db["knowledge_sources"].index_information()
    chunk_indexes = db["knowledge_chunks"].index_information()
    assert chunk_indexes["idx_knowledge_chunks_chunk_id_unique"]["unique"] is True
    assert chunk_indexes["idx_knowledge_chunks_source_ingestion_order_unique"]["unique"] is True

    for forbidden in ("mentora", "trustmatrix_test"):
        with pytest.raises(ValidationError):
            Settings(mongodb_db_name=forbidden)

    class _OtherDb:
        name = "mentora"

        def __getitem__(self, _key):  # any access would be a test failure
            raise AssertionError("must not access a non-trustmatrix database")

    with pytest.raises(ValueError):
        LexicalKnowledgeRetriever(_OtherDb())
    with pytest.raises(ValueError):
        ingest_knowledge_source(_OtherDb(), "x.md")
    with pytest.raises(ValueError):
        remove_knowledge_source(_OtherDb(), "x")

    pkg = PROJECT_ROOT / "backend" / "app" / "services" / "knowledge"
    for py_file in pkg.glob("*.py"):
        assert "mentora" not in py_file.read_text(encoding="utf-8").lower()


def test_12_cli_ingestion_list_and_storage_overlap_refusal(kb_env, monkeypatch, capsys):
    from scripts import ingest_knowledge as cli

    monkeypatch.setattr(cli, "get_settings", lambda: kb_env["settings"])
    monkeypatch.setattr(cli, "close_mongodb_connection", lambda: None)
    good = kb_env["write"]("cli/guide.md", ELA_DOC)
    bad = kb_env["write"]("cli/empty.txt", b"")

    assert cli.main(["--source-dir", str(kb_env["dir"]), "--file", good]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["results"][0]["status"] == "ingested"

    assert cli.main(["--source-dir", str(kb_env["dir"]), "--file", bad]) == 1
    failed = json.loads(capsys.readouterr().out)["results"][0]
    assert failed["status"] == "failed" and str(kb_env["dir"]) not in failed["error"]

    assert cli.main(["--list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert any(s["source_id"] == compute_knowledge_source_id(good) for s in listed)
    assert all("relative_path" not in s for s in listed)

    assert cli.main(["--source-dir", str(kb_env["storage"] / "uploads")]) == 2
    assert "must not overlap" in capsys.readouterr().err
    assert not os.path.exists(kb_env["storage"] / "uploads")  # refused before creating anything
