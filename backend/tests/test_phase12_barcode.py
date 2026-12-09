"""Phase 12 Barcode Intelligence & Product Identification tests.

All images are synthetic: generated with zxing-cpp's own writer (Apache-2.0) or with the small EAN-13
renderer below (needed for deliberately wrong check digits, which the writer refuses). The product
catalog is always exercised through `httpx.MockTransport`; an autouse fixture makes any attempt to
reach the live catalog fail the test. Database tests upload into temporary storage, track every
created scan and delete all of its records afterwards; no existing data is read or modified.
"""

import io
import json
import logging

import cv2
import httpx
import numpy as np
from PIL import Image
from pymongo.collection import Collection
from pymongo.errors import PyMongoError
import pytest
import zxingcpp

from app.config import Settings, get_settings
from app.database import get_database
from app.routes import barcode as barcode_route
from app.routes import scans as scans_route
from app.schemas.barcode import BarcodeAnalysis
from app.services import scan_service
from app.services.barcode import (
    CatalogClient,
    UnsupportedScanForBarcodeError,
    build_barcode_analysis,
    clear_catalog_cache,
    gs1_check_digit,
    normalize_decoded,
    parse_catalog_payload,
    validate_symbol,
)
from app.services.barcode import barcode_service
from app.services.barcode.catalog import CATALOG_HOST, USER_AGENT
from app.services.file_processing import compute_sha256_file, resolve_safe_storage_path

EAN = "4006381333931"
UPC = "036000291452"
C128 = "TM-LOT-2026/0042"
QR_SECRET = "https://example.test/qr-payload-should-not-leak"

# ----------------------------------------------------------------------------- synthetic images

_L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
_G = ["0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001", "0001001", "0010111"]
_R = ["1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100", "1001000", "1110100"]
_PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


def render_ean13(digits: str, scale: int = 3, height: int = 120) -> np.ndarray:
    """Render any 13 digits as EAN-13 bars, including a deliberately wrong check digit."""
    d = [int(c) for c in digits]
    bits = "101" + "".join((_L if p == "L" else _G)[d[i + 1]] for i, p in enumerate(_PARITY[d[0]]))
    bits += "01010" + "".join(_R[x] for x in d[7:]) + "101"
    bits = "0" * 12 + bits + "0" * 12
    row = np.array([0 if b == "1" else 255 for b in bits], np.uint8).repeat(scale)
    return np.tile(row, (height, 1))


def symbol(content: str, fmt, scale: int = 3) -> np.ndarray:
    return np.array(zxingcpp.write_barcode_to_image(zxingcpp.create_barcode(content, fmt), scale=scale))


def canvas(items, size=(700, 900)) -> np.ndarray:
    out = np.full(size, 255, np.uint8)
    for y, x, arr in items:
        out[y:y + arr.shape[0], x:x + arr.shape[1]] = arr
    return out


def png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG")
    return buf.getvalue()


def ean_img(scale=3):
    return symbol(EAN, zxingcpp.BarcodeFormat.EAN13, scale)


def upc_img(scale=3):
    return symbol(UPC, zxingcpp.BarcodeFormat.UPCA, scale)


def c128_img(scale=2):
    return symbol(C128, zxingcpp.BarcodeFormat.Code128, scale)


# ----------------------------------------------------------------------------- catalog doubles


def off_found(code, **product):
    body = {"code": code, "status": 1, "status_verbose": "product found",
            "product": {"code": code, "product_name": "Synthetic Test Cereal", "brands": "Example Foods,Example Group",
                        "quantity": "500 g", "categories": "en:breakfast-cereals, Cereals", **product}}
    return httpx.Response(200, json=body)


def off_missing(code):
    return httpx.Response(404, json={"code": code, "status": 0, "status_verbose": "product not found"})


class Recorder:
    """MockTransport handler that records requests and answers from a per-GTIN table."""

    def __init__(self, answers=None, default=None):
        self.answers = answers or {}
        self.default = default
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        gtin = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
        answer = self.answers.get(gtin, self.default)
        if answer is None:
            return off_missing(gtin)
        return answer(request, gtin) if callable(answer) else answer


def client_for(handler, **kwargs) -> CatalogClient:
    return CatalogClient(transport=httpx.MockTransport(handler), **kwargs)


