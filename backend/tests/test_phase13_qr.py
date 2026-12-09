"""Phase 13 QR Code Security & Phishing Engine tests.

All QR images are synthetic, generated with zxing-cpp's own writer (Apache-2.0). Pure tests run with
every socket operation blocked, proving the engine works fully offline. Database tests (which need the
MongoDB connection) instead record every hostname resolution and fail if any host from a decoded payload
is ever looked up. Database tests upload into temporary storage, track every created scan and delete all
of its records afterwards; no existing data is read or modified.
"""

import inspect
import io
import json
import logging
import socket

import httpx
import numpy as np
from PIL import Image
from pymongo.collection import Collection
from pymongo.errors import PyMongoError
import pytest
import zxingcpp

from app.config import Settings, get_settings
from app.database import get_database
from app.routes import qr as qr_route
from app.routes import scans as scans_route
from app.schemas.qr import QrAnalysis
from app.services import qr as qr_package
from app.services import scan_service
from app.services.file_processing import compute_sha256_file, resolve_safe_storage_path
from app.services.qr import (
    UnsupportedScanForQrError,
    analyze_emvco,
    analyze_url,
    band_for,
    build_qr_analysis,
    classify_payload,
    crc16_ccitt_false,
    parse_ipv4_loose,
    parse_tlv,
    score_indicators,
    skeleton,
)
from app.services.qr import qr_service
from app.services.qr.scoring import dedupe_indicators

SECRETS = ("hunter2-secret", "JBSWY3DPEHPK3PXP", "abc123SECRET", "s3cr3tpw", "+8801700000000",
           "jane@example.com", "123456789012", "01711223344")
PAYLOAD_HOSTS = ("example.org", "bit.ly", "paypal", "bkash", "example.net", "xn--", "evil.example")

# ----------------------------------------------------------------------------- helpers


def qr_img(text, fmt=zxingcpp.BarcodeFormat.QRCode, scale=5) -> np.ndarray:
    return np.array(zxingcpp.write_barcode_to_image(zxingcpp.create_barcode(text, fmt), scale=scale))


def canvas(items, size=(900, 1100)) -> np.ndarray:
    out = np.full(size, 255, np.uint8)
    for y, x, arr in items:
        out[y:y + arr.shape[0], x:x + arr.shape[1]] = arr
    return out


def png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG")
    return buf.getvalue()


def analyze(data: bytes, **kwargs):
    doc = build_qr_analysis(data, scan_id="phase13-synthetic", file_id="f", sha256="0" * 64,
                            integrity_verified=True, **kwargs)
    QrAnalysis.model_validate({k: v for k, v in doc.items() if k != "result_fingerprint"})
    return doc


def single(text, **kw):
    doc = analyze(png(canvas([(40, 40, qr_img(text, **kw))], (500, 600))))
    assert len(doc["qr_codes"]) == 1, doc["qr_codes"]
    return doc, doc["qr_codes"][0]


def codes(indicators):
    return {i["code"] for i in indicators}


def emv(fields, crc=None):
    body = "".join(f"{t}{len(v):02d}{v}" for t, v in fields) + "6304"
    return body + (crc or f"{crc16_ccitt_false(body.encode()):04X}")


GOOD_EMV_FIELDS = [("00", "01"), ("01", "11"), ("26", "0015com.example.pay0112123456789012"), ("52", "5812"),
                   ("53", "050"), ("58", "BD"), ("59", "Example Tea Stall"), ("60", "Dhaka"),
                   ("62", "0211017112233440503REF")]


@pytest.fixture()
def offline(monkeypatch):
    """Block every network primitive: any attempt fails the test."""
    def deny(*args, **kwargs):
        raise AssertionError(f"Network access attempted: {args[:2]}")

    monkeypatch.setattr(socket, "getaddrinfo", deny)
    monkeypatch.setattr(socket, "gethostbyname", deny)
    monkeypatch.setattr(socket, "create_connection", deny)
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    monkeypatch.setattr(httpx.Client, "send", deny)


