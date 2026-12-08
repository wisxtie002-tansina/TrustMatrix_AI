# TrustMatrix AI — Real Dataset Sourcing & Provenance Audit (Phase 7.1)

**Audit Date:** `2026-12-07`
**Scope:** Openly accessible datasets for (1) Human-written English, (2) AI-generated English, (3) Human-written Bangla, (4) AI-generated Bangla, and (5) Mixed Bangla-English.

The two Hugging Face licenses and the BanglaAiDetect access status were rechecked during recovery. Other candidates below document the earlier research; exclusion here is scoped to this collection, not a proof that no suitable dataset exists anywhere. Publisher provenance is distinct from independent authorship verification.

---

## Summary Matrix

| Track | Status | Approved Open Datasets Found | Action Taken in Phase 7.1 |
| --- | --- | --- | --- |
| **1. Human-written English** | **VERIFIED** | `liamdugan/raid` (`MIT`), `yaful/MAGE` (`Apache-2.0`) | RAID exposes document/prompt `source_id`; MAGE lacks author/prompt IDs and is quarantined from training |
| **2. AI-generated English** | **VERIFIED** | `liamdugan/raid` (`MIT`), `yaful/MAGE` (`Apache-2.0`) | Publisher-provided generator labels are checked against raw rows; actual retained counts are recorded in `dataset_quality_report.json` |
| **3. Human-written Bangla** | **GAP REPORTED HONESTLY** | Standalone human corpora exist (`csebuetnlp/xlsum` `CC-BY-NC-SA-4.0`), but no eligible paired Human-vs-AI corpus was obtained from the reviewed candidates | Model kept `unavailable` (`untrained`) to prevent domain-confounded false positives |
| **4. AI-generated Bangla** | **GAP REPORTED HONESTLY** | `BanglaAiDetect` (Zenodo `17225481`) is **embargoed (`files: []`)**; `IndicSynth` is `CC-BY-NC-4.0` instruction data without paired human texts | Model kept `unavailable` (`untrained`); no synthetic/fake labels created |
| **5. Mixed Bangla-English** | **GAP REPORTED HONESTLY** | Human code-mixed sentiment/speech sets exist (`BnSentMix`, `psdn-ai/bangla-10k`), but no eligible paired Human-vs-AI code-switched corpus was obtained in this review | Model kept `unavailable` (`untrained`); deterministic bilingual NLP features remain active |

---

## Detailed Candidate Dataset Audits

### Candidate 1 — RAID (`liamdugan/raid`) [APPROVED — ENGLISH HUMAN & AI]

- **Dataset Name:** RAID (*A Shared Benchmark for Robust Evaluation of Machine-Generated Text Detectors*, ACL 2024)
- **Source URL:** https://huggingface.co/datasets/liamdugan/raid
- **Language:** The selected `raid/train` domains are English. The current repository card also lists Czech and German in `extra`; no Bangla coverage is claimed.
- **Upstream scope:** The publisher describes over 10 million documents across the repository. This recovery downloads only a bounded subset; subset counts are not estimates of full-corpus coverage.
- **Human/AI Label Definitions:**
  - `model == "human"`: Pre-LLM verified human-written source documents (`human_written`).
  - `model in {"gpt4", "chatgpt", "gpt3", "gpt2", "llama-chat", "mistral", "mistral-chat", "mpt", "mpt-chat", "cohere", "cohere-chat"}`: Direct prompt-conditioned machine generations (`ai_generated`).
- **Collection Methodology:** Human source texts were sampled from pre-2022 benchmarks/repositories across 8 genres; title/topic prompts derived from each `source_id` were used to generate parallel completions across 11 LLMs under greedy and sampling decoding, with optional adversarial perturbations (`attack == "none"` selects unmodified text).
- **License:** **MIT License** (`license:mit`).
- **Known Limitations:**
  - Full CSV archive exceeds several gigabytes; bounded, stratified retrieval via the Hugging Face Datasets Server REST API avoids unnecessary multi-GB downloads while preserving exact `id` and `source_id` provenance.
  - The selected English domains do not cover Bangla or Bangla-English code-switching.
  - `source_id` links original documents and derived generations. It is not a human author ID, so distinct documents by the same author cannot be independently isolated using this export alone.
  - MIT is the publisher-declared dataset license; original third-party text rights are not independently re-cleared by this project.

