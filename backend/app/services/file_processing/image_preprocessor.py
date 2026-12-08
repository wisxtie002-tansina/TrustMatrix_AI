"""Non-destructive OpenCV + Pillow image preprocessing for TrustMatrix AI."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageOps

from app.services.file_processing.file_storage import save_processed_bytes

try:
    import cv2

    HAS_OPENCV = True
except ImportError:  # pragma: no cover
    cv2 = None  # type: ignore[assignment]
    HAS_OPENCV = False

EXIF_ORIENTATION_TAG = 274


@dataclass(frozen=True)
class PreprocessingResult:
    """Outcome of generating a preprocessed working copy of an image."""

    status: str
    method: str
    exif_orientation_corrected: bool
    perspective_corrected: bool
    enhancements_applied: list[str]
    note: str
    processed_relative_path: str | None

    def to_public_dict(self) -> dict:
        """Return safe metadata suitable for API responses (no filesystem paths)."""
        return {
            "status": self.status,
            "method": self.method,
            "exif_orientation_corrected": self.exif_orientation_corrected,
            "perspective_corrected": self.perspective_corrected,
            "enhancements_applied": self.enhancements_applied,
            "has_processed_preview": self.processed_relative_path is not None,
            "note": self.note,
        }


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    """Order 4 quadrilateral vertices as top-left, top-right, bottom-right, bottom-left."""
    rect = np.zeros((4, 2), dtype="float32")
    sums = pts.sum(axis=1)
    rect[0] = pts[np.argmin(sums)]
    rect[2] = pts[np.argmax(sums)]

    diffs = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diffs)]
    rect[3] = pts[np.argmax(diffs)]
    return rect


def _detect_and_warp_document(bgr_image: np.ndarray) -> tuple[np.ndarray, bool]:
    """Attempt conservative 4-corner document boundary detection and perspective warp."""
    height, width = bgr_image.shape[:2]
    image_area = float(height * width)
    if height < 120 or width < 120:
        return bgr_image, False

    gray = cv2.cvtColor(bgr_image, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 60, 180)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(
        closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:5]

    for contour in contours:
        area = cv2.contourArea(contour)
        if area < 0.22 * image_area or area > 0.96 * image_area:
            continue

        perimeter = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * perimeter, True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            pts = approx.reshape(4, 2).astype("float32")
            rect = _order_quad_points(pts)
            (tl, tr, br, bl) = rect

            width_top = float(np.linalg.norm(tr - tl))
            width_bottom = float(np.linalg.norm(br - bl))
            max_width = int(max(width_top, width_bottom))

            height_right = float(np.linalg.norm(tr - br))
            height_left = float(np.linalg.norm(tl - bl))
            max_height = int(max(height_right, height_left))

            if max_width < 80 or max_height < 80:
                continue

            destination = np.array(
                [
                    [0, 0],
                    [max_width - 1, 0],
                    [max_width - 1, max_height - 1],
                    [0, max_height - 1],
                ],
                dtype="float32",
            )
            matrix = cv2.getPerspectiveTransform(rect, destination)
            warped = cv2.warpPerspective(bgr_image, matrix, (max_width, max_height))
            return warped, True

    return bgr_image, False


def preprocess_uploaded_image(
    image_bytes: bytes,
    file_id: str,
    extension: str,
    source: str,
    storage_root: Path,
) -> PreprocessingResult:
    """Generate a preprocessed image copy while preserving the original untouched."""
    enhancements: list[str] = []
    exif_corrected = False
    perspective_corrected = False

    try:
        with Image.open(BytesIO(image_bytes)) as pil_img:
            exif = pil_img.getexif()
            orientation = exif.get(EXIF_ORIENTATION_TAG, 1) if exif else 1
            if orientation != 1:
                exif_corrected = True
                enhancements.append("exif_orientation_correction")

            transposed = ImageOps.exif_transpose(pil_img)
            rgb_img = transposed.convert("RGB")

        if HAS_OPENCV and cv2 is not None:
            rgb_array = np.array(rgb_img)
            bgr_image = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)

            if source == "camera":
                bgr_image, perspective_corrected = _detect_and_warp_document(bgr_image)
                if perspective_corrected:
                    enhancements.append("document_perspective_correction")

            # Edge-preserving noise reduction
            denoised = cv2.bilateralFilter(bgr_image, d=5, sigmaColor=35, sigmaSpace=35)
            enhancements.append("noise_reduction")

            # Gentle LAB L-channel brightness & contrast normalization
            lab = cv2.cvtColor(denoised, cv2.COLOR_BGR2LAB)
            l_channel, a_channel, b_channel = cv2.split(lab)
            mean_luminance = float(np.mean(l_channel))
            if mean_luminance < 105.0:
                gamma = 0.85
                lut = np.array(
                    [((i / 255.0) ** gamma) * 255 for i in range(256)],
                    dtype="uint8",
                )
                l_channel = cv2.LUT(l_channel, lut)
                enhancements.append("brightness_enhancement")

            clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
            l_enhanced = clahe.apply(l_channel)
            enhancements.append("contrast_enhancement")

            merged_lab = cv2.merge((l_enhanced, a_channel, b_channel))
            final_rgb = cv2.cvtColor(merged_lab, cv2.COLOR_LAB2RGB)
            output_pil = Image.fromarray(final_rgb)
            method_name = (
                "opencv_perspective_denoise_clahe"
                if perspective_corrected
                else "opencv_denoise_clahe"
            )
        else:  # pragma: no cover - Pillow fallback
            output_pil = ImageOps.autocontrast(rgb_img, cutoff=1)
            output_pil = ImageEnhance.Sharpness(output_pil).enhance(1.1)
            enhancements.append("pillow_autocontrast")
            method_name = "pillow_fallback_autocontrast"

        out_buffer = BytesIO()
        save_ext = ".png" if extension.lower() == ".png" else ".jpg"
        if save_ext == ".png":
            output_pil.save(out_buffer, format="PNG", optimize=True)
        else:
            output_pil.save(out_buffer, format="JPEG", quality=92)

        processed_rel_path = save_processed_bytes(
            out_buffer.getvalue(),
            file_id=file_id,
            extension=save_ext,
            storage_root=storage_root,
        )

        if source == "camera" and not perspective_corrected:
            boundary_note = (
                "No reliable four-corner document boundary was detected; "
                "the full frame was preserved without aggressive cropping. "
            )
        elif source == "camera" and perspective_corrected:
            boundary_note = (
                "Four-corner document boundary detected and perspective-aligned. "
            )
        else:
            boundary_note = "Original image framing preserved without cropping. "

        note = (
            f"{boundary_note}Original upload remains unaltered; preprocessing "
            "prepares a separate working copy and does not establish authenticity."
        )

        return PreprocessingResult(
            status="completed",
            method=method_name,
            exif_orientation_corrected=exif_corrected,
            perspective_corrected=perspective_corrected,
            enhancements_applied=enhancements,
            note=note,
            processed_relative_path=processed_rel_path,
        )
    except Exception as exc:
        return PreprocessingResult(
            status="failed",
            method="unavailable",
            exif_orientation_corrected=False,
            perspective_corrected=False,
            enhancements_applied=[],
            note=f"Preprocessing copy could not be generated ({type(exc).__name__}); original image preserved.",
            processed_relative_path=None,
        )
