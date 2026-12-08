"""Error Level Analysis (ELA) for JPEG images with safe non-applicable handling for PNG."""

from io import BytesIO
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.services.image_forensics.evidence_builder import (
    build_image_evidence,
    normalize_region_box,
)

DEFAULT_ELA_QUALITY = 90


def analyze_ela(
    *,
    raw_bytes: bytes,
    scan_id: str,
    run_id: str,
    recompress_quality: int = DEFAULT_ELA_QUALITY,
) -> dict[str, Any]:
    """Run JPEG Error Level Analysis and generate an aligned visual heatmap PNG when applicable."""
    with Image.open(BytesIO(raw_bytes)) as img:
        detected_format = str(img.format or "UNKNOWN").upper()
        width, height = img.size
        quant_tables = (
            len(getattr(img, "quantization", {}) or {})
            if detected_format == "JPEG"
            else 0
        )

        if detected_format != "JPEG":
            ev = build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="ela",
                severity="info",
                title="Error Level Analysis marked Not Applicable for non-JPEG format",
                description=(
                    f"Image format is {detected_format}; JPEG DCT recompression error analysis does not apply."
                ),
                observed_value=f"Format={detected_format} (lossless/non-JPEG)",
                expected_context="ELA compares lossy 8x8 DCT quantization error relative to a reference JPEG save.",
                reasoning="Synthesizing ELA on a PNG only measures first-time JPEG encoding edges rather than edit history.",
                limitations="Format conversions from edited JPEGs to PNG discard prior JPEG quantization grid markers.",
                content_location="Image compression stream",
            )
            return {
                "summary": {
                    "status": "not_applicable",
                    "applicable": False,
                    "detected_format": detected_format,
                    "recompress_quality": recompress_quality,
                    "quantization_table_count": 0,
                    "visualization_available": False,
                    "reason": "Error Level Analysis is applicable to JPEG images only.",
                    "hotspot_regions": [],
                },
                "visualization_bytes": None,
                "evidence": [ev],
            }

        if width < 32 or height < 32:
            ev = build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="ela",
                severity="info",
                title="Image too small for block-level ELA statistics",
                description=f"Image dimensions ({width}×{height}px) are below the 32×32 minimum block threshold.",
                observed_value=f"{width}×{height}px",
                expected_context="Minimum 32×32px required for multiple 8x8 DCT block comparisons.",
                reasoning="Too few compression blocks exist to distinguish localized anomalies.",
                limitations="Very small thumbnails cannot support spatial ELA inference.",
                content_location="Full frame",
            )
            return {
                "summary": {
                    "status": "inconclusive",
                    "applicable": True,
                    "detected_format": detected_format,
                    "recompress_quality": recompress_quality,
                    "quantization_table_count": quant_tables,
                    "visualization_available": False,
                    "reason": "Image dimensions are smaller than 32×32 pixels.",
                    "hotspot_regions": [],
                },
                "visualization_bytes": None,
                "evidence": [ev],
            }

        orig_rgb = ImageOps.exif_transpose(img).convert("RGB")
        vis_w, vis_h = orig_rgb.size
        buf = BytesIO()
        orig_rgb.save(buf, format="JPEG", quality=recompress_quality)
        buf.seek(0)
        with Image.open(buf) as re_img:
            re_rgb = re_img.convert("RGB")

    orig_arr = np.asarray(orig_rgb, dtype=np.float32)
    re_arr = np.asarray(re_rgb, dtype=np.float32)
    diff = np.abs(orig_arr - re_arr)
    ela_map = diff.mean(axis=2)  # per-pixel error magnitude in [0, 255]

    global_mean = float(np.mean(ela_map))
    global_std = float(np.std(ela_map))
    global_median = float(np.median(ela_map))
    p95 = float(np.percentile(ela_map, 95))
    p99 = float(np.percentile(ela_map, 99))

    # Build Sobel edge magnitude map so crisp natural edges aren't miscounted as smooth-region splices
    gray = cv2.cvtColor(orig_arr.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    edge_mag = np.sqrt(gx * gx + gy * gy)

    block_size = 16 if min(vis_w, vis_h) >= 64 else 8
    rows_b = vis_h // block_size
    cols_b = vis_w // block_size
    trimmed_ela = ela_map[: rows_b * block_size, : cols_b * block_size]
    trimmed_edge = edge_mag[: rows_b * block_size, : cols_b * block_size]

    block_means = trimmed_ela.reshape(rows_b, block_size, cols_b, block_size).mean(axis=(1, 3))
    block_edges = trimmed_edge.reshape(rows_b, block_size, cols_b, block_size).mean(axis=(1, 3))

    b_med = float(np.median(block_means))
    b_mad = float(np.median(np.abs(block_means - b_med))) * 1.4826
    b_max = float(np.max(block_means)) if block_means.size else 0.0
    b_cv = float(np.std(block_means) / max(b_med, 0.5)) if block_means.size else 0.0

    # Outlier block mask: residual significantly exceeds global median + baseline noise
    outlier_thresh = b_med + max(4.5, 3.2 * b_mad)
    raw_outliers = (block_means > outlier_thresh).astype(np.uint8)
    # Distinguish smooth/moderate-texture outliers from sharp high-contrast text/edge contours
    edge_cap = max(65.0, float(np.percentile(block_edges, 92)))
    non_edge_outliers = ((block_means > outlier_thresh) & (block_edges <= edge_cap)).astype(np.uint8)

    outlier_ratio = float(raw_outliers.sum() / max(1, raw_outliers.size))
    non_edge_ratio = float(non_edge_outliers.sum() / max(1, non_edge_outliers.size))

    # Find contiguous outlier clusters (>= 3 blocks) in non-edge mask first, fallback to raw if high
    num_labels, _labels, stats, _ = cv2.connectedComponentsWithStats(non_edge_outliers, connectivity=8)
    hotspot_regions: list[dict[str, Any]] = []
    for lbl in range(1, num_labels):
        bx, by, bw, bh, area = [int(v) for v in stats[lbl]]
        if area < 3:
            continue
        x0 = bx * block_size
        y0 = by * block_size
        x1 = min(vis_w, (bx + bw) * block_size)
        y1 = min(vis_h, (by + bh) * block_size)
        patch_mean = float(block_means[by : by + bh, bx : bx + bw].mean())
        hotspot_regions.append(
            {
                "region": normalize_region_box((x0, y0, x1, y1), width=vis_w, height=vis_h),
                "block_area": area,
                "mean_ela_error": round(patch_mean, 3),
                "elevation_over_median": round(patch_mean - b_med, 3),
            }
        )
    hotspot_regions.sort(key=lambda item: (item["block_area"], item["mean_ela_error"]), reverse=True)
    hotspot_regions = hotspot_regions[:5]

    # Render crystal-clear visual ELA heatmap matching display dimensions (exact 1:1 aspect)
    scale = min(18.0, 255.0 / max(p99, 10.0))
    ela_u8 = np.clip(ela_map * scale, 0, 255).astype(np.uint8)
    ela_bgr = cv2.applyColorMap(ela_u8, cv2.COLORMAP_INFERNO)
    ok, png_buf = cv2.imencode(".png", ela_bgr)
    visualization_bytes = png_buf.tobytes() if ok else None

    evidence: list[dict[str, Any]] = []
    if global_std < 0.15 and p99 < 1.0:
        status = "inconclusive"
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="ela",
                severity="info",
                title="Near-uniform ELA response across near-flat JPEG content",
                description="Image exhibits minimal DCT residual variation across blocks.",
                observed_value=f"mean={global_mean:.2f}, std={global_std:.2f}, p99={p99:.2f}",
                expected_context="Flat synthetic graphics or solid fills produce near-zero JPEG quantization residuals.",
                reasoning="Without spatial texture variance, Error Level Analysis cannot separate compression history reliably.",
                limitations="Uniform solid-color regions carry insufficient DCT energy for ELA tamper localization.",
                content_location="Full frame",
            )
        )
    else:
        status = "completed"
        largest_cluster_blocks = hotspot_regions[0]["block_area"] if hotspot_regions else 0
        if (largest_cluster_blocks >= 4 and (b_max - b_med) >= 7.0) or non_edge_ratio >= 0.04:
            top_box = hotspot_regions[0]["region"] if hotspot_regions else None
            evidence.append(
                build_image_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="ela",
                    severity="medium",
                    title="Localized JPEG compression error hotspot cluster detected",
                    description=(
                        "ELA identified spatially contiguous non-edge blocks with markedly different JPEG recompression error "
                        "relative to the global baseline."
                    ),
                    observed_value=(
                        f"median_block={b_med:.2f}, max_block={b_max:.2f}, largest_cluster={largest_cluster_blocks} blocks, "
                        f"non_edge_outlier_ratio={non_edge_ratio:.2%}"
                    ),
                    expected_context="Single-save unedited JPEGs usually exhibit consistent error levels across comparable smooth/textured areas.",
                    reasoning=(
                        "Regions spliced from a different JPEG quality level or saved independently before re-encoding retain distinct DCT residuals."
                    ),
                    limitations=(
                        "High-contrast graphic overlays, crisp text, bright specular highlights, or saturated colors can also produce localized ELA spikes."
                    ),
                    region=top_box,
                    image_width=vis_w,
                    image_height=vis_h,
                    content_location="Localized JPEG block cluster",
                )
            )
        elif outlier_ratio >= 0.03:
            evidence.append(
                build_image_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="ela",
                    severity="low",
                    title="Mild edge-correlated or scattered ELA elevation",
                    description="Elevated recompression error appears primarily along high-contrast edges or scattered blocks.",
                    observed_value=(
                        f"mean={global_mean:.2f}, p95={p95:.2f}, outlier_ratio={outlier_ratio:.2%}, "
                        f"non_edge_outlier_ratio={non_edge_ratio:.2%}"
                    ),
                    expected_context="Sharp object edges and text routinely exhibit higher quantization error than flat skies/walls.",
                    reasoning="Pattern appears consistent with normal edge quantization rather than a cohesive foreign splice.",
                    limitations="Multiple JPEG re-saves over social media gradually equalize ELA differences and can obscure subtle edits.",
                    content_location="Full frame",
                )
            )
        else:
            evidence.append(
                build_image_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="ela",
                    severity="info",
                    title="Uniform JPEG error level distribution observed",
                    description="No contiguous non-edge block clusters exceeded the localized ELA outlier threshold.",
                    observed_value=(
                        f"mean={global_mean:.2f}, median_block={b_med:.2f}, std={global_std:.2f}, "
                        f"p99={p99:.2f}, quant_tables={quant_tables}"
                    ),
                    expected_context="Consistent quantization error across blocks indicates uniform final JPEG encoding.",
                    reasoning="Does not reveal an obvious mismatch in local JPEG compression history.",
                    limitations="Repeated high-compression re-saving or lossless editing before export can erase ELA splice signatures.",
                    content_location="Full frame",
                )
            )

    summary = {
        "status": status,
        "applicable": True,
        "detected_format": detected_format,
        "recompress_quality": recompress_quality,
        "quantization_table_count": quant_tables,
        "visualization_available": visualization_bytes is not None,
        "global_mean_error": round(global_mean, 3),
        "global_std_error": round(global_std, 3),
        "global_median_error": round(global_median, 3),
        "p95_error": round(p95, 3),
        "p99_error": round(p99, 3),
        "block_size": block_size,
        "block_median_error": round(b_med, 3),
        "block_max_error": round(b_max, 3),
        "block_error_cv": round(b_cv, 3),
        "outlier_block_ratio": round(outlier_ratio, 4),
        "non_edge_outlier_ratio": round(non_edge_ratio, 4),
        "hotspot_regions": hotspot_regions,
    }
    return {
        "summary": summary,
        "visualization_bytes": visualization_bytes,
        "evidence": evidence,
    }
