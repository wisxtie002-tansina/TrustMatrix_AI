"""Product catalog lookup for Phase 12 (Open Food Facts), kept separate from barcode decoding.

Safety rules:

* Only a checksum-valid 13-digit GTIN is ever sent, inside a fixed HTTPS URL on one allowlisted host;
  no user-controlled text reaches the request. TLS certificate verification stays enabled and
  redirects are not followed.
* Responses are size-bounded and parsed from an allowlist of fields. Text is cleaned and truncated.
  Nothing is inferred or filled in: a field the catalog does not provide is listed as unavailable.
* Open Food Facts is a community-maintained open database. A listing shows what contributors recorded
  for that number; it does not verify the physical product, the brand owner or authenticity.
* Only definitive answers are cached (found: 24 h, not listed: 1 h). Timeouts, network failures and
  invalid responses are never cached, so a later request retries.
"""

import json
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

import httpx

CATALOG_SOURCE = "Open Food Facts"
CATALOG_HOST = "world.openfoodfacts.org"
CATALOG_API_URL = "https://world.openfoodfacts.org/api/v2/product/{gtin}.json"
CATALOG_PRODUCT_URL = "https://world.openfoodfacts.org/product/{gtin}"
CATALOG_FIELDS = "code,product_name,generic_name,brands,quantity,categories,countries"
USER_AGENT = "TrustMatrixAI/1.0 (barcode-catalog-lookup)"
MAX_RESPONSE_BYTES = 512 * 1024
MAX_TEXT_LENGTH = 200
MAX_LIST_ITEMS = 5
FOUND_TTL_SECONDS = 24 * 3600
NOT_FOUND_TTL_SECONDS = 3600
CACHE_MAX_ENTRIES = 1024
CATALOG_NOTICE = (
    "Catalog data comes from Open Food Facts, a community-maintained open database. A listing shows what "
    "contributors recorded for this number; it does not verify the physical product, its manufacturer or "
    "its authenticity. A missing listing does not mean a product is counterfeit."
)

# Public field name -> catalog field name
FIELD_MAP = (
    ("product_name", "product_name"),
    ("generic_name", "generic_name"),
    ("brands", "brands"),
    ("quantity", "quantity"),
    ("categories", "categories"),
    ("countries", "countries"),
)
LIST_FIELDS = frozenset({"brands", "categories", "countries"})

STATUS_FOUND = "found"
STATUS_NOT_FOUND = "not_found"
STATUS_TIMEOUT = "timeout"
STATUS_ERROR = "error"
STATUS_DISABLED = "disabled"
STATUS_NOT_APPLICABLE = "not_applicable"
STATUS_SKIPPED = "skipped"

