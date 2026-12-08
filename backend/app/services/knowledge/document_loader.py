"""Safe loading of trusted knowledge-source documents (PDF, DOCX, TXT, Markdown).

Reuses the existing Phase 5 extraction utilities (`process_pdf_file`, the DOCX block iterator and
`normalize_ocr_text`). Every path is confined to the dedicated knowledge-source directory: absolute
paths, `..` traversal, hidden components, symlinks and oversized files are rejected.
"""

from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO
import os
from pathlib import Path
import re
from typing import Any
import unicodedata

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph
import pymupdf

from app.config import Settings, get_settings
from app.services.file_processing import compute_sha256_bytes, resolve_safe_storage_path
from app.services.ocr.docx_extractor import _iter_docx_blocks
from app.services.ocr.image_ocr import OCRInputError
from app.services.ocr.pdf_ocr import PDFPageLimitError, process_pdf_file
from app.services.ocr.text_normalizer import normalize_ocr_text

SUPPORTED_KNOWLEDGE_EXTENSIONS: dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".txt": "text",
    ".md": "markdown",
    ".markdown": "markdown",
}
MAX_METADATA_VALUE_CHARS = 300
_FRONT_MATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
_DOCX_HEADING_STYLE_RE = re.compile(r"^heading\s*([1-6])$", re.IGNORECASE)


class KnowledgeSourceError(ValueError):
    """Base error for knowledge-source loading; messages never contain absolute paths."""


class InvalidKnowledgeSourceError(KnowledgeSourceError):
    """Raised for unsafe paths, symlinks, unsupported extensions, or oversized files."""


class EmptyKnowledgeSourceError(KnowledgeSourceError):
    """Raised when a source contains no extractable text."""


class CorruptedKnowledgeSourceError(KnowledgeSourceError):
    """Raised when a source cannot be decoded or parsed."""


@dataclass
class LoadedKnowledgeDocument:
    """Extracted text units (one per page for PDF) plus document metadata."""

    relative_path: str
    filename: str
    source_format: str
    extension: str
    raw_bytes: bytes
    sha256: str
    units: list[dict[str, Any]]
    title: str
    document_metadata: dict[str, Any] = field(default_factory=dict)
    page_count: int | None = None


def normalize_relative_source_path(relative_path: str) -> str:
    """Return a canonical NFC, forward-slash relative path used for stable source identity."""
    cleaned = unicodedata.normalize("NFC", str(relative_path or "")).replace("\\", "/").strip()
    return Path(cleaned).as_posix() if cleaned else ""


def resolve_knowledge_source_path(source_dir: Path, relative_path: str) -> Path:
    """Resolve `relative_path` strictly inside `source_dir`, refusing traversal, hidden parts and symlinks."""
    rel = normalize_relative_source_path(relative_path)
    if not rel or rel in {".", "/"}:
        raise InvalidKnowledgeSourceError("A relative knowledge-source file path is required.")
    if any(part.startswith(".") for part in Path(rel).parts):
        raise InvalidKnowledgeSourceError("Hidden files and directories cannot be ingested.")

    try:
        resolved = resolve_safe_storage_path(source_dir, rel)
    except ValueError as exc:
        raise InvalidKnowledgeSourceError(
            "Knowledge-source path must stay inside the knowledge-source directory."
        ) from exc

    # Refuse symlinks at every level (even ones that point back inside the directory).
    current = source_dir.resolve()
    for part in Path(rel).parts:
        current = current / part
        if current.is_symlink():
            raise InvalidKnowledgeSourceError("Symbolic links are not permitted in knowledge sources.")

    if not resolved.is_file():
        raise InvalidKnowledgeSourceError("Knowledge-source file does not exist or is not a regular file.")
    return resolved