# ----------------------------------------------------------------------------- pure tests (offline)


def test_1_valid_payload_types_and_supported_formats(offline):
    cases = {
        "https://www.example.org/help": "url",
        "WIFI:T:WPA;S:CafeNet;P:hunter2-secret;;": "wifi",
        "otpauth://totp/Example:alice?secret=JBSWY3DPEHPK3PXP&issuer=Example": "otp_secret",
        "mailto:help@example.org?subject=Hi": "email",
        "tel:+8801812345678": "phone",
        "SMSTO:16216:START": "sms",
        "geo:23.8103,90.4125": "geo",
        "MECARD:N:Doe,Jane;TEL:+8801700000000;EMAIL:jane@example.com;;": "contact",
        "BEGIN:VEVENT\nSUMMARY:Team meeting\nEND:VEVENT": "calendar",
        "bitcoin:bc1qexampleaddressxxxxxxxxxxxxxxxxxxxxxx?amount=0.01": "crypto_payment",
        "upi://pay?pa=merchant@okbank&pn=Shop&am=10.00&cu=INR": "upi_payment",
        emv(GOOD_EMV_FIELDS): "emvco_payment",
        "Meeting room 4B, bring your laptop": "text",
        "বাংলা লেখা — Bangla text": "text",
    }
    for text, expected in cases.items():
        doc, q = single(text)
        assert (q["decode_status"], q["payload_type"]) == ("decoded", expected), text
        assert q["payload_length"] == len(text.encode("utf-8")) and len(q["payload_sha256"]) == 64
        assert q["band"] in ("Low", "Medium", "High") and q["score"] is not None
    assert single("Meeting room 4B, bring your laptop")[1]["score"] == 0

    # Each supported symbology is decoded and named as the library reports it.
    for fmt, name in ((zxingcpp.BarcodeFormat.QRCode, "QR Code"), (zxingcpp.BarcodeFormat.MicroQRCode, "Micro QR Code"),
                      (zxingcpp.BarcodeFormat.RMQRCode, "rMQR Code")):
        _, q = single("HTTPS://EX.TEST/A", fmt=fmt, scale=8)
        assert q["format"] == name and q["payload_type"] == "url"
    caps = qr_package.get_qr_capabilities()
    assert caps["supported_formats"] == ["QR Code", "Micro QR Code", "rMQR Code"]
    assert "Model 1" in " ".join(caps["limitations"]) and caps["network_access"].startswith("none")


