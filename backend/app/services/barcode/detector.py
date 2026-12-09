"""Barcode detection for Phase 12, using zxing-cpp over a fixed set of preprocessing passes.

The decoder runs on several deterministic image variants (original, contrast-enhanced, upscaled,
binarized, sharpened) so that low-contrast, small or noisy symbols can still be read. Results from
all passes are mapped back to original pixel coordinates and merged:

* the same symbol found by several passes (same format and value, overlapping position) is ONE
  detection that lists every pass that found it;
* the same value found at clearly different positions is a separate physical occurrence, and is
  reported as a duplicate group by the service.

Coordinates are in the pixel space of the EXIF-oriented image, which is how browsers display it.
Decoder error messages are never passed through (they contain library source locations); they are
mapped to fixed, documented descriptions.
"""

from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from app.services.barcode.symbology import normalize_decoded

PIPELINE_VERSION = "barcode-pipeline-1"
MAX_IMAGE_PIXELS = 80_000_000  # same ceiling as upload validation
MAX_PROCESSING_SIDE = 4096  # larger images are downscaled for decoding; coordinates are mapped back
UPSCALE_BELOW_SIDE = 800  # small images get an additional 2x upscaled pass
MAX_DETECTIONS = 50
MERGE_IOU = 0.3

# Supported formats plus zxing-cpp format *families* that contain them; never reported as "unsupported".
SUPPORTED_OR_FAMILY_NAMES = frozenset({"EAN-13", "UPC-A", "Code 128", "EAN/UPC", "ISBN"})

ERROR_DESCRIPTIONS = {
    "Checksum": "The symbol was read, but its check digit or check character does not match its data.",
    "Format": "The symbol's structure could not be decoded consistently (damaged, cropped or partially obscured).",
    "Unsupported": "The symbol uses a feature this decoder does not support.",
}


class UnreadableImageError(ValueError):
    """The stored file could not be decoded as an image."""


@dataclass
class Detection:
    format: str
    value: str
    gtin_13: str | None
    raw_format: str
    symbology_identifier: str
    decoder_valid: bool
    decoder_error: str | None
    polygon: list[dict[str, int]]
    bbox: dict[str, int]
    rotation: int
    passes: list[str] = field(default_factory=list)


@dataclass
class UnsupportedSymbol:
    format: str
    polygon: list[dict[str, int]]
    bbox: dict[str, int]


def engine_info() -> dict[str, str]:
    import zxingcpp

    try:
        from importlib.metadata import version

        engine_version = version("zxing-cpp")
    except Exception:  # pragma: no cover - metadata missing in unusual installs
        engine_version = getattr(zxingcpp, "__version__", "unknown")
    return {"name": "zxing-cpp", "version": str(engine_version), "pipeline_version": PIPELINE_VERSION}


def load_oriented_grayscale(raw_bytes: bytes) -> tuple[np.ndarray, int, int, str]:
    """Decode image bytes into an EXIF-oriented grayscale array; raise UnreadableImageError on failure."""
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            image_format = str(img.format or "UNKNOWN").upper()
            img.load()
            oriented = ImageOps.exif_transpose(img)
            gray = oriented.convert("L")
            arr = np.array(gray, dtype=np.uint8)
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise UnreadableImageError(
            f"The stored image could not be decoded ({type(exc).__name__}); it may be corrupted or truncated."
        ) from exc
    height, width = arr.shape[:2]
    if width < 1 or height < 1:
        raise UnreadableImageError("The stored image has zero pixel dimensions.")
    return arr, width, height, image_format