class NoNetworkClient(CatalogClient):
    def lookup(self, gtin_13):  # pragma: no cover - only reached on a test bug
        raise AssertionError(f"Unexpected catalog lookup for {gtin_13}")


@pytest.fixture(autouse=True)
def _no_live_catalog(monkeypatch):
    clear_catalog_cache()
    monkeypatch.setattr(barcode_service, "_catalog_client", lambda cfg: NoNetworkClient())
    yield
    clear_catalog_cache()


def analyze(data: bytes, client: CatalogClient | None = None, **kwargs):
    doc = build_barcode_analysis(data, scan_id="phase12-synthetic", file_id="f", sha256="0" * 64,
                                 integrity_verified=True, client=client or client_for(Recorder()), **kwargs)
    BarcodeAnalysis.model_validate({k: v for k, v in doc.items() if k != "result_fingerprint"})
    return doc


# ----------------------------------------------------------------------------- pure tests


def test_1_valid_ean13_with_catalog_listing():
    rec = Recorder({EAN: lambda req, g: off_found(g)})
    doc = analyze(png(canvas([(40, 60, ean_img())])), client_for(rec))
    assert doc["outcome"] == "all_valid" and len(doc["barcodes"]) == 1
    b = doc["barcodes"][0]
    assert (b["format"], b["value"], b["gtin_13"], b["decode_status"], b["is_valid"]) == ("EAN-13", EAN, EAN, "decoded", True)
    v = b["validation"]
    assert v["checksum_status"] == "valid" and v["checksum_method"] == "gs1_mod10"
    assert v["expected_check_digit"] == v["actual_check_digit"] == 1
    assert b["classification"] == "trade_item"
    # Coordinates: inside the image, around where the symbol was placed.
    box = b["bounding_box"]
    assert 50 <= box["x"] <= 120 and 35 <= box["y"] <= 60 and box["width"] > 200 and len(b["polygon"]) == 4
    # Catalog: only listed fields, unavailable ones named, source link, no invented values.
    cat = b["catalog"]
    assert cat["status"] == "found" and cat["source"] == "Open Food Facts"
    assert cat["product"]["product_name"] == "Synthetic Test Cereal"
    assert cat["product"]["brands"] == ["Example Foods", "Example Group"]
    assert cat["product"]["categories"] == ["breakfast cereals", "Cereals"]
    assert set(cat["unavailable_fields"]) == {"generic_name", "countries"}
    assert cat["source_url"] == f"https://world.openfoodfacts.org/product/{EAN}"
    assert "does not verify" in doc["catalog_notice"]
    # Request: fixed HTTPS host, the validated number only, generic user agent.
    (req,) = rec.requests
    assert req.url.scheme == "https" and req.url.host == CATALOG_HOST and req.url.path == f"/api/v2/product/{EAN}.json"
    assert req.headers["User-Agent"] == USER_AGENT and "@" not in USER_AGENT


def test_2_valid_upca_is_reported_as_12_digits_and_looked_up_as_gtin13():
    rec = Recorder()
    doc = analyze(png(canvas([(40, 40, upc_img())])), client_for(rec))
    (b,) = doc["barcodes"]
    assert (b["format"], b["value"], b["gtin_13"], b["is_valid"]) == ("UPC-A", UPC, "0" + UPC, True)
    assert b["validation"]["expected_check_digit"] == 2 and b["validation"]["checksum_status"] == "valid"
    assert [r.url.path for r in rec.requests] == [f"/api/v2/product/0{UPC}.json"]
    assert b["catalog"]["status"] == "not_found" and b["catalog"]["product"] is None
    assert normalize_decoded("EAN-13", "0" + UPC) == ("UPC-A", UPC, "0" + UPC)
    assert normalize_decoded("UPC-A", UPC) == ("UPC-A", UPC, "0" + UPC)
    assert normalize_decoded("EAN-13", EAN) == ("EAN-13", EAN, EAN)