def test_2_url_phishing_indicators(offline):
    expected = {
        "javascript:alert(document.cookie)": {"dangerous_scheme"},
        "data:text/html;base64,PHNjcmlwdD4=": {"dangerous_scheme"},
        "file:///etc/passwd": {"dangerous_scheme"},
        "http://example.org/": {"plain_http"},
        "intent://scan/#Intent;scheme=zxing;end": {"app_scheme"},
        "example.org/path": {"missing_scheme"},
        "https://bkash.com@evil.example/pay": {"userinfo_trick"},
        "https://93.184.216.34/login": {"raw_ip_host", "credential_wording"},
        "http://3232235777/": {"obfuscated_ip", "local_network_target", "plain_http"},
        "http://0xC0A80101/": {"obfuscated_ip", "local_network_target", "plain_http"},
        "http://0300.0250.1.1/": {"obfuscated_ip", "local_network_target", "plain_http"},
        "http://[::1]:8080/": {"raw_ip_host", "local_network_target", "plain_http", "unusual_port"},
        "https://router.local/": {"local_network_target"},
        "https://bit.ly/3xYz": {"url_shortener"},
        "https://example.org/r?next=https%3A%2F%2Fevil.example": {"embedded_redirect"},
        "https://downloads.example.net/app.apk": {"executable_download"},
        "https://a.b.c.d.e.example.org/": {"deep_subdomains"},
        "https://ex%61mple.org/": {"encoded_host"},
        "https://bkassh.com/offer": {"typosquat_domain"},
        "https://paypal-secure.example/": {"brand_in_domain", "credential_wording"},
        "https://paypal.com.account-verify.example.ru/": {"brand_in_subdomain", "credential_wording"},
        "https://paypa1.com/": {"brand_lookalike"},
        "https://paypal.xyz/": {"brand_unlisted_domain"},
        "https://example.org/‮gpj.exe": {"hidden_characters", "executable_download"},
    }
    for url, want in expected.items():
        record, indicators = analyze_url(url)
        got = codes(indicators)
        assert want <= got, f"{url}: expected {want}, got {got}"
    # Official domains and ordinary links produce no brand or phishing indicators.
    for url in ("https://www.paypal.com/signin", "https://accounts.google.com/", "https://www.bkash.com/",
                "https://www.nagad.com.bd/", "https://www.example.org/", "https://amazon.co.uk/",
                "https://storage.googleapis.com/x"):
        got = codes(analyze_url(url)[1])
        assert not {c for c in got if c.startswith("brand") or c in ("typosquat_domain",)}, (url, got)
    assert analyze_url("https://www.example.org/")[1] == []
    # IPv4 parsing matches browser semantics.
    assert parse_ipv4_loose("3232235777") == ("192.168.1.1", True)
    assert parse_ipv4_loose("192.168.1.1") == ("192.168.1.1", False)
    assert parse_ipv4_loose("127.1") == ("127.0.0.1", True)
    for not_ip in ("deadbeef.cafe", "1e100.net", "256.1.1.1", "0x", "1.2.3.4.5"):
        assert parse_ipv4_loose(not_ip)[0] is None, not_ip
    # Only http/https links without hidden tricks are offered for opening (and never fetched).
    assert analyze_url("https://www.example.org/a b")[0]["openable_url"] is None
    assert analyze_url("javascript:alert(1)")[0]["openable_url"] is None
    assert analyze_url("https://bkash.com@evil.example/")[0]["openable_url"] is None
    assert analyze_url("https://www.example.org/x?q=1")[0]["openable_url"] == "https://www.example.org/x?q=1"


def test_3_punycode_and_homograph_domains(offline):
    rec, ind = analyze_url("https://xn--80ak6aa92e.com/")  # "аррӏе" written in Cyrillic
    assert rec["host_unicode"] == "аррӏе.com" and rec["host_ascii"] == "xn--80ak6aa92e.com"
    assert {"whole_script_homograph", "brand_lookalike"} <= codes(ind)
    rec, ind = analyze_url("https://pаypal.com/")  # Cyrillic "а" inside Latin text
    assert rec["host_ascii"].startswith("xn--") and {"mixed_script_homograph", "brand_lookalike"} <= codes(ind)
    assert rec["openable_url"].startswith("https://xn--"), "the opened destination is the real (ASCII) host"
    assert "invalid_punycode" in codes(analyze_url("https://xn--a-ecp.xn--zz-.com/")[1]) or \
        "malformed_idn" in codes(analyze_url("https://xn--abc-.com/")[1])
    assert "malformed_idn" in codes(analyze_url("https://xn--example-.com/")[1])
    # Legitimate internationalized domains (e.g. Bangla) are informational, not penalized.
    rec, ind = analyze_url("https://বাংলা.বাংলা/")
    assert codes(ind) == {"internationalized_domain"} and score_indicators(dedupe_indicators(ind)) == 0
    assert skeleton("pаypal") == "paypal" and skeleton("PAYPA1") == "paypal"
    # In a full image analysis the display escapes hidden characters.
    _, q = single("https://example.org/‮gpj.exe")
    assert "⟦U+202E⟧" in q["display_payload"] and "‮" not in json.dumps(q, ensure_ascii=False)
    assert q["band"] == "High"


