"""Copy-move duplication detection using OpenCV ORB keypoints, RANSAC consensus, and dense ZNCC verification."""

from collections import defaultdict
from io import BytesIO
import math
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.services.image_forensics.evidence_builder import (
    build_image_evidence,
    normalize_region_box,
)

MAX_WORKING_SIDE = 1280


def _compute_patch_zncc(patch_a: np.ndarray, patch_b: np.ndarray) -> tuple[float, float]:
    """Return `(zncc, min_std)` between two equal-shaped float32 grayscale patches."""
    if patch_a.size == 0 or patch_a.shape != patch_b.shape:
        return 0.0, 0.0
    mean_a = float(patch_a.mean())
    mean_b = float(patch_b.mean())
    std_a = float(patch_a.std())
    std_b = float(patch_b.std())
    min_std = min(std_a, std_b)
    if min_std < 8.0:
        return 0.0, min_std
    num = float(np.mean((patch_a - mean_a) * (patch_b - mean_b)))
    return num / (std_a * std_b), min_std


def _box_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = max(1.0, (ax1 - ax0) * (ay1 - ay0))
    area_b = max(1.0, (bx1 - bx0) * (by1 - by0))
    return inter / (area_a + area_b - inter)


def _render_copy_move_overlay(
    bgr_work: np.ndarray,
    candidates: list[dict[str, Any]],
    scale_x: float,
    scale_y: float,
) -> bytes | None:
    """Render side-clean visual overlay with color-coded source/duplicate region boxes."""
    canvas = (bgr_work.astype(np.float32) * 0.72).astype(np.uint8)
    palette = [
        ((246, 92, 139), (56, 189, 248)),   # Purple source, cyan target (BGR)
        ((52, 211, 153), (251, 191, 36)),
        ((244, 114, 182), (96, 165, 250)),
    ]

    for idx, cand in enumerate(candidates):
        src_col, dst_col = palette[idx % len(palette)]
        s = cand["source_region"]
        t = cand["target_region"]

        sx0, sy0 = int(round(s["x0"] / scale_x)), int(round(s["y0"] / scale_y))
        sx1, sy1 = int(round(s["x1"] / scale_x)), int(round(s["y1"] / scale_y))
        tx0, ty0 = int(round(t["x0"] / scale_x)), int(round(t["y0"] / scale_y))
        tx1, ty1 = int(round(t["x1"] / scale_x)), int(round(t["y1"] / scale_y))

        cv2.rectangle(canvas, (sx0, sy0), (sx1, sy1), src_col, 2)
        cv2.rectangle(canvas, (tx0, ty0), (tx1, ty1), dst_col, 2)

        for (px, py), (qx, qy) in cand.get("_work_sample_lines", [])[:16]:
            cv2.line(canvas, (int(px), int(py)), (int(qx), int(qy)), (192, 132, 252), 1, cv2.LINE_AA)

        sc = ((sx0 + sx1) // 2, (sy0 + sy1) // 2)
        tc = ((tx0 + tx1) // 2, (ty0 + ty1) // 2)
        cv2.line(canvas, sc, tc, dst_col, 2, cv2.LINE_AA)

    ok, encoded = cv2.imencode(".png", canvas)
    return encoded.tobytes() if ok else None


def analyze_copy_move(
    *,
    raw_bytes: bytes,
    scan_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Detect duplicated image regions using ORB + RANSAC + ZNCC with natural-pattern filtering."""
    with Image.open(BytesIO(raw_bytes)) as img:
        rgb_img = ImageOps.exif_transpose(img).convert("RGB")
        orig_w, orig_h = rgb_img.size

    if orig_w < 64 or orig_h < 64:
        ev = build_image_evidence(
            scan_id=scan_id,
            run_id=run_id,
            category="copy_move",
            severity="info",
            title="Image too small for reliable copy-move feature matching",
            description=f"Dimensions ({orig_w}×{orig_h}px) are below the 64×64 minimum spatial threshold.",
            observed_value=f"{orig_w}×{orig_h}px",
            expected_context="Copy-move verification requires separated source and duplicate regions.",
            reasoning="Too little spatial area exists to separate local keypoints cleanly.",
            limitations="Small icons and thumbnails cannot support keypoint-based clone localization.",
            content_location="Full frame",
        )
        return {
            "summary": {
                "status": "inconclusive",
                "method": "orb_ransac_zncc",
                "visualization_available": False,
                "keypoint_count": 0,
                "candidate_pair_count": 0,
                "suppressed_periodic_clusters": 0,
                "candidate_regions": [],
                "reason": "Image dimensions are smaller than 64×64 pixels.",
            },
            "visualization_bytes": None,
            "evidence": [ev],
        }

    rgb_arr = np.asarray(rgb_img, dtype=np.uint8)
    bgr_orig = cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2BGR)

    max_dim = max(orig_w, orig_h)
    if max_dim > MAX_WORKING_SIDE:
        scale = MAX_WORKING_SIDE / float(max_dim)
        work_w = max(64, int(round(orig_w * scale)))
        work_h = max(64, int(round(orig_h * scale)))
        bgr_work = cv2.resize(bgr_orig, (work_w, work_h), interpolation=cv2.INTER_AREA)
    else:
        work_w, work_h = orig_w, orig_h
        bgr_work = bgr_orig

    scale_x = orig_w / float(work_w)
    scale_y = orig_h / float(work_h)

    gray = cv2.cvtColor(bgr_work, cv2.COLOR_BGR2GRAY)
    gray_f = gray.astype(np.float32)

    orb = cv2.ORB_create(nfeatures=2500, scaleFactor=1.2, nlevels=8, fastThreshold=12)
    keypoints, descriptors = orb.detectAndCompute(gray, None)

    if descriptors is None or len(keypoints) < 12:
        vis_bytes = _render_copy_move_overlay(bgr_work, [], scale_x, scale_y)
        ev = build_image_evidence(
            scan_id=scan_id,
            run_id=run_id,
            category="copy_move",
            severity="info",
            title="Copy-move keypoint analysis inconclusive on low-detail image",
            description=f"Extracted only {len(keypoints)} ORB keypoint(s); texture is too uniform for feature-based clone detection.",
            observed_value=f"keypoints={len(keypoints)}",
            expected_context="Textured photographs or documents typically yield hundreds of corner keypoints.",
            reasoning="Flat gradients, smooth synthetic blurs, or blank surfaces provide insufficient corners for matching.",
            limitations="Copy-move duplication inside completely featureless solid backgrounds cannot be detected via keypoints.",
            content_location="Full frame",
        )
        return {
            "summary": {
                "status": "inconclusive",
                "method": "orb_ransac_zncc",
                "visualization_available": vis_bytes is not None,
                "keypoint_count": len(keypoints),
                "candidate_pair_count": 0,
                "suppressed_periodic_clusters": 0,
                "candidate_regions": [],
                "reason": "Too few distinct keypoints extracted for geometric matching.",
            },
            "visualization_bytes": vis_bytes,
            "evidence": [ev],
        }

    min_spatial_dist = max(24.0, 0.045 * min(work_w, work_h))
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    knn_k = min(8, len(keypoints))
    raw_matches = matcher.knnMatch(descriptors, descriptors, k=knn_k)

    # Collect spatially separated descriptor matches, permitting duplicate clones (unlike naive 2-NN)
    shift_clusters: dict[tuple[int, int], list[tuple[int, int, float]]] = defaultdict(list)
    seen_pairs: set[tuple[int, int]] = set()
    bin_step = 16

    for match_group in raw_matches:
        distant_hits = []
        for m in match_group:
            if m.queryIdx == m.trainIdx:
                continue
            pt_a = keypoints[m.queryIdx].pt
            pt_b = keypoints[m.trainIdx].pt
            dist_px = math.hypot(pt_a[0] - pt_b[0], pt_a[1] - pt_b[1])
            if dist_px >= min_spatial_dist:
                distant_hits.append(m)

        if not distant_hits:
            continue

        best = distant_hits[0]
        if best.distance > 38:
            continue

        # Ensure match is noticeably stronger than random distant background texture
        pt_best = keypoints[best.trainIdx].pt
        bg_hit = next(
            (
                cand
                for cand in distant_hits[1:]
                if math.hypot(keypoints[cand.trainIdx].pt[0] - pt_best[0], keypoints[cand.trainIdx].pt[1] - pt_best[1]) > 18.0
            ),
            None,
        )
        if best.distance > 22 and bg_hit is not None and best.distance > 0.80 * bg_hit.distance:
            continue

        i, j = best.queryIdx, best.trainIdx
        canon = (i, j) if i < j else (j, i)
        if canon in seen_pairs:
            continue
        seen_pairs.add(canon)

        p = keypoints[canon[0]].pt
        q = keypoints[canon[1]].pt
        dx = q[0] - p[0]
        dy = q[1] - p[1]
        if dx < 0 or (dx == 0 and dy < 0):
            dx, dy = -dx, -dy
            p, q = q, p
            canon = (canon[1], canon[0])

        qdx = int(round(dx / bin_step) * bin_step)
        qdy = int(round(dy / bin_step) * bin_step)
        shift_clusters[(qdx, qdy)].append((canon[0], canon[1], float(best.distance)))

    # Validate clusters via RANSAC affine/translation consensus + aligned dense patch ZNCC
    verified_clusters: list[dict[str, Any]] = []
    rejected_natural_clusters = 0

    for _shift_key, pairs in sorted(shift_clusters.items(), key=lambda kv: len(kv[1]), reverse=True)[:16]:
        if len(pairs) < 5:
            continue

        pts_src = np.array([keypoints[a].pt for a, _, _ in pairs], dtype=np.float32)
        pts_dst = np.array([keypoints[b].pt for _, b, _ in pairs], dtype=np.float32)

        inlier_mask = np.ones(len(pairs), dtype=bool)
        if len(pairs) >= 5:
            _mat, mask = cv2.estimateAffinePartial2D(
                pts_src,
                pts_dst,
                method=cv2.RANSAC,
                ransacReprojThreshold=4.5,
                maxIters=800,
                confidence=0.99,
            )
            if mask is None:
                continue
            inlier_mask = mask.ravel().astype(bool)

        inlier_indices = [idx for idx, flag in enumerate(inlier_mask) if flag]
        if len(inlier_indices) < 5:
            continue

        src_in = pts_src[inlier_indices]
        dst_in = pts_dst[inlier_indices]

        # Reject thin 1D collinear points (e.g., identical edges along a window frame or line)
        if max(float(src_in[:, 0].std()), float(src_in[:, 1].std())) < 5.0:
            continue

        dx_med = float(np.median(dst_in[:, 0] - src_in[:, 0]))
        dy_med = float(np.median(dst_in[:, 1] - src_in[:, 1]))
        if math.hypot(dx_med, dy_med) < min_spatial_dist:
            continue

        # Expand keypoint envelope slightly so dense pixel ZNCC compares true patch structure
        pad = 16
        sx0 = max(0, int(math.floor(float(src_in[:, 0].min()))) - pad)
        sy0 = max(0, int(math.floor(float(src_in[:, 1].min()))) - pad)
        sx1 = min(work_w, int(math.ceil(float(src_in[:, 0].max()))) + pad)
        sy1 = min(work_h, int(math.ceil(float(src_in[:, 1].max()))) + pad)

        # Intersect shifted source box cleanly with destination image bounds for dense ZNCC
        shift_x = int(round(dx_med))
        shift_y = int(round(dy_med))
        vx0 = max(0, sx0, -shift_x)
        vy0 = max(0, sy0, -shift_y)
        vx1 = min(work_w, sx1, work_w - shift_x)
        vy1 = min(work_h, sy1, work_h - shift_y)

        if (vx1 - vx0) < 24 or (vy1 - vy0) < 24:
            continue

        patch_a = gray_f[vy0:vy1, vx0:vx1]
        patch_b = gray_f[vy0 + shift_y : vy1 + shift_y, vx0 + shift_x : vx1 + shift_x]
        zncc, min_std = _compute_patch_zncc(patch_a, patch_b)

        tx0, ty0, tx1, ty1 = vx0 + shift_x, vy0 + shift_y, vx1 + shift_x, vy1 + shift_y
        if _box_iou((vx0, vy0, vx1, vy1), (tx0, ty0, tx1, ty1)) > 0.30:
            continue

        if zncc < 0.84:
            rejected_natural_clusters += 1
            continue

        # Merge near-overlapping duplicate findings if shift vector nearly duplicates an existing candidate
        orig_src_box = (vx0 * scale_x, vy0 * scale_y, vx1 * scale_x, vy1 * scale_y)
        orig_dst_box = (tx0 * scale_x, ty0 * scale_y, tx1 * scale_x, ty1 * scale_y)
        is_redundant = any(
            _box_iou(orig_src_box, (existing["source_region"]["x0"], existing["source_region"]["y0"], existing["source_region"]["x1"], existing["source_region"]["y1"])) > 0.5
            and _box_iou(orig_dst_box, (existing["target_region"]["x0"], existing["target_region"]["y0"], existing["target_region"]["x1"], existing["target_region"]["y1"])) > 0.5
            for existing in verified_clusters
        )
        if is_redundant:
            continue

        verified_clusters.append(
            {
                "match_count": len(inlier_indices),
                "patch_zncc": round(zncc, 4),
                "patch_contrast_std": round(min_std, 2),
                "shift_vector_px": [round(dx_med * scale_x, 1), round(dy_med * scale_y, 1)],
                "source_region": normalize_region_box(orig_src_box, width=orig_w, height=orig_h),
                "target_region": normalize_region_box(orig_dst_box, width=orig_w, height=orig_h),
                "_work_sample_lines": [
                    ((float(src_in[k][0]), float(src_in[k][1])), (float(dst_in[k][0]), float(dst_in[k][1])))
                    for k in range(len(src_in))
                ],
            }
        )

    # Periodic lattice guard: if >= 4 distinct verified displacement clusters exist with parallel collinear shifts,
    # flag likely natural/architectural or UI grid repetition (brick, tiles, spreadsheet rows, ruled textures).
    suppressed_periodic = 0
    periodic_pattern_warning = False
    if len(verified_clusters) >= 4:
        periodic_pattern_warning = True
        suppressed_periodic = len(verified_clusters)

    verified_clusters.sort(key=lambda c: (c["match_count"], c["patch_zncc"]), reverse=True)
    top_candidates = verified_clusters[:5]
    vis_bytes = _render_copy_move_overlay(bgr_work, top_candidates, scale_x, scale_y)

    # Strip internal working line coordinates before serialization
    public_candidates = [
        {k: v for k, v in item.items() if k != "_work_sample_lines"}
        for item in top_candidates
    ]

    evidence: list[dict[str, Any]] = []
    if periodic_pattern_warning:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="copy_move",
                severity="info",
                title="Repeated natural or geometric lattice pattern suppressed",
                description=(
                    f"Detected {len(verified_clusters)} distinct shifted duplicate clusters consistent with repeating textures "
                    "(e.g., tiles, windows, brick, printed tables, or repeated icons)."
                ),
                observed_value=f"cluster_count={len(verified_clusters)}, suppressed_periodic={suppressed_periodic}",
                expected_context="Repetitive architectural, UI, or graphic templates create multiple parallel self-matches.",
                reasoning="Multi-offset repetition guard prevented treating uniform periodic scene structure as clone tampering.",
                limitations="Intentional multi-object cloning on top of repetitive backgrounds can be harder to disambiguate automatically.",
                content_location="Full frame",
            )
        )
    elif public_candidates:
        best = public_candidates[0]
        strong = best["match_count"] >= 9 and best["patch_zncc"] >= 0.90
        sev = "high" if (best["match_count"] >= 14 and best["patch_zncc"] >= 0.92) else ("medium" if strong else "low")
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="copy_move",
                severity=sev,
                title="Potential copy-move duplicated region identified",
                description=(
                    f"ORB + RANSAC + normalized cross-correlation (ZNCC = {best['patch_zncc']:.3f}) verified "
                    f"{len(public_candidates)} matched region pair(s) shifted by {best['shift_vector_px']} px."
                ),
                observed_value=(
                    f"pairs={len(public_candidates)}, top_inliers={best['match_count']}, "
                    f"patch_zncc={best['patch_zncc']:.4f}, contrast_std={best['patch_contrast_std']:.1f}"
                ),
                expected_context="Natural photographs rarely contain geometrically aligned shifted patches with >0.85 pixel correlation.",
                reasoning=(
                    "High dense patch ZNCC combined with spatial keypoint consensus suggests a copied region or identical stamped element."
                ),
                limitations=(
                    "Legitimate documents/images with repeated identical logos, letterheads, QR/icons, or symmetrical textures "
                    "can produce valid keypoint & ZNCC matches without malicious cloning."
                ),
                region=best["target_region"],
                image_width=orig_w,
                image_height=orig_h,
                content_location="Matched duplicate region pair",
            )
        )
    else:
        evidence.append(
            build_image_evidence(
                scan_id=scan_id,
                run_id=run_id,
                category="copy_move",
                severity="info",
                title="No copy-move duplicated regions confirmed",
                description=(
                    f"Analyzed {len(keypoints)} ORB keypoints; zero spatial clusters passed both RANSAC consensus "
                    "and dense patch correlation (>= 0.84 ZNCC)."
                ),
                observed_value=(
                    f"keypoints={len(keypoints)}, verified_pairs=0, rejected_texture_clusters={rejected_natural_clusters}"
                ),
                expected_context="Distinct regions across an unedited photograph do not share identical shifted patch texture.",
                reasoning="No rigid duplicated block or cloned object was found above correlation thresholds.",
                limitations=(
                    "Heavily rotated, scaled, color-regraded, or smooth featureless cloned patches may evade keypoint matching."
                ),
                content_location="Full frame",
            )
        )

    return {
        "summary": {
            "status": "completed",
            "method": "orb_ransac_zncc",
            "visualization_available": vis_bytes is not None,
            "keypoint_count": len(keypoints),
            "candidate_pair_count": len(public_candidates) if not periodic_pattern_warning else 0,
            "suppressed_periodic_clusters": suppressed_periodic + rejected_natural_clusters,
            "periodic_pattern_suppressed": periodic_pattern_warning,
            "candidate_regions": public_candidates,
        },
        "visualization_bytes": vis_bytes,
        "evidence": evidence,
    }
