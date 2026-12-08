# TrustMatrix AI — Document Forensics (Phase 6)

Phase 6 inspects uploaded PDF and DOCX files for observable technical characteristics, records explainable evidence, and presents results in the document workspace and scan detail viewer. Analysis reads the original file without rewriting it. Each successful execution creates a separate forensic run in MongoDB.

Findings support review; they do not establish fraud, authorship, AI editing, or authenticity. Metadata edits, font changes, OCR layers, collaborative revisions, and signatures can all occur in legitimate workflows.

## Architecture overview

```text
React Document Analysis / Scan Detail
  └─ ForensicsSummary + evidence, metadata, font, layout, page, signature and OCR viewers
       └─ frontend/src/services/api.js
            └─ FastAPI routes/forensics.py + schemas/forensics.py
                 └─ services/forensics/forensics_service.py
                      ├─ Validated stored-file lookup and SHA-256 checks
                      ├─ pdf_analyzer.py
                      │    └─ metadata / fonts / layout / hidden content / revisions /
                      │       signatures / stored OCR comparison
                      ├─ docx_analyzer.py
                      │    └─ ZIP/OOXML validation / metadata / fonts / layout /
                      │       tracked changes / hidden content / relationships
                      ├─ evidence_builder.py: evidence and rule-based interpretation
                      └─ PyMongo → trustmatrix
                           ├─ detection_results: run summaries
                           ├─ evidence: individual findings
                           ├─ page_analyses: PDF pages or DOCX structural unit
                           └─ scans: forensic status and latest run reference
```

Source modules are under [`backend/app/services/forensics`](../backend/app/services/forensics/). Phase 6 reuses the [upload workflow](UPLOAD_WORKFLOW.md) and [Phase 5 OCR workflow](OCR_WORKFLOW.md); it does not automatically rerun OCR or change the overall scan/OCR status.

## Processing workflow

1. Upload a PDF or DOCX through the existing intake endpoint or Document Analysis page. Intake stores the original bytes, SHA-256 digest, and `scan_id`.
2. Optionally run Phase 5 OCR first. For a digital PDF, use `force_ocr: true` when the purpose is to compare rendered pixels with its native text layer.
3. Run document forensics for the `scan_id`. The POST request is synchronous and returns the completed report; it is not a background-job submission.
4. Resolve the file inside the configured storage root, check the extension, and compare its current digest with the intake digest. A mismatch is recorded as a warning.
5. Open the document read-only and dispatch the appropriate analyzers. PDF inspection uses page geometry and PDF objects; DOCX inspection uses in-memory ZIP members and OOXML structures.
6. Build evidence with observations, context, reasoning, locations, severity, and limitations. Aggregate the evidence into a transparent anomaly score and interpretation.
7. Store a new UUID `run_id`, evidence, and page/unit records. Record the digest and whether the original bytes remained unchanged during analysis. Older successful runs remain available.
8. Review the tabs and historical runs in the UI. After rerunning OCR, rerun forensics to capture a comparison using the new OCR results.

## Technologies used

| Technology | Role in this implementation |
| --- | --- |
| Python 3.13, FastAPI, Pydantic, Uvicorn | Synchronous API execution, validation, response models, and server |
| PyMuPDF | PDF metadata, page text/spans, geometry, images, annotations, and signature widgets |
| pikepdf | PDF object/trailer inspection, XMP, content streams, forms, and passive action inspection |
| `python-docx`, `lxml`, Python `zipfile` | DOCX readability checks and in-memory OOXML inspection; XML parsing disables external entity resolution and network access |
| pyHanko and its cryptographic/certificate dependencies | Offline PDF CMS signature validation, coverage, and post-signature modification analysis |
| `certifi` | Local CA bundle used for signature certificate-chain evaluation |
| Tesseract 5, `pytesseract`, OpenCV, Pillow | Existing Phase 5 rendered-page OCR and preprocessing; Phase 6 consumes stored results |
| `unicodedata`, `difflib`, `collections.Counter` | Normalized PDF/OCR text comparison and token differences |
| PyMongo / MongoDB | Forensic run history, evidence, page/unit summaries, and scan status |
| React 19, Vite 6, Tailwind CSS v4, Lucide React | Interactive forensic report and historical-run selection |
| pytest, FastAPI TestClient / HTTPX | Backend regression and forensic integration tests |

