# TrustMatrix AI

**TrustMatrix AI** is an AI-powered Digital Trust & Fraud Intelligence Platform built as a beginner-friendly, modular full-stack web application designed to run smoothly in VS Code.

> **Current Stage:** Phase 7 — Bangla & English AI Text Detection Engine (NLP + Machine Learning + Explainable AI), building on Phase 6 PDF & DOCX Document Forensics and Phase 5 Bangla & English OCR.

- **Bangla, English & Mixed AI Text Detection (Phase 7):** Unicode NFC language/script distribution (`U+0980–U+09FF` Bangla + English), 24 stylometric/statistical/repetition features, lightweight `scikit-learn` (`TfidfVectorizer` word/character n-grams + `LogisticRegression` + optional `CalibratedClassifierCV`), paragraph/sentence segment inspection, feature-contribution Explainable AI, and honest untrained-model status reporting.
- **PDF forensics (Phase 6):** Document Info/XMP metadata, fonts, page geometry, hidden content and actions, incremental-save indicators, offline digital-signature verification, and comparison with stored OCR text.
- **DOCX forensics (Phase 6):** Core/app/custom metadata, fonts and structural layout, hidden text, comments, tracked insertions/deletions/formatting changes, and external relationships.
- **Evidence and review:** Each run records observed values, reasoning, limitations and locations, preserves earlier analysis runs in MongoDB (`trustmatrix`), and preserves user-submitted text and files verbatim.

No individual stylometric metric proves AI authorship, and text-only analysis cannot establish whether a human edited AI-generated text. Until a provenance-verified bilingual dataset is trained via `train_text_detector.py` and evaluated via `evaluate_text_detector.py`, the engine honestly reports `model_unavailable` without fabricating classification scores. See the beginner-friendly Bangla [AI Text Detection guide](docs/AI_TEXT_DETECTION.md) and [Document Forensics guide](docs/DOCUMENT_FORENSICS.md).

---

## Technology Stack

- **Frontend:** React 19 (JavaScript / `.jsx`), Vite 6, Tailwind CSS v4, React Router, Recharts, Lucide React, Fetch & XHR Upload Progress
- **Backend:** Python 3.13, FastAPI, Pydantic (`pydantic-settings`), Uvicorn, Pillow, OpenCV (`opencv-python-headless`), Tesseract 5 (`pytesseract`), PyMuPDF (`pymupdf`), `python-docx`
- **Document Forensics:** `pikepdf` for PDF objects/XMP, PyMuPDF for text/fonts/geometry, `python-docx` and `lxml` for OOXML inspection, and `pyHanko` with its cryptographic dependencies for offline PDF signature validation
- **NLP & AI Text Detection:** `scikit-learn` (`TfidfVectorizer`, `LogisticRegression`, `CalibratedClassifierCV`, `StandardScaler`), `joblib`, `numpy`, and custom Bangla/English Unicode NFC stylometric & repetition analyzers
- **Database:** MongoDB (`PyMongo` synchronous `MongoClient`, isolated strictly to `trustmatrix`)

---

## Project Structure