def test_4_sensitive_data_is_masked_everywhere(offline):
    payloads = [
        "WIFI:T:WPA;S:CafeNet;P:hunter2-secret;;",
        "otpauth://totp/Example:alice?secret=JBSWY3DPEHPK3PXP&issuer=Example",
        "https://user:s3cr3tpw@example.org/reset?token=abc123SECRET&lang=en",
        "BEGIN:VCARD\nVERSION:3.0\nFN:Jane Doe\nTEL:+8801700000000\nEMAIL:jane@example.com\nEND:VCARD",
        emv(GOOD_EMV_FIELDS),
    ]
    image = canvas([(20, 20, qr_img(payloads[0])), (20, 420, qr_img(payloads[1])), (20, 780, qr_img(payloads[2], scale=4)),
                    (480, 20, qr_img(payloads[3], scale=4)), (480, 560, qr_img(payloads[4], scale=4))], (1000, 1200))
    doc = analyze(png(image))
    assert len(doc["qr_codes"]) == 5
    dumped = json.dumps(doc, default=str, ensure_ascii=False)
    for secret in SECRETS:
        assert secret not in dumped, secret
    by_type = {q["payload_type"]: q for q in doc["qr_codes"]}
    assert by_type["wifi"]["details"]["password"] == "••••••••" and by_type["wifi"]["details"]["password_present"]
    assert "wifi_password" in by_type["wifi"]["masked_fields"]
    assert by_type["otp_secret"]["details"]["secret"] == "••••••••"
    url = by_type["url"]
    assert "url_secrets" in url["masked_fields"] and "token=••••••••" in url["display_payload"]
    assert url["urls"][0]["openable_url"] is None and "masked" in url["urls"][0]["open_blocked_reason"]
    assert by_type["contact"]["details"]["phone_count"] == 1 and by_type["contact"]["details"]["email_count"] == 1
    assert by_type["emvco_payment"]["details"]["account_references"] == ["26.01: ••••••••9012"]
    assert by_type["emvco_payment"]["details"]["additional_data"]["mobile_number"].endswith("3344")


def test_5_emvco_crc_and_upi_parsing(offline):
    assert crc16_ccitt_false(b"123456789") == 0x29B1  # published CRC-16/CCITT-FALSE check value
    good = emv(GOOD_EMV_FIELDS)
    details, ind = analyze_emvco(good)
    assert details["crc_status"] == "valid" and details["structure_valid"] and details["merchant_name"] == "Example Tea Stall"
    assert details["currency"] == "BDT (050)" and details["payment_networks"] == ["com.example.pay"]
    assert codes(ind) == {"payment_verification_required"}
    assert "do not verify the merchant" in details["authenticity_note"]
    text = json.dumps(details).lower()
    assert "authentic merchant" not in text and "verified merchant" not in text

    bad_crc = good[:-4] + ("0000" if not good.endswith("0000") else "1111")
    details, ind = analyze_emvco(bad_crc)
    assert details["crc_status"] == "invalid" and "emvco_crc_mismatch" in codes(ind)
    assert score_indicators(dedupe_indicators(ind)) >= 60
    tampered = good.replace("Example Tea Stall", "Example Tea Stull")  # edited without recomputing CRC
    assert analyze_emvco(tampered)[0]["crc_status"] == "invalid"
    assert "emvco_crc_missing" in codes(analyze_emvco("000201010211" + "52045812")[1])
    assert "emvco_malformed" in codes(analyze_emvco("000201" + "5904Ab")[1])
    missing = emv([("00", "01"), ("53", "050"), ("58", "BD")])
    assert "emvco_missing_fields" in codes(analyze_emvco(missing)[1])
    with_amount = emv(GOOD_EMV_FIELDS[:5] + [("54", "12a")] + GOOD_EMV_FIELDS[5:])
    assert "emvco_invalid_amount" in codes(analyze_emvco(with_amount)[1])
    assert parse_tlv("0002AB")[1] is None and parse_tlv("0005AB")[1] is not None

    upi = classify_payload("upi://pay?pa=merchant@okbank&pn=Merchant%20Name&am=250.00&cu=INR", is_binary=False,
                           payload_length=0)
    assert upi["payload_type"] == "upi_payment" and upi["details"]["payee_address"] == "merchant@okbank"
    assert upi["details"]["payee_name"] == "Merchant Name" and upi["details"]["amount"] == "250.00"
    assert codes(upi["indicators"]) == {"payment_verification_required", "prefilled_amount"}
    assert "does not verify" in upi["details"]["authenticity_note"]
    bad = classify_payload("upi://mandate?pn=X&am=12a&cu=USD&url=http://bit.ly/x", is_binary=False, payload_length=0)
    assert {"upi_missing_payee", "upi_invalid_amount", "upi_unusual_action", "upi_unexpected_currency",
            "url_shortener", "plain_http"} <= codes(bad["indicators"])
    assert "upi_invalid_payee" in codes(classify_payload("upi://pay?pa=not-a-vpa", is_binary=False,
                                                         payload_length=0)["indicators"])