Dependencies are declared in [`backend/requirements.txt`](../backend/requirements.txt) and [`frontend/package.json`](../frontend/package.json). The forensic rules are deterministic heuristics; Phase 6 does not introduce an AI model that predicts fraud.

## PDF forensic capabilities

### Metadata analysis

Reads Document Info fields including title, author, subject, keywords, Creator, Producer, creation time, and modification time. Reads available XMP fields, PDF version, trailer identifiers, encryption information, linearization, and object/stream counts.

Checks include sparse metadata, malformed timestamps, creation time after modification time, Info/XMP disagreements, and a Producer suggesting a different processing tool from the Creator. Raw and normalized UTC timestamps are retained where parsing succeeds. Metadata is editable and may be omitted or stale; it is not a verified record of origin or editing history.

### Font analysis

Builds a font family/size inventory from native text spans, with dominant fonts and per-page details. Rules look for unexpected family or size changes within a line, minority body fonts, very small text, and unusually wide character spacing. Subset font prefixes are normalized, and contextual checks reduce some heading, footer, symbol, and superscript false positives.

These checks inspect encoded text, not the visual identity of letters in raster images. Multilingual fonts, templates, fallback fonts, formulas, and deliberate typography can trigger benign differences.

### Layout analysis

Inspects page dimensions and rotation, text and image bounding boxes, partial image/text overlap, off-page text, duplicate or conflicting overlapping text spans, adjacent baseline offsets, and irregular line spacing. Per-page records summarize geometry and findings.

Overlap is a geometric indicator, not proof that one object visually conceals another. Draw order, transparency, multi-column layouts, diagrams, and decorative text can affect interpretation; this is not a pixel-level image-tampering detector.

### Hidden content detection

Detects invisible text indicators such as rendering mode `3 Tr` or transparent spans, near-white text without a detected dark vector background, annotations, editable form widgets, and embedded-file entries. Invisible text over a full-page raster image is treated in the context of an expected OCR/accessibility layer.

Passively inspects JavaScript/action indicators such as `/JS`, `/JavaScript`, `/OpenAction`, `/AA`, `/Launch`, and external-action types. Embedded content is not executed, attachments are not opened, and action URLs are not fetched. Detection does not establish that an attachment is malicious or that a script has executed. Background heuristics cannot fully resolve white text over complex images or artwork.

### Incremental revisions

Counts `%%EOF` markers, `/Prev` pointers, and classic `xref` keywords; records offsets, trailer-ID differences, linearization, and bytes after the final EOF. These provide an estimate of incremental-save activity, with an adjustment for linearized PDFs.

Signing, form filling, and ordinary editing commonly append revisions. Byte-pattern counts are heuristic indicators, not an exact edit timeline. Phase 6 does not reconstruct or compare historical page versions, and a full rewrite may remove previous revisions entirely.

### Digital signature verification

Detects signed and unsigned AcroForm signature fields and reports their locations, byte ranges, coverage, available certificate details, and post-signature bytes. pyHanko checks cryptographic integrity and evaluates permitted versus disallowed subsequent changes.

| API status code | Meaning |
| --- | --- |
| `signature_field_detected` | A signature field exists, including an unsigned placeholder; this alone is not a verified signature. |
| `cryptographic_integrity_verified` | The signed-byte digest and signature validate, but the certificate chain was not trusted locally. |
| `certificate_chain_trusted` | Integrity validates and the chain is trusted under the local validation context. |
| `signature_verification_unavailable` | Verification could not complete, for example because the dependency or a readable signature structure is unavailable. |
| `signature_invalid` | Digest/signature validation fails, or the validator identifies disallowed changes/unclear coverage. |

Validation uses the local CA bundle with `allow_fetching=False`. It does not fetch missing intermediates or current online revocation information. A self-signed certificate can have valid cryptographic integrity without a trusted chain. A valid signature binds bytes to a key; it does not prove the truth of the content or independently establish the signer's identity. A visual handwritten signature image is not a cryptographic signature. Unsigned documents are not automatically suspicious.

### OCR versus native PDF text