```text
TrustmatrixAI/
├── backend/
│   ├── .venv/                  # Isolated Python 3.13 virtual environment (gitignored)
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py             # FastAPI app, lifespan, CORS, exception handlers
│   │   ├── config.py           # Environment configuration via pydantic-settings
│   │   ├── database.py         # PyMongo connection, 9 collections & indexes
│   │   ├── schemas/
│   │   │   ├── __init__.py
│   │   │   ├── scan.py           # Scan Pydantic schemas & validation
│   │   │   ├── ocr.py            # OCR requests and page-wise results
│   │   │   ├── forensics.py      # Forensic evidence, runs and diagnostics
│   │   │   └── text_detection.py # Phase 7 AI text detection schemas
│   │   ├── routes/
│   │   │   ├── __init__.py
│   │   │   ├── health.py         # GET /api/v1/health
│   │   │   ├── scans.py          # Scan CRUD and file/text intake
│   │   │   ├── ocr.py            # OCR execution, results and diagnostics
│   │   │   ├── forensics.py      # Forensic execution, run history and diagnostics
│   │   │   └── text_detection.py # AI text detection execution, history & health
│   │   └── services/
│   │       ├── __init__.py
│   │       ├── scan_service.py   # Synchronous MongoDB CRUD helpers
│   │       ├── file_processing/  # Validation, hashing and secure storage
│   │       ├── ocr/              # Bangla/English OCR and native extraction
│   │       ├── forensics/        # PDF/DOCX analyzers and evidence persistence
│   │       └── text_detection/   # 14 modular NLP, ML, calibration & XAI modules
│   ├── data/
│   │   └── text_detection/       # Dataset schema README, template CSV & training_config.json
│   ├── scripts/
│   │   ├── setup_ocr_models.sh
│   │   ├── evaluate_ocr.py
│   │   ├── train_text_detector.py
│   │   └── evaluate_text_detector.py
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_api.py
│   │   ├── test_mongodb.py
│   │   ├── test_dashboard.py
│   │   ├── test_phase4_uploads.py
│   │   ├── test_phase5_ocr.py
│   │   ├── test_phase6_forensics.py
│   │   └── test_phase7_text_detection.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/        # Upload, OCR, forensic evidence and history viewers
│   │   ├── pages/             # Dashboard, analysis, scan history/details and settings
│   │   ├── services/
│   │   │   └── api.js          # Reusable Fetch API client
│   │   ├── App.jsx             # Application routes and shared layout
│   │   ├── main.jsx
│   │   └── index.css
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── docs/
│   ├── UPLOAD_WORKFLOW.md
│   ├── OCR_WORKFLOW.md
│   ├── DOCUMENT_FORENSICS.md
│   ├── AI_TEXT_DETECTION.md
│   ├── KNOWLEDGE_BASE.md
│   └── INTELLIGENCE_REPORT.md
├── .env                        # Local backend + frontend env (gitignored; Vite reads VITE_* from here)
├── .env.example
├── .gitignore
└── README.md
```

---

## Python Environment & Backend Installation

1. Open the `TrustmatrixAI` folder in VS Code and open an integrated terminal.
2. If `backend/.venv` does not already exist, create an isolated virtual environment using Python 3.13:
   ```bash
   /opt/anaconda3/bin/python3 -m venv backend/.venv
   ```
3. Activate the virtual environment and install backend dependencies:
   ```bash
   source backend/.venv/bin/activate
   pip install -r backend/requirements.txt
   python -m pip check
   ```

Phase 6 dependencies are included in the same requirements file. Tesseract and its language models are needed for rendered-page OCR; metadata and structural forensic analysis can run without stored OCR results.

---

## MongoDB Configuration

1. Make sure MongoDB Community Server is running locally on `mongodb://127.0.0.1:27017` (for macOS Homebrew: `brew services start mongodb-community`).
2. Copy `.env.example` to `.env` in the project root (if `.env` does not already exist):
   ```env
   MONGODB_URI=mongodb://127.0.0.1:27017
   MONGODB_DB_NAME=trustmatrix
   FRONTEND_URL=http://localhost:5185
   BACKEND_URL=http://127.0.0.1:8000
   MAX_UPLOAD_SIZE_MB=20
   MAX_TEXT_CHARS=100000
   TESSERACT_CMD=
   TESSDATA_DIR=
   TESSDATA_VARIANT=best
   PDF_OCR_DPI=220
   PDF_MAX_PAGES=50
   HANDWRITING_OCR_ENABLED=false
   VITE_API_BASE_URL=http://127.0.0.1:8000
   ```
3. On startup, the backend connects to `trustmatrix` and idempotently initializes these eleven collections and their indexes: `scans`, `scan_files`, `page_analyses`, `ocr_results`, `evidence`, `detection_results`, `qr_analyses`, `barcode_analyses`, `reports`, `knowledge_sources`, and `knowledge_chunks`.

Phase 6 stores run summaries in `detection_results`, findings in `evidence`, and PDF page/DOCX structural summaries in `page_analyses`, linked by `scan_id` and `run_id`. The source file stays in local storage; `scan_files` keeps its metadata and intake hash. Re-running forensics preserves earlier runs. Keep `MONGODB_DB_NAME=trustmatrix`; application configuration rejects the protected `mentora` database.

---

