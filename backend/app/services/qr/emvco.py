"""EMVCo Merchant-Presented QR parsing and CRC-16 validation (Phase 13).

EMVCo MPM payloads (used by Bangla QR and many national payment QR schemes) are a flat list of
`ID(2 digits) LENGTH(2 digits) VALUE` objects. Templates 26–51 (merchant account information) and 62
(additional data) contain nested objects. The final object `63` holds a CRC-16/CCITT-FALSE checksum
(polynomial 0x1021, initial value 0xFFFF) computed over the whole payload up to and including "6304".

A structurally valid payload with a correct CRC shows only that the data was not corrupted or edited
without recomputing the checksum. It does NOT show who the merchant is, that the account belongs to
the named merchant, or that a printed sticker has not been replaced. Account identifiers are partly
masked before storage.
"""

import re
from typing import Any

from app.services.qr.common import escape_for_display, make_indicator, mask_identifier

CURRENCIES = {"050": "BDT", "356": "INR", "840": "USD", "978": "EUR", "826": "GBP", "702": "SGD", "458": "MYR",
              "764": "THB", "360": "IDR", "608": "PHP", "704": "VND", "156": "CNY", "392": "JPY", "410": "KRW",
              "586": "PKR", "144": "LKR", "524": "NPR", "036": "AUD", "124": "CAD", "784": "AED", "682": "SAR"}
MANDATORY = (("00", "Payload Format Indicator"), ("52", "Merchant Category Code"), ("53", "Transaction Currency"),
             ("58", "Country Code"), ("59", "Merchant Name"), ("60", "Merchant City"), ("63", "CRC"))
ADDITIONAL_DATA_FIELDS = {"01": "bill_number", "02": "mobile_number", "03": "store_label", "04": "loyalty_number",
                          "05": "reference_label", "06": "customer_label", "07": "terminal_label", "08": "purpose"}
NOT_AUTHENTIC_NOTE = ("A valid structure and checksum do not verify the merchant, the receiving account or that the "
                      "printed code is genuine. Confirm the payee name in your payment app before paying.")


def crc16_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def parse_tlv(payload: str) -> tuple[list[tuple[str, str, int]], str | None]:
    """Parse ID-LENGTH-VALUE objects. Returns ([(id, value, offset)], error_or_None)."""
    objects: list[tuple[str, str, int]] = []
    pos = 0
    while pos < len(payload):
        header = payload[pos:pos + 4]
        if len(header) < 4 or not header.isdigit():
            return objects, f"Malformed object header at position {pos}."
        tag, length = header[:2], int(header[2:])
        value = payload[pos + 4: pos + 4 + length]
        if len(value) != length:
            return objects, f"Object {tag} declares {length} characters but the payload ends early."
        objects.append((tag, value, pos))
        pos += 4 + length
    return objects, None


def is_emvco(payload: str) -> bool:
    return payload.startswith("000201") and len(payload) >= 20


