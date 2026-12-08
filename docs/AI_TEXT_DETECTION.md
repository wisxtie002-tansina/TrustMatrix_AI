# TrustMatrix AI — Phase 7: বাংলা ও ইংরেজি AI Text Detection Engine গাইড

এই ডকুমেন্টে **TrustMatrix AI (Phase 7)**-এর বাংলা, ইংরেজি এবং মিশ্র ভাষার (Mixed Bangla-English) **AI Text Detection Engine** কীভাবে কাজ করে তা সহজ ও শিক্ষানবিশ-বান্ধব (beginner-friendly) বাংলায় ব্যাখ্যা করা হয়েছে, যাতে বিশ্ববিদ্যালয়ের সেমিস্টার প্রজেক্ট ও সুপারভাইজরের সামনে উপস্থাপন করা সহজ হয়।

---

## ১. AI Text Detection বলতে কী বোঝায়? (What AI Text Detection Means)

**AI Text Detection** হলো এমন একটি প্রমাণভিত্তিক ভাষাগত বিশ্লেষণ পদ্ধতি, যার মাধ্যমে কোনো লেখা মানুষের স্বাভাবিক লেখার ধরনের সাথে বেশি মেলে, নাকি Large Language Model (যেমন ChatGPT, Gemini, Claude ইত্যাদি) দিয়ে তৈরি লেখার পরিসংখ্যানগত প্যাটার্নের সাথে বেশি মেলে—তা পরিমাপ করা হয়।

গুরুত্বপূর্ণ বিষয় হলো:
- এটি কোনো **“শতভাগ নিশ্চিত সত্যতা যাচাইকারী যন্ত্র” নয়**।
- এটি লেখার ভেতরের শব্দচয়ন, বাক্যের দৈর্ঘ্যের ওঠানামা, পুনরাবৃত্তি এবং অক্ষরের গঠন বিশ্লেষণ করে **সম্ভাব্য ভাষাগত সংকেত (linguistic indicators)** ও **মডেলের ফিচার অবদান (feature contributions)** তুলে ধরে।
- যদি সিস্টেমে কোনো যাচাইকৃত ডেটাসেট দিয়ে ট্রেইন করা মডেল লোড করা না থাকে, তবে সিস্টেম কোনো বানানো স্কোর দেখায় না; সততার সাথে **`Model unavailable`** স্ট্যাটাস দেখায় এবং শুধুমাত্র প্রকৃত পরিমাপকৃত NLP বৈশিষ্ট্যগুলো প্রদর্শন করে।

---

## ২. সিস্টেম আর্কিটেকচার ডায়াগ্রাম (Simple Architecture Diagram)

```text
User Input (Direct Bangla / English / Mixed Text, PDF, DOCX, অথবা Stored OCR Output)
   │
   ▼
FastAPI Endpoint (/api/v1/scans/{scan_id}/text-detection)
   │
   ├─► 1. Language Detector & Preprocessor
   │      • Unicode NFC Normalization (মূল টেক্সট অপরিবর্তিত রেখে)
   │      • Unicode Script Range (বাংলা: U+0980–U+09FF, ইংরেজি: A–Z / a–z)
   │      • বাংলা সংখ্যা (০–৯) ও দাঁড়ি (।, ॥) ইংরেজি শব্দ হিসেবে ভুল গণনা রোধ
   │
   ├─► 2. Paragraph & Sentence Segmenter
   │      • অনুচ্ছেদ (Paragraph) ও বাক্য (Sentence: ।, ॥, ., ?, !) বিভাজন
   │      • সংক্ষিপ্ত শব্দ (ড., Dr., e.g.) ও দশমিক সংখ্যায় (৩.১৪, 3.14) ভুল বিভাজন প্রতিরোধ
   │
   ├─► 3. NLP Feature Extraction (২৪টি সংখ্যাগত বৈশিষ্ট্য + পর্যবেক্ষণ)
   │      • Statistical Features (Sentence length CV, Burstiness, MATTR, Entropy)
   │      • Repetition Analyzer (Duplicate bigrams/trigrams, Repeated structures, Paragraph Jaccard)
   │      • Stylometric Analyzer (Punctuation density, Function words, Sentence openings/endings)
   │
   ├─► 4. Pluggable ML Classifier & Calibration (যদি ট্রেইনড মডেল উপস্থিত থাকে)
   │      • Word TF-IDF (1–2 n-grams) + Character TF-IDF (2–5 / 3–5 char_wb n-grams) + Stylometry
   │      • Logistic Regression (Raw linear log-odds score)
   │      • CalibratedClassifierCV (Validated probability 1%–99% + Confidence Band)
   │
   ├─► 5. Segment Analyzer & Explainable AI (XAI) Engine
   │      • প্রতিটি অনুচ্ছেদ ও বাক্যের পৃথক বিশ্লেষণ (ছোট অংশে Insufficient text বার্তা)
   │      • ফিচার অবদান ($w_j \times x_j$), বাস্তব পরিমাপ ও সীমাবদ্ধতাসহ ব্যাখ্যা তৈরি
   │
   ▼
MongoDB Database (`trustmatrix` ONLY — `detection_results` ও `evidence` কালেকশন)
   │
   ▼
React 19 Frontend (`TextDetectionPanel`, `ExplanationPanel`, `SegmentAnalysis`, `DetectionHistory`)
```