def test_6_multiple_duplicate_binary_damaged_and_unreadable_images(offline):
    url = "https://bit.ly/3xYz"
    image = canvas([(20, 20, qr_img(url)), (20, 500, qr_img("WIFI:T:nopass;S:FreeAirport;;")), (480, 500, qr_img(url))])
    doc = analyze(png(image))
    assert [q["payload_type"] for q in doc["qr_codes"]] == ["url", "wifi", "url"]
    (dup,) = doc["duplicates"]
    assert dup["count"] == 2 and dup["qr_ids"] == ["QR-001", "QR-003"]
    assert doc["overall"]["score"] == 30 and doc["overall"]["band"] == "Medium" and doc["overall"]["highest_qr_id"] == "QR-001"
    assert doc["summary"]["by_band"] == {"Low": 1, "Medium": 2, "High": 0, "Inconclusive": 0}
    assert all(len(q["detected_in_passes"]) >= 2 for q in doc["qr_codes"]), "each symbol reported once across passes"

    binary = np.array(zxingcpp.write_barcode_to_image(
        zxingcpp.create_barcode(bytes([0, 1, 2, 255, 254, 10]), zxingcpp.BarcodeFormat.QRCode), scale=6))
    doc = analyze(png(canvas([(40, 40, binary)], (400, 400))))
    (q,) = doc["qr_codes"]
    assert q["payload_type"] == "binary" and q["band"] == "Inconclusive" and q["score"] is None
    assert doc["outcome"] == "inconclusive" and doc["overall"]["band"] == "Inconclusive"

    damaged = qr_img("https://example.org/a-reasonably-long-path?with=query&x=1", scale=6)
    h, w = damaged.shape
    damaged[h // 4: 3 * h // 4, w // 4: 3 * w // 4] = 255
    doc = analyze(png(canvas([(40, 40, damaged)], (600, 600))))
    assert len(doc["qr_codes"]) == 1, "the damaged symbol is reported once, not once per format guess"
    (q,) = doc["qr_codes"]
    assert q["decode_status"] == "unreadable" and q["display_payload"] is None and q["band"] == "Inconclusive"
    assert "error correction" in q["decoder_note"] and "QRDecoder" not in json.dumps(doc, default=str)

    noise = (np.random.default_rng(3).random((400, 500)) * 255).astype(np.uint8)
    doc = analyze(png(noise))
    assert doc["outcome"] == "none_found" and doc["overall"]["band"] == "Inconclusive" and doc["qr_codes"] == []
    for data in (b"\x89PNG\r\n\x1a\n" + b"\x00" * 30, b"not an image", b""):
        with pytest.raises(UnsupportedScanForQrError):
            analyze(data)


def test_7_scoring_bands_and_dedupe():
    for score, band in ((0, "Low"), (29, "Low"), (30, "Medium"), (59, "Medium"), (60, "High"), (100, "High"),
                        (None, "Inconclusive")):
        assert band_for(score) == band
    ind = [{"code": "a", "severity": "high"}, {"code": "b", "severity": "medium"}, {"code": "c", "severity": "low"},
           {"code": "d", "severity": "low"}]
    assert score_indicators(ind) == 60 + 15 + 5
    repeated = [dict(code="url_shortener", severity="medium", title="t", evidence="e", explanation="x",
                     limitation=None, source=f"text#{i}", points=30) for i in range(8)]
    deduped = dedupe_indicators(repeated)
    assert len(deduped) == 1 and deduped[0]["occurrences"] == 8 and score_indicators(deduped) == 30
    assert score_indicators([{"code": c, "severity": "high"} for c in "abcdef"]) == 100
    from app.services.qr.scoring import SCORE_LABEL
    assert "not a probability" in SCORE_LABEL


def test_8_no_network_access_is_possible(offline):
    """With every socket primitive blocked, a full analysis of link-heavy codes still succeeds."""
    links = ["https://bit.ly/abc", "http://3232235777/", "https://xn--80ak6aa92e.com/", "https://paypal.com@evil.example/"]
    image = canvas([(20 + 440 * (i // 2), 20 + 520 * (i % 2), qr_img(u)) for i, u in enumerate(links)])
    doc = analyze(png(image))
    assert len(doc["qr_codes"]) == 4 and doc["overall"]["band"] == "High"
    # Static guarantee: no QR module imports a networking library.
    import app.services.qr.common as m1
    import app.services.qr.decoder as m2
    import app.services.qr.emvco as m3
    import app.services.qr.payload_parser as m4
    import app.services.qr.qr_service as m5
    import app.services.qr.scoring as m6
    import app.services.qr.url_analyzer as m7
    for module in (m1, m2, m3, m4, m5, m6, m7):
        source = inspect.getsource(module)
        for forbidden in ("import socket", "import httpx", "import requests", "urllib.request", "http.client",
                          "import dns", "aiohttp", "getaddrinfo", "gethostbyname"):
            assert forbidden not in source, f"{module.__name__} contains {forbidden!r}"


# ----------------------------------------------------------------------------- API / MongoDB (isolated)


@pytest.fixture()
def qr_env(tmp_path, monkeypatch, client):
    storage = tmp_path / "phase13_storage"
    custom = Settings(storage_dir=storage)
    for module in (scans_route, scan_service, qr_route):
        monkeypatch.setattr(module, "get_settings", lambda: custom)
    resolved: list[str] = []
    real_getaddrinfo = socket.getaddrinfo

    def recording_getaddrinfo(host, *args, **kwargs):
        resolved.append(str(host))
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", recording_getaddrinfo)

    def no_http(*args, **kwargs):
        raise AssertionError("Outbound HTTP attempted")

    # The TestClient uses its own in-process transport; only real network transports are blocked.
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_http)
    created: list[str] = []
    env = {"client": client, "storage": storage, "created": created, "resolved": resolved}
    yield env
    leaked = [h for h in resolved if any(p in h for p in PAYLOAD_HOSTS)]
    assert not leaked, f"payload hosts were resolved: {leaked}"
    db = get_database()  # the TestClient lifespan may have closed the earlier client
    assert db.name == "trustmatrix"
    for scan_id in created:
        scan_service.delete_scan(db, scan_id, storage_root=storage)
    if created:
        db["qr_analyses"].delete_many({"scan_id": {"$in": created}})
        assert db["qr_analyses"].count_documents({"scan_id": {"$in": created}}) == 0
    get_settings.cache_clear()


def upload(env, data: bytes, name="poster.png") -> str:
    resp = env["client"].post("/api/v1/scans/upload", files={"file": (name, data, "image/png")})
    assert resp.status_code == 201, resp.text
    scan_id = resp.json()["scan_id"]
    env["created"].append(scan_id)
    return scan_id


def test_9_api_persistence_idempotency_history_and_deletion(qr_env):
    env, client = qr_env, qr_env["client"]
    db = get_database()
    image = canvas([(20, 20, qr_img("https://paypa1.com/signin")), (20, 500, qr_img("WIFI:T:WPA;S:CafeNet;P:hunter2-secret;;")),
                    (480, 20, qr_img("https://paypa1.com/signin"))])
    scan_id = upload(env, png(image), name="cafe-poster.png")
    fdoc = db["scan_files"].find_one({"scan_id": scan_id}, {"_id": False})
    original = resolve_safe_storage_path(env["storage"], fdoc["relative_storage_path"])
    sha_before = compute_sha256_file(original)
    scan_before = db["scans"].find_one({"scan_id": scan_id}, {"_id": False})

    assert client.get(f"/api/v1/scans/{scan_id}/qr-analysis").json() == {"scan_id": scan_id, "analysis": None, "history": []}
    first = client.post(f"/api/v1/scans/{scan_id}/qr-analysis")
    assert first.status_code == 200, first.text
    a1 = first.json()
    assert a1["reused_existing"] is False and a1["overall"]["band"] == "High" and len(a1["duplicates"]) == 1
    stored = db["qr_analyses"].find_one({"analysis_id": a1["analysis_id"]})
    assert stored["scan_id"] == scan_id and len(stored["result_fingerprint"]) == 64
    stored_text = json.dumps(stored, default=str, ensure_ascii=False)
    assert "hunter2-secret" not in stored_text, "secrets are never stored"

    again = client.post(f"/api/v1/scans/{scan_id}/qr-analysis").json()
    assert again["reused_existing"] is True and again["analysis_id"] == a1["analysis_id"]
    assert db["qr_analyses"].count_documents({"scan_id": scan_id}) == 1, "deterministic result is not duplicated"

    # A new method version produces a new history entry (simulated by a changed fingerprint input).
    original_version = qr_service.QR_SERVICE_VERSION
    try:
        qr_service.QR_SERVICE_VERSION = "1.0.0-test"
        a2 = client.post(f"/api/v1/scans/{scan_id}/qr-analysis").json()
    finally:
        qr_service.QR_SERVICE_VERSION = original_version
    assert a2["reused_existing"] is False and a2["analysis_id"] != a1["analysis_id"]
    latest = client.get(f"/api/v1/scans/{scan_id}/qr-analysis").json()
    assert [h["analysis_id"] for h in latest["history"]] == [a2["analysis_id"], a1["analysis_id"]]
    assert latest["history"][0]["band"] == "High" and latest["history"][0]["payload_types"] == ["url", "wifi"]
    old = client.get(f"/api/v1/scans/{scan_id}/qr-analyses/{a1['analysis_id']}").json()
    assert old["analysis_id"] == a1["analysis_id"]
    recent = client.get("/api/v1/qr-analyses", params={"limit": 50}).json()
    mine = [i for i in recent["items"] if i["scan_id"] == scan_id]
    assert [i["analysis_id"] for i in mine] == [a2["analysis_id"], a1["analysis_id"]]
    assert mine[0]["original_filename"] == "cafe-poster.png"

    assert compute_sha256_file(original) == sha_before
    assert db["scans"].find_one({"scan_id": scan_id}, {"_id": False}) == scan_before
    assert client.delete(f"/api/v1/scans/{scan_id}").status_code == 200
    assert db["qr_analyses"].count_documents({"scan_id": scan_id}) == 0


def test_10_api_validation_security_and_storage_failure(qr_env, monkeypatch, caplog):
    env, client = qr_env, qr_env["client"]
    db = get_database()
    text_scan = client.post("/api/v1/scans/text", json={"text": "Plain text with no QR code in it at all."}).json()
    env["created"].append(text_scan["scan_id"])
    resp = client.post(f"/api/v1/scans/{text_scan['scan_id']}/qr-analysis")
    assert resp.status_code == 400 and "requires an uploaded image scan" in resp.json()["detail"]
    qr_type_scan = client.post("/api/v1/scans", json={"input_type": "qr"}).json()
    env["created"].append(qr_type_scan["scan_id"])
    assert client.post(f"/api/v1/scans/{qr_type_scan['scan_id']}/qr-analysis").status_code == 400
    assert client.post("/api/v1/scans/phase13-missing/qr-analysis").status_code == 404
    assert client.get("/api/v1/scans/phase13-missing/qr-analysis").status_code == 404
    assert client.post("/api/v1/scans/bad%01id/qr-analysis").status_code == 400
    assert client.post(f"/api/v1/scans/{'x' * 300}/qr-analysis").status_code == 400
    for limit in (0, 51, "x"):
        assert client.get("/api/v1/qr-analyses", params={"limit": limit}).status_code == 422
    caps = client.get("/api/v1/qr/capabilities").json()
    assert caps["methodology"]["version"] == "qr-method-1" and "not a probability" in caps["methodology"]["score_label"]

    scan_id = upload(env, png(canvas([(40, 40, qr_img("https://user:s3cr3tpw@example.org/?token=abc123SECRET"))], (500, 600))))
    assert client.get(f"/api/v1/scans/{scan_id}/qr-analyses/nope").status_code == 404
    assert client.get(f"/api/v1/scans/{scan_id}/qr-analyses/bad%7fid").status_code == 400
    assert client.delete(f"/api/v1/scans/{scan_id}/qr-analysis").status_code == 405

    real_insert = Collection.insert_one

    def failing_insert(self, document, *args, **kwargs):
        if self.name == "qr_analyses":
            real_insert(self, document, *args, **kwargs)  # write lands, acknowledgement lost
            raise PyMongoError("timeout mongodb+srv://user:pw@cluster.example/")
        return real_insert(self, document, *args, **kwargs)

    monkeypatch.setattr(Collection, "insert_one", failing_insert)
    with caplog.at_level(logging.INFO):
        resp = client.post(f"/api/v1/scans/{scan_id}/qr-analysis")
    assert resp.status_code == 500 and resp.json()["detail"] == "The QR analysis could not be stored. Please retry."
    assert db["qr_analyses"].count_documents({"scan_id": scan_id}) == 0, "partial write removed"
    assert "pw@" not in caplog.text and "pw@" not in resp.text
    monkeypatch.setattr(Collection, "insert_one", real_insert)

    ok = client.post(f"/api/v1/scans/{scan_id}/qr-analysis")
    assert ok.status_code == 200
    for leak in (str(env["storage"]), "relative_storage_path", "result_fingerprint", '"_id"', "uploads/",
                 "s3cr3tpw", "abc123SECRET"):
        assert leak not in ok.text, leak
    stored = json.dumps(db["qr_analyses"].find_one({"scan_id": scan_id}), default=str)
    assert "s3cr3tpw" not in stored and "abc123SECRET" not in stored
    for path in (f"/api/v1/scans/{scan_id}/qr-analysis", "/api/v1/qr-analyses"):
        text = client.get(path).text
        assert str(env["storage"]) not in text and "result_fingerprint" not in text and "s3cr3tpw" not in text

    # A stored file that no longer decodes: clean 400, nothing new stored.
    fdoc = db["scan_files"].find_one({"scan_id": scan_id})
    resolve_safe_storage_path(env["storage"], fdoc["relative_storage_path"]).write_bytes(b"\x89PNG\r\n\x1a\ntruncated")
    count = db["qr_analyses"].count_documents({"scan_id": scan_id})
    bad = client.post(f"/api/v1/scans/{scan_id}/qr-analysis")
    assert bad.status_code == 400 and "could not be decoded" in bad.json()["detail"]
    assert db["qr_analyses"].count_documents({"scan_id": scan_id}) == count

    class Other:
        name = "mentora"

    with pytest.raises(ValueError):
        qr_service.execute_qr_analysis(Other(), scan_id)
    with pytest.raises(ValueError):
        qr_service.list_recent_qr_analyses(Other())