Compares each page's native text with stored `ocr_results`. Comparison normalizes Unicode NFC, whitespace, and selected typographic punctuation, then measures case-insensitive character similarity and shared-token reading order. Reports include character/word counts, a heuristic character-difference count, missing/additional token samples, excerpts, extraction method, and OCR confidence where present.

Similarity at least `0.90` is classified as consistent; `0.70 <= similarity < 0.90` is minor variance; below `0.70` is a notable discrepancy. A notable discrepancy is medium severity when stored Tesseract confidence is at least `75`, otherwise low. These thresholds are heuristics, not calibrated accuracy or fraud probabilities. The difference count is not an edit-distance metric.

No stored OCR means `Comparison unavailable: OCR result not found.` Image-only pages and missing OCR pages receive specific states. Image-only PDFs without stored OCR receive an inconclusive overall interpretation. DOCX does not use this PDF comparison.

**Use `force_ocr: true` for an independent comparison.** Phase 5 normally extracts digital PDF text directly (`native_pdf_text`). The current comparator's special reused-native label checks a different method spelling (`pdf_native_text`), so reused native text may be reported as `consistent`. Check `ocr_extraction_method`; only rendered-page OCR such as `tesseract_ocr` provides the intended independent pixel comparison. Low resolution, Bangla shaping, ligatures, watermarks, OCR mistakes, and reading order can all produce differences without document manipulation.

## DOCX forensic capabilities

### Metadata analysis

Reads `docProps/core.xml`, `docProps/app.xml`, and `docProps/custom.xml`: author, last modifier, title/subject/keywords, creation/modification times, revision counter, application/version, company, editing time, reported page/word counts, and custom property names/types/values.

Checks sparse or malformed properties, inconsistent dates, differing author/last-modifier values, and revision-counter anomalies. Word's reported page count and save counter are metadata supplied by the authoring application, not independently verified measurements or a recoverable version history.

### Fonts and layout

Inspects document defaults, styles, and run properties for font inventories, mixed families/sizes within body paragraphs, micro-text, and unusual spacing/scaling overrides. Layout analysis summarizes paragraphs, tables, alignment, sections, explicit page breaks, differing section geometry, and floating text boxes.

DOCX is a reflowable document format. Findings use Paragraph, Run, Table, or XML-part locations. `page_count`, forensic `page_number`, and fixed-coordinate locations are `null` where unavailable; the report stores one OOXML structural unit rather than inventing rendered pages. Style resolution and main-body analysis do not reproduce Word's complete layout engine or every header, footer, theme, and nested formatting case.

### Hidden content, tracked changes, and package relationships

Detects unaccepted insertions (`w:ins`), deletions (`w:del`), formatting revisions (`w:rPrChange`, `w:pPrChange`), and the tracking setting. Reports available authors, dates, text excerpts, and paragraph references. Also inspects reviewer comments and explicit hidden-run properties (`w:vanish`, `w:webHidden`).

Inventories media and embedded OLE/ActiveX package entries and inspects `.rels` files. Ordinary hyperlinks are distinguished from external resources such as attached templates, linked images, frames, and OLE objects. Relationships are not fetched and embedded binaries are not executed or analyzed as malware.

Tracked changes describe surviving OOXML markup, not a complete audit trail. Accepted/rejected changes and consolidated saves may remove earlier text. Metadata authors are editable strings. Main-body and explicit-run checks do not cover every possible OOXML revision or inherited hidden-style mechanism, and preview lists/excerpts are capped.

OOXML `_xmlsignatures/` parts are counted when present; **DOCX cryptographic signature validation is not implemented** (`signature_summary.supported` is `false`).

## Evidence, risk interpretation, and limitations

Each evidence item contains `evidence_id`, `scan_id`, `run_id`, `category`, `severity`, `title`, `description`, `observed_value`, `expected_context`, `reasoning`, `limitations`, and `created_at`. PDF findings may add a page number and `{x0, y0, x1, y1}` bounding box in page coordinates; DOCX findings use `content_location`.

Categories are `metadata`, `font`, `layout`, `revision`, `signature`, `hidden_content`, and `ocr_comparison`. The score sums severity weights (`info=0`, `low=6`, `medium=18`, `high=35`) and caps the result at `100`. It is explicitly labeled **“Rule-based anomaly score — not a probability of fraud.”** Repeated or correlated indicators can increase the score; it is not statistically calibrated.

