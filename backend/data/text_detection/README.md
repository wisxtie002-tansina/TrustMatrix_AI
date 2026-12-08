# TrustMatrix AI — Phase 7 Text Detection Dataset & Training Guide

This directory defines the dataset schema, provenance requirements, and training configuration for the **TrustMatrix AI Phase 7 Bangla, English, and Mixed-Language AI Text Detection Engine**.

## Honest Untrained Baseline Policy

No verified, license-audited bilingual corpus was bundled inside the repository at initial checkout. In accordance with academic integrity rules:

- **No random or fabricated labels are used to pre-train a fake production model.**
- Until you curate a verified dataset and run `train_text_detector.py` and `evaluate_text_detector.py`, the backend honestly reports:
  - `training_status: "untrained"`
  - `evaluation_status: "model_unavailable"`
  - `overall_classification: "Model unavailable"`
- Even while untrained, all **NLP feature extraction** (Unicode script distribution, Bangla/English sentence segmentation, MATTR lexical diversity, burstiness, n-gram repetition, and stylometric ratios) runs live and deterministically without substituting heuristics for ML predictions.

---

## Required CSV Dataset Schema

See [`dataset_template.csv`](./dataset_template.csv) for the exact column structure. Every row in a real training CSV **must** provide these 9 columns:

| Field | Required | Allowed Values / Format | Purpose |
| --- | --- | --- | --- |
| `text_id` | Yes | Unique string ID (e.g., `bn_hum_0001`) | Tracks sample provenance and prevents train/test leakage |
| `text` | Yes | Raw UTF-8 passage (minimum 25 words recommended) | Preserved verbatim; normalized to Unicode NFC in memory |
| `language` | Yes | `bangla`, `english`, or `mixed` | Routes sample to the matching language classifier track |
| `label` | Yes | `human_written`, `ai_generated`, or `ai_assisted_or_edited` | Ground-truth provenance label (binary classifiers train on `human_written` vs `ai_generated`) |
| `source` | Yes | Dataset name, publication, or benchmark | Records origin for provenance auditing and fallback group splitting |
| `domain` | Yes | e.g., `academic`, `news`, `essay`, `technical` | Ensures balanced domain representation across classes |
| `generation_method` | Yes | e.g., `human_original`, `llm_prompted_zero_shot` | Documents how the text was authored or generated |
| `license` | Yes | e.g., `CC-BY-4.0`, `MIT`, `institutional_consent` | Verifies legal permission to train and evaluate on the sample |
| `author_group` | Yes | Author ID, article cluster, or prompt-seed group | Prevents splitting passages from the same author/topic across train and test |

> **Important Note on `ai_assisted_or_edited`:** Only assign `ai_assisted_or_edited` when verifiable creation logs or author provenance exist. Text-only classifiers cannot reliably infer post-generation human editing from surface text alone.

---

## Data Hygiene & Anti-Leakage Protections

`backend/scripts/train_text_detector.py` enforces the following safeguards automatically:

1. **Template Guard:** Rejects `TEMPLATE_EXAMPLE_ONLY` placeholder rows from `dataset_template.csv`.
2. **Provenance & License Check:** Rejects rows with missing `source` or `license` fields.
3. **Near-Duplicate Filtering:** Computes character 4-gram Jaccard similarity across samples and drops near-duplicates (`>= 0.85` similarity) before splitting so paraphrased clones cannot leak between splits.
4. **Group-Aware Stratified Splitting:** Splits samples by `author_group` (falling back to `source`) into:
   - **Train split (70%)** — fits Word TF-IDF, Character TF-IDF, Stylometric scaler, and `LogisticRegression`.
   - **Validation split (15%)** — fits `CalibratedClassifierCV` (`sigmoid`) via `FrozenEstimator` when sufficient samples exist.
   - **Held-Out Test split (15%)** — saved to `held_out_test_split.csv` and **never** seen during training or calibration.

---

## Training & Evaluation Commands

From the project root:

```bash
# 1. Train language-specific models (english, bangla, mixed) on your curated CSV
./backend/.venv/bin/python backend/scripts/train_text_detector.py \
  --dataset backend/data/text_detection/my_verified_dataset.csv \
  --config backend/data/text_detection/training_config.json \
  --output-dir backend/models/text_detection

# 2. Evaluate strictly on the held-out test split (writes evaluation_report.json)
./backend/.venv/bin/python backend/scripts/evaluate_text_detector.py \
  --model-dir backend/models/text_detection \
  --test-csv backend/models/text_detection/held_out_test_split.csv
```

Once both commands succeed, `GET /api/v1/text-detection/health` automatically transitions from `model_unavailable` to `trained_and_evaluated`.
