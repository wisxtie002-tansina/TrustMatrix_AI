# Unified Forensic Intelligence Report (Phase 10)

The intelligence report combines the **stored** results of Document Forensics (Phase 6), Text
Detection (Phase 7) and Image Forensics (Phase 8) for one scan, links related findings with fixed
correlation rules, and attaches cited background from the Knowledge Base (Phase 9).

It never re-runs an analysis, never changes a module's score or interpretation, and never computes a
combined fraud probability or risk score.

## Using it

Open a scan in **Scan History → Scan Record Details**. The **Unified Intelligence Report** card shows:

- the status of each module (completed, missing, pending, failed or not applicable);
- a **Generate Report** button, enabled once at least one module has a completed run;
- the report sections and a history selector for earlier reports.

Generating again with unchanged inputs (same source runs, same Knowledge Base corpus, same engine and
rule versions) returns the existing report instead of storing a duplicate.

## Report sections

| Section | Content |
| --- | --- |
| A. Executive summary | Deterministic headline and per-module statements, each labelled by statement type |
| B–D. Findings | Every Phase 6 / 7 / 8 finding, normalized, with its original `evidence_id`, `source_run_id`, location, severity and limitations |
| E. Correlations | Rule-based links between findings: why linked, supporting evidence, what cannot be concluded |
| F. Knowledge references | Verbatim Knowledge Base excerpts numbered K1, K2 … with source title, section, pages and SHA-256 |
| G. Alternative explanations | Common benign causes for each finding type present |
| H. Limitations | Report-level and module reliability notices |
| I. Unresolved questions | What the available evidence cannot answer, and how to resolve it |
| Timeline & provenance | Scan, analysis-run and report timestamps; SHA-256 integrity check; source run IDs |

### Statement types

- **Observed:** measured by a module from the file.
- **Rule-based:** produced by a fixed, documented rule.
- **Model output:** produced by an evaluated Phase 7 model; describes writing style only.
- **Correlated:** linked by a Phase 10 rule; shows a relationship, not a cause.
- **External context:** Knowledge Base background; not evidence about the scan.

## Correlation rules (`corr-rules-1`)

| Rule | Link condition | Strength |
| --- | --- | --- |
| `DOC_TEXT_SPAN_OVERLAP` | Text quoted by a font/layout/hidden-content finding occurs verbatim in a segment Phase 7 marked potentially AI-like | strong |
| `DOC_DUPLICATE_SPANS_TEXT_REPETITION` | Duplicated text spans + Phase 7 "elevated phrase repetition" measured on the native text layer | strong if the duplicate occurs ≥ 2 times in the analyzed text, else moderate |
| `DOC_OCR_DISCREPANCY_TEXT_INPUT` | Native-vs-OCR discrepancy on a page that Phase 7 analyzed | moderate |
| `DOC_HIDDEN_TEXT_IN_ANALYZED_TEXT` | Hidden/invisible text quoted by Phase 6 occurs verbatim in the analyzed text | strong |
| `IMAGE_TEXT_SAME_FILE` | Medium/high image signal anomaly + AI-like text signal from the same image's OCR text | weak (no spatial mapping) |
| `DOC_SAME_PAGE_CLUSTER` | Findings from ≥ 2 Phase 6 categories on one page | moderate |
| `IMAGE_MULTI_METHOD_REGION` | Two different Phase 8 methods report overlapping pixel regions | strong |

The rules follow three principles:

- **Severity is never raised.** A correlation takes the **lowest** severity among the findings it links.
- **No partial links.** If a rule's preconditions partly hold but its link condition fails, the report records an *insufficient evidence* entry instead of a correlation.
- **No image-to-document link.** Image forensics (JPG/PNG) and document forensics (PDF/DOCX) apply to different file types, so a single scan never has both.

## API (`/api/v1`)

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/intelligence/health` | Engine/rule versions and rule list; confirms no LLM, vector search or fraud probability |
| POST | `/scans/{scan_id}/intelligence-report` | Generate a report, or return the identical existing one (`reused_existing: true`). 409 if no module has completed |
| GET | `/scans/{scan_id}/intelligence-report` | Latest report (or `null`), history and module readiness |
| GET | `/scans/{scan_id}/intelligence-reports` | Report history, newest first |
| GET | `/scans/{scan_id}/intelligence-reports/{report_id}` | One historical report |

There is no update or delete endpoint. Reports are removed only when their scan is deleted.

## Storage and safety

Reports are stored in the existing `reports` collection (`report_type: "unified_intelligence"`).

- **Indexes:**
  - unique `report_id`;
  - `(scan_id, generated_at)`;
  - a unique partial index on `(scan_id, input_fingerprint)` that prevents duplicates.
- **Read-only sources:** source collections are only read. The original upload is only re-hashed, to verify that its SHA-256 matches the intake value and every forensic run.
- **No partial reports:** a report is validated against the response schema before a single `insert_one`. A failed write is cleaned up.
- **No leaked internals:** responses are explicit allow-lists, so storage paths, database URIs and raw module error text are never returned.
- **Knowledge Base outages:** if the Knowledge Base is empty or unavailable, the report is still generated and says so; no citation is fabricated.

## Limitations

- **Text-only links to documents:** Phase 7 segments are not mapped to PDF coordinates or DOCX runs, so document findings link to text only through identical quoted text.
- **Weak image–text links:** OCR text is not mapped to image regions, so image–text correlations are weak, file-level links.
- **Keyword-based references:** Knowledge Base references come from BM25 keyword retrieval, so they may miss relevant background or include loosely related excerpts.
- **Absence proves nothing:** no correlation does not indicate authenticity, and correlated anomalies do not prove fraud, tampering or AI generation.