def discover_knowledge_sources(source_dir: Path) -> tuple[list[str], list[str]]:
    """List supported source files (sorted relative paths) without following symlinks.

    Returns `(supported, skipped)` where `skipped` holds unsupported or unsafe entries.
    """
    root = source_dir.resolve()
    supported: list[str] = []
    skipped: list[str] = []
    if not root.is_dir():
        return supported, skipped

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current_dir = Path(dirpath)
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and not (current_dir / d).is_symlink()
        )
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full = current_dir / name
            rel = normalize_relative_source_path(full.relative_to(root).as_posix())
            if full.is_symlink() or Path(name).suffix.lower() not in SUPPORTED_KNOWLEDGE_EXTENSIONS:
                skipped.append(rel)
                continue
            supported.append(rel)
    return sorted(supported), sorted(skipped)


def _clean_metadata_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    text = unicodedata.normalize("NFC", str(value)).strip()
    return text[:MAX_METADATA_VALUE_CHARS] or None


def _title_from_filename(filename: str) -> str:
    stem = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
    return re.sub(r"\s+", " ", stem) or filename


def _first_markdown_heading(text: str) -> str | None:
    for line in text.split("\n"):
        match = re.match(r"^#{1,2}[ \t]+(.+?)[ \t]*#*[ \t]*$", line.strip())
        if match:
            return match.group(1).strip()
    return None


def _load_text_like(raw_bytes: bytes, source_format: str) -> tuple[list[dict], str | None, dict]:
    if b"\x00" in raw_bytes:
        raise CorruptedKnowledgeSourceError("Text source contains binary NUL bytes.")
    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CorruptedKnowledgeSourceError("Text source is not valid UTF-8.") from exc

    text = decoded.replace("\r\n", "\n").replace("\r", "\n")
    metadata: dict[str, Any] = {}
    title: str | None = None
    if source_format == "markdown":
        front = _FRONT_MATTER_RE.match(text)
        if front:
            for line in front.group(1).split("\n"):
                key, sep, value = line.partition(":")
                if sep and key.strip().lower() in {"title", "author", "source", "date", "license"}:
                    metadata[key.strip().lower()] = _clean_metadata_value(value.strip().strip("'\""))
            title = metadata.get("title")
            text = text[front.end():]

    normalized = normalize_ocr_text(text)
    if title is None:
        title = _first_markdown_heading(normalized)
    return [{"page_number": None, "text": normalized}], title, metadata


def _load_docx(raw_bytes: bytes) -> tuple[list[dict], str | None, dict]:
    try:
        document = docx.Document(BytesIO(raw_bytes))
    except Exception as exc:
        raise CorruptedKnowledgeSourceError("Corrupted or unreadable DOCX document.") from exc

    segments: list[str] = []
    first_title: str | None = None
    for block in _iter_docx_blocks(document):
        if isinstance(block, Paragraph):
            para_text = block.text.strip()
            if not para_text:
                continue
            style_name = str(getattr(block.style, "name", "") or "").strip()
            heading_match = _DOCX_HEADING_STYLE_RE.match(style_name)
            if style_name.lower() == "title":
                first_title = first_title or para_text
                segments.append(f"# {para_text}")
            elif heading_match:
                segments.append(f"{'#' * int(heading_match.group(1))} {para_text}")
            else:
                segments.append(para_text)
        elif isinstance(block, Table):
            rows: list[str] = []
            for row in block.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                segments.append("\n".join(rows))

    props = document.core_properties
    metadata = {
        "title": _clean_metadata_value(props.title),
        "author": _clean_metadata_value(props.author),
        "subject": _clean_metadata_value(props.subject),
        "created": _clean_metadata_value(props.created),
        "modified": _clean_metadata_value(props.modified),
    }
    text = normalize_ocr_text("\n\n".join(segments))
    title = metadata.get("title") or first_title or _first_markdown_heading(text)
    return [{"page_number": None, "text": text}], title, metadata


