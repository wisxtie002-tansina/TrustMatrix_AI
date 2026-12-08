"""Interpolation / resampling periodicity detection via 2nd-difference linear prediction and 2D FFT."""

from io import BytesIO
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.services.image_forensics.evidence_builder import build_image_evidence

MAX_CROP_SIDE = 768
# Classic 4-neighbor linear interpolation residual filter: r = I(x,y) - 0.25*(N+S+E+W)
INTERP_RESIDUAL_KERNEL = np.array(
    [
        [0.0, -0.25, 0.0],
        [-0.25, 1.0, -0.25],
        [0.0, -0.25, 0.0],
    ],
    dtype=np.float32,
)
JPEG_HARMONIC_FREQS = (0.125, 0.25, 0.375, 0.50)


def _compute_spectrum_stats(gray_patch: np.ndarray) -> dict[str, Any]:
    """Compute Hanning-windowed 2D FFT magnitude of the linear-prediction p-map and separate JPEG 8x8 peaks."""
    h, w = gray_patch.shape[:2]
    residual = cv2.filter2D(
        gray_patch, cv2.CV_32F, INTERP_RESIDUAL_KERNEL, borderType=cv2.BORDER_REFLECT_101
    )
    med = float(np.median(residual))
    mad_sigma = float(np.median(np.abs(residual - med))) * 1.4826
    denom = max(1e-2, 2.0 * (mad_sigma ** 2))
    p_map = np.exp(-((residual ** 2) / denom)).astype(np.float32)
    p_centered = p_map - float(p_map.mean())

    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    spectrum = np.fft.fftshift(np.fft.fft2(p_centered * win))
    mag = np.abs(spectrum).astype(np.float32)

    fy_vec = np.fft.fftshift(np.fft.fftfreq(h))
    fx_vec = np.fft.fftshift(np.fft.fftfreq(w))
    fy = fy_vec[:, None]
    fx = fx_vec[None, :]
    radial = np.sqrt(fx * fx + fy * fy)

    # Exclude DC + low-frequency illumination band (r <= 0.045 cycles/pixel)
    mid_high = radial > 0.045
    harms = np.array(JPEG_HARMONIC_FREQS, dtype=np.float32)
    near_jpeg_x = (np.min(np.abs(np.abs(fx_vec)[:, None] - harms[None, :]), axis=1) < 0.015)[None, :]
    near_jpeg_y = (np.min(np.abs(np.abs(fy_vec)[:, None] - harms[None, :]), axis=1) < 0.015)[:, None]
    # JPEG 8x8 block artifacts sit along exact 1/8 harmonics or axial axis harmonics
    is_jpeg_grid = (
        (near_jpeg_x & (np.abs(fy) < 0.015))
        | (near_jpeg_y & (np.abs(fx) < 0.015))
        | (near_jpeg_x & near_jpeg_y)
    )
    # Exclude exact horizontal/vertical fx=0 or fy=0 axis ridges (caused by image border wrap / UI lines)
    off_axis = (np.abs(fx) >= 0.025) & (np.abs(fy) >= 0.025)

    non_grid_mask = mid_high & (~is_jpeg_grid) & off_axis
    baseline_med = float(np.median(mag[mid_high])) if mid_high.any() else 1.0
    baseline_med = max(baseline_med, 1e-4)

    non_grid_vals = mag[non_grid_mask]
    non_grid_max = float(non_grid_vals.max()) if non_grid_vals.size else 0.0
    non_grid_snr = non_grid_max / baseline_med

    jpeg_vals = mag[mid_high & is_jpeg_grid]
    jpeg_grid_snr = (float(jpeg_vals.max()) / baseline_med) if jpeg_vals.size else 0.0

    # Find top non-grid normalized frequency peak coordinate for explainability
    peak_freq = None
    if non_grid_vals.size:
        masked_mag = np.where(non_grid_mask, mag, 0.0)
        py, px = np.unravel_index(int(np.argmax(masked_mag)), masked_mag.shape)
        peak_freq = [round(float(fx[0, px]), 4), round(float(fy[py, 0]), 4)]

    return {
        "mag": mag,
        "residual_sigma": round(mad_sigma, 4),
        "non_grid_peak_snr": round(non_grid_snr, 3),
        "jpeg_8x8_grid_snr": round(jpeg_grid_snr, 3),
        "peak_normalized_freq": peak_freq,
    }


