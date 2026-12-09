"""QR payload classification, type-specific parsing and sensitive-data masking (Phase 13).

The raw payload is never stored. Callers keep only its SHA-256 and length; everything returned here
(`display_payload`, `details`, URL records, indicator evidence) has secrets masked and hidden characters
made visible. Masked values: Wi-Fi passwords, authenticator (OTP) secrets, URL user-info passwords and
sensitive URL parameters, payment account identifiers (last 4 characters kept), and contact-card
phone/e-mail values (only counts are kept).
"""

import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from app.services.qr import emvco
from app.services.qr.common import escape_for_display, make_indicator, mask_secret
from app.services.qr.url_analyzer import analyze_url, find_embedded_urls, looks_like_url, mask_url

MAX_URLS_PER_PAYLOAD = 10
TEXT_PREVIEW_CHARS = 500
CRYPTO_SCHEMES = frozenset({"bitcoin", "ethereum", "litecoin", "bitcoincash", "dogecoin", "monero", "tron", "solana"})
UPI_VPA_RE = re.compile(r"^[A-Za-z0-9._\-]{2,256}@[A-Za-z][A-Za-z0-9.\-]{1,64}$")
AMOUNT_RE = re.compile(r"^\d{1,10}(\.\d{1,2})?$")

PAYLOAD_TYPES = ("url", "wifi", "email", "phone", "sms", "geo", "contact", "calendar", "otp_secret",
                 "crypto_payment", "emvco_payment", "upi_payment", "text", "binary")


def _split_escaped(body: str, sep: str = ";") -> list[str]:
    """Split on `sep` honouring backslash escapes (used by WIFI: and MECARD: formats)."""
    parts, cur, escape = [], [], False
    for ch in body:
        if escape:
            cur.append(ch)
            escape = False
        elif ch == "\\":
            escape = True
        elif ch == sep:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur))
    return parts