---

## ৩. NLP কীভাবে কাজ করে? (How NLP Works)

**NLP (Natural Language Processing)** হলো কম্পিউটার বিজ্ঞানের সেই শাখা যেখানে মানুষের ভাষা (যেমন বাংলা ও ইংরেজি) কম্পিউটার যাতে গাণিতিকভাবে বুঝতে ও বিশ্লেষণ করতে পারে তার পদ্ধতি তৈরি করা হয়। আমাদের ইঞ্জিনে NLP ধাপে ধাপে কাজ করে:

1. **Unicode NFC Normalization:** বাংলায় অনেক অক্ষর দুইভাবে লেখা থাকতে পারে (যেমন `য + ় = য়` অথবা কম্পোজড রূপ)। `NFC` নরমালাইজেশন সব বাংলা অক্ষরকে একক মানসম্মত রূপে আনে, তবে ব্যবহারকারীর মূল লেখা কখনোই পরিবর্তন বা সম্পাদনা করে না।
2. **Script Detection:** ইউনিকোড কোড পয়েন্ট (`U+0980` থেকে `U+09FF`) দেখে বাংলা অক্ষর এবং `A–Z / a–z` দেখে ইংরেজি অক্ষরের অনুপাত বের করা হয়।
3. **Tokenization ও Sentence Segmentation:** লেখাকে অনুচ্ছেদ, বাক্য এবং অর্থবোধক শব্দে (lexical words) ভাগ করা হয়।

---

## ৪. TF-IDF কীভাবে কাজ করে? (How TF-IDF Works)

মেশিন লার্নিং মডেল সরাসরি বাংলা বা ইংরেজি শব্দ পড়তে পারে না; তাকে সংখ্যার ভেক্টর দিতে হয়। **TF-IDF (Term Frequency – Inverse Document Frequency)** প্রতিটি শব্দ বা শব্দগুচ্ছের গুরুত্ব সংখ্যায় রূপান্তর করে:

- **TF (Term Frequency):** একটি নির্দিষ্ট লেখায় কোনো শব্দ কতবার এসেছে।
- **IDF (Inverse Document Frequency):** শব্দটি পুরো ডেটাসেটের সব লেখায় কতটা সাধারণ বা বিরল। যেমন `এবং`, `করে`, `the`, `is` প্রায় সব লেখায় থাকে বলে এদের IDF কম হয়; কিন্তু বিশেষ বা বৈশিষ্ট্যসূচক শব্দগুচ্ছের IDF বেশি হয়।
- আমাদের পাইপলাইনে `sublinear_tf=True` সহ **Word 1-gram ও 2-gram TF-IDF** ব্যবহার করা হয়েছে।

---

## ৫. Character N-grams কী? (What Character N-grams Are)

**Character n-gram** হলো শব্দের ভেতরের পরপর `n`-টি অক্ষরের ছোট ছোট টুকরো।
উদাহরণস্বরূপ, `"নিরাপত্তা"` শব্দটির Character 3-gram হতে পারে: `নির`, `িরা`, `রাপ`, `াপত`, `পত্`, `ত্ত`, `্তা`।

বাংলা ও মিশ্র ভাষায় Character n-grams অত্যন্ত কার্যকর কারণ:
- বাংলা একটি **বিভক্তি ও প্রত্যয়সমৃদ্ধ ভাষা** (যেমন `-গুলো`, `-দের`, `-ভাবে`, `-করণের`)। পুরো শব্দ না মিললেও শব্দের গঠন ও বিভক্তির ছন্দ Character n-gram (`char_wb`, দৈর্ঘ্য ২–৫ বা ৩–৫) সহজেই ধরতে পারে।
- OCR থেকে পাওয়া লেখায় সামান্য বানান বা অক্ষর ত্রুটি থাকলেও Character n-gram পুরোপুরি ব্যর্থ হয় না।