def analyze_resampling(
    *,
    raw_bytes: bytes,
    scan_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Inspect spatial resampling periodicity without altering original pixel-grid sampling."""
    with Image.open(BytesIO(raw_bytes)) as img:
        detected_format = str(img.format or "UNKNOWN").upper()
        rgb_img = ImageOps.exif_transpose(img).convert("RGB")
        orig_w, orig_h = rgb_img.size

    if orig_w < 96 or orig_h < 96:
        ev = build_image_evidence(
            scan_id=scan_id,
            run_id=run_id,
            category="resampling",
            severity="info",
            title="Image too small for 2D DFT resampling periodicity analysis",
            description=f"Dimensions ({orig_w}×{orig_h}px) are below the 96×96 minimum resolution.",
            observed_value=f"{orig_w}×{orig_h}px",
            expected_context="Frequency-domain resampling peaks require sufficient contiguous spatial samples.",
            reasoning="Small crops lack spectral resolution to separate interpolation harmonics from random noise.",
            limitations="Low-resolution thumbnails cannot yield reliable frequency-domain resampling conclusions.",
            content_location="Full frame",
        )
        return {
            "summary": {
                "status": "inconclusive",
                "method": "interp_residual_2d_fft",
                "visualization_available": False,
                "reason": "Image dimensions are smaller than 96×96 pixels.",
            },
            "visualization_bytes": None,
            "evidence": [ev],
        }

    gray_full = cv2.cvtColor(np.asarray(rgb_img, dtype=np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)

    # Analyze native-resolution center window up to 768x768 (NEVER resize before FFT!)
    cw = min(orig_w, MAX_CROP_SIDE)
    ch = min(orig_h, MAX_CROP_SIDE)
    x0 = (orig_w - cw) // 2
    y0 = (orig_h - ch) // 2
    center_patch = gray_full[y0 : y0 + ch, x0 : x0 + cw]

    # Guard against near-constant synthetic blank images
    if float(center_patch.std()) < 2.0:
        ev = build_image_evidence(
            scan_id=scan_id,
            run_id=run_id,
            category="resampling",
            severity="info",
            title="Resampling analysis inconclusive on flat/solid center region",
            description="Luminance variance in the inspected native-resolution window is near zero.",
            observed_value=f"center_std={float(center_patch.std()):.2f}",
            expected_context="Pixel interpolation traces require textured tonal gradients to evaluate.",
            reasoning="Solid uniform fills yield zero prediction residual variation.",
            limitations="Blank margins or solid backgrounds carry no resampling periodicity signal.",
            content_location=f"Native center window ({cw}×{ch}px)",
        )
        return {
            "summary": {
                "status": "inconclusive",
                "method": "interp_residual_2d_fft",
                "visualization_available": False,
                "reason": "Near-zero luminance variance in native center window.",
            },
            "visualization_bytes": None,
            "evidence": [ev],
        }

    center_stats = _compute_spectrum_stats(center_patch)

    # Check 2x2 quadrants if image >= 256x256 to spot localized spliced/resized inserts
    quadrant_snrs: dict[str, float] = {}
    if orig_w >= 256 and orig_h >= 256:
        hw, hh = min(orig_w // 2, 384), min(orig_h // 2, 384)
        coords = {
            "top_left": (0, 0),
            "top_right": (orig_w - hw, 0),
            "bottom_left": (0, orig_h - hh),
            "bottom_right": (orig_w - hw, orig_h - hh),
        }
        for qname, (qx, qy) in coords.items():
            qpatch = gray_full[qy : qy + hh, qx : qx + hw]
            if float(qpatch.std()) >= 2.0:
                qres = _compute_spectrum_stats(qpatch)
                quadrant_snrs[qname] = qres["non_grid_peak_snr"]

    max_quad_snr = max(quadrant_snrs.values()) if quadrant_snrs else 0.0
    min_quad_snr = min(quadrant_snrs.values()) if quadrant_snrs else 0.0
    quad_ratio = (max_quad_snr / max(min_quad_snr, 1.0)) if quadrant_snrs else 1.0

    # Generate visual 2D log-FFT spectrum PNG (scaled to clean display size 384x384)
    mag = center_stats["mag"]
    log_mag = np.log1p(mag)
    p995 = float(np.percentile(log_mag, 99.5))
    spec_u8 = np.clip((log_mag / max(p995, 1e-3)) * 255.0, 0, 255).astype(np.uint8)
    spec_bgr = cv2.applyColorMap(spec_u8, cv2.COLORMAP_VIRIDIS)
    # Draw subtle reference crosshairs
    sh, sw = spec_bgr.shape[:2]
    cv2.line(spec_bgr, (sw // 2, 0), (sw // 2, sh), (120, 110, 140), 1)
    cv2.line(spec_bgr, (0, sh // 2), (sw, sh // 2), (120, 110, 140), 1)
    spec_resized = cv2.resize(spec_bgr, (384, 384), interpolation=cv2.INTER_NEAREST)
    ok, encoded = cv2.imencode(".png", spec_resized)
    visualization_bytes = encoded.tobytes() if ok else None

    non_grid_snr = center_stats["non_grid_peak_snr"]
    jpeg_snr = center_stats["jpeg_8x8_grid_snr"]
    effective_snr = max(non_grid_snr, max_quad_snr)

    evidence: list[dict[str, Any]] = []
    if effective_snr >= 9.5:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="resampling",
                severity="medium",
                title="Strong off-grid periodic resampling signature detected",
                description=(
                    "2D DFT analysis of linear-prediction residuals detected prominent off-axis spectral peaks "
                    "outside normal 8×8 JPEG DCT block harmonics."
                ),
                observed_value=(
                    f"center_non_grid_snr={non_grid_snr:.2f}, max_quadrant_snr={max_quad_snr:.2f}, "
                    f"peak_freq={center_stats['peak_normalized_freq']}, jpeg_grid_snr={jpeg_snr:.2f}"
                ),
                expected_context="Unscaled natural optical captures typically show flat diffuse residual spectra without sharp off-grid peaks.",
                reasoning=(
                    "Bilinear/bicubic scaling, rotation, or localized geometric warping induces periodic pixel-correlation harmonics."
                ),
                limitations=(
                    "Web resizing, camera digital zoom, screenshots containing regular text/UI grids, or periodic fabric textures "
                    "produce identical spectral peaks without malicious editing."
                ),
                content_location=f"Native resolution window ({cw}×{ch}px)",
            )
        )
    elif effective_snr >= 6.5:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="resampling",
                severity="low",
                title="Moderate spatial periodicity observed in prediction residual spectrum",
                description="Weak-to-moderate off-grid spectral peaks detected relative to background spectrum median.",
                observed_value=(
                    f"center_non_grid_snr={non_grid_snr:.2f}, max_quadrant_snr={max_quad_snr:.2f}, "
                    f"quadrant_ratio={quad_ratio:.2f}"
                ),
                expected_context="Moderate peaks commonly arise from routine thumbnail generation, downscaling, or structured scenes.",
                reasoning="Indicates possible scaling/interpolation or mildly periodic surface detail.",
                limitations="Post-edit JPEG recompression rapidly attenuates weak interpolation harmonics.",
                content_location=f"Native resolution window ({cw}×{ch}px)",
            )
        )
    else:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="resampling",
                severity="info",
                title="No significant non-JPEG resampling harmonics detected",
                description="Prediction-residual 2D DFT magnitude spectrum shows no strong non-8×8 interpolation spikes.",
                observed_value=(
                    f"center_non_grid_snr={non_grid_snr:.2f}, max_quadrant_snr={max_quad_snr:.2f}, "
                    f"jpeg_8x8_grid_snr={jpeg_snr:.2f} ({detected_format})"
                ),
                expected_context="Consistent with unscaled sensor output or images whose resampling trace was erased by heavy recompression.",
                reasoning="No prominent linear/bicubic lattice correlation peaks surfaced above baseline spectrum noise.",
                limitations="Repeated JPEG saving, sharpening filters, or anti-forensic noise addition can suppress resampling peaks.",
                content_location=f"Native resolution window ({cw}×{ch}px)",
            )
        )

    return {
        "summary": {
            "status": "completed",
            "method": "interp_residual_2d_fft",
            "visualization_available": visualization_bytes is not None,
            "inspected_window": [cw, ch],
            "residual_sigma": center_stats["residual_sigma"],
            "non_grid_peak_snr": non_grid_snr,
            "max_quadrant_snr": round(max_quad_snr, 3),
            "quadrant_snrs": quadrant_snrs,
            "jpeg_8x8_grid_snr": jpeg_snr,
            "peak_normalized_freq": center_stats["peak_normalized_freq"],
        },
        "visualization_bytes": visualization_bytes,
        "evidence": evidence,
    }