---

### Candidate 2 — MAGE (`yaful/MAGE`) [LICENSE VERIFIED — TRAINING QUARANTINED]

- **Dataset Name:** MAGE (*Machine-Generated Text Detection in the Wild*, ACL 2024)
- **Source URL:** https://huggingface.co/datasets/yaful/MAGE
- **Language:** English (`english`)
- **Upstream scope:** Multiple source domains and generators, with publisher-provided training/validation/test splits. The prior guide contained inconsistent full-corpus totals; use the actual fetched counts and source revisions in `dataset_quality_report.json` for this recovery.
- **Human/AI Label Definitions (Verified Against Raw Rows):**
  - **CRITICAL SCHEMA NOTE:** In `yaful/MAGE`, integer `label == 1` corresponds to `*_human` (`human_written`), and integer `label == 0` corresponds to `*_machine_*` (`ai_generated`). Our ingestion script verifies **both** the numeric `label` and the `_human` / `_machine_` token in `src` on every row so labels can never be inverted.
- **Collection Methodology:** Combines 10 established human writing datasets with continuation, topical, and specified-prompt generations across 27 LLMs, providing official out-of-distribution testbeds.
- **License:** **Apache-2.0** (`license:apache-2.0`).
- **Known Limitations:**
  - The flat export exposes `text`, `label`, and `src`, but no real author, original-document, or prompt ID. Row offsets, adjacent row blocks, generation tags, and split names do **not** prove independent groups. MAGE rows are retained in the raw cache for audit and excluded from training until genuine linkage is supplied.
  - Official split membership alone does not establish independence from RAID, which may reuse underlying corpora.
  - Apache-2.0 is the publisher-declared dataset license; underlying text rights are not independently re-cleared.
  - English-only.

---

### Candidate 3 — HC3 (`Hello-SimpleAI/HC3`) [DOCUMENTED — EXCLUDED FROM PRIMARY TRAINING]

- **Dataset Name:** Human-ChatGPT Comparison Corpus (HC3)
- **Source URL:** https://huggingface.co/datasets/Hello-SimpleAI/HC3
- **Language:** English (and Chinese subset; no Bangla)
- **Number of Samples:** ~24,322 questions (~58k human answers, ~27k ChatGPT answers).
- **Human/AI Label Definitions:** `human_answers` (crowd/expert QA responses from ELI5, Finance, Medicine, WikiCSAI) vs. `chatgpt_answers` (early `gpt-3.5` responses).
- **Collection Methodology:** Paired Q&A prompts answered by humans and early ChatGPT (late 2022 / early 2023).
- **License:** **CC-BY-SA-4.0** (ShareAlike copyleft, with nested upstream Reddit/Wikipedia terms).
- **Known Limitations & Exclusion Reason:**
  1. Single generator family (early ChatGPT only), causing models trained primarily on HC3 to overfit to 2022 ChatGPT transition phrases (`"Certainly!"`, `"It is important to note"`).
  2. ShareAlike (`CC-BY-SA-4.0`) + nested source terms are less permissive than `RAID` (`MIT`) and `MAGE` (`Apache-2.0`), and HC3's legacy Python dataset loader script is deprecated on Hugging Face Datasets Server (`HTTP 501`).

---

### Candidate 4 — SemEval-2024 Task 8 (`d0rj/SemEval2024-task8`, `anyangsong/SemEval2024-Task8-SubtaskA`) [AUDITED — NO BANGLA COVERAGE]

- **Dataset Name:** SemEval-2024 Task 8 (*Multigenerator, Multidomain, and Multilingual Machine-Generated Text Detection*)
- **Source URL:** https://huggingface.co/datasets/d0rj/SemEval2024-task8
- **Languages Covered:** English, Arabic, German, Italian, Chinese, Urdu, Bulgarian, Indonesian, Russian (`en`, `ar`, `de`, `it`, `zh`, `ur`, `bg`, `id`, `ru`).
- **Number of Samples:** ~172,417 multilingual samples derived from M4/M4GT.
- **License:** `Apache-2.0` / `MIT` mirrors.
- **Known Limitations:** **Does not include Bengali/Bangla (`bn`)** or Bangla-English code-switched text.

---

