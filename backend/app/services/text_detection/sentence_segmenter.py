"""Paragraph and sentence segmentation for Bangla, English, and Mixed-language documents.

Supports Bangla sentence terminators (। U+0964, ॥ U+0965, ?, !) and English terminators (., ?, !)
with abbreviation and decimal number protection.
"""

import re
import unicodedata

ENGLISH_ABBREVIATIONS = frozenset(
    {
        "mr",
        "mrs",
        "ms",
        "dr",
        "prof",
        "sr",
        "jr",
        "vs",
        "etc",
        "fig",
        "no",
        "vol",
        "pp",
        "dept",
        "inc",
        "ltd",
        "co",
        "st",
        "ave",
        "jan",
        "feb",
        "mar",
        "apr",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "nov",
        "dec",
    }
)

BANGLA_ABBREVIATIONS = frozenset(
    {
        "ড",
        "ডা",
        "মো",
        "মোঃ",
        "মি",
        "জনাব",
        "প্রফেসর",
        "অধ্যাপক",
        "ইঞ্জি",
        "নং",
    }
)

SENTENCE_TERMINATORS = frozenset({".", "!", "?", "।", "॥"})
CLOSING_QUOTES_BRACKETS = frozenset({'"', "'", "”", "’", ")", "]", "}"})


def split_paragraphs(text: str) -> list[str]:
    """Split text into non-empty paragraphs while preserving original wording inside each paragraph."""
    if not text or not text.strip():
        return []

    unified = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    raw_blocks = re.split(r"\n\s*\n+", unified)
    paragraphs = [blk.strip() for blk in raw_blocks if blk.strip()]

    # Fallback: if a multi-line pasted passage uses single newlines between substantial paragraphs
    if len(paragraphs) == 1 and "\n" in paragraphs[0]:
        lines = [ln.strip() for ln in paragraphs[0].split("\n") if ln.strip()]
        if len(lines) >= 2 and all(
            len(ln.split()) >= 12 and ln[-1] in SENTENCE_TERMINATORS | CLOSING_QUOTES_BRACKETS
            for ln in lines
        ):
            return lines

    return paragraphs


def _is_decimal_dot(text: str, idx: int) -> bool:
    """Return True if `.` at `idx` sits between two ASCII or Bangla digits (e.g. `3.14`, `১২.৫`)."""
    if text[idx] != "." or idx == 0 or idx + 1 >= len(text):
        return False
    prev_ch = text[idx - 1]
    next_ch = text[idx + 1]
    prev_is_digit = prev_ch.isdigit() or ("\u09e6" <= prev_ch <= "\u09ef")
    next_is_digit = next_ch.isdigit() or ("\u09e6" <= next_ch <= "\u09ef")
    return prev_is_digit and next_is_digit


def _is_abbreviation_dot(text: str, idx: int) -> bool:
    """Return True if `.` at `idx` belongs to a known title, initial, or multi-dot acronym (e.g. `Dr.`, `e.g.`, `ড.`)."""
    if text[idx] != ".":
        return False

    # Extract preceding word token before the dot
    start = idx - 1
    while start >= 0 and (
        text[start].isalpha()
        or ("\u0980" <= text[start] <= "\u09ff")
        or text[start] == "."
    ):
        start -= 1
    preceding = unicodedata.normalize("NFC", text[start + 1 : idx]).strip(".")
    if not preceding:
        return False

    lowered = preceding.lower()
    if lowered in ENGLISH_ABBREVIATIONS or preceding in BANGLA_ABBREVIATIONS:
        return True

    # Single-letter initial (e.g. "A. Rahman", "U.S.", "e.g.")
    if len(preceding) == 1 and preceding.isalpha():
        return True
    if "." in text[start + 1 : idx]:
        return True

    return False


def split_sentences(text: str) -> list[str]:
    """Segment Bangla, English, or Mixed text into individual sentences."""
    if not text or not text.strip():
        return []

    cleaned = text.strip()
    sentences: list[str] = []
    n = len(cleaned)
    seg_start = 0
    i = 0

    while i < n:
        ch = cleaned[i]
        if ch in SENTENCE_TERMINATORS:
            if ch == "." and (_is_decimal_dot(cleaned, i) or _is_abbreviation_dot(cleaned, i)):
                i += 1
                continue

            # Consume consecutive terminators (e.g. "...", "?!") and trailing closing quotes
            end = i + 1
            while end < n and cleaned[end] in SENTENCE_TERMINATORS:
                end += 1
            while end < n and cleaned[end] in CLOSING_QUOTES_BRACKETS:
                end += 1

            # Split if at end of text or followed by whitespace / Bangla or capital letter
            if end == n or cleaned[end].isspace() or ("\u0980" <= cleaned[end] <= "\u09ff"):
                piece = cleaned[seg_start:end].strip()
                if piece:
                    sentences.append(piece)
                seg_start = end
                while seg_start < n and cleaned[seg_start].isspace():
                    seg_start += 1
                i = seg_start
                continue

        i += 1

    if seg_start < n:
        tail = cleaned[seg_start:].strip()
        if tail:
            sentences.append(tail)

    return sentences


def segment_document(text: str) -> dict:
    """Segment a document into ordered paragraphs and nested/flat sentence records."""
    paragraphs_raw = split_paragraphs(text)
    paragraphs: list[dict] = []
    all_sentences: list[dict] = []
    global_sentence_idx = 0

    for p_idx, p_text in enumerate(paragraphs_raw, start=1):
        p_id = f"p{p_idx}"
        p_sents_raw = split_sentences(p_text)
        p_sentences: list[dict] = []

        for s_local_idx, s_text in enumerate(p_sents_raw, start=1):
            global_sentence_idx += 1
            s_id = f"{p_id}_s{s_local_idx}"
            sent_record = {
                "sentence_id": s_id,
                "paragraph_id": p_id,
                "index": global_sentence_idx,
                "paragraph_sentence_index": s_local_idx,
                "text": s_text,
            }
            p_sentences.append(sent_record)
            all_sentences.append(sent_record)

        paragraphs.append(
            {
                "paragraph_id": p_id,
                "index": p_idx,
                "text": p_text,
                "sentence_count": len(p_sentences),
                "sentences": p_sentences,
            }
        )

    return {
        "paragraph_count": len(paragraphs),
        "sentence_count": len(all_sentences),
        "paragraphs": paragraphs,
        "sentences": all_sentences,
    }