def _load_pdf(path: Path, raw_bytes: bytes, cfg: Settings) -> tuple[list[dict], str | None, dict, int]:
    metadata: dict[str, Any] = {}
    try:
        with pymupdf.open(stream=raw_bytes, filetype="pdf") as pdf_doc:
            if not pdf_doc.is_encrypted:
                meta = pdf_doc.metadata or {}
                metadata = {
                    key: _clean_metadata_value(meta.get(key))
                    for key in ("title", "author", "subject", "creationDate", "modDate")
                }
    except Exception as exc:
        raise CorruptedKnowledgeSourceError("Corrupted or unreadable PDF document.") from exc

    try:
        pages = process_pdf_file(path, language="auto", force_ocr=False, settings=cfg)
    except PDFPageLimitError as exc:
        raise InvalidKnowledgeSourceError(
            f"PDF exceeds the configured page limit of {cfg.pdf_max_pages} pages."
        ) from exc
    except OCRInputError as exc:
        raise CorruptedKnowledgeSourceError(str(exc)) from exc
    except Exception as exc:  # e.g. OCR engine unavailable for a scanned page
        raise CorruptedKnowledgeSourceError(
            f"PDF text extraction failed ({type(exc).__name__})."
        ) from exc

    units = [
        {"page_number": int(page["page_number"]), "text": str(page.get("extracted_text") or "")}
        for page in pages
    ]
    return units, metadata.get("title"), metadata, len(pages)


def load_knowledge_document(
    source_dir: Path,
    relative_path: str,
    settings: Settings | None = None,
) -> LoadedKnowledgeDocument:
    """Validate, read, hash and extract a trusted knowledge source without modifying it."""
    cfg = settings if settings is not None else get_settings()
    rel = normalize_relative_source_path(relative_path)
    path = resolve_knowledge_source_path(source_dir, rel)

    extension = path.suffix.lower()
    source_format = SUPPORTED_KNOWLEDGE_EXTENSIONS.get(extension)
    if source_format is None:
        raise InvalidKnowledgeSourceError(
            f"Unsupported knowledge-source type '{extension or 'none'}'. "
            f"Supported: {', '.join(sorted(SUPPORTED_KNOWLEDGE_EXTENSIONS))}."
        )

    size = path.stat().st_size
    if size == 0:
        raise EmptyKnowledgeSourceError("Knowledge-source file is empty.")
    if size > cfg.knowledge_max_source_size_bytes:
        raise InvalidKnowledgeSourceError(
            f"Knowledge-source file exceeds the {cfg.knowledge_max_source_size_mb} MB limit."
        )

    raw_bytes = path.read_bytes()
    if len(raw_bytes) > cfg.knowledge_max_source_size_bytes:
        raise InvalidKnowledgeSourceError(
            f"Knowledge-source file exceeds the {cfg.knowledge_max_source_size_mb} MB limit."
        )
    sha256 = compute_sha256_bytes(raw_bytes)

    page_count: int | None = None
    if source_format == "pdf":
        units, title, metadata, page_count = _load_pdf(path, raw_bytes, cfg)
        # The PDF extractor re-reads the file: make sure it was not swapped in between.
        if compute_sha256_bytes(path.read_bytes()) != sha256:
            raise CorruptedKnowledgeSourceError("Knowledge-source file changed during ingestion.")
    elif source_format == "docx":
        units, title, metadata = _load_docx(raw_bytes)
    else:
        units, title, metadata = _load_text_like(raw_bytes, source_format)

    if not any(unit["text"].strip() for unit in units):
        raise EmptyKnowledgeSourceError("Knowledge source contains no extractable text.")

    return LoadedKnowledgeDocument(
        relative_path=rel,
        filename=path.name,
        source_format=source_format,
        extension=extension,
        raw_bytes=raw_bytes,
        sha256=sha256,
        units=units,
        title=(title or _title_from_filename(path.name))[:MAX_METADATA_VALUE_CHARS],
        document_metadata={k: v for k, v in metadata.items() if v},
        page_count=page_count,
    )
