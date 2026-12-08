# TrustMatrix AI — Dataset Collection & Curation Guide (Phase 7.1)

This guide defines the mandatory scientific, legal, and methodological rules for collecting, validating, and partitioning training and evaluation corpora for the **TrustMatrix AI Phase 7.1 AI Text Detection Engine**.

---

## 1. Core Principles

1. **Zero Synthetic Self-Labeling:** Never fabricate synthetic "human" passages or use an unverified detector to pseudo-label web scrapes as ground truth.
2. **Domain & Topic Parity (Anti-Confounding):** Every language track must include **both `human_written` and `ai_generated` samples across matching domains/topics**. Pairing human news articles (`csebuetnlp/xlsum`) against AI chatbot instruction answers (`IndicSynth`) is **strictly prohibited** because a classifier trained on domain-mismatched corpora learns *topic/register shortcuts* rather than authorship signals.
3. **Permissive License Verification First:** Check license compatibility, dataset byte size, and upstream restrictions *before* downloading or ingesting any external dataset.
4. **Group-Isolated Held-Out Test Split:** Group related passages by `author_group` (e.g., original prompt `source_id`, human author ID, or document cluster) so that a human article and an LLM generation derived from the same prompt/seed **never** straddle the train/validation and held-out test splits.

---

## 2. Mandatory Sample Schema (10 Fields)

Every collected sample row in `backend/data/text_detection/` must satisfy all 10 fields below:

| Column | Type | Allowed Values / Constraints | Purpose |
| --- | --- | --- | --- |
| `text_id` | `string` | Globally unique identifier (e.g., `raid_en_000142`) | Prevents duplicate ingestion and enables deterministic train/test leak verification |
| `text` | `string` | Raw UTF-8 passage (`>= 25` lexical words recommended; `>= 15` minimum) | Preserved verbatim; normalized to Unicode NFC in memory during feature extraction |
| `language` | `string` | `english`, `bangla`, or `mixed` | Verified against `detect_language(text)` Unicode script distribution |
| `label` | `string` | `human_written`, `ai_generated`, or `ai_assisted_or_edited` | Verified provenance class (binary classifiers train strictly on `human_written` vs. `ai_generated`) |
| `source` | `string` | Canonical dataset/repository identifier (e.g., `liamdugan/raid`, `yaful/MAGE`) | Tracks upstream provenance for cross-source generalization audits |
| `domain` | `string` | Topic/genre category (e.g., `abstracts`, `news`, `wiki`, `books`, `reviews`, `reddit`, `cmv`, `eli5`, `xsum`, `sci_gen`, `wp`) | Enables topic balance diagnostics and per-domain evaluation |
| `generation_method` | `string` | `human_original` for human text; exact model + decoding tag for AI text (e.g., `gpt4_sampling`, `chatgpt_greedy`, `llama-chat_sampling`, `mistral-chat_sampling`, `gpt-3.5-turbo_topical`) | Enables Leave-Generator-Analysis and per-LLM recall breakdown |
| `license` | `string` | Explicit verified license identifier (`MIT`, `Apache-2.0`, `CC-BY-4.0`, `CC-BY-SA-4.0`, `CC0-1.0`, `institutional_written_consent`) | Enforces legal compliance; non-permissive or `unknown` licenses are rejected |
| `author_group` | `string` | Prompt `source_id`, human author cluster, or article seed ID | Keeps the verified linkage unit together; a document ID does not establish author-disjointness |
| `collection_date` | `string` | ISO-8601 date (`YYYY-MM-DD`, e.g., `2026-12-07`) | Records exact curation snapshot date for reproducibility |

---

## 3. Approved License Policy

Only datasets carrying one of the following verified licenses may be ingested into the TrustMatrix training pipeline:

- `MIT`
- `Apache-2.0`
- `CC-BY-4.0`
- `CC-BY-SA-4.0` *(only when sub-corpus attribution requirements are preserved)*
- `CC0-1.0` / `Public-Domain`
- `institutional_written_consent` *(for future university-collected Bangla / Mixed corpora with signed contributor consent)*

Datasets carrying `CC-BY-NC-4.0`, `CC-BY-NC-SA-4.0`, `license:other`, or unspecified/embargoed terms **must be rejected** by the automated provenance validator (`app/services/text_detection/data_quality.py`).

---

## 4. Separation of Training, Validation, and Final Held-Out Test Splits

1. **Pre-Split Hygiene (`data_quality.py`):**
   - Strip empty/whitespace rows and passages below the minimum lexical word threshold.
   - Verify Unicode script consistency (`detect_language(text)["language"] == row["language"]`).
   - Drop exact normalized SHA-256 duplicates (flagging any cross-label collisions).
   - Drop near-duplicates using character 4-gram Jaccard similarity (`>= 0.85`).
2. **Disjoint Partitioning:**
   - **Training Split (~70% of groups):** Fits Word TF-IDF, Character WB TF-IDF, Stylometric `StandardScaler`, and `LogisticRegression`.
   - **Validation Split (~15% of groups):** Fits `CalibratedClassifierCV(FrozenEstimator(base_pipeline), method="sigmoid")` for Platt probability calibration without refitting classifier weights.
   - **Final Held-Out Test Split (~15% of groups + independent external holdout slices):** Stored separately (`held_out_test_split.csv`), **never** inspected for hyperparameter tuning or vocabulary fitting, and verified for zero `text_id`, `author_group`, or near-duplicate overlap with training/validation.

---

## 5. Protocol for Closing the Bangla & Mixed Bangla-English Dataset Gap

No eligible Bangla or mixed-language paired corpus was obtained from the sources reviewed for this recovery (see [`dataset_sources.md`](./dataset_sources.md)):

1. **Keep `bangla` and `mixed` ML models marked `unavailable` (`untrained`)** until the evidence supports an identifiable authorship task, reliable source/author grouping, both labels in independent fit/calibration/test partitions, and uncertainty appropriate to the intended use. A fixed row count alone is not evidence of sufficiency. Evaluation precision depends on independent groups, class prevalence, and target error rates; choose a documented precision target before a future collection study.
2. To build a compliant university Bangla / Mixed corpus in a future data-collection study:
   - Collect human-authored Bangla and code-switched passages with explicit `institutional_written_consent` or from `CC-BY-4.0` sources predating consumer LLMs (pre-November 2022) across the intended deployment domains, for example (`academic`, `news`, `essay`, `campus_technical`).
   - Generate topic-matched AI counterparts on the **same prompts/topics** across documented generator families representative of the intended evaluation, assigning the shared topic seed as `author_group` so paired human/AI items always stay in the same split.
   - Run `backend/scripts/curate_real_dataset.py --audit-only` to generate an updated `dataset_quality_report.json` before executing `train_text_detector.py`.