def test_3_valid_code128_without_any_catalog_dependency():
    doc = analyze(png(canvas([(40, 40, c128_img())])), NoNetworkClient())
    (b,) = doc["barcodes"]
    assert (b["format"], b["value"], b["is_valid"], b["gtin_13"]) == ("Code 128", C128, True, None)
    assert b["validation"]["checksum_method"] == "code128_mod103_decoder_verified"
    assert "not recomputed" in b["validation"]["explanation"]
    assert b["catalog"]["status"] == "not_applicable" and b["classification"] == "not_gtin"
    # Still fully supported when the catalog is disabled or unreachable.
    for client in (CatalogClient(enabled=False), client_for(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x")))):
        assert analyze(png(canvas([(40, 40, c128_img())])), client)["barcodes"][0]["is_valid"] is True


def test_4_invalid_checksums_are_never_reported_valid(monkeypatch):
    assert gs1_check_digit(EAN[:-1]) == 1 and gs1_check_digit(UPC[:-1]) == 2
    bad = validate_symbol("EAN-13", EAN[:-1] + "2", decoder_valid=True)
    assert bad["checksum_status"] == "invalid" and bad["expected_check_digit"] == 1 and bad["actual_check_digit"] == 2
    for value, fmt in (("400638133393", "EAN-13"), ("40063813339a1", "EAN-13"), ("٤٠٠٦٣٨١٣٣٣٩٣١", "EAN-13"),
                       ("03600029145", "UPC-A"), ("036000291453", "UPC-A")):
        assert validate_symbol(fmt, value, decoder_valid=True)["checksum_status"] == "invalid", value
    assert validate_symbol("Code 128", "ABC", decoder_valid=False)["checksum_status"] == "invalid"
    assert validate_symbol("Code 128", "", decoder_valid=True)["structure_valid"] is False

    # A printed symbol with a wrong check digit: located, value shown, marked invalid, never looked up.
    doc = analyze(png(canvas([(40, 40, render_ean13(EAN[:-1] + "2"))])), NoNetworkClient())
    (b,) = doc["barcodes"]
    assert b["decode_status"] == "checksum_failed" and b["is_valid"] is False and b["gtin_13"] is None
    assert b["validation"]["checksum_status"] == "invalid" and b["catalog"]["status"] == "not_applicable"
    assert doc["outcome"] == "none_valid" and doc["summary"]["valid_count"] == 0

    # Even if a decoder wrongly accepts a bad number, the independent recomputation rejects it.
    real_read = zxingcpp.read_barcodes

    class Lying:
        def __init__(self, r):
            self._r = r

        def __getattr__(self, name):
            return getattr(self._r, name)

        text = EAN[:-1] + "7"
        valid = True
        error = None

    def lying_reader(image, **kwargs):
        return [Lying(r) for r in real_read(image, **kwargs)]

    doc = analyze(png(canvas([(40, 40, ean_img())])), NoNetworkClient(), reader=lying_reader)
    b = doc["barcodes"][0]
    assert b["decode_status"] == "decoded" and b["is_valid"] is False and b["validation"]["checksum_status"] == "invalid"


def test_5_unreadable_unsupported_and_corrupt_images():
    noise = (np.random.default_rng(3).random((400, 500)) * 255).astype(np.uint8)
    doc = analyze(png(noise), NoNetworkClient())
    assert doc["outcome"] == "none_found" and doc["barcodes"] == [] and "could be read" in doc["message"]

    blurred = cv2.GaussianBlur(canvas([(40, 40, symbol(EAN, zxingcpp.BarcodeFormat.EAN13, 2))]), (0, 0), 3.0)
    assert analyze(png(blurred), NoNetworkClient())["outcome"] == "none_found"

    qr = canvas([(40, 40, symbol(QR_SECRET, zxingcpp.BarcodeFormat.QRCode, 6))])
    doc = analyze(png(qr), NoNetworkClient())
    assert doc["outcome"] == "unsupported_only" and [u["format"] for u in doc["unsupported_symbols"]] == ["QR Code"]
    assert QR_SECRET not in json.dumps(doc, default=str), "unsupported symbol content is never decoded or stored"

    for data in (b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, b"not an image", b""):
        with pytest.raises(UnsupportedScanForBarcodeError):
            analyze(data, NoNetworkClient())

    # A symbol that is located but cannot be decoded carries no value and no check result.
    real_read = zxingcpp.read_barcodes

    class Broken:
        def __init__(self, r):
            self._r = r

        def __getattr__(self, name):
            return getattr(self._r, name)

        text = "garbage"
        valid = False

        class error:
            class type:
                name = "Format"

    doc = analyze(png(canvas([(40, 40, ean_img())])), NoNetworkClient(),
                  reader=lambda image, **kw: [Broken(r) for r in real_read(image, **kw)])
    (b,) = doc["barcodes"]
    assert b["decode_status"] == "unreadable" and b["value"] is None and b["validation"]["checksum_status"] == "not_evaluated"
    dumped = json.dumps(doc, default=str)
    assert "garbage" not in dumped and ".cpp" not in dumped, "decoder internals never leak"


def test_6_multiple_barcodes_duplicates_and_preprocessing():
    rec = Recorder()
    image = canvas([(20, 20, ean_img()), (250, 20, upc_img()), (250, 450, ean_img()), (480, 20, c128_img())])
    doc = analyze(png(image), client_for(rec))
    got = [(b["format"], b["value"]) for b in doc["barcodes"]]
    assert got == [("EAN-13", EAN), ("UPC-A", UPC), ("EAN-13", EAN), ("Code 128", C128)], got
    assert doc["summary"]["total_detected"] == 4 and doc["summary"]["unique_values"] == 3
    # Five passes read every symbol, but each physical symbol is reported exactly once.
    assert all(len(b["detected_in_passes"]) >= 2 for b in doc["barcodes"])
    (dup,) = doc["duplicates"]
    assert dup["value"] == EAN and dup["count"] == 2 and "not as a sign of tampering" in dup["note"]
    assert {b["barcode_id"] for b in doc["barcodes"] if b["duplicate_group_id"] == dup["group_id"]} == set(dup["barcode_ids"])
    boxes = [b["bounding_box"] for b in doc["barcodes"] if b["duplicate_group_id"]]
    assert abs(boxes[0]["x"] - boxes[1]["x"]) > 300, "duplicates are at different positions"
    # One catalog request per distinct number.
    assert sorted(r.url.path for r in rec.requests) == sorted([f"/api/v2/product/{EAN}.json", f"/api/v2/product/0{UPC}.json"])

    # Difficult scans: very low contrast + noise is recovered only by preprocessing passes.
    base = symbol(EAN, zxingcpp.BarcodeFormat.EAN13, 2).astype(float)
    hard = np.clip(base * 0.15 + 110 + np.random.default_rng(5).normal(0, 10, base.shape), 0, 255).astype(np.uint8)
    doc = analyze(png(hard), client_for(Recorder()))
    (b,) = doc["barcodes"]
    assert b["value"] == EAN and b["is_valid"] and "original" not in b["detected_in_passes"]
    assert {p["name"] for p in doc["preprocessing_passes"]} >= {"original", "contrast_enhanced", "binarized_otsu"}


def test_7_catalog_unknown_timeout_failures_cache_and_sanitizing():
    calls = {"n": 0}

    def timeout(request):
        calls["n"] += 1
        raise httpx.ReadTimeout("timed out", request=request)

    c = client_for(timeout, timeout_seconds=1.5)
    assert c.lookup(EAN)["status"] == "timeout" and c.lookup(EAN)["status"] == "timeout"
    assert calls["n"] == 2, "timeouts are never cached"
    assert "1.5 seconds" in c.lookup(EAN)["message"]

    def respond(resp):
        return lambda request: resp

    cases = {
        "connect": (lambda r: (_ for _ in ()).throw(httpx.ConnectError("dns fail"))),
        "500": respond(httpx.Response(500, text="boom")),
        "429": respond(httpx.Response(429)),
        "redirect": respond(httpx.Response(301, headers={"Location": "https://attacker.example/x"})),
        "bad json": respond(httpx.Response(200, content=b"<html>not json</html>")),
        "oversized": respond(httpx.Response(200, content=b'{"status":1,"product":{"product_name":"' + b"a" * 600_000 + b'"}}')),
        "wrong code": respond(off_found("5901234123457")),
        "not a dict": respond(httpx.Response(200, json=["x"])),
    }
    for name, handler in cases.items():
        clear_catalog_cache()
        seen = []
        result = client_for(lambda r, h=handler, log=seen: (log.append(r), h(r))[1]).lookup(EAN)
        assert result["status"] == "error" and result["product"] is None, name
        assert len(seen) == 1, f"{name}: no retries or followed redirects"
        assert "attacker" not in json.dumps(result, default=str)

    clear_catalog_cache()
    rec = Recorder()
    c = client_for(rec)
    assert c.lookup(EAN)["status"] == "not_found" and c.lookup(EAN)["from_cache"] is True and len(rec.requests) == 1
    # A listing without name or brand is treated as not found (nothing is invented).
    assert parse_catalog_payload(EAN, {"status": 1, "product": {"code": EAN, "quantity": "1 l"}})["status"] == "not_found"

    clear_catalog_cache()
    hostile = Recorder({EAN: lambda req, g: off_found(g, product_name="  Bad\x00\x1bName <script>x</script>  ",
                                                       image_url="https://tracker.example/p.png", brands=["A", 5, None])})
    found = client_for(hostile).lookup(EAN)
    assert found["status"] == "found" and found["product"]["product_name"] == "Bad Name <script>x</script>"
    assert found["product"]["brands"] == ["A"] and "tracker" not in json.dumps(found, default=str)
    assert client_for(hostile).lookup(EAN)["from_cache"] is True and len(hostile.requests) == 1

    disabled = Recorder()
    assert client_for(disabled, enabled=False).lookup(EAN)["status"] == "disabled" and disabled.requests == []
    assert client_for(disabled).lookup("12345")["status"] == "not_applicable" and disabled.requests == []

    # A catalog failure never affects decoding or validation.
    clear_catalog_cache()
    doc = analyze(png(canvas([(40, 40, ean_img())])), client_for(timeout))
    assert doc["barcodes"][0]["is_valid"] is True and doc["barcodes"][0]["catalog"]["status"] == "timeout"
    assert any("catalog lookup failed" in w for w in doc["warnings"])


# ----------------------------------------------------------------------------- API / MongoDB (isolated)


@pytest.fixture()
def barcode_env(tmp_path, monkeypatch, client):
    storage = tmp_path / "phase12_storage"
    custom = Settings(storage_dir=storage)
    for module in (scans_route, scan_service, barcode_route):
        monkeypatch.setattr(module, "get_settings", lambda: custom)
    created: list[str] = []
    env = {"client": client, "storage": storage, "settings": custom, "created": created}
    yield env
    db = get_database()  # the TestClient lifespan may have closed the earlier client
    assert db.name == "trustmatrix"
    for scan_id in created:
        scan_service.delete_scan(db, scan_id, storage_root=storage)
    if created:
        db["barcode_analyses"].delete_many({"scan_id": {"$in": created}})
        assert db["barcode_analyses"].count_documents({"scan_id": {"$in": created}}) == 0
    get_settings.cache_clear()


def upload(env, data: bytes, name="label.png") -> str:
    resp = env["client"].post("/api/v1/scans/upload", files={"file": (name, data, "image/png")})
    assert resp.status_code == 201, resp.text
    scan_id = resp.json()["scan_id"]
    env["created"].append(scan_id)
    return scan_id


def use_catalog(monkeypatch, handler):
    monkeypatch.setattr(barcode_service, "_catalog_client", lambda cfg: client_for(handler))


def state(db, scan_id):
    return (db["scans"].find_one({"scan_id": scan_id}, {"_id": False}),
            db["scan_files"].find_one({"scan_id": scan_id}, {"_id": False}),
            {name: db[name].count_documents({"scan_id": scan_id})
             for name in ("evidence", "detection_results", "reports", "qr_analyses", "ocr_results")})


def test_8_mongodb_persistence_idempotency_history_and_cascade(barcode_env, monkeypatch):
    env, client = barcode_env, barcode_env["client"]
    db = get_database()
    scan_id = upload(env, png(canvas([(20, 20, ean_img()), (250, 20, upc_img()), (250, 450, ean_img())])),
                     name="product-label.png")
    fdoc = db["scan_files"].find_one({"scan_id": scan_id}, {"_id": False})
    original_path = resolve_safe_storage_path(env["storage"], fdoc["relative_storage_path"])
    sha_before, before = compute_sha256_file(original_path), state(db, scan_id)

    assert client.get(f"/api/v1/scans/{scan_id}/barcode-analysis").json() == {"scan_id": scan_id, "analysis": None, "history": []}

    use_catalog(monkeypatch, Recorder())
    first = client.post(f"/api/v1/scans/{scan_id}/barcode-analysis")
    assert first.status_code == 200, first.text
    a1 = first.json()
    assert a1["reused_existing"] is False and a1["summary"]["total_detected"] == 3 and len(a1["duplicates"]) == 1
    stored = db["barcode_analyses"].find_one({"analysis_id": a1["analysis_id"]})
    assert stored["scan_id"] == scan_id and len(stored["result_fingerprint"]) == 64 and stored["input"]["sha256"] == sha_before

    # Same input and same catalog outcome: no duplicate record.
    again = client.post(f"/api/v1/scans/{scan_id}/barcode-analysis").json()
    assert again["reused_existing"] is True and again["analysis_id"] == a1["analysis_id"]
    assert db["barcode_analyses"].count_documents({"scan_id": scan_id}) == 1

    # The catalog now lists the EAN: a new history entry records the changed outcome.
    clear_catalog_cache()
    use_catalog(monkeypatch, Recorder({EAN: lambda req, g: off_found(g)}))
    a2 = client.post(f"/api/v1/scans/{scan_id}/barcode-analysis").json()
    assert a2["reused_existing"] is False and a2["analysis_id"] != a1["analysis_id"]
    assert db["barcode_analyses"].count_documents({"scan_id": scan_id}) == 2

    latest = client.get(f"/api/v1/scans/{scan_id}/barcode-analysis").json()
    assert latest["analysis"]["analysis_id"] == a2["analysis_id"]
    assert [h["analysis_id"] for h in latest["history"]] == [a2["analysis_id"], a1["analysis_id"]]
    assert latest["history"][0]["formats"] == ["EAN-13", "UPC-A"]
    old = client.get(f"/api/v1/scans/{scan_id}/barcode-analyses/{a1['analysis_id']}").json()
    assert old["analysis_id"] == a1["analysis_id"] and {b["catalog"]["status"] for b in old["barcodes"]} == {"not_found"}

    recent = client.get("/api/v1/barcode-analyses", params={"limit": 50}).json()
    mine = [i for i in recent["items"] if i["scan_id"] == scan_id]
    assert [i["analysis_id"] for i in mine] == [a2["analysis_id"], a1["analysis_id"]]
    assert mine[0]["original_filename"] == "product-label.png"

    # Read-only with respect to the upload and every other phase's records.
    assert compute_sha256_file(original_path) == sha_before and state(db, scan_id) == before

    # Deleting the scan removes its barcode analyses.
    assert client.delete(f"/api/v1/scans/{scan_id}").status_code == 200
    assert db["barcode_analyses"].count_documents({"scan_id": scan_id}) == 0


def test_9_api_validation(barcode_env):
    env, client = barcode_env, barcode_env["client"]
    text_scan = client.post("/api/v1/scans/text", json={"text": "Plain text with no barcode in it at all."}).json()
    env["created"].append(text_scan["scan_id"])
    resp = client.post(f"/api/v1/scans/{text_scan['scan_id']}/barcode-analysis")
    assert resp.status_code == 400 and "requires an uploaded image scan" in resp.json()["detail"]
    qr_scan = client.post("/api/v1/scans", json={"input_type": "barcode"}).json()
    env["created"].append(qr_scan["scan_id"])
    assert client.post(f"/api/v1/scans/{qr_scan['scan_id']}/barcode-analysis").status_code == 400

    assert client.post("/api/v1/scans/phase12-missing-scan/barcode-analysis").status_code == 404
    assert client.get("/api/v1/scans/phase12-missing-scan/barcode-analysis").status_code == 404
    assert client.post("/api/v1/scans/bad%01id/barcode-analysis").status_code == 400
    assert client.post(f"/api/v1/scans/{'x' * 300}/barcode-analysis").status_code == 400
    scan_id = upload(env, png(canvas([(40, 40, c128_img())])))
    assert client.get(f"/api/v1/scans/{scan_id}/barcode-analyses/nope").status_code == 404
    assert client.get(f"/api/v1/scans/{scan_id}/barcode-analyses/bad%7fid").status_code == 400
    for limit in (0, 51, "x"):
        assert client.get("/api/v1/barcode-analyses", params={"limit": limit}).status_code == 422
    assert client.delete(f"/api/v1/scans/{scan_id}/barcode-analysis").status_code == 405

    caps = client.get("/api/v1/barcode/capabilities").json()
    assert caps["supported_formats"] == ["EAN-13", "UPC-A", "Code 128"] and caps["engine"]["name"] == "zxing-cpp"
    assert caps["catalog"]["source"] == "Open Food Facts" and caps["catalog"]["applies_to"] == ["EAN-13", "UPC-A"]

    # Code 128 works end to end with no catalog involvement (NoNetworkClient would fail the test).
    ok = client.post(f"/api/v1/scans/{scan_id}/barcode-analysis").json()
    assert ok["barcodes"][0]["value"] == C128 and ok["barcodes"][0]["catalog"]["status"] == "not_applicable"

    # Over-size uploads are rejected by the shared upload limit before any analysis.
    small = Settings(storage_dir=env["storage"], max_upload_size_mb=1)
    import app.routes.scans as sr
    original = sr.get_settings
    sr.get_settings = lambda: small
    try:
        big = np.random.default_rng(1).integers(0, 255, (1200, 1200), dtype=np.uint8)
        assert client.post("/api/v1/scans/upload", files={"file": ("big.png", png(big), "image/png")}).status_code == 413
    finally:
        sr.get_settings = original


def test_10_security_storage_failure_and_corrupted_files(barcode_env, monkeypatch, caplog):
    env, client = barcode_env, barcode_env["client"]
    db = get_database()
    scan_id = upload(env, png(canvas([(40, 40, ean_img())])))
    use_catalog(monkeypatch, Recorder())
    real_insert = Collection.insert_one

    def failing_insert(self, document, *args, **kwargs):
        if self.name == "barcode_analyses":
            real_insert(self, document, *args, **kwargs)  # write lands, acknowledgement lost
            raise PyMongoError("timeout mongodb+srv://user:pw@cluster.example/")
        return real_insert(self, document, *args, **kwargs)

    monkeypatch.setattr(Collection, "insert_one", failing_insert)
    with caplog.at_level(logging.INFO):
        resp = client.post(f"/api/v1/scans/{scan_id}/barcode-analysis")
    assert resp.status_code == 500 and resp.json()["detail"] == "The barcode analysis could not be stored. Please retry."
    assert db["barcode_analyses"].count_documents({"scan_id": scan_id}) == 0, "partial write removed"
    assert "pw@" not in caplog.text and "pw@" not in resp.text
    monkeypatch.setattr(Collection, "insert_one", real_insert)

    ok = client.post(f"/api/v1/scans/{scan_id}/barcode-analysis")
    body = ok.text
    for leak in (str(env["storage"]), "relative_storage_path", "result_fingerprint", '"_id"', "uploads/"):
        assert leak not in body, leak
    for path in (f"/api/v1/scans/{scan_id}/barcode-analysis", "/api/v1/barcode-analyses"):
        text = client.get(path).text
        assert str(env["storage"]) not in text and "result_fingerprint" not in text and '"_id"' not in text

    # A stored file that no longer decodes: clean 400, nothing stored, integrity mismatch never crashes.
    fdoc = db["scan_files"].find_one({"scan_id": scan_id})
    resolve_safe_storage_path(env["storage"], fdoc["relative_storage_path"]).write_bytes(b"\x89PNG\r\n\x1a\ntruncated")
    count = db["barcode_analyses"].count_documents({"scan_id": scan_id})
    bad = client.post(f"/api/v1/scans/{scan_id}/barcode-analysis")
    assert bad.status_code == 400 and "could not be decoded" in bad.json()["detail"]
    assert db["barcode_analyses"].count_documents({"scan_id": scan_id}) == count

    # Database isolation guard.
    class Other:
        name = "mentora"

    with pytest.raises(ValueError):
        barcode_service.execute_barcode_analysis(Other(), scan_id)
    with pytest.raises(ValueError):
        barcode_service.list_recent_barcode_analyses(Other())