## OCR Engine Setup (Tesseract 5 + Bangla/English Models)

1. Install Tesseract OCR on macOS:
   ```bash
   brew install tesseract
   ```
2. Download the official `tessdata_best` models (`ben.traineddata`, `eng.traineddata`, `osd.traineddata`) into `backend/models/tessdata/`:
   ```bash
   ./backend/scripts/setup_ocr_models.sh
   ```
3. Verify Tesseract and OCR diagnostics:
   ```bash
   tesseract --version
   curl http://127.0.0.1:8000/api/v1/ocr/health
   ```

---

## Frontend Installation

1. The frontend reads its environment from the project-root `.env` (`envDir` in `frontend/vite.config.js`); there is no separate `frontend/.env`. Make sure the root `.env` contains:
   ```env
   VITE_API_BASE_URL=http://127.0.0.1:8000
   ```
   Only `VITE_`-prefixed variables are exposed to the browser bundle; never give a secret a `VITE_` prefix.
2. Install frontend packages:
   ```bash
   cd frontend
   npm install
   ```

---

## Running the Application

Use two separate terminals in VS Code:

### Terminal 1 — Start Backend (FastAPI)

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Terminal 2 — Start Frontend (React + Vite)

```bash
cd frontend
npm run dev
```

Open **http://localhost:5185** in your browser to view the TrustMatrix AI application (port `5185` is configured with `strictPort: true` so it does not collide with `5173`).

### Run PDF or DOCX Forensics

1. Open **Document Analysis** and upload a `.pdf` or `.docx` file. The default upload limit is 20 MB; PDF inspection uses `PDF_MAX_PAGES` (50 by default).
2. For PDF OCR comparison, run OCR first. Enable **Force OCR on digital pages** when you need text recognized from rendered PDF pixels; ordinary OCR may reuse native PDF text. Forensics reads stored OCR results and does not start OCR automatically.
3. Click **Run Forensic Analysis** in the document workspace or scan details. Review the metadata, fonts, layout, signatures, hidden content, revisions, OCR comparison and evidence tabs.
4. Use **Re-run Forensic Analysis** to create another run and **Forensic Run** to select stored results. Open **Settings** to inspect forensic dependency diagnostics.

The equivalent API workflow is:

```bash
# Upload a file and copy scan_id from the response.
curl -F 'file=@/absolute/path/document.pdf' \
  http://127.0.0.1:8000/api/v1/scans/upload

SCAN_ID='replace-with-returned-scan-id'

# Optional for PDFs: generate independent raster OCR before comparison.
curl -X POST "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/ocr" \
  -H 'Content-Type: application/json' \
  -d '{"language":"mixed","force_ocr":true}'

# Run forensics synchronously; no request body is needed.
curl -X POST "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/forensics"

# Retrieve the latest completed run and run list.
curl "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/forensics"
```

PDF signatures are checked offline, so certificate trust and revocation coverage depend on locally available material. DOCX signature parts are detected but are not cryptographically verified. DOCX findings use XML/paragraph/run locations rather than fixed page coordinates. Revision indicators do not reconstruct a complete editing history.

---

## Testing MongoDB & Backend APIs

With MongoDB running and `MONGODB_DB_NAME=trustmatrix`, run the complete backend suite (69 tests: 49 Phase 1–6 regression tests and 20 dedicated Phase 7 tests) and check dependency compatibility:

```bash
cd backend
source .venv/bin/activate
python -m pytest -v
python -m pip check
```

To run only the Phase 7 AI Text Detection suite from the same backend directory:

```bash
python -m pytest -v tests/test_phase7_text_detection.py
```

Tests use temporary scan IDs and clean their records and files through the cleanup fixture. Do not clear or drop the database to run them.

Verify MongoDB directly using `mongosh`:

```bash
mongosh trustmatrix --eval "db.getCollectionNames()"
```

Build the frontend for production from a terminal in the project root:

```bash
cd frontend
npm run build
```

---

## API Documentation URLs

When the backend server is running:

- **Swagger UI:** http://127.0.0.1:8000/docs
- **ReDoc:** http://127.0.0.1:8000/redoc
- **Health Endpoint:** http://127.0.0.1:8000/api/v1/health
- **OCR Health Endpoint:** http://127.0.0.1:8000/api/v1/ocr/health
- **Forensics Health Endpoint:** http://127.0.0.1:8000/api/v1/forensics/health
- **AI Text Detection Health Endpoint:** http://127.0.0.1:8000/api/v1/text-detection/health
- **Upload & Camera Workflow Guide:** [docs/UPLOAD_WORKFLOW.md](docs/UPLOAD_WORKFLOW.md)
- **Bangla & English OCR Guide:** [docs/OCR_WORKFLOW.md](docs/OCR_WORKFLOW.md)
- **PDF & DOCX Forensics Guide:** [docs/DOCUMENT_FORENSICS.md](docs/DOCUMENT_FORENSICS.md)
- **Bangla & English AI Text Detection Guide (বাংলা ব্যাখ্যা):** [docs/AI_TEXT_DETECTION.md](docs/AI_TEXT_DETECTION.md)
- **Knowledge Base & Lexical Retrieval Guide (Phase 9):** [docs/KNOWLEDGE_BASE.md](docs/KNOWLEDGE_BASE.md)
- **Unified Intelligence Report Guide (Phase 10):** [docs/INTELLIGENCE_REPORT.md](docs/INTELLIGENCE_REPORT.md)

### Phase 7 AI Text Detection Endpoints (`/api/v1`)

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/text-detection/health` | Model availability, version, supported languages (`bangla`, `english`, `mixed`), training/evaluation status, and NLP extractor status |
| `POST` | `/scans/{scan_id}/text-detection` | Analyze pasted UTF-8 text, stored OCR pages, or native PDF/DOCX text and store a non-overwriting detection run |
| `GET` | `/scans/{scan_id}/text-detection` | Read the latest detection run and historical run list (`not_started` when no run exists yet) |
| `GET` | `/scans/{scan_id}/text-detection/{detection_run_id}` | Read a specific historical detection run |

### Phase 12 Barcode Intelligence Endpoints (`/api/v1`)

Decodes EAN-13, UPC-A and Code 128 in uploaded JPEG/PNG image scans with `zxing-cpp`, recomputes GS1 check digits independently, and looks up checksum-valid EAN-13/UPC-A numbers in Open Food Facts (community data; a listing never proves authenticity). Optional settings: `BARCODE_CATALOG_ENABLED` (default `true`) and `BARCODE_CATALOG_TIMEOUT_SECONDS` (default `4`, max `15`).

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/barcode/capabilities` | Supported formats, decoder version, catalog source/status and limitations |
| `POST` | `/scans/{scan_id}/barcode-analysis` | Analyze an image scan and store the result in `barcode_analyses` (an identical stored result is reused) |
| `GET` | `/scans/{scan_id}/barcode-analysis` | Latest analysis (or `null`) and the scan's analysis history |
| `GET` | `/scans/{scan_id}/barcode-analyses/{analysis_id}` | One historical analysis |
| `GET` | `/barcode-analyses?limit=10` | Most recent analyses across scans (summary fields only) |

### Phase 13 QR Code Security & Phishing Endpoints (`/api/v1`)

Decodes QR Code, Micro QR Code and rMQR Code symbols in uploaded JPEG/PNG image scans with `zxing-cpp` (QR Code Model 1 could not be verified with the installed library and is not claimed). Each payload is classified (link, Wi-Fi, email, phone, SMS, location, contact, calendar, authenticator secret, crypto, EMVCo or UPI payment, text, binary) and checked **fully offline**: decoded links are never fetched, DNS-resolved or sent to reputation services. Link checks cover dangerous and app schemes, plain HTTP, raw and obfuscated IP hosts, local-network targets, user-info tricks, Punycode/IDN and mixed- or whole-script homographs, typosquats and brand names on unrelated domains (small curated brand list), shorteners, embedded redirects, double encoding and executable downloads. EMVCo payloads are parsed as TLV and their CRC-16/CCITT-FALSE is verified; UPI links are parsed. Neither check proves who receives a payment.

