"""Comprehensive Phase 8 Image Forensics tests: metadata/EXIF, ELA, noise, copy-move, resampling, API, DB."""

from io import BytesIO
import json

import cv2
import numpy as np
from PIL import Image, ImageDraw, TiffImagePlugin
import pytest
from pydantic import ValidationError

from app.config import PROJECT_ROOT, Settings, get_settings
from app.database import _ensure_safe_db_name, get_database
from app.routes import image_forensics as image_forensics_route
from app.routes import scans as scans_route
from app.services import scan_service
from app.services.file_processing import compute_sha256_bytes, resolve_safe_storage_path
from app.services.image_forensics import (
    IMAGE_FORENSICS_MODULE_NAME,
    analyze_copy_move,
    analyze_ela,
    analyze_image_metadata,
    analyze_noise_residual,
    analyze_resampling,
    evaluate_pretrained_model_adapter,
)

JPEG_MIME = "image/jpeg"
PNG_MIME = "image/png"


def _make_textured_base(w: int = 384, h: int = 384, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    base_luma = 128.0 + 38.0 * np.sin(xx / 45.0) * np.cos(yy / 52.0)
    noise = rng.normal(0.0, 9.0, size=(h, w))
    r = np.clip(base_luma + noise + 10.0 * np.cos(xx / 90.0), 0, 255)
    g = np.clip(base_luma + rng.normal(0.0, 9.0, size=(h, w)), 0, 255)
    b = np.clip(base_luma + rng.normal(0.0, 9.0, size=(h, w)) - 10.0 * np.sin(yy / 80.0), 0, 255)
    return np.stack([r, g, b], axis=2).astype(np.uint8)


def _encode_image(arr: np.ndarray, fmt: str = "JPEG", quality: int = 92) -> bytes:
    img = Image.fromarray(arr, mode="RGB")
    buf = BytesIO()
    if fmt == "JPEG":
        img.save(buf, format="JPEG", quality=quality)
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def _make_exif_jpeg_with_anomalies() -> bytes:
    """Create a JPEG with camera EXIF, GPS location tags, conflicting timestamps, and Photoshop tag."""
    arr = _make_textured_base(320, 240, seed=11)
    img = Image.fromarray(arr, mode="RGB")

    exif = Image.Exif()
    exif[0x010F] = "TrustCam"                      # Make
    exif[0x0110] = "TC-900"                        # Model
    exif[0x0131] = "Adobe Photoshop 2025 (Mac)"    # Software
    exif[0x0112] = 1                               # Orientation
    exif[0x0132] = "2025:01:01 10:00:00"           # File DateTime EARLIER than capture
    exif[0x9003] = "2026:03:15 14:30:00"           # DateTimeOriginal
    exif[0x9004] = "2026:03:15 14:30:00"           # DateTimeDigitized

    # Embed GPS coordinates (23 deg 48 min 36 sec N, 90 deg 24 min 36 sec E)
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = (
        TiffImagePlugin.IFDRational(23, 1),
        TiffImagePlugin.IFDRational(48, 1),
        TiffImagePlugin.IFDRational(36, 1),
    )
    gps_ifd[3] = "E"
    gps_ifd[4] = (
        TiffImagePlugin.IFDRational(90, 1),
        TiffImagePlugin.IFDRational(24, 1),
        TiffImagePlugin.IFDRational(36, 1),
    )

    buf = BytesIO()
    img.save(buf, format="JPEG", quality=92, exif=exif.tobytes())
    return buf.getvalue()


def _assert_all_evidence_explained(evidence_list: list[dict]) -> None:
    for item in evidence_list:
        assert item["evidence_id"]
        assert item["scan_id"]
        assert item["module"] == IMAGE_FORENSICS_MODULE_NAME
        assert item["category"] in {
            "metadata",
            "ela",
            "noise_residual",
            "copy_move",
            "resampling",
            "pretrained_model",
        }
        assert item["severity"] in {"info", "low", "medium", "high"}
        assert item["title"]
        assert item["description"]
        assert item["observed_value"] != ""
        assert item["expected_context"]
        assert item["reasoning"]
        assert item["limitations"]
        assert item["created_at"]


@pytest.fixture()
def isolated_phase8_env(tmp_path, monkeypatch):
    storage_dir = tmp_path / "phase8_storage"
    custom = Settings(storage_dir=storage_dir)
    monkeypatch.setattr(scans_route, "get_settings", lambda: custom)
    monkeypatch.setattr(scan_service, "get_settings", lambda: custom)
    monkeypatch.setattr(image_forensics_route, "get_settings", lambda: custom)
    yield storage_dir
    get_settings.cache_clear()


# ---------- Unit Tests for Individual Forensic Analyzers ----------


def test_1_metadata_exif_timestamp_software_and_gps_redaction():
    """Verify EXIF/software/timestamp extraction AND strict GPS coordinate redaction."""
    raw = _make_exif_jpeg_with_anomalies()
    res = analyze_image_metadata(raw_bytes=raw, scan_id="s-meta", run_id="r-meta")
    summary = res["summary"]
    evidence = res["evidence"]

    _assert_all_evidence_explained(evidence)
    assert summary["status"] == "completed"
    assert summary["detected_format"] == "JPEG"
    assert summary["make"] == "TrustCam"
    assert summary["model"] == "TC-900"
    assert "Photoshop" in summary["software"]
    assert summary["gps_present"] is True
    assert summary["gps_redacted"] is True
    assert summary["editing_software_detected"] is True

    # Precise GPS numbers must NEVER appear anywhere in serialized output
    dumped = json.dumps(res, default=str)
    for forbidden in ("23.8", "90.4", "23, 48", "90, 24", "48/1"):
        assert forbidden not in dumped

    titles = [e["title"] for e in evidence]
    assert any("GPS location metadata detected and redacted" in t for t in titles)
    assert any("precedes capture timestamp" in t for t in titles)
    assert any("editing or re-encoding software" in t.lower() for t in titles)


def test_2_missing_exif_and_png_text_markers():
    """Verify stripped JPEG missing-EXIF notice and PNG format metadata inspection."""
    stripped_jpg = _encode_image(_make_textured_base(128, 128), fmt="JPEG", quality=90)
    jpg_res = analyze_image_metadata(raw_bytes=stripped_jpg, scan_id="s1", run_id="r1")
    assert jpg_res["summary"]["exif_present"] is False
    assert any(
        e["severity"] == "low" and "absent" in e["title"].lower()
        for e in jpg_res["evidence"]
    )

    plain_png = _encode_image(_make_textured_base(128, 128), fmt="PNG")
    png_res = analyze_image_metadata(raw_bytes=plain_png, scan_id="s2", run_id="r2")
    assert png_res["summary"]["detected_format"] == "PNG"
    assert png_res["summary"]["exif_present"] is False
    # Missing EXIF on PNG is normal and must be logged strictly as info (never medium/high)
    assert all(e["severity"] == "info" for e in png_res["evidence"])


def test_3_ela_jpeg_hotspot_vs_png_not_applicable():
    """Verify JPEG ELA detects localized compression mismatch and PNG reports Not Applicable."""
    # Splice a heavily recompressed Q=30 patch onto a smooth Q=95 base JPEG
    rng = np.random.default_rng(42)
    base = np.full((320, 320, 3), 130, dtype=np.uint8)
    base_noise = rng.normal(0, 12, (320, 320, 3))
    arr = np.clip(base + base_noise, 0, 255).astype(np.uint8)
    spliced_patch = _encode_image(arr[80:200, 80:200], fmt="JPEG", quality=30)
    with Image.open(BytesIO(spliced_patch)) as pimg:
        arr_copy = arr.copy()
        arr_copy[80:200, 80:200] = np.asarray(pimg.convert("RGB"))
    composed_jpg = _encode_image(arr_copy, fmt="JPEG", quality=96)

    ela_res = analyze_ela(raw_bytes=composed_jpg, scan_id="s-ela", run_id="r-ela")
    _assert_all_evidence_explained(ela_res["evidence"])
    assert ela_res["summary"]["status"] == "completed"
    assert ela_res["summary"]["applicable"] is True
    assert ela_res["visualization_bytes"] is not None
    assert ela_res["visualization_bytes"].startswith(b"\x89PNG\r\n\x1a\n")

    # PNG must cleanly report Not Applicable with zero fake heatmap
    png_bytes = _encode_image(arr_copy, fmt="PNG")
    png_ela = analyze_ela(raw_bytes=png_bytes, scan_id="s-ela2", run_id="r-ela2")
    assert png_ela["summary"]["status"] == "not_applicable"
    assert png_ela["summary"]["applicable"] is False
    assert png_ela["visualization_bytes"] is None


def test_4_noise_residual_regional_inconsistency_and_edge_cases():
    """Verify noise residual detects smooth erased/blurred region and handles tiny images."""
    noisy = _make_textured_base(320, 320, seed=19)
    # Overwrite central 128x128 patch with smooth blurred fill (simulating local airbrushing/inpainting)
    noisy[96:224, 96:224] = cv2.GaussianBlur(noisy[96:224, 96:224], (15, 15), 5.0)
    png_bytes = _encode_image(noisy, fmt="PNG")

    noise_res = analyze_noise_residual(raw_bytes=png_bytes, scan_id="s-n1", run_id="r-n1")
    _assert_all_evidence_explained(noise_res["evidence"])
    assert noise_res["summary"]["status"] == "completed"
    assert noise_res["visualization_bytes"].startswith(b"\x89PNG\r\n\x1a\n")
    assert len(noise_res["summary"]["inconsistent_regions"]) >= 1
    assert any(e["severity"] == "medium" for e in noise_res["evidence"])

    # Tiny <48px image returns inconclusive cleanly
    tiny_bytes = _encode_image(np.zeros((24, 24, 3), dtype=np.uint8), fmt="PNG")
    tiny_res = analyze_noise_residual(raw_bytes=tiny_bytes, scan_id="s-n2", run_id="r-n2")
    assert tiny_res["summary"]["status"] == "inconclusive"
    assert tiny_res["visualization_bytes"] is None


def test_5_copy_move_cloning_vs_periodic_natural_pattern():
    """Verify ORB+RANSAC+ZNCC detects genuine cloned patches while suppressing periodic grids."""
    # Construct image with rich textured background + distinct textured object cloned from (40,40) to (250,240)
    rng = np.random.default_rng(101)
    canvas = np.full((420, 420, 3), 235, dtype=np.uint8)
    stamp = Image.new("RGB", (110, 110), color=(240, 242, 246))
    draw = ImageDraw.Draw(stamp)
    for k in range(18):
        x = int(rng.integers(8, 90))
        y = int(rng.integers(8, 90))
        w = int(rng.integers(10, 26))
        col = tuple(int(c) for c in rng.integers(20, 160, size=3))
        draw.rectangle([x, y, x + w, y + w], outline=col, width=2)
        draw.line([x, y + w, min(105, x + 22), max(5, y - 6)], fill=col, width=2)
    stamp_arr = np.asarray(stamp, dtype=np.uint8)
    canvas[40:150, 40:150] = stamp_arr
    canvas[240:350, 250:360] = stamp_arr
    # Slight smooth background texture elsewhere
    canvas[180:220, 60:180] = rng.integers(210, 225, (40, 120, 3), dtype=np.uint8)

    clone_png = _encode_image(canvas, fmt="PNG")
    cm_res = analyze_copy_move(raw_bytes=clone_png, scan_id="s-cm1", run_id="r-cm1")
    _assert_all_evidence_explained(cm_res["evidence"])
    assert cm_res["summary"]["status"] == "completed"
    assert cm_res["summary"]["candidate_pair_count"] >= 1
    assert any(e["severity"] in {"medium", "high"} for e in cm_res["evidence"])
    assert cm_res["visualization_bytes"].startswith(b"\x89PNG\r\n\x1a\n")

    # Regular tiled checkerboard pattern (repeating across many shifts) should NOT escalate as tampering
    tile = np.zeros((64, 64, 3), dtype=np.uint8)
    tile[:32, :32] = 220
    tile[32:, 32:] = 220
    tile[8:24, 8:24] = 90
    checker = np.tile(tile, (6, 6, 1))
    checker_png = _encode_image(checker, fmt="PNG")
    grid_res = analyze_copy_move(raw_bytes=checker_png, scan_id="s-cm2", run_id="r-cm2")
    assert all(e["severity"] == "info" for e in grid_res["evidence"])


def test_6_resampling_fft_and_pretrained_model_adapter():
    """Verify 2D FFT resampling separates JPEG 8x8 grid from upscaled interpolation and adapter stays honest."""
    # Up-sample a textured image by 1.37x using bicubic resampling to introduce interpolation periodicity
    small = _make_textured_base(220, 220, seed=55)
    upscaled = cv2.resize(small, (301, 301), interpolation=cv2.INTER_CUBIC)
    up_png = _encode_image(upscaled, fmt="PNG")

    rs_res = analyze_resampling(raw_bytes=up_png, scan_id="s-rs1", run_id="r-rs1")
    _assert_all_evidence_explained(rs_res["evidence"])
    assert rs_res["summary"]["status"] == "completed"
    assert rs_res["summary"]["non_grid_peak_snr"] > 3.0
    assert rs_res["visualization_bytes"].startswith(b"\x89PNG\r\n\x1a\n")

    # Pretrained adapter reports honest deferred status with audited candidates and no fake probabilities
    pm_res = evaluate_pretrained_model_adapter(
        raw_bytes=up_png, scan_id="s-pm1", run_id="r-pm1"
    )
    _assert_all_evidence_explained(pm_res["evidence"])
    assert pm_res["summary"]["available"] is False
    assert pm_res["summary"]["status"] == "deferred_no_verified_local_model"
    assert len(pm_res["summary"]["audited_candidates"]) >= 3


# ---------- API, MongoDB Persistence, Error Handling, and Isolation Integration Tests ----------


def test_7_full_api_lifecycle_persistence_streaming_and_cleanup(
    client, isolated_phase8_env, cleanup_scan_ids
):
    """Test upload -> run forensics twice -> MongoDB persistence -> PNG streaming -> non-destructive delete."""
    jpg_bytes = _make_exif_jpeg_with_anomalies()
    expected_sha = compute_sha256_bytes(jpg_bytes)

    up_resp = client.post(
        "/api/v1/scans/upload",
        files={"file": ("evidence_photo.jpg", jpg_bytes, JPEG_MIME)},
        data={"source": "upload"},
    )
    assert up_resp.status_code == 201
    scan_id = up_resp.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    health_resp = client.get("/api/v1/image-forensics/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ready"
    assert health_resp.json()["pretrained_model"]["available"] is False

    # Initial GET returns clean not_started state
    initial = client.get(f"/api/v1/scans/{scan_id}/image-forensics")
    assert initial.status_code == 200
    assert initial.json()["image_forensics_status"] == "not_started"
    assert initial.json()["run_id"] is None

    # Execute Run 1 and Run 2
    run1_resp = client.post(f"/api/v1/scans/{scan_id}/image-forensics")
    assert run1_resp.status_code == 200, run1_resp.text
    run1 = run1_resp.json()
    run1_id = run1["run_id"]

    assert run1["image_forensics_status"] == "completed"
    assert run1["file_sha256"] == expected_sha
    assert run1["original_file_unchanged"] is True
    assert run1["image_format"] == "JPEG"
    assert run1["anomaly_score_label"] == "Technical anomaly index — not a probability of manipulation."
    assert run1["artifacts"]["ela_heatmap"]["available"] is True
    assert run1["artifacts"]["noise_residual"]["available"] is True
    assert run1["artifacts"]["copy_move_overlay"]["available"] is True
    assert run1["artifacts"]["resampling_map"]["available"] is True
    _assert_all_evidence_explained(run1["evidence"])

    # Verify streamed PNG visualization endpoints & security headers
    for art_name in ("ela_heatmap", "noise_residual", "copy_move_overlay", "resampling_map"):
        art_resp = client.get(
            f"/api/v1/scans/{scan_id}/image-forensics/artifacts/{art_name}?run_id={run1_id}"
        )
        assert art_resp.status_code == 200
        assert art_resp.headers["content-type"] == "image/png"
        assert art_resp.headers["x-content-type-options"] == "nosniff"
        assert art_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

    run2 = client.post(f"/api/v1/scans/{scan_id}/image-forensics").json()
    assert run2["run_id"] != run1_id
    assert len(run2["previous_runs"]) == 2
    assert client.get(f"/api/v1/scans/{scan_id}/image-forensics/{run1_id}").status_code == 200

    # Confirm MongoDB persistence in `trustmatrix` without raw image binaries or path leaks
    db = get_database()
    assert db.name == "trustmatrix"
    stored = db["detection_results"].find_one(
        {"scan_id": scan_id, "run_id": run1_id, "module": IMAGE_FORENSICS_MODULE_NAME}
    )
    assert stored is not None
    for k, v in stored.items():
        assert not isinstance(v, bytes), f"Raw binary stored in MongoDB field {k}"

    rel_ela = stored["artifacts"]["ela_heatmap"]["relative_storage_path"]
    assert resolve_safe_storage_path(isolated_phase8_env, rel_ela).is_file()

    # Original file must remain byte-for-byte intact
    fdoc = db["scan_files"].find_one({"scan_id": scan_id})
    orig_path = resolve_safe_storage_path(isolated_phase8_env, fdoc["relative_storage_path"])
    assert compute_sha256_bytes(orig_path.read_bytes()) == expected_sha

    # Delete scan must clean DB + generated PNG artifacts
    del_resp = client.delete(f"/api/v1/scans/{scan_id}")
    assert del_resp.status_code == 200
    assert not (isolated_phase8_env / rel_ela).exists()
    assert db["detection_results"].count_documents({"scan_id": scan_id}) == 0


def test_8_png_workflow_corrupted_image_and_error_paths(
    client, isolated_phase8_env, cleanup_scan_ids
):
    """Verify PNG N/A ELA behavior, non-image rejection, corrupted bytes handling, and 400/404 paths."""
    # PNG workflow: ELA unavailable -> 404 on ela_heatmap artifact
    png_bytes = _encode_image(_make_textured_base(160, 160), fmt="PNG")
    png_scan = client.post(
        "/api/v1/scans/upload",
        files={"file": ("sample.png", png_bytes, PNG_MIME)},
        data={"source": "upload"},
    ).json()
    png_id = png_scan["scan_id"]
    cleanup_scan_ids.append(png_id)

    png_res = client.post(f"/api/v1/scans/{png_id}/image-forensics")
    assert png_res.status_code == 200
    body = png_res.json()
    assert body["ela_summary"]["status"] == "not_applicable"
    assert body["artifacts"]["ela_heatmap"]["available"] is False
    assert (
        client.get(f"/api/v1/scans/{png_id}/image-forensics/artifacts/ela_heatmap").status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/scans/{png_id}/image-forensics/artifacts/invalid_name").status_code
        == 400
    )

    # Non-image (text scan) rejected with HTTP 400
    txt_scan = client.post(
        "/api/v1/scans/text",
        json={"text": "This plain text submission must not run image forensics."},
    ).json()
    cleanup_scan_ids.append(txt_scan["scan_id"])
    assert client.post(f"/api/v1/scans/{txt_scan['scan_id']}/image-forensics").status_code == 400

    # Unknown scan_id returns 404
    missing_id = "00000000-0000-0000-0000-000000000000"
    assert client.post(f"/api/v1/scans/{missing_id}/image-forensics").status_code == 404
    assert client.get(f"/api/v1/scans/{missing_id}/image-forensics").status_code == 404

    # Corrupt stored JPEG bytes cleanly handled without crash and marks failed state
    bad_scan_up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("corrupt_target.jpg", _encode_image(_make_textured_base(80, 80), "JPEG"), JPEG_MIME)},
        data={"source": "upload"},
    ).json()
    bad_id = bad_scan_up["scan_id"]
    cleanup_scan_ids.append(bad_id)
    bad_fdoc = get_database()["scan_files"].find_one({"scan_id": bad_id})
    bad_path = resolve_safe_storage_path(isolated_phase8_env, bad_fdoc["relative_storage_path"])
    bad_path.write_bytes(b"\xff\xd8\xff\xe0CORRUPTED_TRUNCATED_JPEG")

    bad_run = client.post(f"/api/v1/scans/{bad_id}/image-forensics")
    assert bad_run.status_code == 400
    bad_scan = get_database()["scans"].find_one({"scan_id": bad_id})
    assert bad_scan["image_forensics_status"] == "failed"
    assert bad_scan["status"] == "queued"


