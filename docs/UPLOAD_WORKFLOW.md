# TrustMatrix AI — Multi-Input Upload & Camera Workflow (Phase 4)

This guide explains how TrustMatrix AI validates, hashes, preprocesses, and stores documents, images, camera captures, and pasted Bangla/English text in a beginner-friendly way.

---

## 1. Supported Formats

| Category | Extensions | Max Size (Default) | Notes |
| :--- | :--- | :--- | :--- |
| **Documents** | `.pdf`, `.docx` | `20 MB` (`MAX_UPLOAD_SIZE_MB`) | Verified by PDF header/footer and OOXML ZIP inspection. |
| **Images & Screenshots** | `.jpg`, `.jpeg`, `.png` | `20 MB` (`MAX_UPLOAD_SIZE_MB`) | Verified by magic bytes + Pillow decode + OpenCV working copy. |
| **Camera Captures** | `.jpg` / `.png` (`source=camera`) | `20 MB` | Captured via browser `getUserMedia` + HTML5 `<canvas>`. |
| **Pasted Text** | UTF-8 JSON (`POST /api/v1/scans/text`) | `100,000` chars (`MAX_TEXT_CHARS`) | Supports Bangla (`বাংলা`), English, and mixed passages. |
| **Legacy `.doc`** | Rejected unless safe converter configured | — | Returns a clear HTTP `415` message advising export to `.docx` or `.pdf`. |

---

## 2. Multi-Layer File Validation & Magic Bytes

TrustMatrix AI never trusts the file extension or browser-supplied `Content-Type` header on its own. Every upload passes through `backend/app/services/file_processing/file_validator.py`:

1. **Filename Sanitization & Path Traversal Check:** Rejects null bytes, control characters, directory slashes, and `..` traversal sequences.
2. **Extension & MIME Consistency:** Rejects unsupported extensions and mismatches (for example, uploading a `.pdf` filename with `Content-Type: image/png`).
3. **Magic Bytes (File Signatures) & Structural Checks:**
   - **PDF (`.pdf`):** Must begin with `%PDF-1.` or `%PDF-2.` and include PDF object markers (`obj` / `endobj`) and `%%EOF`.
   - **JPEG (`.jpg`, `.jpeg`):** Must start with `FF D8 FF` and pass `Pillow` image verification within safe pixel bounds (`<= 80M` pixels).
   - **PNG (`.png`):** Must start with `89 50 4E 47 0D 0A 1A 0A` (`\x89PNG\r\n\x1a\n`) and pass `Pillow` verification.
   - **DOCX (`.docx`):** Must begin with `PK\x03\x04` (ZIP container), stay within strict **ZIP bomb limits** (entry count `<= 2000`, uncompressed total `<= 100 MB`, compression ratio `<= 100:1`), contain both `[Content_Types].xml` and `word/document.xml` (parsed safely without XML `<!ENTITY` declarations), and contain no `word/vbaProject.bin` macros.

---

## 3. SHA-256 Hashing

Every uploaded file or UTF-8 text passage is hashed using `hashlib.sha256` (`file_hash.py`). The 64-character hexadecimal SHA-256 digest provides a tamper-evident fingerprint recorded in `trustmatrix.scan_files` and returned in the upload confirmation.

---

## 4. Secure Local File Storage

Files are stored outside the frontend web root under `backend/storage/` (ignored by `.gitignore`):

```text
backend/storage/
├── uploads/      # Unaltered original uploaded documents & images (<uuid>.<ext>)
├── processed/    # Non-destructive OpenCV preprocessed image copies
├── texts/        # UTF-8 encoded pasted text passages (<uuid>.txt)
└── temp/         # Atomic staging files (*.part) cleaned automatically
```

- **Randomized Filenames:** Physical files use generated UUIDs (`<file_id>.pdf`), never user-supplied filenames.
- **Atomic Writes & Permissions:** Files are written to `temp/*.part` with `0600` permissions, flushed (`fsync`), and atomically moved into place.
- **Path Confinement:** `resolve_safe_storage_path()` verifies every resolved path stays inside `backend/storage/`, and internal filesystem paths are never returned in API responses.
- **Rollback & Deletion Cleanup:** If MongoDB insertion fails, newly written disk files are deleted immediately. Calling `DELETE /api/v1/scans/{scan_id}` removes `scans`, `scan_files`, and confined disk files safely.

---

## 5. Browser Camera Capture & OpenCV Preprocessing

- **Frontend (`CameraCapture.jsx`):** Requests camera access with `navigator.mediaDevices.getUserMedia` (preferring `environment` camera on mobile devices), renders a live `<video>` stream, captures a JPEG frame via `<canvas>`, allows **Retake** or **Confirm & Upload** (`source=camera`), stops all camera tracks on capture or unmount, and provides a one-click **File Upload Fallback** if permission is denied or no camera exists.
- **Backend (`image_preprocessor.py`):**
  - Preserves the original uploaded image untouched in `uploads/`.
  - Applies EXIF orientation normalization, gentle bilateral denoising, and LAB `CLAHE` brightness/contrast normalization onto a separate file in `processed/`.
  - For `source=camera`, searches for a convex four-corner document contour (`22%–96%` of frame area) and applies `cv2.getPerspectiveTransform` + `cv2.warpPerspective` when reliable; otherwise preserves the full frame without aggressive cropping.
  - **Important:** Preprocessing improves visual clarity for upcoming OCR stages and never proves image or document authenticity.

---

## 6. MongoDB Records Created

Each intake creates two linked documents in the `trustmatrix` database:
1. **`scans`:** `scan_id` (UUID), `input_type` (`document`, `image`, or `text`), `original_filename`, `status` (`queued`), `risk_score` (`null`), `confidence_level` (`null`), `created_at`, `updated_at`.
2. **`scan_files`:** `file_id`, `scan_id`, `original_filename`, `stored_filename`, `relative_storage_path` (internal only), `extension`, `detected_content_type`, `size_bytes`, `sha256`, `source` (`upload`, `camera`, or `paste`), `preprocessing_status`, `created_at`.

---

## 7. Error Handling Summary

- `400 Bad Request` — Empty file/text, invalid magic-byte signature, corrupted PDF/image/DOCX, macro-enabled Word file, path traversal filename, or ZIP bomb ratio.
- `413 Content Too Large` — File exceeds `MAX_UPLOAD_SIZE_MB` (`20 MB`) or text exceeds `MAX_TEXT_CHARS` (`100,000` chars).
- `415 Unsupported Media Type` — Unsupported file extension, legacy `.doc`, or declared MIME mismatch.
- `503 Service Unavailable` — MongoDB temporarily unavailable (partial disk files rolled back automatically).

---

## 8. How to Test Uploads

Run the automated test suite (uses isolated temporary storage and cleans up all test records):

```bash
cd backend
source .venv/bin/activate
pytest tests/test_phase4_uploads.py -v
```

Or test interactively in the UI at **http://localhost:5185**:
- **Documents & Camera:** `http://localhost:5185/analysis/document`
- **Images & Preprocessing Preview:** `http://localhost:5185/analysis/image`
- **Bangla & English Text:** `http://localhost:5185/analysis/text`
- **Stored Records & Metadata:** `http://localhost:5185/history`
