"""Barcode validation for Phase 12: format normalization, check digits and GS1 prefix classes.

Pure functions with no I/O. Validation is independent of the decoder: GS1 check digits (EAN-13 and
UPC-A) are recomputed from the decoded digits, so a value is never reported as valid only because a
decoder returned it.

Code 128 carries a modulo-103 symbol check character that is consumed by the decoder and is not part
of the decoded text, so it cannot be recomputed here. Its status reflects the decoder's own verification
(`decoder_verified`), and this is stated explicitly in every result.
"""

from typing import Any

EAN_13 = "EAN-13"
UPC_A = "UPC-A"
CODE_128 = "Code 128"
SUPPORTED_FORMATS = (EAN_13, UPC_A, CODE_128)
GTIN_FORMATS = frozenset({EAN_13, UPC_A})

MAX_CODE128_LENGTH = 128

CHECKSUM_VALID = "valid"
CHECKSUM_INVALID = "invalid"

# GS1 prefixes that are not globally unique trade item numbers, so a catalog lookup is not meaningful.
# Source: GS1 General Specifications, "GS1 Company Prefix" allocation table.
_SPECIAL_PREFIXES: tuple[tuple[str, str, str, bool], ...] = (
    # (start, end, classification, catalog_lookup_meaningful)  — inclusive 3-digit prefix ranges
    ("020", "029", "restricted_circulation", False),
    ("040", "049", "restricted_circulation_company_internal", False),
    ("050", "059", "coupon", False),
    ("200", "299", "restricted_circulation", False),
    ("977", "977", "serial_publication_issn", True),
    ("978", "979", "book_isbn", True),
    ("980", "980", "refund_receipt", False),
    ("981", "984", "coupon_common_currency", False),
    ("990", "999", "coupon", False),
)

CLASSIFICATION_NOTES = {
    "trade_item": "Standard GS1 trade item number (GTIN).",
    "restricted_circulation": "GS1 restricted-circulation number (e.g. in-store or variable-measure item); not globally unique.",
    "restricted_circulation_company_internal": "GS1 number reserved for use inside one company; not globally unique.",
    "coupon": "GS1 coupon number range; not a product identifier.",
    "coupon_common_currency": "GS1 common-currency coupon range; not a product identifier.",
    "serial_publication_issn": "Serial publication (ISSN) number range.",
    "book_isbn": "Book (ISBN, \"Bookland\") number range.",
    "refund_receipt": "GS1 refund-receipt range; not a product identifier.",
    "not_gtin": "Code 128 carries free-form data, not a GS1 trade item number.",
}


def gs1_check_digit(body: str) -> int:
    """Return the GS1 modulo-10 check digit for `body` (all digits except the check digit)."""
    if not body.isdigit() or not body.isascii():
        raise ValueError("GS1 check digits are defined for ASCII digits only.")
    total = 0
    # Weights alternate 3,1,3,... starting from the rightmost body digit.
    for position, char in enumerate(reversed(body)):
        total += int(char) * (3 if position % 2 == 0 else 1)
    return (10 - total % 10) % 10


def validate_gtin(value: str, expected_length: int) -> dict[str, Any]:
    """Structurally validate a GTIN and recompute its check digit independently of the decoder."""
    if not isinstance(value, str) or not value.isascii() or not value.isdigit() or len(value) != expected_length:
        return {
            "structure_valid": False,
            "checksum_status": CHECKSUM_INVALID,
            "checksum_method": "gs1_mod10",
            "expected_check_digit": None,
            "actual_check_digit": None,
            "explanation": f"Expected exactly {expected_length} digits; the decoded value does not have that structure.",
        }
    expected = gs1_check_digit(value[:-1])
    actual = int(value[-1])
    ok = expected == actual
    return {
        "structure_valid": True,
        "checksum_status": CHECKSUM_VALID if ok else CHECKSUM_INVALID,
        "checksum_method": "gs1_mod10",
        "expected_check_digit": expected,
        "actual_check_digit": actual,
        "explanation": (
            "GS1 modulo-10 check digit recomputed from the decoded digits and matches."
            if ok
            else f"GS1 modulo-10 check digit mismatch: the last digit is {actual} but the digits require {expected}. "
            "The number is malformed, misprinted or misread."
        ),
    }


def validate_code128(value: str, decoder_valid: bool) -> dict[str, Any]:
    """Validate Code 128 content; the mod-103 check character is verified only by the decoder."""
    structure_ok = isinstance(value, str) and 0 < len(value) <= MAX_CODE128_LENGTH
    ok = bool(decoder_valid and structure_ok)
    if not structure_ok:
        explanation = f"Decoded Code 128 content is empty or longer than {MAX_CODE128_LENGTH} characters."
    elif ok:
        explanation = (
            "The decoding library verified the Code 128 modulo-103 symbol check character. That character is not "
            "part of the decoded text, so it is not recomputed independently."
        )
    else:
        explanation = "The decoding library reported that the Code 128 modulo-103 symbol check character does not match."
    return {
        "structure_valid": structure_ok,
        "checksum_status": CHECKSUM_VALID if ok else CHECKSUM_INVALID,
        "checksum_method": "code128_mod103_decoder_verified",
        "expected_check_digit": None,
        "actual_check_digit": None,
        "explanation": explanation,
    }


def normalize_decoded(raw_format: str, raw_text: str) -> tuple[str | None, str, str | None]:
    """Map a decoder result to `(format, value, gtin_13)`; returns format None if unsupported.

    An EAN-13 symbol whose first digit is 0 is physically identical to a UPC-A symbol (UPC-A is the
    GS1 subset of EAN-13 with a leading zero), so it is reported as UPC-A with its 12-digit number.
    """
    text = raw_text or ""
    if raw_format in (EAN_13, UPC_A):
        digits = text
        if raw_format == UPC_A and len(digits) == 12:
            return UPC_A, digits, "0" + digits
        if len(digits) == 13 and digits.startswith("0") and digits.isdigit():
            return UPC_A, digits[1:], digits
        return EAN_13, digits, digits if len(digits) == 13 and digits.isdigit() else None
    if raw_format == CODE_128:
        return CODE_128, text, None
    return None, text, None


def validate_symbol(fmt: str, value: str, *, decoder_valid: bool) -> dict[str, Any]:
    """Return the validation block for a supported symbol."""
    if fmt == EAN_13:
        return validate_gtin(value, 13)
    if fmt == UPC_A:
        return validate_gtin(value, 12)
    if fmt == CODE_128:
        return validate_code128(value, decoder_valid)
    raise ValueError(f"Unsupported barcode format: {fmt}")


def classify_gtin(gtin_13: str | None, fmt: str) -> tuple[str, bool]:
    """Return `(classification, catalog_lookup_meaningful)` for a GS1 number."""
    if fmt not in GTIN_FORMATS or not gtin_13 or len(gtin_13) != 13 or not gtin_13.isdigit():
        return "not_gtin", False
    prefix = gtin_13[:3]
    for start, end, label, meaningful in _SPECIAL_PREFIXES:
        if start <= prefix <= end:
            return label, meaningful
    return "trade_item", True