def test_9_phase8_database_isolation():
    """Confirm Phase 8 exclusively targets `trustmatrix` and blocks `mentora` everywhere."""
    settings = get_settings()
    assert settings.mongodb_db_name == "trustmatrix"
    db = get_database()
    assert db.name == "trustmatrix"

    for forbidden in ("mentora", "MENTORA", "trustmatrix_test"):
        with pytest.raises(ValidationError):
            Settings(mongodb_db_name=forbidden)
        with pytest.raises(ValueError):
            _ensure_safe_db_name(forbidden)

    img_dir = PROJECT_ROOT / "backend" / "app" / "services" / "image_forensics"
    for py_file in img_dir.glob("*.py"):
        assert "mentora" not in py_file.read_text(encoding="utf-8").lower()


def test_10_model_adapter_stays_fail_closed_with_verified_manifest(tmp_path, monkeypatch):
    """A SHA-256-verified manifest must not make the adapter claim a usable model or emit scores."""
    import hashlib

    from app.services.image_forensics import model_adapter

    weights = tmp_path / "weights.onnx"
    weights.write_bytes(b"placeholder-weights-for-manifest-check-only")
    (tmp_path / model_adapter.MANIFEST_FILENAME).write_text(
        json.dumps(
            {
                "model_id": "local-test-model",
                "license": "MIT",
                "weights_file": "weights.onnx",
                "sha256": hashlib.sha256(weights.read_bytes()).hexdigest(),
                "evaluation_verified": True,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(model_adapter, "DEFAULT_IMAGE_MODEL_DIR", tmp_path)

    status = model_adapter.get_pretrained_model_status()
    assert status["sha256_verified"] is True
    assert status["available"] is False
    assert status["enabled"] is False
    assert status["status"] == "verified_manifest_inference_not_integrated"

    res = evaluate_pretrained_model_adapter(raw_bytes=b"", scan_id="s-pm2", run_id="r-pm2")
    assert res["summary"]["available"] is False
    assert all(e["severity"] == "info" for e in res["evidence"])
    dumped = json.dumps(res, default=str).lower()
    for forbidden in ("probability", "confidence", "accuracy="):
        assert forbidden not in dumped

    # Tampered weights must fail verification
    weights.write_bytes(b"tampered")
    assert model_adapter.get_pretrained_model_status()["status"] == "verification_failed"


# ---------- Failure-injection tests: orchestration / persistence recovery ----------


def _stored_files(storage_dir, subdir: str) -> set[str]:
    target = storage_dir / subdir
    return {p.name for p in target.rglob("*") if p.is_file()} if target.exists() else set()


def _upload_jpeg_and_run_once(client, cleanup_scan_ids) -> tuple[str, str, str]:
    jpg_bytes = _make_exif_jpeg_with_anomalies()
    up = client.post(
        "/api/v1/scans/upload",
        files={"file": ("recovery.jpg", jpg_bytes, JPEG_MIME)},
        data={"source": "upload"},
    )
    assert up.status_code == 201
    scan_id = up.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)
    first = client.post(f"/api/v1/scans/{scan_id}/image-forensics")
    assert first.status_code == 200, first.text
    return scan_id, first.json()["run_id"], compute_sha256_bytes(jpg_bytes)


def _assert_failed_run_fully_rolled_back(
    client, storage_dir, scan_id, good_run_id, expected_sha, artifacts_before, evidence_before, response,
    expected_status=500,
) -> None:
    db = get_database()
    assert db.name == "trustmatrix"

    # Database outages remain HTTP 503; processing failures remain HTTP 500.
    assert response.status_code == expected_status
    detail = response.json()["detail"]
    if expected_status == 503:
        assert "Database service is temporarily unavailable" in detail
    else:
        assert "Partial results from this run were discarded" in detail
    assert str(storage_dir) not in detail and "forensics/" not in detail and "injected" not in detail

    # Scan is `failed`, never stuck in `processing`; latest successful run pointer preserved
    scan = db["scans"].find_one({"scan_id": scan_id})
    assert scan["image_forensics_status"] == "failed"
    assert "Partial results from this run were discarded" in scan["image_forensics_error"]
    assert scan["image_forensics_latest_run_id"] == good_run_id
    assert scan["status"] == "queued"

    # No incomplete run record or orphaned evidence from the failed run
    run_ids = set(db["detection_results"].distinct("run_id", {"scan_id": scan_id}))
    assert run_ids == {good_run_id}
    assert set(db["evidence"].distinct("run_id", {"scan_id": scan_id})) == {good_run_id}
    assert db["evidence"].count_documents({"scan_id": scan_id}) == evidence_before

    # No orphaned artifact or temp files; previous run's artifacts untouched
    assert _stored_files(storage_dir, "forensics") == artifacts_before
    assert _stored_files(storage_dir, "temp") == set()

    # Original upload byte-for-byte intact
    fdoc = db["scan_files"].find_one({"scan_id": scan_id})
    assert fdoc["sha256"] == expected_sha
    orig_path = resolve_safe_storage_path(storage_dir, fdoc["relative_storage_path"])
    assert compute_sha256_bytes(orig_path.read_bytes()) == expected_sha

    # Previous successful run still fully retrievable, including its artifacts
    prev = client.get(f"/api/v1/scans/{scan_id}/image-forensics/{good_run_id}")
    assert prev.status_code == 200
    assert prev.json()["image_forensics_status"] == "completed"
    art = client.get(
        f"/api/v1/scans/{scan_id}/image-forensics/artifacts/ela_heatmap?run_id={good_run_id}"
    )
    assert art.status_code == 200 and art.content.startswith(b"\x89PNG\r\n\x1a\n")
    latest = client.get(f"/api/v1/scans/{scan_id}/image-forensics").json()
    assert latest["run_id"] == good_run_id


def test_11_artifact_persistence_failure_rolls_back_run(
    client, isolated_phase8_env, cleanup_scan_ids, monkeypatch
):
    """An OSError mid-way through artifact writes marks `failed` and removes partial PNGs."""
    from app.services.image_forensics import image_forensics_service

    scan_id, good_run_id, expected_sha = _upload_jpeg_and_run_once(client, cleanup_scan_ids)
    db = get_database()
    artifacts_before = _stored_files(isolated_phase8_env, "forensics")
    evidence_before = db["evidence"].count_documents({"scan_id": scan_id})
    assert len(artifacts_before) == 4

    real_save = image_forensics_service.save_forensic_artifact_bytes
    calls = {"n": 0}

    def failing_save(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] > 2:  # first two artifacts are written, third write fails
            raise OSError("injected disk failure at /secret/internal/path")
        return real_save(*args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(image_forensics_service, "save_forensic_artifact_bytes", failing_save)
        resp = client.post(f"/api/v1/scans/{scan_id}/image-forensics")

    assert calls["n"] == 3
    assert "/secret/internal/path" not in resp.text
    _assert_failed_run_fully_rolled_back(
        client, isolated_phase8_env, scan_id, good_run_id, expected_sha,
        artifacts_before, evidence_before, resp,
    )


@pytest.mark.parametrize(
    ("failing_collection", "failing_method"),
    [("evidence", "insert_many"), ("detection_results", "insert_one")],
)
def test_12_mongodb_persistence_failure_rolls_back_run(
    client, isolated_phase8_env, cleanup_scan_ids, monkeypatch, failing_collection, failing_method
):
    """A MongoDB write failure on evidence or the run record leaves no orphans and marks `failed`."""
    from pymongo.collection import Collection
    from pymongo.errors import PyMongoError

    scan_id, good_run_id, expected_sha = _upload_jpeg_and_run_once(client, cleanup_scan_ids)
    db = get_database()
    artifacts_before = _stored_files(isolated_phase8_env, "forensics")
    evidence_before = db["evidence"].count_documents({"scan_id": scan_id})

    real_method = getattr(Collection, failing_method)
    triggered = {"hit": False}

    def failing_write(self, *args, **kwargs):
        if self.name == failing_collection and self.database.name == "trustmatrix":
            triggered["hit"] = True
            raise PyMongoError("injected write failure mongodb+srv://user:pw@host")
        return real_method(self, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Collection, failing_method, failing_write)
        resp = client.post(f"/api/v1/scans/{scan_id}/image-forensics")

    assert triggered["hit"] is True
    assert "mongodb+srv" not in resp.text and "pw@host" not in resp.text
    _assert_failed_run_fully_rolled_back(
        client, isolated_phase8_env, scan_id, good_run_id, expected_sha,
        artifacts_before, evidence_before, resp,
        expected_status=503,
    )

    # Recovery: a subsequent run succeeds normally after the transient failure
    retry = client.post(f"/api/v1/scans/{scan_id}/image-forensics")
    assert retry.status_code == 200
    assert retry.json()["image_forensics_status"] == "completed"
    assert db["scans"].find_one({"scan_id": scan_id})["image_forensics_status"] == "completed"


def test_13_failure_logs_never_leak_uris_paths_or_tracebacks(
    client, isolated_phase8_env, cleanup_scan_ids, monkeypatch, caplog
):
    """Failure and cleanup logs carry only scan_id/run_id and exception class names."""
    import logging

    from pymongo.collection import Collection
    from pymongo.errors import PyMongoError

    from app.services.image_forensics import image_forensics_service

    fake_uri = "mongodb+srv://leak_user:leak_pass@leak-cluster.example.net/?appName=Leak"
    fake_path = "/Users/internal/secret_storage/forensics/leak.png"
    secret_text = f"{fake_uri} {fake_path}"

    scan_id, _good_run_id, _sha = _upload_jpeg_and_run_once(client, cleanup_scan_ids)

    real_save = image_forensics_service.save_forensic_artifact_bytes
    save_calls = {"n": 0}

    def failing_save(*args, **kwargs):
        save_calls["n"] += 1
        if save_calls["n"] == 1:  # one artifact is written so the artifact-cleanup path runs
            return real_save(*args, **kwargs)
        raise OSError(f"injected artifact failure {secret_text}")

    def failing_delete(*args, **kwargs):
        raise OSError(f"injected cleanup failure {secret_text}")

    real_delete_many = Collection.delete_many
    real_update_one = Collection.update_one

    def failing_delete_many(self, *args, **kwargs):
        if self.name in {"evidence", "detection_results"}:
            raise PyMongoError(f"injected rollback failure {secret_text}")
        return real_delete_many(self, *args, **kwargs)

    def failing_update_one(self, filter_doc, update, *args, **kwargs):
        if self.name == "scans" and update.get("$set", {}).get("image_forensics_status") == "failed":
            raise PyMongoError(f"injected status failure {secret_text}")
        return real_update_one(self, filter_doc, update, *args, **kwargs)

    # Every failure/cleanup step raises an exception carrying the fake URI and path, so all
    # four log calls (failure, evidence/run rollback, artifact rollback, status update) run.
    caplog.set_level(logging.DEBUG, logger=image_forensics_service.__name__)
    with monkeypatch.context() as m:
        m.setattr(image_forensics_service, "save_forensic_artifact_bytes", failing_save)
        m.setattr(image_forensics_service, "safe_delete_stored_file", failing_delete)
        m.setattr(Collection, "delete_many", failing_delete_many)
        m.setattr(Collection, "update_one", failing_update_one)
        resp = client.post(f"/api/v1/scans/{scan_id}/image-forensics")

    # Safe API response is preserved
    assert resp.status_code == 500
    assert "Partial results from this run were discarded" in resp.json()["detail"]
    assert "(OSError)" in resp.json()["detail"]

    records = [r for r in caplog.records if r.name == image_forensics_service.__name__]
    messages = [r.getMessage() for r in records]
    assert any("failed (OSError); rolling back partial results" in msg for msg in messages)
    assert any("Could not remove partial evidence records" in msg and "(PyMongoError)" in msg for msg in messages)
    assert any("Could not remove partial detection_results records" in msg for msg in messages)
    assert any("Could not remove partial artifact" in msg and "(OSError)" in msg for msg in messages)
    assert any("Could not mark scan" in msg and "(PyMongoError)" in msg for msg in messages)
    assert save_calls["n"] == 2

    # No tracebacks, exception messages, URIs, credentials, or internal paths in any captured log
    for record in records:
        assert record.exc_info is None
        assert record.exc_text is None
    full_log = caplog.text
    for forbidden in (
        "mongodb+srv://", "leak_user", "leak_pass", "leak-cluster",
        "/Users/internal", "secret_storage", "leak.png", "injected", "Traceback",
    ):
        assert forbidden not in full_log, forbidden
        assert forbidden not in resp.text, forbidden