Interpretation follows evidence counts rather than score bands:

| Interpretation | Rule/context |
| --- | --- |
| No significant anomalies detected. | No low, medium, or high findings. This does not guarantee authenticity. |
| Some technical anomalies detected. | At least one low/medium finding, below the next rule. |
| Multiple suspicious indicators detected. | At least one high finding, three medium findings, or two medium plus two low findings. Despite its wording, this label can follow a single high finding. |
| Inconclusive. | The service uses this for PDFs without native spans and without an available stored OCR comparison. |
| Analysis incomplete. | Supported by the interpretation helper; the current successful-run service passes `analysis_complete=True`. Failed analyses use API errors and scan failure state instead. |

Review specific observations and their limitations before drawing a conclusion. Missing metadata, unsigned files, or legitimate collaboration are not proof of fraud. Conversely, clean results cannot prove authenticity. Parser failures or unsupported checks can reduce coverage; a completed run or ready health response is not a guarantee that every possible document feature was checked.

## API endpoints and usage

Base URL for local development: `http://127.0.0.1:8000`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/forensics/health` | Parser/dependency versions, analysis version, supported extensions, and capability flags |
| POST | `/api/v1/scans/upload` | Existing multipart intake (`file`, `source`); returns the `scan_id` |
| POST | `/api/v1/scans/{scan_id}/ocr` | Existing OCR/native extraction; accepts language and `force_ocr` |
| GET | `/api/v1/scans/{scan_id}/ocr` | Inspect stored OCR results and extraction methods |
| POST | `/api/v1/scans/{scan_id}/forensics` | Execute a new forensic run; no request body required |
| GET | `/api/v1/scans/{scan_id}/forensics` | Latest successful run and historical-run summaries, or `not_started`/failure state if none exists |
| GET | `/api/v1/scans/{scan_id}/forensics/{run_id}` | Retrieve a specific stored run |

Example with a running backend:

```bash
curl -sS http://127.0.0.1:8000/api/v1/forensics/health

curl -sS -X POST http://127.0.0.1:8000/api/v1/scans/upload \
  -F 'file=@/absolute/path/document.pdf' -F 'source=upload'

# Replace this value with scan_id from the upload response.
SCAN_ID='your-scan-id'

# Optional for PDF; run this first for independent rendered-page comparison.
curl -sS -X POST "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/ocr" \
  -H 'Content-Type: application/json' \
  -d '{"language":"auto","force_ocr":true}'

curl -sS -X POST "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/forensics"
curl -sS "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/forensics"