---

## ৬. Logistic Regression কীভাবে কাজ করে? (How Logistic Regression Works)

**Logistic Regression** হলো একটি হালকা (CPU-friendly), দ্রুত এবং সহজে ব্যাখ্যাযোগ্য (explainable) মেশিন লার্নিং ক্লাসিফায়ার।

1. মডেলটি প্রতিটি ফিচারের ($x_j$, যেমন কোনো নির্দিষ্ট n-gram বা stylometric পরিমাপ) জন্য প্রশিক্ষণের সময় একটি ওজন বা গুরুত্ব ($w_j$) শেখে।
2. সব ফিচারের গুণফল যোগ করে একটি **Raw Linear Decision Score (Log-odds)** বের করে:
   $$z = b + \sum_{j} w_j x_j$$
   এখানে $z > 0$ হলে লেখাটি AI-like ক্লাসের দিকে এবং $z < 0$ হলে Human-like ক্লাসের দিকে ঝুঁকে থাকে। **লক্ষ্য করুন: এই Raw Score কখনোই সরাসরি শতকরা সম্ভাবনা (probability) নয়।**
3. পর্যাপ্ত ভ্যালিডেশন ডেটা থাকলে **CalibratedClassifierCV (Platt / Sigmoid Scaling)** ব্যবহার করে এই স্কোরকে ক্যালিব্রেটেড সম্ভাবনায় রূপান্তর করা হয় এবং `[0.01, 0.99]` সীমার মধ্যে রাখা হয়, যাতে কখনোই `0%` বা `100%` চূড়ান্ত দাবি না করা হয়।

---

## ৭. Stylometric Analysis বলতে কী বোঝায়? (What Stylometric Analysis Means)

**Stylometry** হলো লেখকের লেখার শৈলী বা ছন্দের গাণিতিক পরিমাপ। Phase 7 ইঞ্জিনে ২৪টি সংখ্যাগত বৈশিষ্ট্য পরিমাপ করা হয়, যার মধ্যে উল্লেখযোগ্য:

- **Sentence Length Variation (CV) ও Burstiness:** মানুষ সাধারণত কখনো ছোট বাক্য, কখনো বড় জটিল বাক্য লেখে (উচ্চ বৈচিত্র্য)। অনেক সময় AI-জেনারেটেড লেখায় প্রতিটি বাক্যের দৈর্ঘ্য প্রায় একই রকম (সুষম বা uniform) থাকে।
- **Lexical Diversity (TTR ও ২৫-শব্দের MATTR):** লেখায় কত দ্রুত নতুন নতুন শব্দ আসছে তার পরিমাপ।
- **Repetition Analysis:** একই ২-শব্দ (bigram), ৩-শব্দ (trigram) বা ৪-শব্দের ফ্রেজ বারবার ফিরে আসা এবং অনুচ্ছেদগুলোর পারস্পরিক মিল (Jaccard similarity)।
- **Function Words ও Sentence Openings:** সংযোজক অব্যয় (`এবং`, `কিন্তু`, `এছাড়াও`, `তদুপরি`, `Furthermore`, `Moreover`) দিয়ে বাক্য শুরু করার হার এবং বিরামচিহ্নের ঘনত্ব।

> **সতর্কতা:** শুধুমাত্র Burstiness বা পুনরাবৃত্তি দেখেই কখনো বলা যায় না লেখাটি AI লিখেছে। মানুষও নিয়মমাফিক রিপোর্ট লিখতে পারে, আবার আধুনিক AI বৈচিত্র্যময় বাক্যও লিখতে পারে। তাই সব ফিচার একসাথে মূল্যায়ন করা হয়।

---

## ৮. মডেল কীভাবে প্রশিক্ষণ (Train) দেওয়া হয়? (How the Model Is Trained)

প্রশিক্ষণের জন্য [`backend/scripts/train_text_detector.py`](../backend/scripts/train_text_detector.py) স্ক্রিপ্ট এবং [`backend/data/text_detection/`](../backend/data/text_detection/) ফোল্ডারের কনফিগারেশন ব্যবহৃত হয়:

1. **ডেটাসেট যাচাই:** CSV ফাইলে `text_id`, `text`, `language`, `label` (`human_written` / `ai_generated`), `source`, `domain`, `generation_method`, `license` এবং `author_group` থাকতে হয়। কোনো টেমপ্লেট প্লেসহোল্ডার বা লাইসেন্সবিহীন সারি থাকলে স্ক্রিপ্ট তা প্রত্যাখ্যান করে।
2. **Near-Duplicate দূরীকরণ:** Character 4-gram Jaccard similarity (`>= 0.85`) পরীক্ষা করে প্রায়-হুবহু কপি স্যাম্পল বাদ দেওয়া হয়, যাতে ট্রেনিং ও টেস্ট সেটে একই লেখার প্যারাফ্রেজ না যায়।
3. **Group-Aware Split:** `author_group` অনুযায়ী ডেটাকে ৩ ভাগে ভাগ করা হয়—**Train (70%)**, **Validation (15%)** (ক্যালিব্রেশনের জন্য), এবং **Held-Out Test (15%)**।
4. **ভাষাভিত্তিক পৃথক মডেল:** বাংলা (`bangla_detector.joblib`), ইংরেজি (`english_detector.joblib`) এবং মিশ্র ভাষার (`mixed_detector.joblib`) জন্য আলাদা পাইপলাইন সংরক্ষণ করা হয় এবং SHA-256 হ্যাশসহ `model_manifest.json` তৈরি হয়।

---

## ৯. টেস্টিং ও মূল্যায়ন কীভাবে কাজ করে? (How Testing and Evaluation Work)

[`backend/scripts/evaluate_text_detector.py`](../backend/scripts/evaluate_text_detector.py) শুধুমাত্র **Held-Out Test Set** (`held_out_test_split.csv`)-এর ওপর মডেল পরীক্ষা করে—যা প্রশিক্ষণের সময় মডেল কখনো দেখেনি:

- প্রথমেই পরীক্ষা করা হয় যেন টেস্ট সেটের কোনো `text_id` ট্রেনিং বা ভ্যালিডেশন সেটে না থাকে (Leakage Check)।
- **বাংলা, ইংরেজি ও মিশ্র ভাষার ফলাফল আলাদাভাবে** হিসাব করা হয়:
  - Accuracy, Precision, Recall, F1-Score, ROC-AUC
  - Confusion Matrix (`TN`, `FP`, `FN`, `TP`)
  - False-Positive Rate (মানুষের লেখাকে ভুলবশত AI বলার হার) এবং False-Negative Rate
  - Brier Score ও Expected Calibration Error (ECE)
- কখনোই ট্রেনিং অ্যাকুরেসিকে টেস্ট অ্যাকুরেসি হিসেবে দেখানো হয় না এবং বাস্তব পরীক্ষা ছাড়া ৯০–৯৫% নির্ভুলতার দাবি করা হয় না।

---

## ১০. ব্যাখ্যা কীভাবে তৈরি হয়? (How Explanations Are Generated)

আমাদের **Explainable AI (XAI) Engine** (`explanation_engine.py`) কোনো কাল্পনিক কারণ বানায় না এবং বাইরের কোনো LLM দিয়ে ব্যাখ্যা লেখায় না:

1. যখন মডেল লোড থাকে, তখন লিনিয়ার ক্লাসিফায়ারের প্রকৃত গাণিতিক অবদান ($w_j \times x_j$) হিসাব করে দেখানো হয় কোন Character n-grams, Word n-grams এবং Stylometric বৈশিষ্ট্যগুলো স্কোরকে কোন দিকে নিয়ে গেছে।
2. প্রতিটি ব্যাখ্যায় ৫টি তথ্য স্পষ্টভাবে থাকে:
   - **Observed Feature** (কোন বৈশিষ্ট্য দেখা হয়েছে)
   - **Actual Measured Value** (প্রকৃত মাপা মান)
   - **Comparison / Model Contribution** (তুলনা বা মডেলের গাণিতিক অবদান)
   - **Interpretation** (সহজ ব্যাখ্যা, যা কখনোই মডেলের আউটপুটের বিরোধিতা করে না)
   - **Limitation** (এই বৈশিষ্ট্যটির সীমাবদ্ধতা কী)
3. ব্যাকরণগত নির্ভুলতা বা আনুষ্ঠানিক (formal) ভাষাকে কখনোই AI লেখার প্রমাণ হিসেবে দাবি করা হয় না।

---