### Candidate 5 — BanglaAiDetect (Zenodo Record `17225481`) [AUDITED — EMBARGOED / FILES UNAVAILABLE]

- **Dataset Name:** *BanglaAiDetect: A Large-Scale Benchmark Dataset for Human vs AI-Generated Bangla Text*
- **Source URL:** https://zenodo.org/records/17225481
- **Language:** Bangla (`bangla`)
- **Reported Samples:** 40,000 texts (20,000 human-written from newspapers/blogs/social media with PII scrubbed; 20,000 AI-generated via Gemini Pro, GPT-4, and Grok).
- **Human/AI Label Definitions:** Balanced binary `human` vs `ai` authorship.
- **License Metadata:** `CC-BY-4.0`.
- **Known Limitations & Blocking Issue:** Live inspection of the Zenodo REST API (`https://zenodo.org/api/records/17225481`) on `2026-12-07` confirmed `access_right: "embargoed"`, `embargo_date: "2026-12-30"`, and `files: []` (zero downloadable data files). Rechecked during checkpoint recovery; metadata alone is not training data.

---

### Candidate 6 — BanglaTuring (`MahatirTusher/bangla-ai-text-detector`) [AUDITED — WEIGHTS ONLY, NO PUBLIC DATASET]

- **Resource Name:** BanglaTuring (*BanglaBERT-SupCon Bengali AI-Generated Text Detector*)
- **Source URL:** https://huggingface.co/MahatirTusher/bangla-ai-text-detector
- **Language:** Bangla (`bangla`)
- **Number of Samples:** Public dataset not released on Hugging Face Hub (`0` public dataset repositories under `MahatirTusher`).
- **Collection Methodology:** Fine-tuned `csebuetnlp/banglabert` (ELECTRA transformer) on private multi-LLM generations (ChatGPT, Claude, DeepSeek, Gemini, Grok).
- **License:** `MIT` (applies to transformer model weights & inference snippet).
- **Known Limitations:** Provides transformer weights rather than an auditable labeled text dataset, and TrustMatrix Phase 7.1 explicitly retains its lightweight explainable `TF-IDF + Stylometric + LogisticRegression` architecture without introducing opaque transformer dependencies or unverified pseudo-labels.

---

### Candidate 7 — IndicSynth & Standalone Bangla Human Corpora (`vdivyasharma/IndicSynth`, `csebuetnlp/xlsum`, `Badhon/BanglaAirlineIntent`) [REJECTED — LICENSE & DOMAIN CONFOUNDING]

- **Source URLs:**
  - https://huggingface.co/datasets/vdivyasharma/IndicSynth (`CC-BY-NC-4.0`)
  - https://huggingface.co/datasets/csebuetnlp/xlsum (`CC-BY-NC-SA-4.0`)
  - https://huggingface.co/datasets/Badhon/BanglaAirlineIntent (`CC-BY-NC-SA-4.0`)
- **Language:** Bangla (`bn`)
- **Known Limitations & Rejection Reasons:**
  1. **Restrictive Non-Commercial Licenses (`CC-BY-NC-4.0` / `CC-BY-NC-SA-4.0`)**.
  2. **Fatal Methodological Confounding:** `IndicSynth` contains synthetic instruction-following Q&A pairs, whereas `xlsum` contains BBC Bangla news articles and `BanglaAirlineIntent` contains short customer-service utterances. Combining human news articles with AI instruction responses violates domain parity and produces a spurious topic classifier rather than a valid AI text detector.

---

### Candidate 8 — Bangla-English Code-Mixed Corpora (`BnSentMix`, `psdn-ai/bangla-10k`) [REJECTED FOR DETECTION — HUMAN-ONLY, NO AI COUNTERPART]

- **Source URLs:**
  - https://huggingface.co/datasets/psdn-ai/bangla-10k (`license:other`)
  - `BnSentMix` (20,000 code-mixed sentiment comments from social media/e-commerce)
- **Language:** Mixed Bangla-English (`mixed`)
- **Known Limitations & Rejection Reasons:** Contain human speech/sentiment samples only, with **no provenance-verified AI-generated code-mixed counterparts** and non-standard licensing (`license:other`). Generating synthetic LLM samples locally to pair against them was rejected per Phase 7.1 anti-fabrication rules.