def analyze_emvco(payload: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    indicators: list[dict[str, Any]] = []

    def add(code, severity, title, evidence, explanation, limitation=None):
        indicators.append(make_indicator(code, severity, title, evidence, explanation, source="emvco",
                                         limitation=limitation))

    objects, error = parse_tlv(payload)
    tags = [t for t, _, _ in objects]
    values = {t: v for t, v, _ in objects}
    details: dict[str, Any] = {
        "scheme": "EMVCo Merchant-Presented QR",
        "structure_valid": error is None,
        "crc_status": "not_evaluated",
        "crc_expected": None,
        "crc_found": None,
        "point_of_initiation": None,
        "merchant_name": None,
        "merchant_city": None,
        "country_code": None,
        "merchant_category_code": None,
        "currency": None,
        "amount": None,
        "payment_networks": [],
        "account_references": [],
        "additional_data": {},
        "authenticity_note": NOT_AUTHENTIC_NOTE,
    }
    if error:
        add("emvco_malformed", "high", "Payment QR structure is malformed", error,
            "The payment data does not follow the EMVCo layout, so a payment app may misread or reject it.",
            limitation="Some providers add proprietary data; a malformed structure is still a strong warning.")

    # CRC: must be the last object, 4 hex digits, over everything up to and including "6304".
    if objects and objects[-1][0] == "63":
        tag, crc_value, offset = objects[-1]
        expected = f"{crc16_ccitt_false(payload[:offset + 4].encode('utf-8')):04X}"
        details["crc_expected"] = expected
        details["crc_found"] = crc_value.upper() if re.fullmatch(r"[0-9A-Fa-f]{4}", crc_value) else escape_for_display(crc_value)
        if len(crc_value) == 4 and crc_value.upper() == expected:
            details["crc_status"] = "valid"
        else:
            details["crc_status"] = "invalid"
            add("emvco_crc_mismatch", "high", "Payment QR checksum (CRC) does not match",
                f"found {details['crc_found']}, computed {expected}",
                "The payment data was corrupted or edited after the checksum was created.",
                limitation="A correct checksum can be recomputed by anyone, so a match does not prove authenticity.")
    else:
        details["crc_status"] = "missing"
        add("emvco_crc_missing", "high", "Payment QR has no checksum as its last field",
            "object 63 missing or not last",
            "EMVCo payment codes must end with a CRC checksum; without it, corruption or edits cannot be detected.")

    if tags and tags[0] != "00":
        add("emvco_format_indicator", "medium", "Payload Format Indicator is not the first field", f"first field: {tags[0]}",
            "EMVCo requires the format indicator (00) first.")
    elif values.get("00") not in (None, "01"):
        add("emvco_format_indicator", "medium", "Unexpected Payload Format Indicator", values.get("00", ""),
            "EMVCo defines the value 01 for this field.")
    missing = [name for tag, name in MANDATORY if tag not in values]
    if not any("02" <= t <= "51" for t in tags):
        missing.append("Merchant Account Information (02–51)")
    if missing and not error:
        add("emvco_missing_fields", "medium", "Required payment fields are missing", ", ".join(missing),
            "Missing mandatory fields make the code non-compliant; payment apps may reject or misinterpret it.")

    poi = values.get("01")
    details["point_of_initiation"] = {"11": "static", "12": "dynamic"}.get(poi or "", poi)
    details["merchant_name"] = escape_for_display(values.get("59", ""), limit=60) or None
    details["merchant_city"] = escape_for_display(values.get("60", ""), limit=40) or None
    details["country_code"] = escape_for_display(values.get("58", ""), limit=3) or None
    mcc = values.get("52")
    details["merchant_category_code"] = mcc if mcc and mcc.isdigit() and len(mcc) == 4 else (escape_for_display(mcc or "", limit=8) or None)
    currency = values.get("53")
    details["currency"] = (f"{CURRENCIES.get(currency, 'unknown')} ({currency})" if currency else None)
    amount = values.get("54")
    if amount is not None:
        if re.fullmatch(r"\d{1,10}(\.\d{1,3})?", amount):
            details["amount"] = amount
            add("prefilled_amount", "info", "Amount is pre-filled", f"{amount} {details['currency'] or ''}".strip(),
                "The code requests a fixed amount; check it before confirming the payment.")
        else:
            details["amount"] = escape_for_display(amount, limit=16)
            add("emvco_invalid_amount", "medium", "Amount field is not a valid number", escape_for_display(amount, limit=16),
                "An invalid amount field is a sign of a malformed or tampered code.")

    for tag, value, _ in objects:
        if "26" <= tag <= "51":
            sub, sub_error = parse_tlv(value)
            sub_values = {t: v for t, v, _ in sub}
            guid = sub_values.get("00")
            details["payment_networks"].append(escape_for_display(guid, limit=64) if guid else f"template {tag}")
            for sub_tag, sub_value, _ in sub:
                if sub_tag != "00":
                    details["account_references"].append(f"{tag}.{sub_tag}: {mask_identifier(sub_value)}")
            if sub_error:
                add("emvco_malformed_template", "medium", f"Merchant account template {tag} is malformed", sub_error,
                    "Nested payment account data does not follow the EMVCo layout.")
        elif "02" <= tag <= "25":
            details["payment_networks"].append(f"card network field {tag}")
            details["account_references"].append(f"{tag}: {mask_identifier(value)}")
        elif tag == "62":
            sub, _ = parse_tlv(value)
            for sub_tag, sub_value, _ in sub:
                name = ADDITIONAL_DATA_FIELDS.get(sub_tag)
                if name == "mobile_number":
                    details["additional_data"][name] = mask_identifier(sub_value)
                elif name:
                    details["additional_data"][name] = escape_for_display(sub_value, limit=40)
    details["account_references"] = details["account_references"][:10]
    details["payment_networks"] = details["payment_networks"][:10]

    add("payment_verification_required", "info", "Payment QR: merchant identity cannot be verified from the code",
        details["merchant_name"] or "no merchant name", NOT_AUTHENTIC_NOTE)
    return details, indicators