Each code receives a **QR security indicator** (0–100, method `qr-method-1`): the highest-severity indicator plus half the second plus a quarter of the rest (high 60, medium 30, low 10, info 0), capped at 100. Bands: Low 0–29, Medium 30–59, High 60–100; unreadable or binary codes are **Inconclusive**. It is a heuristic indicator, **not a probability** of fraud, and it is separate from the Phase 11 risk score. A Low result does not mean a link is safe, and legitimate links (for example shorteners) can score Medium or High.

Raw payloads are never stored: only a SHA-256, length and a display copy with Wi-Fi passwords, authenticator secrets, URL credentials/tokens and payment account numbers masked. The web UI opens an `http(s)` link only after an explicit confirmation dialog that shows the real (ASCII/Punycode) host, in a new tab with `noopener,noreferrer`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/qr/capabilities` | Supported formats, payload types, scoring methodology, safety notice and limitations |
| `POST` | `/scans/{scan_id}/qr-analysis` | Analyze an image scan and store the result in `qr_analyses` (an identical stored result is reused) |
| `GET` | `/scans/{scan_id}/qr-analysis` | Latest analysis (or `null`) and the scan's analysis history |
| `GET` | `/scans/{scan_id}/qr-analyses/{analysis_id}` | One historical analysis |
| `GET` | `/qr-analyses?limit=10` | Most recent analyses across scans (summary fields only, `limit` 1–50) |

Errors: `404` unknown scan or analysis, `400` non-image scan, invalid identifier or undecodable stored image, `422` invalid `limit`, `500` storage failure (any partial write is removed). Deleting a scan also deletes its QR analyses.

### Phase 7 বাংলা সারসংক্ষেপ (Beginner-Friendly Bangla Overview)

- **AI Text Detection কী:** এটি বাংলা, ইংরেজি ও মিশ্র ভাষার লেখায় বাক্যের দৈর্ঘ্যের বৈচিত্র্য (Sentence Length CV ও Burstiness), শব্দভাণ্ডারের বৈচিত্র্য (MATTR), পুনরাবৃত্তি (Duplicate n-grams), এবং অক্ষরের গঠন (Character n-grams) বিশ্লেষণ করে সম্ভাব্য ভাষাগত সংকেত ও মডেলের ফিচার অবদান দেখায়।
- **কীভাবে কাজ করে:** মূল টেক্সট অপরিবর্তিত রেখে `Unicode NFC` নরমালাইজেশন করা হয়। এরপর **Word TF-IDF**, **Character TF-IDF** এবং **২৪টি Stylometric/Statistical বৈশিষ্ট্য** একত্র করে **Logistic Regression** ও **CalibratedClassifierCV** (যদি ভ্যালিডেশন ডেটাসহ ট্রেইন করা থাকে) দিয়ে বিশ্লেষণ করা হয়।
- **স্বচ্ছতা ও সীমাবদ্ধতা:** যদি কোনো যাচাইকৃত ডেটাসেট দিয়ে মডেল এখনো ট্রেইন করা না থাকে, সিস্টেম কোনো ভুয়া স্কোর না বানিয়ে সততার সাথে `Model unavailable` দেখায়। শুধুমাত্র চূড়ান্ত টেক্সট দেখে কোনো সফটওয়্যার নিশ্চিতভাবে প্রমাণ করতে পারে না যে একজন মানুষ AI-এর তৈরি লেখা সম্পাদনা (AI-edited) করেছে কি না। বিস্তারিত সহজ বাংলায় পড়ুন: [docs/AI_TEXT_DETECTION.md](docs/AI_TEXT_DETECTION.md)।

Phase 6 endpoints use the `/api/v1` prefix:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/forensics/health` | Dependency versions and available PDF/DOCX capabilities |
| `POST` | `/scans/{scan_id}/forensics` | Analyze an uploaded PDF/DOCX and persist a new forensic run |
| `GET` | `/scans/{scan_id}/forensics` | Read the latest stored run and historical run list; returns `not_started` when no run exists for a new scan |
| `GET` | `/scans/{scan_id}/forensics/{run_id}` | Read a specific stored run |

Successful forensic requests return summaries, structured evidence, page/structural analyses, warnings, a rule-based anomaly score, and run history. Unsupported or malformed documents return `400`, missing scans/runs return `404`, PDFs above the configured page limit return `413`, and password-protected PDFs return `422`.