## ১১. কেন AI Detection শতভাগ নিখুঁত নয়? (Why AI Detection Is Imperfect)

- আধুনিক ভাষা মডেলগুলো মানুষের লেখা বিশাল টেক্সট কর্পাস থেকেই ভাষা শেখে, ফলে মানুষের লেখা ও AI লেখার পরিসংখ্যানগত বণ্টন একে অপরের সাথে ওভারল্যাপ করে।
- ছোট অনুচ্ছেদ বা একক বাক্যে (যেমন ২৫ শব্দের নিচে) পরিসংখ্যানগত তথ্য খুবই কম থাকে—তাই আমাদের সিস্টেম ছোট টেক্সটে জোর করে অনুমান না করে **`Insufficient text`** দেখায়।
- একাডেমিক গবেষণাপত্র, আইনি দলিল বা সংবাদ প্রতিবেদনের নির্ধারিত কাঠামোর কারণে মানুষের লেখাতেও উচ্চ সামঞ্জস্য ও পুনরাবৃত্তি দেখা যেতে পারে (False Positive ঝুঁকি)।
- OCR থেকে পাওয়া লেখায় স্ক্যানিং ত্রুটির কারণে অক্ষরের বিন্যাস কিছুটা বদলে যেতে পারে।

---

## ১২. AI-Generated এবং AI-Edited লেখার পার্থক্য (AI-Generated vs. AI-Edited Text)

| বৈশিষ্ট্য | সম্পূর্ণ AI-Generated লেখা | AI-Edited / AI-Assisted লেখা |
| --- | --- | --- |
| **উৎপত্তি** | একটি প্রম্পট থেকে সম্পূর্ণ অনুচ্ছেদ বা নিবন্ধ LLM তৈরি করেছে। | মানুষ মূল খসড়া লিখে AI দিয়ে ব্যাকরণ/ভাষা পরিমার্জন করেছে, অথবা AI-এর খসড়া মানুষ ব্যাপকভাবে সম্পাদনা করেছে। |
| **ভাষাগত সংকেত** | বাক্যের ছন্দ, ট্রানজিশন শব্দ ও n-gram বণ্টনে মডেলের নিজস্ব প্রবণতা তুলনামূলক বেশি স্পষ্ট থাকতে পারে। | মানব ও মেশিন—উভয়ের ভাষাগত বৈশিষ্ট্য মিশে থাকে। |
| **টেক্সট-ভিত্তিক শনাক্তকরণের সীমা** | পর্যাপ্ত দৈর্ঘ্য ও ট্রেইনড মডেল থাকলে পরিসংখ্যানগত সংকেত শনাক্ত করা সম্ভব। | **শুধুমাত্র চূড়ান্ত টেক্সট দেখে কোনো সফটওয়্যার নিশ্চিতভাবে প্রমাণ করতে পারে না যে একজন মানুষ AI-এর লেখা সম্পাদনা করেছে কি না।** এর জন্য লেখার ভার্সন হিস্ট্রি বা প্রকৃত প্রোভেন্যান্স প্রয়োজন। |

---

## ১৩. API এন্ডপয়েন্ট ও ডেটাবেস আইসোলেশন (API & MongoDB Isolation)

- **ডেটাবেস:** শুধুমাত্র `trustmatrix` MongoDB ডেটাবেস ব্যবহৃত হয় (`detection_results` এবং `evidence` কালেকশন)। অন্য কোনো প্রজেক্টের ডেটাবেস (যেমন `mentora`)-এর সাথে কোনো সংযোগ বা নির্ভরতা নেই এবং কনফিগারেশন লেভেলে তা কঠোরভাবে ব্লক করা হয়েছে।
- **প্রধান API সমূহ:**
  - `GET /api/v1/text-detection/health` — মডেলের প্রাপ্যতা, সংস্করণ, প্রশিক্ষণ ও মূল্যায়ন স্ট্যাটাস।
  - `POST /api/v1/scans/{scan_id}/text-detection` — নতুন ডিটেকশন রান শুরু ও MongoDB-তে সংরক্ষণ (পূর্ববর্তী রান মুছে না ফেলে)।
  - `GET /api/v1/scans/{scan_id}/text-detection` — সর্বশেষ ফলাফল এবং পূর্ববর্তী সব রানের ইতিহাস।
  - `GET /api/v1/scans/{scan_id}/text-detection/{detection_run_id}` — নির্দিষ্ট কোনো পূর্ববর্তী রানের বিস্তারিত ফলাফল।