def _fields(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in _split_escaped(body):
        key, sep, value = part.partition(":")
        if sep and key and key.upper() not in out:
            out[key.upper()] = value
    return out


def _result(payload_type: str, display: str, *, details: dict | None = None, masked: list[str] | None = None,
            indicators: list | None = None, urls: list | None = None) -> dict[str, Any]:
    return {"payload_type": payload_type, "display_payload": escape_for_display(display), "details": details or {},
            "masked_fields": masked or [], "indicators": indicators or [], "urls": urls or []}


def _analyze_urls(candidates: list[str], source: str, out: dict[str, Any]) -> None:
    for i, candidate in enumerate(candidates[:MAX_URLS_PER_PAYLOAD], 1):
        record, indicators = analyze_url(candidate, source=f"{source}#{i}" if len(candidates) > 1 else source)
        out["urls"].append(record)
        out["indicators"].extend(indicators)
        if record["masked"] and "url_secrets" not in out["masked_fields"]:
            out["masked_fields"].append("url_secrets")


def _wifi(payload: str) -> dict[str, Any]:
    f = _fields(payload[5:])
    security = (f.get("T") or "").upper() or "unspecified"
    password = f.get("P")
    details = {"ssid": escape_for_display(f.get("S", ""), limit=64) or None, "security": security,
               "password": mask_secret(password), "password_present": bool(password),
               "hidden_network": (f.get("H", "").lower() == "true")}
    display = f"WIFI: network {details['ssid'] or '(no name)'} · security {security} · password " \
              f"{'present (masked)' if password else 'none'}"
    out = _result("wifi", display, details=details, masked=["wifi_password"] if password else [])
    if security in ("NOPASS", "") or (not password and security == "unspecified"):
        out["indicators"].append(make_indicator(
            "open_wifi", "low", "Open Wi-Fi network (no password)", details["ssid"] or "(no name)",
            "Traffic on open networks can be observed by others nearby; anyone can create a network with any name.",
            source="wifi"))
    elif security == "WEP":
        out["indicators"].append(make_indicator(
            "weak_wifi_security", "low", "Outdated Wi-Fi security (WEP)", "WEP",
            "WEP encryption can be broken quickly.", source="wifi"))
    return out


def _otp(payload: str) -> dict[str, Any]:
    try:
        parts = urlsplit(payload)
        params = parse_qs(parts.query, keep_blank_values=True)
    except ValueError:
        return _result("otp_secret", "otpauth: (unparseable)", masked=["otp_secret"])
    label = unquote(parts.path.lstrip("/"))
    issuer = (params.get("issuer") or [""])[0] or (label.split(":", 1)[0] if ":" in label else "")
    details = {"kind": parts.netloc or None, "issuer": escape_for_display(issuer, limit=60) or None,
               "account_label": escape_for_display(label, limit=80) or None,
               "secret": mask_secret((params.get("secret") or [""])[0]),
               "algorithm": (params.get("algorithm") or [None])[0], "digits": (params.get("digits") or [None])[0]}
    out = _result("otp_secret", f"Authenticator setup for {details['issuer'] or 'unknown issuer'} (secret masked)",
                  details=details, masked=["otp_secret"])
    out["indicators"].append(make_indicator(
        "authenticator_secret", "low", "Adds a two-factor (authenticator) secret",
        details["issuer"] or "unknown issuer",
        "Only scan authenticator codes shown during your own account setup; a code from someone else can link your "
        "authenticator to their account.", source="otp"))
    return out


def _email(payload: str) -> dict[str, Any]:
    if payload[:7].lower() == "matmsg:":
        f = _fields(payload[7:])
        address, subject, body = f.get("TO", ""), f.get("SUB", ""), f.get("BODY", "")
    else:
        parts = urlsplit(payload)
        address = unquote(parts.path)
        params = parse_qs(parts.query, keep_blank_values=True)
        subject, body = (params.get("subject") or [""])[0], (params.get("body") or [""])[0]
    details = {"to": escape_for_display(address, limit=120) or None, "subject": escape_for_display(subject, limit=120) or None,
               "body_preview": escape_for_display(body, limit=200) or None}
    out = _result("email", f"E-mail to {details['to'] or '(no address)'}", details=details)
    _analyze_urls(find_embedded_urls(body), "email_body", out)
    return out


def _phone(payload: str) -> dict[str, Any]:
    number = payload.split(":", 1)[1] if ":" in payload else payload
    details = {"number": escape_for_display(number, limit=40)}
    out = _result("phone", f"Call {details['number']}", details=details)
    out["indicators"].append(make_indicator(
        "initiates_call", "info", "Starts a phone call", details["number"],
        "Check the number before calling; premium-rate numbers can incur charges.", source="phone"))
    return out


def _sms(payload: str) -> dict[str, Any]:
    body_text = payload.split(":", 1)[1] if ":" in payload else ""
    number, _, message = body_text.partition(":") if payload[:6].lower() == "smsto:" else (body_text, "", "")
    if payload[:4].lower() == "sms:" and "?" in body_text:
        number, _, query = body_text.partition("?")
        message = (parse_qs(query).get("body") or [""])[0]
    details = {"number": escape_for_display(number, limit=40) or None,
               "message_preview": escape_for_display(message, limit=200) or None}
    out = _result("sms", f"Send SMS to {details['number'] or '(no number)'}", details=details)
    if message:
        out["indicators"].append(make_indicator(
            "prefilled_sms", "low", "Pre-written text message", details["number"] or "",
            "Sending a pre-written message to a short code can subscribe you to paid services.", source="sms"))
    _analyze_urls(find_embedded_urls(message), "sms_body", out)
    return out


def _geo(payload: str) -> dict[str, Any]:
    coords = payload[4:].split("?")[0]
    details = {"coordinates": escape_for_display(coords, limit=60)}
    return _result("geo", f"Location {details['coordinates']}", details=details)


def _contact(payload: str) -> dict[str, Any]:
    upper = payload.upper()
    if upper.startswith("MECARD:"):
        f = _fields(payload[7:])
        name, org = f.get("N", "").replace(",", " "), f.get("ORG", "")
        phones = re.findall(r"(?i)(?:^|;)TEL:", payload[7:])
        emails = re.findall(r"(?i)(?:^|;)EMAIL:", payload[7:])
        urls = [f["URL"]] if f.get("URL") else []
    else:
        lines = [line.strip() for line in payload.splitlines()]

        def values(prefix):
            return [line.split(":", 1)[1] for line in lines if line.upper().split(";")[0].split(":")[0] == prefix and ":" in line]
        name = (values("FN") or values("N") or [""])[0].replace(";", " ").strip()
        org = (values("ORG") or [""])[0].replace(";", " ").strip()
        phones, emails, urls = values("TEL"), values("EMAIL"), values("URL")
    details = {"name": escape_for_display(name, limit=80) or None, "organization": escape_for_display(org, limit=80) or None,
               "phone_count": len(phones), "email_count": len(emails)}
    out = _result("contact", f"Contact card: {details['name'] or '(no name)'}", details=details,
                  masked=["contact_details"] if phones or emails else [])
    _analyze_urls([u for u in urls if u][:MAX_URLS_PER_PAYLOAD], "contact_url", out)
    return out


def _calendar(payload: str) -> dict[str, Any]:
    summary = next((line.split(":", 1)[1] for line in payload.splitlines() if line.upper().startswith("SUMMARY")), "")
    details = {"summary": escape_for_display(summary.strip(), limit=120) or None}
    out = _result("calendar", f"Calendar event: {details['summary'] or '(untitled)'}", details=details)
    _analyze_urls(find_embedded_urls(payload), "calendar", out)
    return out


def _crypto(payload: str, scheme: str) -> dict[str, Any]:
    body = payload.split(":", 1)[1]
    address, _, query = body.partition("?")
    params = parse_qs(query, keep_blank_values=True)
    details = {"currency": scheme, "address": escape_for_display(address, limit=120),
               "amount": (params.get("amount") or [None])[0], "label": escape_for_display((params.get("label") or [""])[0], limit=60) or None}
    out = _result("crypto_payment", f"{scheme} payment to {details['address']}", details=details)
    out["indicators"].append(make_indicator(
        "crypto_payment", "low", "Cryptocurrency payment request", scheme,
        "Cryptocurrency payments cannot be reversed. Verify the recipient address through a separate channel.",
        source="crypto"))
    return out


def _upi(payload: str) -> dict[str, Any]:
    indicators: list[dict[str, Any]] = []
    try:
        parts = urlsplit(payload)
        params = {k.lower(): v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
    except ValueError:
        params, parts = {}, None
    action = (parts.netloc or parts.path.strip("/")).lower() if parts else ""
    vpa = params.get("pa", "")
    amount = params.get("am")
    currency = params.get("cu")
    details = {"scheme": "UPI", "action": action or None, "payee_address": escape_for_display(vpa, limit=80) or None,
               "payee_name": escape_for_display(params.get("pn", ""), limit=80) or None, "amount": amount,
               "currency": currency, "note": escape_for_display(params.get("tn", ""), limit=80) or None,
               "merchant_code": params.get("mc"), "transaction_ref": escape_for_display(params.get("tr", ""), limit=40) or None,
               "authenticity_note": ("A UPI code shows only the payee address it requests money for. It does not verify "
                                     "the payee's identity; confirm the name shown by your UPI app before paying.")}

    def add(code, severity, title, evidence, explanation):
        indicators.append(make_indicator(code, severity, title, evidence, explanation, source="upi"))

    if not vpa:
        add("upi_missing_payee", "high", "UPI code has no payee address (pa)", "pa missing",
            "A UPI payment code without a payee address is malformed.")
    elif not UPI_VPA_RE.match(vpa):
        add("upi_invalid_payee", "medium", "UPI payee address has an unusual format", escape_for_display(vpa, limit=80),
            "Payee addresses normally look like name@bank.")
    if action not in ("pay", ""):
        severity = "medium" if action in ("mandate", "collect") else "low"
        add("upi_unusual_action", severity, f"Unusual UPI action '{escape_for_display(action, limit=20)}'", action,
            "Most payment codes use 'pay'. Mandate or collect actions can set up recurring debits or money requests.")
    if amount is not None:
        if AMOUNT_RE.match(amount):
            add("prefilled_amount", "info", "Amount is pre-filled", f"{amount} {currency or ''}".strip(),
                "Check the amount before approving the payment.")
        else:
            add("upi_invalid_amount", "medium", "UPI amount is not a valid number", escape_for_display(amount, limit=20),
                "An invalid amount is a sign of a malformed or tampered code.")
    if currency and currency.upper() != "INR":
        add("upi_unexpected_currency", "medium", f"Unexpected UPI currency {escape_for_display(currency, limit=8)}",
            currency, "UPI payments are made in INR.")
    add("payment_verification_required", "info", "Payment QR: payee identity cannot be verified from the code",
        details["payee_address"] or "", details["authenticity_note"])
    out = _result("upi_payment", f"UPI {action or 'payment'} to {details['payee_address'] or '(no payee)'}",
                  details=details, indicators=indicators)
    if params.get("url"):
        _analyze_urls([params["url"]], "upi_url", out)
    return out


def classify_payload(payload_text: str, *, is_binary: bool, payload_length: int) -> dict[str, Any]:
    """Classify and parse a decoded payload. Never returns secrets in clear text."""
    if is_binary:
        return _result("binary", f"Binary data ({payload_length} bytes; not displayed)",
                       details={"length_bytes": payload_length})
    text = payload_text or ""
    stripped = text.strip()
    lower = stripped.lower()
    scheme = lower.split(":", 1)[0] if ":" in lower else ""

    if emvco.is_emvco(stripped):
        details, indicators = emvco.analyze_emvco(stripped)
        return _result("emvco_payment",
                       f"EMVCo payment QR · {details['merchant_name'] or 'unnamed merchant'} · "
                       f"{details['merchant_city'] or ''}".rstrip(" ·"),
                       details=details, indicators=indicators, masked=["payment_account_identifiers"])
    if lower.startswith("wifi:"):
        return _wifi(stripped)
    if lower.startswith("upi:"):
        return _upi(stripped)
    if lower.startswith("otpauth:") or lower.startswith("otpauth-migration:"):
        return _otp(stripped)
    if lower.startswith(("mailto:", "matmsg:")):
        return _email(stripped)
    if lower.startswith("tel:"):
        return _phone(stripped)
    if lower.startswith(("sms:", "smsto:", "mms:", "mmsto:")):
        return _sms(stripped)
    if lower.startswith("geo:"):
        return _geo(stripped)
    if lower.startswith(("begin:vcard", "mecard:")):
        return _contact(stripped)
    if lower.startswith(("begin:vevent", "begin:vcalendar")):
        return _calendar(stripped)
    if scheme in CRYPTO_SCHEMES:
        return _crypto(stripped, scheme)
    if looks_like_url(stripped) or (text != stripped and looks_like_url(stripped)) or _url_with_hidden(text):
        out = _result("url", mask_url(stripped)[0])
        _analyze_urls([text.strip("\r\n\t ")], "url", out)
        return out
    preview = text[:TEXT_PREVIEW_CHARS]
    out = _result("text", preview, details={"length_chars": len(text), "truncated": len(text) > TEXT_PREVIEW_CHARS})
    embedded = find_embedded_urls(text)
    if embedded:
        _analyze_urls(embedded, "text_link", out)
        masked_preview = preview
        for url in embedded:
            masked_preview = masked_preview.replace(url, mask_url(url)[0])
        out["display_payload"] = escape_for_display(masked_preview)
    return out


def _url_with_hidden(text: str) -> bool:
    """A link-like payload that contains invisible characters is still analyzed as a link."""
    cleaned = "".join(ch for ch in text if ch.isprintable() and not ch.isspace())
    return bool(cleaned) and cleaned != text.strip() and looks_like_url(cleaned) and len(text) < 4096
