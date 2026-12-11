# TrustMatrix AI — Bangla & English OCR Workflow (Phase 5)

This guide explains how TrustMatrix AI extracts printed Bangla (`বাংলা`), English, and mixed Bangla-English text from images, scanned documents, PDFs, and DOCX files using Tesseract 5, PyMuPDF, OpenCV, and `python-docx`.

---

## 1. What OCR Means & Tesseract 5 Architecture

**OCR (Optical Character Recognition)** converts pixels inside an image (such as a photo, screenshot, or scanned PDF page) into machine-readable Unicode text.

TrustMatrix AI uses **Tesseract OCR 5.x** in LSTM neural-network mode (`--oem 1`, automatic page segmentation `--psm 3`) paired with official **`tessdata_best`** models stored locally in `backend/models/tessdata/`:
- `ben.traineddata` — Printed Bengali (Bangla) script model
- `eng.traineddata` — Printed English (Latin) script model
- `osd.traineddata` — Orientation and Script Detection support
- Combined language string `ben+eng` for **Auto / Mixed** Bangla-English documents

---

## 2. Native Text Extraction vs. Printed OCR vs. Handwriting OCR

TrustMatrix AI strictly labels each extraction method so forensic reviewers always know how text was obtained:

| Document / Input Type | Method Label | Engine | Confidence Field | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Digital PDF page (has text stream) | `native_pdf_text` | PyMuPDF (`pymupdf`) | `null` | Direct extraction from PDF text layer (not OCR). |
| Scanned / image-only PDF page (or `force_ocr=true`) | `tesseract_ocr` | Tesseract 5 | `raw_tesseract_word_confidence` | Rendered safely at configurable DPI (`220` default), then OCR'd. |
| Word document (`.docx`) | `native_docx_text` | `python-docx` | `null` | Extracts paragraphs and tables in reading order without inventing page breaks. |
| Image / screenshot / camera photo | `tesseract_ocr` | Tesseract 5 | `raw_tesseract_word_confidence` | Preprocessed copy in memory; original upload untouched. |
| Handwritten notes | Experimental adapter (`orus_ocr_v0_adapter`) | Disabled by default | Not configured | **Never** represented as reliable Tesseract printed OCR. |

### Experimental Handwriting OCR Status (`mhabrar/Orus-OCR-V0`)
- Candidate evaluated: `mhabrar/Orus-OCR-V0` (`MIT License (Non-Commercial)` + upstream detector `datalab-to/indra-ocr` under modified OpenRAIL-M research/non-commercial terms).
- Because of non-commercial licensing restrictions and extra runtime requirements, `HANDWRITING_OCR_ENABLED=false` by default, and optional dependencies are isolated in `backend/requirements-handwriting-optional.txt`.
- When disabled or unconfigured, `/api/v1/ocr/health` and the UI explicitly report: **"Handwriting OCR is experimental and not configured."**

---

## 3. Image Preprocessing & Multi-Page PDF Pipeline

1. **Image OCR (`image_ocr.py`):**
   - Applies EXIF orientation correction, upscales small low-resolution inputs (`2x` bicubic while scaling bounding boxes back to original coordinates), runs mild edge-preserving denoising (`fastNlMeansDenoising`) and `CLAHE` contrast normalization (avoiding harsh binarization that breaks thin Bangla vowel matras `ি`, `ী`, `ু`, `ঁ`), and corrects small skew (`0.5°–10°`).
   - Never overwrites the original uploaded image in `backend/storage/uploads/`.
2. **Multi-Page PDF (`pdf_ocr.py`):**
   - Opens safely via `pymupdf` without executing embedded PDF JavaScript.
   - Enforces configurable `PDF_MAX_PAGES` (`50` default) and caps rendered pixel size (`<= 4200px`) to prevent memory exhaustion.
   - Inspects every page individually: digital pages use `native_pdf_text`, scanned pages render at `PDF_OCR_DPI` (`220`) and run `tesseract_ocr`, and `force_ocr=true` compares OCR word count against native PDF text to flag discrepancies.
3. **Unicode Normalization & Script Detection (`text_normalizer.py`):**
   - Applies Unicode `NFC` normalization without rewriting, translating, or spell-correcting OCR output.
   - Classifies script distribution via Unicode blocks (`U+0980–U+09FF` vs. Latin `A–Z/a–z`) as `Bangla`, `English`, `Mixed`, or `Unknown`.

---

## 4. Confidence Indicators & MongoDB Persistence

- Word-level confidences (`0–100`) and bounding boxes `(x, y, width, height)` are parsed from Tesseract TSV output (`Output.DICT`), ignoring non-word rows (`conf < 0`).
- **Tesseract confidence is NOT a calibrated accuracy probability.** The UI displays qualitative bands:
  - `>= 80`: **Higher OCR confidence**
  - `60–79.9`: **Moderate OCR confidence**
  - `< 60`: **Low OCR confidence** (with explicit user warnings and low-quality line list)
- **MongoDB Storage (`trustmatrix.ocr_results`):**
  - Stores one document per page/logical unit (`ocr_id`, `scan_id`, `ocr_run_id`, `page_number`, `extraction_method`, `engine`, `language_detected`, `extracted_text`, `word_count`, `mean_word_confidence`, `blocks` capped at `1500`/page, `processing_time_ms`, `warnings`, `created_at`).
  - Retrying OCR stages a new run, then publishes it through `scans.ocr_latest_run_id` only after every page is saved. Readers ignore incomplete staged pages. Failed persistence preserves prior results; successful publication cleans up the previous run on a best-effort basis. Legacy records without a run pointer remain readable.
  - Updates `scans.ocr_status` (`not_started` / `processing` / `completed` / `partial` / `failed`), `ocr_completed_at`, and `ocr_error` while leaving overall AI analysis `scans.status` as `queued`.