def _passes(base: np.ndarray) -> list[tuple[str, np.ndarray, float]]:
    """Return `(name, image, scale)` variants; coordinates divide by `scale` to map back."""
    h, w = base.shape[:2]
    scale = 1.0
    if max(h, w) > MAX_PROCESSING_SIDE:
        scale = MAX_PROCESSING_SIDE / max(h, w)
        base = cv2.resize(base, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    variants: list[tuple[str, np.ndarray, float]] = [("original", base, scale)]
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    variants.append(("contrast_enhanced", clahe.apply(base), scale))
    if min(base.shape[:2]) < UPSCALE_BELOW_SIDE:
        up = cv2.resize(base, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        variants.append(("upscaled_2x", up, scale * 2.0))
    blurred = cv2.GaussianBlur(base, (3, 3), 0)
    _, binary = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    variants.append(("binarized_otsu", binary, scale))
    denoised = cv2.medianBlur(base, 3)
    sharpened = cv2.addWeighted(denoised, 1.8, cv2.GaussianBlur(denoised, (0, 0), 2.0), -0.8, 0)
    variants.append(("denoised_sharpened", sharpened, scale))
    return variants


def _geometry(position: Any, scale: float, width: int, height: int) -> tuple[list[dict[str, int]], dict[str, int]]:
    pts = []
    for corner in (position.top_left, position.top_right, position.bottom_right, position.bottom_left):
        x = int(round(corner.x / scale))
        y = int(round(corner.y / scale))
        pts.append({"x": min(max(x, 0), width - 1), "y": min(max(y, 0), height - 1)})
    xs = [p["x"] for p in pts]
    ys = [p["y"] for p in pts]
    bbox = {"x": min(xs), "y": min(ys), "width": max(xs) - min(xs) + 1, "height": max(ys) - min(ys) + 1}
    return pts, bbox


def _iou(a: dict[str, int], b: dict[str, int]) -> float:
    ax2, ay2 = a["x"] + a["width"], a["y"] + a["height"]
    bx2, by2 = b["x"] + b["width"], b["y"] + b["height"]
    iw = max(0, min(ax2, bx2) - max(a["x"], b["x"]))
    ih = max(0, min(ay2, by2) - max(a["y"], b["y"]))
    inter = iw * ih
    union = a["width"] * a["height"] + b["width"] * b["height"] - inter
    return inter / union if union > 0 else 0.0


def _center_inside(a: dict[str, int], b: dict[str, int]) -> bool:
    cx, cy = a["x"] + a["width"] / 2, a["y"] + a["height"] / 2
    return b["x"] <= cx <= b["x"] + b["width"] and b["y"] <= cy <= b["y"] + b["height"]


def _same_symbol(a: dict[str, int], b: dict[str, int]) -> bool:
    return _iou(a, b) >= MERGE_IOU or _center_inside(a, b) or _center_inside(b, a)


def _error_type(result: Any) -> str | None:
    err = getattr(result, "error", None)
    if not err:
        return None
    name = getattr(getattr(err, "type", None), "name", None) or "Format"
    return name if name in ERROR_DESCRIPTIONS else "Format"


def detect_barcodes(gray: np.ndarray, *, reader: Any = None) -> dict[str, Any]:
    """Decode supported symbols across all passes; also locate (but never decode) unsupported ones."""
    import zxingcpp

    read = reader or zxingcpp.read_barcodes
    height, width = gray.shape[:2]
    supported = [zxingcpp.BarcodeFormat.EAN13, zxingcpp.BarcodeFormat.UPCA, zxingcpp.BarcodeFormat.Code128]
    detections: list[Detection] = []
    pass_log: list[dict[str, Any]] = []
    truncated = False

    for name, image, scale in _passes(gray):
        found = 0
        for result in read(image, formats=supported, try_rotate=True, try_downscale=True, try_invert=True,
                           return_errors=True):
            raw_format = str(result.format)
            fmt, value, gtin_13 = normalize_decoded(raw_format, result.text or "")
            if fmt is None:
                continue
            found += 1
            polygon, bbox = _geometry(result.position, scale, width, height)
            err_type = _error_type(result)
            decoder_valid = bool(result.valid) and err_type is None
            # Error results with no usable text (e.g. format errors) are kept, but carry no value.
            if not decoder_valid and err_type != "Checksum":
                value, gtin_13 = "", None
            match = next(
                (d for d in detections
                 if d.format == fmt and d.value == value and d.decoder_valid == decoder_valid and _same_symbol(d.bbox, bbox)),
                None,
            )
            if match is not None:
                if name not in match.passes:
                    match.passes.append(name)
                continue
            if len(detections) >= MAX_DETECTIONS:
                truncated = True
                continue
            detections.append(Detection(
                format=fmt, value=value, gtin_13=gtin_13, raw_format=raw_format,
                symbology_identifier=str(result.symbology_identifier or ""), decoder_valid=decoder_valid,
                decoder_error=err_type, polygon=polygon, bbox=bbox,
                rotation=int(getattr(result, "rotation", 0) or 0), passes=[name],
            ))
        pass_log.append({"name": name, "symbols_read": found})

    # A symbol read cleanly in one pass and with errors in another (same place, same format) is the
    # same physical symbol: the clean read wins, the error read is dropped.
    clean = [d for d in detections if d.decoder_valid]
    detections = clean + [
        d for d in detections
        if not d.decoder_valid and not any(c.format == d.format and _same_symbol(c.bbox, d.bbox) for c in clean)
    ]

    unsupported: list[UnsupportedSymbol] = []
    others = [f for f in zxingcpp.barcode_formats_list(zxingcpp.BarcodeFormat.AllReadable)
              if str(f) not in SUPPORTED_OR_FAMILY_NAMES]
    if others:
        _name, base_image, base_scale = _passes(gray)[0]
        for result in read(base_image, formats=others, try_rotate=True, try_downscale=True, try_invert=True):
            if str(result.format) in SUPPORTED_OR_FAMILY_NAMES:
                continue
            polygon, bbox = _geometry(result.position, base_scale, width, height)
            if any(_same_symbol(d.bbox, bbox) for d in detections):
                continue
            if len(unsupported) < MAX_DETECTIONS:
                unsupported.append(UnsupportedSymbol(format=str(result.format), polygon=polygon, bbox=bbox))

    detections.sort(key=lambda d: (d.bbox["y"], d.bbox["x"], d.format, d.value))
    unsupported.sort(key=lambda u: (u.bbox["y"], u.bbox["x"], u.format))
    return {
        "width": width,
        "height": height,
        "detections": detections,
        "unsupported": unsupported,
        "passes": pass_log,
        "truncated": truncated,
    }