_GTIN_RE = re.compile(r"^[0-9]{13}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_LANG_TAG_RE = re.compile(r"^[a-z]{2}:")
_cache: "OrderedDict[str, tuple[float, dict[str, Any]]]" = OrderedDict()
_cache_lock = threading.Lock()


def clear_catalog_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _cache_get(gtin: str) -> dict[str, Any] | None:
    with _cache_lock:
        entry = _cache.get(gtin)
        if entry is None:
            return None
        expires, value = entry
        if time.monotonic() >= expires:
            _cache.pop(gtin, None)
            return None
        _cache.move_to_end(gtin)
        return dict(value)


def _cache_put(gtin: str, value: dict[str, Any], ttl: float) -> None:
    with _cache_lock:
        _cache[gtin] = (time.monotonic() + ttl, dict(value))
        _cache.move_to_end(gtin)
        while len(_cache) > CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(_CONTROL_RE.sub(" ", value).split())
    if not text:
        return None
    return text[:MAX_TEXT_LENGTH]


def _clean_list(value: Any) -> list[str] | None:
    if isinstance(value, list):
        parts = value
    elif isinstance(value, str):
        parts = value.split(",")
    else:
        return None
    items: list[str] = []
    for part in parts:
        cleaned = _clean_text(part)
        if cleaned and _LANG_TAG_RE.match(cleaned):  # taxonomy tags such as "en:breakfast-cereals"
            cleaned = _clean_text(cleaned[3:].replace("-", " "))
        if cleaned and cleaned not in items:
            items.append(cleaned)
        if len(items) >= MAX_LIST_ITEMS:
            break
    return items or None


def _result(status: str, gtin: str | None, *, message: str, product: dict[str, Any] | None = None,
            unavailable: list[str] | None = None, from_cache: bool = False) -> dict[str, Any]:
    return {
        "status": status,
        "source": CATALOG_SOURCE,
        "gtin_13": gtin,
        "product": product,
        "unavailable_fields": unavailable or [],
        "source_url": CATALOG_PRODUCT_URL.format(gtin=gtin) if status == STATUS_FOUND and gtin else None,
        "message": message,
        "retrieved_at": datetime.now(timezone.utc),
        "from_cache": from_cache,
    }


def not_applicable(reason: str) -> dict[str, Any]:
    """A lookup that was deliberately not made (unsupported format, invalid checksum, special range)."""
    out = _result(STATUS_NOT_APPLICABLE, None, message=reason)
    out["retrieved_at"] = None
    return out


def parse_catalog_payload(gtin: str, payload: Any) -> dict[str, Any]:
    """Convert an Open Food Facts v2 payload into a found / not_found / error result (no inference)."""
    if not isinstance(payload, dict):
        return _result(STATUS_ERROR, gtin, message="The catalog returned an unexpected response format.")
    status = payload.get("status")
    product = payload.get("product")
    if status in (0, "0") or (status in (1, "1") and not isinstance(product, dict)):
        return _result(STATUS_NOT_FOUND, gtin, message=f"No {CATALOG_SOURCE} listing exists for this number.")
    if status not in (1, "1") or not isinstance(product, dict):
        return _result(STATUS_ERROR, gtin, message="The catalog returned an unexpected response format.")
    listed_code = str(product.get("code") or payload.get("code") or "")
    if listed_code and listed_code.lstrip("0") != gtin.lstrip("0"):
        return _result(STATUS_ERROR, gtin, message="The catalog response referred to a different number and was discarded.")
    fields: dict[str, Any] = {}
    unavailable: list[str] = []
    for public, source in FIELD_MAP:
        value = _clean_list(product.get(source)) if public in LIST_FIELDS else _clean_text(product.get(source))
        if value:
            fields[public] = value
        else:
            unavailable.append(public)
    if "product_name" not in fields and "brands" not in fields:
        return _result(STATUS_NOT_FOUND, gtin,
                       message=f"A {CATALOG_SOURCE} entry exists for this number but lists no product name or brand.",
                       unavailable=unavailable)
    return _result(STATUS_FOUND, gtin, message=f"Listed in {CATALOG_SOURCE}.", product=fields, unavailable=unavailable)


class CatalogClient:
    """Open Food Facts client with bounded timeouts, size limits and a shared in-process cache."""

    def __init__(self, *, timeout_seconds: float = 4.0, enabled: bool = True,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.timeout_seconds = timeout_seconds
        self.enabled = enabled
        self._transport = transport

    def lookup(self, gtin_13: str) -> dict[str, Any]:
        if not self.enabled:
            out = _result(STATUS_DISABLED, gtin_13, message="Product catalog lookup is disabled in this deployment.")
            out["retrieved_at"] = None
            return out
        if not isinstance(gtin_13, str) or not _GTIN_RE.fullmatch(gtin_13):
            return not_applicable("Catalog lookup requires a valid 13-digit GTIN.")
        cached = _cache_get(gtin_13)
        if cached is not None:
            cached["from_cache"] = True
            return cached
        result = self._fetch(gtin_13)
        if result["status"] == STATUS_FOUND:
            _cache_put(gtin_13, result, FOUND_TTL_SECONDS)
        elif result["status"] == STATUS_NOT_FOUND:
            _cache_put(gtin_13, result, NOT_FOUND_TTL_SECONDS)
        return result

    def _fetch(self, gtin_13: str) -> dict[str, Any]:
        url = CATALOG_API_URL.format(gtin=gtin_13)
        try:
            with httpx.Client(
                timeout=httpx.Timeout(self.timeout_seconds),
                follow_redirects=False,
                verify=True,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                transport=self._transport,
            ) as client:
                with client.stream("GET", url, params={"fields": CATALOG_FIELDS}) as response:
                    if response.url.host != CATALOG_HOST:
                        return _result(STATUS_ERROR, gtin_13, message="The catalog response came from an unexpected host.")
                    if response.status_code == 404:
                        body = self._read_bounded(response)
                        if body is None:
                            return _result(STATUS_ERROR, gtin_13, message="The catalog response was too large and was discarded.")
                        try:
                            return parse_catalog_payload(gtin_13, json.loads(body))
                        except ValueError:
                            return _result(STATUS_NOT_FOUND, gtin_13, message=f"No {CATALOG_SOURCE} listing exists for this number.")
                    if response.status_code == 429:
                        return _result(STATUS_ERROR, gtin_13, message="The catalog is rate-limiting requests. Try again later.")
                    if response.status_code != 200:
                        return _result(STATUS_ERROR, gtin_13,
                                       message=f"The catalog service returned HTTP {response.status_code}.")
                    body = self._read_bounded(response)
                    if body is None:
                        return _result(STATUS_ERROR, gtin_13, message="The catalog response was too large and was discarded.")
                    try:
                        payload = json.loads(body)
                    except ValueError:
                        return _result(STATUS_ERROR, gtin_13, message="The catalog returned a response that is not valid JSON.")
                    return parse_catalog_payload(gtin_13, payload)
        except httpx.TimeoutException:
            return _result(STATUS_TIMEOUT, gtin_13,
                           message=f"The catalog did not respond within {self.timeout_seconds:g} seconds.")
        except httpx.HTTPError as exc:
            return _result(STATUS_ERROR, gtin_13,
                           message=f"The catalog could not be reached ({type(exc).__name__}).")

    @staticmethod
    def _read_bounded(response: httpx.Response) -> bytes | None:
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                return None
            chunks.append(chunk)
        return b"".join(chunks)
