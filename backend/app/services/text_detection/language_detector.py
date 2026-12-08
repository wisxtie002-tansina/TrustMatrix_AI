"""Unicode script-based language detection for Bangla, English, and Mixed text.

Bangla Unicode block: U+0980 to U+09FF.
Percentages report alphabetical script character distribution, NOT language-model accuracy.
Bangla numerals (U+09E6–U+09EF) and punctuation are never misclassified as English words.
"""

import unicodedata

BANGLA_BLOCK_START = 0x0980
BANGLA_BLOCK_END = 0x09FF
BANGLA_DIGIT_START = 0x09E6
BANGLA_DIGIT_END = 0x09EF

MIXED_MIN_MINOR_CHARS = 3
MIXED_MIN_MINOR_PERCENT = 12


def is_bangla_digit_char(ch: str) -> bool:
    """Return True if `ch` is a Bengali numeral (০–৯, U+09E6 to U+09EF)."""
    code = ord(ch)
    return BANGLA_DIGIT_START <= code <= BANGLA_DIGIT_END


def is_bangla_script_letter_or_mark(ch: str) -> bool:
    """Return True if `ch` is a Bengali letter or vowel/consonant combining mark in U+0980..U+09FF."""
    code = ord(ch)
    if not (BANGLA_BLOCK_START <= code <= BANGLA_BLOCK_END):
        return False
    if BANGLA_DIGIT_START <= code <= BANGLA_DIGIT_END:
        return False
    category = unicodedata.category(ch)
    return category.startswith(("L", "M"))


def is_english_letter(ch: str) -> bool:
    """Return True if `ch` is a basic Latin English letter (A–Z, a–z)."""
    return ("A" <= ch <= "Z") or ("a" <= ch <= "z")


def detect_language(text: str) -> dict:
    """Detect Bangla, English, Mixed Bangla-English, or Unknown language via Unicode script distribution.

    Returns:
        dict containing:
            - `language`: `"bangla"`, `"english"`, `"mixed"`, or `"unknown"`
            - `language_distribution`: `{"bangla": int, "english": int}`
            - `script_counts`: detailed character counts for diagnostics
            - `has_unsupported_script`: True when non-Bangla/non-English scripts dominate
            - `distribution_note`: explicit note clarifying script distribution semantics
    """
    nfc_text = unicodedata.normalize("NFC", text or "")

    bangla_chars = 0
    english_chars = 0
    bangla_numerals = 0
    ascii_numerals = 0
    other_script_chars = 0

    for ch in nfc_text:
        if is_bangla_digit_char(ch):
            bangla_numerals += 1
        elif "0" <= ch <= "9":
            ascii_numerals += 1
        elif is_bangla_script_letter_or_mark(ch):
            bangla_chars += 1
        elif is_english_letter(ch):
            english_chars += 1
        else:
            category = unicodedata.category(ch)
            if category.startswith("L"):
                other_script_chars += 1

    total_supported = bangla_chars + english_chars
    has_unsupported_script = bool(
        other_script_chars > 0
        and (total_supported == 0 or other_script_chars > total_supported)
    )

    if total_supported == 0 or has_unsupported_script:
        return {
            "language": "unknown",
            "language_distribution": {
                "bangla": 0,
                "english": 0,
            },
            "script_counts": {
                "bangla_chars": bangla_chars,
                "english_chars": english_chars,
                "bangla_numerals": bangla_numerals,
                "ascii_numerals": ascii_numerals,
                "other_script_chars": other_script_chars,
            },
            "has_unsupported_script": has_unsupported_script,
            "distribution_note": (
                "Percentages represent Unicode script distribution between Bangla and English letters, "
                "not language-model accuracy."
            ),
        }

    bangla_pct = int(round((bangla_chars / total_supported) * 100))
    bangla_pct = max(0, min(100, bangla_pct))
    english_pct = 100 - bangla_pct

    minor_chars = min(bangla_chars, english_chars)
    minor_pct = min(bangla_pct, english_pct)

    if minor_chars >= MIXED_MIN_MINOR_CHARS and minor_pct >= MIXED_MIN_MINOR_PERCENT:
        detected = "mixed"
    elif bangla_chars >= english_chars:
        detected = "bangla"
    else:
        detected = "english"

    return {
        "language": detected,
        "language_distribution": {
            "bangla": bangla_pct,
            "english": english_pct,
        },
        "script_counts": {
            "bangla_chars": bangla_chars,
            "english_chars": english_chars,
            "bangla_numerals": bangla_numerals,
            "ascii_numerals": ascii_numerals,
            "other_script_chars": other_script_chars,
        },
        "has_unsupported_script": False,
        "distribution_note": (
            "Percentages represent Unicode script distribution between Bangla and English letters, "
            "not language-model accuracy."
        ),
    }