# Use a run_id from the response or previous_runs list.
RUN_ID='your-run-id'
curl -sS "http://127.0.0.1:8000/api/v1/scans/$SCAN_ID/forensics/$RUN_ID"
```

Responses include run/file identifiers, `analysis_version` (currently `1.0.0`), `forensics_status`, interpretation, score, severity/category counts, contributing factors, analyzer summaries, evidence, page/unit analyses, warnings/errors, timing, and `previous_runs`. The historical list includes the current run. If a rerun fails after an earlier success, the latest GET can return that earlier result alongside `forensics_error`; inspect both fields.

Forensic errors: `404` for missing scan/run/file, `400` for unsupported input or corrupt/unreadable documents, `413` for PDFs beyond `PDF_MAX_PAGES`, and `422` for password-protected PDFs. Only `.pdf` and `.docx` files are supported by this module; image uploads can use OCR but not document forensics.

In the frontend, upload through **Document Analysis**, optionally use **Run OCR** with **Force OCR on digital pages**, then select **Run Forensic Analysis**. Existing scans are available through Scan History/scan detail. Use the evidence, metadata, font, layout/hidden/revision, page/unit, signature, and OCR-comparison tabs and the run history selector. **Re-run Forensic Analysis** creates a new run.

## MongoDB evidence storage

The default database is `trustmatrix`. Both configuration and the database connection layer reject `mentora`. Phase 6 uses the existing collections rather than creating a separate forensic database.

| Collection | Forensic use |
| --- | --- |
| `scans` | `forensics_status`, `forensics_latest_run_id`, `forensics_completed_at`, `forensics_error`, and `updated_at`; overall `status` and `ocr_status` are preserved |
| `scan_files` | Read-only source lookup: extension, safe relative storage path, intake SHA-256 |
| `ocr_results` | Read-only input to PDF comparison; Phase 6 does not replace OCR records |
| `detection_results` | One summary per successful `run_id`, with `module="document_forensics"`, file digest, unchanged-file flag, analyzer summaries, counts, score, and timestamps |
| `evidence` | Individual findings linked by `scan_id` and `run_id` |
| `page_analyses` | One record per PDF page or one unpaginated DOCX structural unit, linked by scan/run/module |

Indexes include `(scan_id, run_id)` on evidence, page analyses, and detection results; evidence also has category/severity indexes. Reruns append records instead of overwriting previous forensic runs. Existing scan deletion removes associated records and stored files, including forensic results.

Run history is application-level preservation, not tamper-proof or write-once storage. Writes across collections are sequential and are not enclosed in a transaction, so a database failure can leave partial persistence. `original_file_unchanged` compares before/after analysis bytes; an intake-hash mismatch is a separate warning, and a missing intake hash cannot establish intake integrity.

## Installation and testing

Use the existing environment when continuing this project. From the project root, for a new installation only:

```bash
python3.13 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r backend/requirements.txt
```

Follow the [README setup](../README.md) for MongoDB, environment files, frontend packages, and server startup. Preserve an existing `.env`; set `MONGODB_DB_NAME=trustmatrix`. No new Phase 6 environment variables are required. Relevant defaults are `MAX_UPLOAD_SIZE_MB=20` and `PDF_MAX_PAGES=50`; `PDF_OCR_DPI=220` affects the prerequisite OCR rendering. DOCX inspection limits archives to 2,000 entries and 100 MiB declared uncompressed data, rejects unsafe member paths, and blocks packages containing `word/vbaProject.bin`.

For OCR comparisons and the full integration suite, install Tesseract 5 and the local `ben`, `eng`, and `osd` traineddata using the [OCR setup guide](OCR_WORKFLOW.md). Start local MongoDB. The forensic health endpoint checks parser availability; inspect its individual `pyhanko` capability and use `/api/v1/ocr/health` separately for OCR readiness. Inspect `/api/v1/health` for database health.

Run the required checks from the project root:

```bash
backend/.venv/bin/python -m pytest backend/tests -v
backend/.venv/bin/python -m pip check
npm --prefix frontend run build
```

The suite contains 49 tests: 38 prior regressions and 11 Phase 6 tests. The Phase 6 tests cover health/dependencies, a normal PDF and unchanged bytes, mixed fonts/sizes, layout/hidden content/metadata/actions, incremental updates, unsigned/signed/tampered signatures, scanned PDFs and run-history cleanup, OCR/native mismatch, DOCX metadata/tracked/hidden/comment/embedded content, DOCX font/layout differences, and invalid/encrypted/unsupported inputs.

Tests use real MongoDB integration with `trustmatrix` and clean their own scan IDs and files. Cleanup does not drop databases or clear unrelated scans; the protection test verifies rejection of `mentora` as configuration. Do not use database-wide deletion to clean test data. A passing suite verifies these exercised behaviors, not exhaustive forensic accuracy on all real-world files.

## Remaining limitations and deferred features

- DOCX cryptographic signature verification, fixed-page DOCX rendering, and full historical PDF/DOCX reconstruction are not implemented.
- Online certificate/revocation checks, malware execution/sandbox analysis, image-pixel tampering detection, and proof of AI editing are outside this module's capabilities.
- Password-protected PDFs need an unencrypted input; there is no forensic password submission flow. Image-only PDFs lack native font/text geometry.
- Native-extraction reuse can receive a misleading comparison label as described above; force raster OCR and inspect the recorded extraction method.
- Some dashboard/intake copy still describes Phase 6 or OCR as planned even though the document workspace and scan detail viewer expose them. This documentation-only handover leaves frontend source unchanged.
- Background job processing, transactional forensic persistence, and a tamper-evident evidence archive are not provided by the current synchronous run workflow.
- Experimental handwriting OCR remains a separate, disabled/unconfigured Phase 5 adapter by default; this handover does not implement it or start Phase 7.
