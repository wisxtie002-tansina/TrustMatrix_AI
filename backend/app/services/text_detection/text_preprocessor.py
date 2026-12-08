"""Language-aware Unicode NFC preprocessing and lexical tokenization for Bangla and English.

Never rewrites, translates, spell-corrects, or alters user-submitted original text.
Bangla numerals (০–৯) and punctuation (।, ॥, etc.) are never classified as English words.
"""

import re
import unicodedata

from app.services.text_detection.language_detector import (
    is_bangla_digit_char,
    is_bangla_script_letter_or_mark,
    is_english_letter,
)

# Matches contiguous Bangla script clusters (including ZWJ/ZWNJ for র‍্য and conjuncts)
# OR English words (with optional internal apostrophes/hyphens).
RAW_TOKEN_PATTERN = re.compile(
    r"(?:[\u0980-\u09FF\u200c\u200d]+|[A-Za-z]+(?:['’\-][A-Za-z]+)*)"
)

# Zero-width and directional control characters to strip EXCEPT U+200C (ZWNJ) and U+200D (ZWJ),
# which are valid in Bangla orthography (e.g., র‍্য and explicit hasanta rendering).
INVISIBLE_NOISE_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad\ufeff\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069]"
)
MAX_CONSECUTIVE_COMBINING_MARKS = 4


def _limit_excessive_combining_marks(text: str) -> str:
    """Bound pathological Zalgo/combining-mark runs without altering normal Bangla/Latin diacritics."""
    out: list[str] = []
    combining_run = 0
    for ch in text:
        if unicodedata.category(ch) in {"Mn", "Me"}:
            combining_run += 1
            if combining_run > MAX_CONSECUTIVE_COMBINING_MARKS:
                continue
        else:
            combining_run = 0
        out.append(ch)
    return "".join(out)


def has_meaningful_visible_content(normalized_text: str) -> bool:
    """Return False when normalized text is empty or consists solely of orphan ZWJ/ZWNJ/whitespace."""
    if not normalized_text:
        return False
    return bool(normalized_text.strip(" \t\n\r\u200c\u200d"))


def normalize_text_nfc(raw_text: str) -> str:
    """Normalize text to Unicode NFC while preserving Bangla orthography and paragraph structure.

    Original text should still be kept untouched for storage/display; this normalized copy is
    used strictly for deterministic feature extraction and classification.
    """
    if not raw_text:
        return ""

    nfc = unicodedata.normalize("NFC", raw_text)
    cleaned = INVISIBLE_NOISE_RE.sub("", nfc)
    cleaned = _limit_excessive_combining_marks(cleaned)
    unified_newlines = cleaned.replace("\r\n", "\n").replace("\r", "\n")

    lines = [line.rstrip(" \t") for line in unified_newlines.split("\n")]
    joined = "\n".join(lines)
    collapsed = re.sub(r"\n{3,}", "\n\n", joined)
    stripped = collapsed.strip()
    if not has_meaningful_visible_content(stripped):
        return ""
    return stripped


def classify_token_script(token: str) -> str:
    """Classify an extracted token as `'bangla'`, `'english'`, `'numeral'`, or `'other'`."""
    has_bn_letter = False
    has_en_letter = False
    has_digit = False

    for ch in token:
        if is_bangla_script_letter_or_mark(ch):
            has_bn_letter = True
        elif is_english_letter(ch):
            has_en_letter = True
        elif is_bangla_digit_char(ch) or ("0" <= ch <= "9"):
            has_digit = True

    if has_bn_letter and has_en_letter:
        return "mixed"
    if has_bn_letter:
        return "bangla"
    if has_en_letter:
        return "english"
    if has_digit:
        return "numeral"
    return "other"


def extract_lexical_tokens(text: str, language: str = "auto") -> list[str]:
    """Extract lexical Bangla and English word tokens, excluding pure Bangla/ASCII numerals and punctuation."""
    normalized = normalize_text_nfc(text)
    if not normalized:
        return []

    tokens: list[str] = []
    for match in RAW_TOKEN_PATTERN.finditer(normalized):
        candidate = match.group(0).strip("\u200c\u200d'’-")
        if not candidate:
            continue

        script = classify_token_script(candidate)
        if script in {"numeral", "other"}:
            continue

        # Strip attached Bangla digits if any (e.g., '২০২৬সালে' -> keep lexical portion or whole word with letters)
        if language == "bangla" and script == "english":
            # Still retain code-switched tokens in lexical count so mixed expressions aren't lost
            tokens.append(candidate)
        else:
            tokens.append(candidate)

    return tokens


def normalize_token_for_frequency(token: str) -> str:
    """Case-fold ASCII Latin letters while preserving Bangla Unicode NFC characters verbatim."""
    nfc = unicodedata.normalize("NFC", token)
    chars = [ch.lower() if ("A" <= ch <= "Z") else ch for ch in nfc]
    return "".join(chars)


def preprocess_text_for_analysis(raw_text: str) -> dict:
    """Prepare normalized text and lexical token lists while preserving exact `original_text`."""
    normalized = normalize_text_nfc(raw_text)
    lexical_tokens = extract_lexical_tokens(normalized)
    lowered_tokens = [normalize_token_for_frequency(tok) for tok in lexical_tokens]

    bangla_tokens = [tok for tok in lexical_tokens if classify_token_script(tok) == "bangla"]
    english_tokens = [tok for tok in lexical_tokens if classify_token_script(tok) == "english"]

    return {
        "original_text": raw_text,
        "normalized_text": normalized,
        "character_count": len(raw_text),
        "normalized_character_count": len(normalized),
        "lexical_tokens": lexical_tokens,
        "normalized_tokens": lowered_tokens,
        "word_count": len(lexical_tokens),
        "bangla_word_count": len(bangla_tokens),
        "english_word_count": len(english_tokens),
    }
