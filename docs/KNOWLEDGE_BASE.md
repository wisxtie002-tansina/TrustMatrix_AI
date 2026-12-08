# Knowledge Base & RAG Foundation (Phase 9)

The knowledge base stores **curated, trusted reference documents** (forensic method guides,
policies, standards) and retrieves cited excerpts for them in Bangla, English or mixed language.
It is the retrieval layer that future explanation and report features will build on.

## What it is (and is not)

- **Lexical retrieval:** Okapi BM25 keyword ranking over Unicode word tokens. Results must share
  words with the query. It is **not** semantic, embedding or vector search, and no pretrained
  model, LLM API or vector database is used.
- **Bangla support:** text is NFC-normalized; vowel signs, conjuncts and the danda (`।`) are
  preserved. Bangla query words of 4+ code points also match forms that differ by a short suffix
  (for example `জালিয়াতির` matches `জালিয়াতি`) at a reduced weight.
- **Scores** rank results within one search. They are not probabilities.
- **Excerpts describe reference material only**, never findings about a scanned item, and the
  knowledge base never changes detection scores or results.

## Adding sources (CLI only)

There is deliberately no public ingestion endpoint. Place `.pdf`, `.docx`, `.txt`, `.md` or
`.markdown` files in `backend/data/knowledge/sources/` (subfolders allowed), then run from the
project root:

```bash
PYTHONPATH=backend ./backend/.venv/bin/python backend/scripts/ingest_knowledge.py            # ingest all
PYTHONPATH=backend ./backend/.venv/bin/python backend/scripts/ingest_knowledge.py --file guides/ela.md
PYTHONPATH=backend ./backend/.venv/bin/python backend/scripts/ingest_knowledge.py --list
PYTHONPATH=backend ./backend/.venv/bin/python backend/scripts/ingest_knowledge.py --remove <source_id>
```

Ingestion rules:

- Paths must stay inside the knowledge directory. Absolute paths, `..`, hidden files and folders,
  symlinks, unsupported types, empty or undecodable files, and files over
  `KNOWLEDGE_MAX_SOURCE_SIZE_MB` are rejected.
- The knowledge directory may not overlap scan-upload storage, so **user scan documents are never
  ingested**.
- Every source is hashed with SHA-256. An unchanged file is skipped (`unchanged`); content already
  ingested under another path is skipped (`duplicate`); a changed file is re-ingested as a new
  version (`reingested`).
- Re-ingestion is safe: new chunks are written first, then the source is switched to them, then
  the old chunks are removed. If anything fails, the previous version stays active.
- Text-only TXT/Markdown must be UTF-8. Markdown YAML front matter (`title`, `author`, `source`,
  `date`, `license`) is recorded as metadata. PDF pages without a text layer are OCR'd with the
  existing Tesseract pipeline.

## Chunking

Chunks follow headings (Markdown `#` headings and DOCX heading styles) and paragraphs, split long
paragraphs at sentence boundaries (`.`, `!`, `?`, `।`, `॥`) and then at word boundaries, and
overlap consecutive chunks of the same section by whole sentences. Every chunk records its source
ID, chunk ID, order, section path, page range (PDF), language and a content hash. Output is
deterministic for the same file and settings.

Settings (optional, in the root `.env`):

| Variable | Default | Meaning |
| --- | --- | --- |
| `KNOWLEDGE_SOURCE_DIR` | `backend/data/knowledge/sources` | Trusted source directory |
| `KNOWLEDGE_CHUNK_SIZE_CHARS` | `1200` | Maximum chunk length (200–8000) |
| `KNOWLEDGE_CHUNK_OVERLAP_CHARS` | `200` | Overlap; must be under half the chunk size |
| `KNOWLEDGE_MAX_SOURCE_SIZE_MB` | `20` | Maximum source file size (1–100) |
| `KNOWLEDGE_SEARCH_MAX_TOP_K` | `20` | Maximum results per search (1–100) |

Changing chunk size or overlap makes the next ingestion re-chunk unchanged files.

## API

- `GET /api/v1/knowledge/health`: retrieval method, corpus size, languages, chunking settings.
- `POST /api/v1/knowledge/search` with `{"query": "...", "top_k": 5, "language": "bn" | "en" | "bn+en", "source_ids": [...]}`:
  ranked excerpts with BM25 score, relative score, matched terms, source title/filename/SHA-256,
  section and page references, and provenance (ingestion ID, content hash, chunking settings).

Responses never include filesystem paths. Data is stored only in the `trustmatrix` database
(`knowledge_sources`, `knowledge_chunks`).

## For developers: grounded context

`app.services.knowledge.build_knowledge_context()` returns `retrieved_facts` (verbatim excerpts with
citation IDs such as `K1`), `citations` per source, and an always-empty `generated_conclusions`
list, keeping retrieved facts separate from any future generated text.
`build_image_forensics_knowledge_query()` and `build_text_detection_knowledge_query()` derive
search keywords from Phase 8 and Phase 7 results without reading or changing their scores.
New retrievers (for example a future vector retriever) implement the `KnowledgeRetriever` protocol.

## Current limitations

- Keyword matching only: synonyms and paraphrases are not matched, and there is no cross-language
  matching (an English query does not find a Bangla-only passage).
- Bangla suffix matching is a simple length-bounded prefix rule, not a linguistic stemmer.
- Plain-text and PDF sections are detected only from Markdown-style `#` headings.
- The BM25 index is built in memory from MongoDB and rebuilt when the corpus changes; it is meant
  for curated collections (tens of thousands of chunks), not web-scale corpora.
