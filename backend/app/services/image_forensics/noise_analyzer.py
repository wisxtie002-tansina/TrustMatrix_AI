"""Local high-pass noise residual analysis and regional sensor-noise inconsistency detection."""

from io import BytesIO
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.services.image_forensics.evidence_builder import (
    build_image_evidence,
    normalize_region_box,
)

# 2nd-order SRM-style cross residual kernel suppresses linear shading gradients while isolating sensor/synthesis noise
NOISE_RESIDUAL_KERNEL = (
    np.array(
        [
            [-1.0, 2.0, -1.0],
            [2.0, -4.0, 2.0],
            [-1.0, 2.0, -1.0],
        ],
        dtype=np.float32,
    )
    / 4.0
)


def analyze_noise_residual(
    *,
    raw_bytes: bytes,
    scan_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Extract high-pass 2nd-order noise residuals, map local sigma variance, and emit PNG heatmap."""
    with Image.open(BytesIO(raw_bytes)) as img:
        rgb_img = ImageOps.exif_transpose(img).convert("RGB")
        width, height = rgb_img.size

    if width < 48 or height < 48:
        ev = build_image_evidence(
            scan_id=scan_id,
            run_id=run_id,
            category="noise_residual",
            severity="info",
            title="Image too small for regional noise residual analysis",
            description=f"Dimensions ({width}×{height}px) are below the 48×48 minimum block size.",
            observed_value=f"{width}×{height}px",
            expected_context="Multiple spatial patches are required to compare regional sensor noise floors.",
            reasoning="Regional noise estimation requires multiple smooth or moderately textured blocks.",
            limitations="Tiny images cannot sustain spatial noise consistency comparisons.",
            content_location="Full frame",
        )
        return {
            "summary": {
                "status": "inconclusive",
                "visualization_available": False,
                "reason": "Image dimensions are smaller than 48×48 pixels.",
                "inconsistent_regions": [],
            },
            "visualization_bytes": None,
            "evidence": [ev],
        }

    rgb_arr = np.asarray(rgb_img, dtype=np.float32)
    gray = cv2.cvtColor(rgb_arr.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    residual = cv2.filter2D(gray, cv2.CV_32F, NOISE_RESIDUAL_KERNEL, borderType=cv2.BORDER_REFLECT_101)

    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    edge_mag = np.sqrt(gx * gx + gy * gy)

    block_size = min(32, max(8, min(width, height) // 6))
    rows_b = height // block_size
    cols_b = width // block_size

    res_trim = residual[: rows_b * block_size, : cols_b * block_size]
    edge_trim = edge_mag[: rows_b * block_size, : cols_b * block_size]

    res_blocks = res_trim.reshape(rows_b, block_size, cols_b, block_size).transpose(0, 2, 1, 3)
    edge_blocks = edge_trim.reshape(rows_b, block_size, cols_b, block_size).mean(axis=(1, 3))

    # Robust MAD estimator per block (insensitive to isolated pixel corners)
    flat_blocks = res_blocks.reshape(rows_b, cols_b, block_size * block_size)
    block_meds = np.median(flat_blocks, axis=2, keepdims=True)
    block_sigma = 1.4826 * np.median(np.abs(flat_blocks - block_meds), axis=2)

    edge_cap = max(45.0, float(np.percentile(edge_blocks, 78)))
    eligible_mask = edge_blocks <= edge_cap
    eligible_sigmas = block_sigma[eligible_mask] if eligible_mask.any() else block_sigma.ravel()

    global_sigma_median = float(np.median(eligible_sigmas))
    global_sigma_mad = float(np.median(np.abs(eligible_sigmas - global_sigma_median))) * 1.4826
    sigma_p10 = float(np.percentile(eligible_sigmas, 10))
    sigma_p90 = float(np.percentile(eligible_sigmas, 90))
    block_cv = float(np.std(eligible_sigmas) / max(global_sigma_median, 0.2))

    # High-noise and ultra-smooth (blur/inpaint mismatch) block masks in non-edge areas
    high_thresh = global_sigma_median + max(1.6, 3.2 * global_sigma_mad)
    low_thresh = 0.35 * global_sigma_median if global_sigma_median >= 1.4 else -1.0

    high_mask = ((block_sigma > high_thresh) & eligible_mask).astype(np.uint8)
    low_mask = ((block_sigma < low_thresh) & eligible_mask).astype(np.uint8) if low_thresh > 0 else np.zeros_like(high_mask)
    combined_mask = np.clip(high_mask + low_mask, 0, 1).astype(np.uint8)

    inconsistent_ratio = float(combined_mask.sum() / max(1, combined_mask.size))

    inconsistent_regions: list[dict[str, Any]] = []
    for kind, mask in (("elevated_noise_patch", high_mask), ("abnormally_smooth_patch", low_mask)):
        num_labels, _labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for lbl in range(1, num_labels):
            bx, by, bw, bh, area = [int(v) for v in stats[lbl]]
            if area < 3:
                continue
            x0 = bx * block_size
            y0 = by * block_size
            x1 = min(width, (bx + bw) * block_size)
            y1 = min(height, (by + bh) * block_size)
            patch_sigma = float(block_sigma[by : by + bh, bx : bx + bw].mean())
            inconsistent_regions.append(
                {
                    "kind": kind,
                    "region": normalize_region_box((x0, y0, x1, y1), width=width, height=height),
                    "block_area": area,
                    "local_noise_sigma": round(patch_sigma, 3),
                    "global_median_sigma": round(global_sigma_median, 3),
                }
            )
    inconsistent_regions.sort(
        key=lambda item: (item["block_area"], abs(item["local_noise_sigma"] - global_sigma_median)),
        reverse=True,
    )
    inconsistent_regions = inconsistent_regions[:5]

    # Build normalized residual visualization PNG (absolute residual energy contrast-stretched via p99)
    abs_res = np.abs(residual)
    # Emphasize spatial local variance alongside crisp residual detail
    local_energy = cv2.GaussianBlur(abs_res, (0, 0), sigmaX=1.8)
    blend = 0.65 * abs_res + 0.35 * local_energy
    p99 = float(np.percentile(blend, 99))
    vis_u8 = np.clip((blend / max(p99, 1.5)) * 255.0, 0, 255).astype(np.uint8)
    vis_bgr = cv2.applyColorMap(vis_u8, cv2.COLORMAP_TURBO)
    ok, png_buf = cv2.imencode(".png", vis_bgr)
    visualization_bytes = png_buf.tobytes() if ok else None

    evidence: list[dict[str, Any]] = []
    if global_sigma_median < 0.08 and float(np.max(block_sigma)) < 0.25:
        status = "completed"
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="noise_residual",
                severity="info",
                title="Ultra-low global sensor noise floor observed",
                description="High-pass residual energy is near zero across the image.",
                observed_value=f"median_sigma={global_sigma_median:.3f}, max_block_sigma={float(np.max(block_sigma)):.3f}",
                expected_context="Computer screenshots, vector exports, heavy denoising, or synthetic renders lack camera sensor grain.",
                reasoning="Indicates smooth digital rendering or strong spatial noise filtering rather than raw optical sensor capture.",
                limitations="Aggressive computational denoiser pipelines on modern smartphones can also produce very low noise floors.",
                content_location="Full frame",
            )
        )
    else:
        status = "completed"
        largest_cluster = inconsistent_regions[0]["block_area"] if inconsistent_regions else 0
        if largest_cluster >= 4 or inconsistent_ratio >= 0.06:
            top = inconsistent_regions[0] if inconsistent_regions else None
            evidence.append(
                build_image_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="noise_residual",
                    severity="medium",
                    title="Regional local noise-floor inconsistency detected",
                    description=(
                        f"Localized non-edge block cluster ({top['kind'].replace('_', ' ') if top else 'outlier blocks'}) "
                        "deviates strongly from the global sensor noise baseline."
                    ),
                    observed_value=(
                        f"global_median_sigma={global_sigma_median:.3f}, outlier_ratio={inconsistent_ratio:.2%}, "
                        f"largest_cluster={largest_cluster} blocks"
                    ),
                    expected_context="Single-exposure unaltered photos normally exhibit comparable noise variance across smooth surfaces.",
                    reasoning=(
                        "Inserts from a different ISO/camera, blurred cover-ups, or neural inpainting patches often exhibit "
                        "noticeably lower or higher high-pass noise variance."
                    ),
                    limitations=(
                        "Shallow depth-of-field bokeh, portrait-mode background blur, HDR tone mapping, or natural shadow noise "
                        "can legitimately create regional noise differences."
                    ),
                    region=top["region"] if top else None,
                    image_width=width,
                    image_height=height,
                    content_location="Non-edge noise anomaly cluster",
                )
            )
        elif inconsistent_ratio >= 0.02 or block_cv >= 0.75:
            evidence.append(
                build_image_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="noise_residual",
                    severity="low",
                    title="Moderate spatial noise variance across regions",
                    description="Noise residual variance shifts moderately between image patches.",
                    observed_value=(
                        f"median_sigma={global_sigma_median:.3f}, p10={sigma_p10:.3f}, p90={sigma_p90:.3f}, cv={block_cv:.2f}"
                    ),
                    expected_context="Natural scenes with both deep shadows and bright uniform skies show moderate signal-dependent noise spread.",
                    reasoning="Spread is mild and insufficient by itself to indicate localized pasting or removal.",
                    limitations="Shot noise scales with brightness and textured detail in natural optical photography.",
                    content_location="Full frame",
                )
            )
        else:
            evidence.append(
                build_image_evidence(
                    scan_id=scan_id,
                    run_id=run_id,
                    category="noise_residual",
                    severity="info",
                    title="Consistent local noise residual profile",
                    description="High-pass 2nd-order noise sigma remains consistent across eligible smooth/moderate-texture blocks.",
                    observed_value=(
                        f"median_sigma={global_sigma_median:.3f}, mad={global_sigma_mad:.3f}, p10={sigma_p10:.3f}, p90={sigma_p90:.3f}"
                    ),
                    expected_context="Consistent local noise floors agree with single-source capture or uniform processing.",
                    reasoning="No contiguous region exhibited isolated noise smoothing or foreign sensor grain elevation.",
                    limitations="Uniform global blurring or heavy post-export downscaling can mask prior regional noise discrepancies.",
                    content_location="Full frame",
                )
            )

    return {
        "summary": {
            "status": status,
            "visualization_available": visualization_bytes is not None,
            "block_size": block_size,
            "global_noise_sigma_median": round(global_sigma_median, 3),
            "global_noise_sigma_mad": round(global_sigma_mad, 3),
            "p10_sigma": round(sigma_p10, 3),
            "p90_sigma": round(sigma_p90, 3),
            "block_noise_cv": round(block_cv, 3),
            "inconsistent_block_ratio": round(inconsistent_ratio, 4),
            "inconsistent_regions": inconsistent_regions,
        },
        "visualization_bytes": visualization_bytes,
        "evidence": evidence,
    }
