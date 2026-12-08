"""Deterministic heading- and paragraph-aware chunking for Bangla, English and mixed text.

Rules:
- Markdown-style headings (`#`..`######`, also emitted for DOCX heading styles) open sections.
  Chunks never span two sections; each chunk records its full section path.
- Paragraphs are packed into chunks up to `chunk_size` characters. Oversized paragraphs are split
  at sentence boundaries (`.`, `!`, `?`, Bangla `।` and `॥`), then at word boundaries.
- Consecutive chunks in the same section overlap by up to `overlap` characters, aligned to whole
  sentences where possible, otherwise to a word boundary.
- Page provenance is tracked per piece, so each chunk reports `page_start`/`page_end`.
The same input text and configuration always yield identical chunks.
"""

from dataclasses import dataclass
import hashlib
import re
from typing import Any

from app.services.ocr.text_normalizer import count_words, detect_script_distribution

CHUNKER_VERSION = "kb-chunker-1"
_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_PARAGRAPH_SPLIT_RE = re.compile(r"\n[ \t]*\n")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।॥])\s+")


@dataclass(frozen=True)
class ChunkingConfig:
    """Chunk size and overlap in characters."""

    chunk_size: int = 1200
    overlap: int = 200

    def __post_init__(self) -> None:
        if self.chunk_size < 50:
            raise ValueError("chunk_size must be at least 50 characters.")
        if self.overlap < 0 or self.overlap * 2 >= self.chunk_size:
            raise ValueError("overlap must be >= 0 and less than half of chunk_size.")

    @property
    def signature(self) -> str:
        """Stable identifier of the chunking algorithm version and parameters."""
        raw = f"{CHUNKER_VERSION}:{self.chunk_size}:{self.overlap}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]

    def as_dict(self) -> dict[str, Any]:
        return {
            "chunker_version": CHUNKER_VERSION,
            "chunk_size_chars": self.chunk_size,
            "overlap_chars": self.overlap,
            "signature": self.signature,
        }


@dataclass(frozen=True)
class _Piece:
    text: str
    page: int | None
    paragraph_seq: int
    section_path: tuple[str, ...]
    is_overlap: bool = False


def _split_long_text(text: str, limit: int) -> list[str]:
    """Split text into parts of at most `limit` chars: sentences, then words, then characters."""
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    for sentence in (s for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()):
        if len(sentence) <= limit:
            parts.append(sentence)
            continue
        window = ""
        for word in sentence.split():
            while len(word) > limit:  # pathological unbroken token (e.g. a very long URL)
                if window:
                    parts.append(window)
                    window = ""
                parts.append(word[:limit])
                word = word[limit:]
            candidate = f"{window} {word}" if window else word
            if len(candidate) > limit:
                parts.append(window)
                window = word
            else:
                window = candidate
        if window:
            parts.append(window)
    return parts


def _iter_pieces(units: list[dict[str, Any]], config: ChunkingConfig) -> list[_Piece]:
    """Parse units into sentence-level pieces carrying page, paragraph and section provenance."""
    pieces: list[_Piece] = []
    section_stack: list[tuple[int, str]] = []
    paragraph_seq = 0

    def add_paragraph(lines: list[str], page: int | None) -> None:
        nonlocal paragraph_seq
        body = "\n".join(lines).strip()
        if not body:
            return
        paragraph_seq += 1
        section = tuple(title for _level, title in section_stack)
        for part in _split_long_text(body, config.chunk_size):
            if part.strip():
                pieces.append(_Piece(part.strip(), page, paragraph_seq, section))

    for unit in units:
        page = unit.get("page_number")
        for paragraph in _PARAGRAPH_SPLIT_RE.split(str(unit.get("text") or "")):
            body_lines: list[str] = []
            for line in paragraph.split("\n"):
                heading = _HEADING_RE.match(line.strip())
                if not heading:
                    body_lines.append(line)
                    continue
                add_paragraph(body_lines, page)
                body_lines = []
                level = len(heading.group(1))
                while section_stack and section_stack[-1][0] >= level:
                    section_stack.pop()
                section_stack.append((level, heading.group(2).strip()))
            add_paragraph(body_lines, page)
    return pieces