---

## 5. Measured Evaluation Results (`backend/scripts/evaluate_ocr.py`)

Measured on `Tesseract 5.5.5` with `tessdata_best` (`docs/ocr_evaluation_results.json`):

| Category | Samples | Mean CER | Mean WER | Avg Time | Empty Rate | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Printed Bangla** | 3 | `0.0000` | `0.0000` | `217.0 ms` | `0.00%` | Evaluated on clean rendered samples |
| **Printed English** | 3 | `0.0000` | `0.0000` | `135.3 ms` | `0.00%` | Evaluated on clean rendered samples |
| **Mixed Bangla-English** | 3 | `0.0191` | `0.1111` | `174.0 ms` | `0.00%` | Evaluated on clean rendered samples |
| **Bangla Handwriting** | 0 | — | — | — | — | **NOT VERIFIED** (adapter not configured) |
| **English Handwriting** | 0 | — | — | — | — | **NOT VERIFIED** (adapter not configured) |

> **Important Limitation:** Clean rendered digital images produce much lower CER/WER than blurry phone photos, skewed scans, low-contrast photocopies, or decorative Bangla fonts. Do not generalize this 9-sample functional check into a universal 90–95% real-world accuracy claim.

---

## 6. Installation & Testing Commands

```bash
# 1. Install Tesseract binary on macOS
brew install tesseract

# 2. Download official tessdata_best models (ben, eng, osd)
./backend/scripts/setup_ocr_models.sh

# 3. Install Python dependencies
cd backend
source .venv/bin/activate
pip install -r requirements.txt

# 4. Run OCR evaluation script
python scripts/evaluate_ocr.py

# 5. Run full Phase 2–5 automated test suite
pytest -v
```

---

## 7. সহজ বাংলায় সম্পূর্ণ OCR ওয়ার্কফ্লো (Bangla Guide)

### OCR কী?
**OCR (Optical Character Recognition)** হলো এমন একটি প্রযুক্তি, যা কোনো ছবি, স্ক্রিনশট বা স্ক্যান করা PDF ফাইল থেকে লেখা পড়ে কম্পিউটারে ব্যবহারযোগ্য ইউনিকোড (Unicode) টেক্সটে রূপান্তর করে।

### TrustMatrix AI কীভাবে কাজ করে?
১. **ফাইল আপলোড (Phase 4):** ব্যবহারকারী প্রথমে PDF, DOCX, JPG বা PNG ফাইল আপলোড করেন অথবা ক্যামেরা দিয়ে ছবি তোলেন। ফাইলটি নিরাপদভাবে `backend/storage/` ফোল্ডারে সংরক্ষিত হয় এবং MongoDB-তে একটি `scan_id` তৈরি হয়।
২. **ভাষা নির্বাচন:** ব্যবহারকারী `Auto / Mixed (ben+eng)`, শুধু `Bangla (ben)` অথবা শুধু `English (eng)` বেছে নিয়ে **Run OCR** বাটনে ক্লিক করেন। (আপলোডের সাথে সাথে অটোমেটিক OCR চলে না; ব্যবহারকারী চাইলে চালান।)
৩. **ফাইলের ধরন অনুযায়ী প্রসেসিং:**
   - **ডিজিটাল PDF (`native_pdf_text`):** যেসব PDF-এ আগে থেকেই ডিজিটাল টেক্সট আছে, সেগুলো `PyMuPDF` দিয়ে সরাসরি পড়া হয়—এগুলোকে OCR বলা হয় না।
   - **স্ক্যান করা PDF বা ছবি (`tesseract_ocr`):** যেসব পেজ শুধু ছবি হিসেবে আছে, সেগুলো `PyMuPDF` দিয়ে ২২0 DPI ছবিতে রূপান্তর করে OpenCV-তে হালকা কনট্রাস্ট ও নয়েজ ঠিক করা হয়, তারপর **Tesseract 5 (`tessdata_best`)** দিয়ে বাংলা ও ইংরেজি লেখা বের করা হয়।
   - **DOCX ফাইল (`native_docx_text`):** Word ফাইলের প্যারাগ্রাফ ও টেবিল সরাসরি `python-docx` দিয়ে পড়া হয় এবং মনগড়া পেজ নম্বর তৈরি করা হয় না।
৪. **কনফিডেন্স ও সীমাবদ্ধতা:** Tesseract প্রতিটি শব্দের জন্য একটি অভ্যন্তরীণ স্কোর দেয় (`Higher`, `Moderate`, `Low OCR confidence`)। এটি শতভাগ সঠিকতার গ্যারান্টি নয়—ঝাপসা ছবি, বাঁকা স্ক্যান বা জটিল বাংলা যুক্তাক্ষরে ভুল হতে পারে।
৫. **হাতের লেখা (Handwriting OCR):** Tesseract মূলত ছাপানো লেখার (printed text) জন্য তৈরি। হাতের লেখার জন্য `Orus-OCR-V0` অ্যাডাপ্টারটি আলাদা **Experimental** হিসেবে রাখা হয়েছে এবং এর নন-কমার্শিয়াল লাইসেন্সের কারণে ডিফল্টভাবে বন্ধ (`Not Configured`) আছে।
৬. **MongoDB সংরক্ষণ ও ফ্রন্টএন্ড প্রদর্শন:** প্রতিটি পেজের লেখা, শব্দের সংখ্যা, বাউন্ডিং বক্স, কনফিডেন্স এবং সতর্কবার্তা MongoDB-এর `ocr_results` কালেকশনে সংরক্ষিত হয় এবং React ইন্টারফেসে পেজ অনুযায়ী দেখা, কপি (`Copy Page Text` / `Copy All Pages`) ও `.txt` ডাউনলোড করা যায়।
