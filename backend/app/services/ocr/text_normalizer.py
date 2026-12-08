"""Unicode NFC normalization and script distribution analysis for Bangla and English text."""

import re
import unicodedata

BENGALI_START = 0x0980
BENGALI_END = 0x09FF


def normalize_ocr_text(raw_text: str) -> str:
    """Normalize extracted text using Unicode NFC while preserving Bangla/English scripts and paragraph breaks.

    Does not rewrite, translate, spell-correct, or paraphrase OCR output.
    """
    if not raw_text:
        return ""

    nfc = unicodedata.normalize("NFC", raw_text)
    unified_newlines = nfc.replace("\r\n", "\n").replace("\r", "\n")

    cleaned_lines = [line.rstrip(" \t\f\v") for line in unified_newlines.split("\n")]
    joined = "\n".join(cleaned_lines)

    # Collapse 3+ consecutive blank lines to a single paragraph break
    collapsed = re.sub(r"\n{3,}", "\n\n", joined)
    return collapsed.strip()


def count_words(text: str) -> int:
    """Count whitespace-delimited tokens in normalized text."""
    stripped = text.strip()
    if not stripped:
        return 0
    return len(stripped.split())


def detect_script_distribution(text: str) -> dict:
    """Inspect Unicode character ranges to report Bangla, English, Mixed, or Unknown script distribution."""
    bangla_chars = 0
    latin_chars = 0

    for ch in text:
        code = ord(ch)
        if BENGALI_START <= code <= BENGALI_END:
            bangla_chars += 1
        elif ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
            latin_chars += 1

    total_script_chars = bangla_chars + latin_chars
    if total_script_chars == 0:
        return {
            "label": "Unknown",
            "code": "unknown",
            "bangla_chars": 0,
            "latin_chars": 0,
        }

    if bangla_chars > 0 and latin_chars > 0:
        minor_count = min(bangla_chars, latin_chars)
        minor_ratio = minor_count / total_script_chars
        if minor_count >= 2 or minor_ratio >= 0.08:
            return {
                "label": "Mixed",
                "code": "bn+en",
                "bangla_chars": bangla_chars,
                "latin_chars": latin_chars,
            }

    if bangla_chars >= latin_chars:
        return {
            "label": "Bangla",
            "code": "bn",
            "bangla_chars": bangla_chars,
            "latin_chars": latin_chars,
        }

    return {
        "label": "English",
        "code": "en",
        "bangla_chars": bangla_chars,
        "latin_chars": latin_chars,
    }