def _sentences_with_seq(pieces: list[_Piece]) -> list[_Piece]:
    """Expand paragraph-level pieces to sentence-level pieces (used for overlap alignment)."""
    out: list[_Piece] = []
    for piece in pieces:
        sentences = [s for s in _SENTENCE_SPLIT_RE.split(piece.text) if s.strip()]
        for sentence in sentences or [piece.text]:
            out.append(_Piece(sentence.strip(), piece.page, piece.paragraph_seq, piece.section_path))
    return out


def _join(pieces: list[_Piece]) -> str:
    out = ""
    prev_seq: int | None = None
    for piece in pieces:
        if out:
            out += " " if piece.paragraph_seq == prev_seq else "\n\n"
        out += piece.text
        prev_seq = piece.paragraph_seq
    return out


def _overlap_tail(pieces: list[_Piece], overlap: int) -> list[_Piece]:
    """Return trailing context (whole sentences if they fit, else a word-aligned tail) as overlap."""
    if overlap <= 0 or not pieces:
        return []
    carried: list[_Piece] = []
    for sentence in reversed(_sentences_with_seq(pieces)):
        if len(_join([sentence, *carried])) > overlap:
            break
        carried.insert(0, sentence)
    if not carried:
        last = pieces[-1]
        tail = last.text[-overlap:]
        cut = tail.find(" ")  # drop a leading partial word so the overlap starts on a word boundary
        tail = tail[cut + 1:] if 0 <= cut < len(tail) - 1 else tail
        carried = [_Piece(tail.strip(), last.page, last.paragraph_seq, last.section_path)]
    return [
        _Piece(p.text, p.page, p.paragraph_seq, p.section_path, is_overlap=True)
        for p in carried
        if p.text
    ]


def chunk_document_units(
    units: list[dict[str, Any]],
    config: ChunkingConfig | None = None,
) -> list[dict[str, Any]]:
    """Chunk extracted text units into ordered, provenance-rich chunk dictionaries."""
    cfg = config or ChunkingConfig()
    pieces = _iter_pieces(units, cfg)
    raw_chunks: list[list[_Piece]] = []
    current: list[_Piece] = []

    for piece in pieces:
        if current and piece.section_path != current[-1].section_path:
            raw_chunks.append(current)
            current = []
        if current and len(_join([*current, piece])) > cfg.chunk_size:
            raw_chunks.append(current)
            carried = _overlap_tail([p for p in current if not p.is_overlap] or current, cfg.overlap)
            current = carried + [piece]
            if len(_join(current)) > cfg.chunk_size:
                current = [piece]
        else:
            current.append(piece)
    if current and any(not p.is_overlap for p in current):
        raw_chunks.append(current)

    chunks: list[dict[str, Any]] = []
    for index, chunk_pieces in enumerate(raw_chunks):
        content = _join(chunk_pieces)
        overlap_pieces = [p for p in chunk_pieces if p.is_overlap]
        overlap_chars = len(_join(overlap_pieces)) if overlap_pieces else 0
        pages = [p.page for p in chunk_pieces if p.page is not None]
        section_path = list(chunk_pieces[-1].section_path)
        script = detect_script_distribution(content)
        chunks.append(
            {
                "chunk_index": index,
                "content": content,
                "section_path": section_path,
                "section": " > ".join(section_path) if section_path else None,
                "page_start": min(pages) if pages else None,
                "page_end": max(pages) if pages else None,
                "char_count": len(content),
                "word_count": count_words(content),
                "language": script["code"],
                "overlap_prefix_chars": overlap_chars,
                "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            }
        )
    return chunks
