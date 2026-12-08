"""Comprehensive Phase 7 test suite (20 dedicated tests): Bangla/English/Mixed AI Text Detection."""

import csv
from io import BytesIO
import unicodedata

import docx
import pymupdf
import pytest
from pydantic import ValidationError

from app.config import PROJECT_ROOT, Settings, get_settings
from app.database import _ensure_safe_db_name, get_database
from app.routes import ocr as ocr_route
from app.routes import scans as scans_route
from app.routes import text_detection as text_detection_route
from app.services import scan_service
from app.services.text_detection import (
    EmptyTextForDetectionError,
    INSUFFICIENT_SEGMENT_MESSAGE,
    LocalJoblibModelProvider,
    NUMERIC_FEATURE_NAMES,
    StylometricFeatureTransformer,
    TEXT_DETECTION_MODULE_NAME,
    TextInputTooLargeError,
    UnsupportedLanguageTextError,
    analyze_raw_text,
    detect_language,
    extract_all_features,
    extract_lexical_tokens,
    normalize_text_nfc,
    segment_document,
    split_sentences,
)
from scripts.evaluate_text_detector import evaluate_models_on_held_out_set
from scripts.train_text_detector import REQUIRED_CSV_COLUMNS, run_training_pipeline

SAMPLE_BANGLA_LONG = (
    "বাংলাদেশে ডিজিটাল নিরাপত্তা এবং নথিপত্র যাচাইকরণের গুরুত্ব প্রতিদিন বৃদ্ধি পাচ্ছে। "
    "বিশ্ববিদ্যালয়, ব্যাংক এবং সরকারি প্রতিষ্ঠানে প্রতিদিন হাজার হাজার পিডিএফ ও ওয়ার্ড ফাইল জমা পড়ে। "
    "কখনো কখনো অসৎ উদ্দেশ্যে নথির তারিখ বা স্বাক্ষর পরিবর্তন করার চেষ্টা দেখা যায়, যা সাধারণ চোখে ধরা কঠিন। "
    "তাই ভাষাগত বৈশিষ্ট্য, বাক্যের গঠন এবং মেটাডেটা একসাথে বিশ্লেষণ করলে পরীক্ষকের জন্য প্রমাণভিত্তিক ধারণা পাওয়া সহজ হয়। "
    "তবে শুধুমাত্র একটি পরিসংখ্যান দেখে চূড়ান্ত সিদ্ধান্ত নেওয়া উচিত নয়, বরং মানুষের প্রত্যক্ষ পর্যালোচনা অপরিহার্য।"
)

SAMPLE_ENGLISH_LONG = (
    "Digital document verification combines structural metadata checks with quantitative linguistic analysis. "
    "When a reviewer inspects an unfamiliar submission, looking at sentence pacing alongside lexical diversity "
    "provides concrete measurements instead of opaque guesswork. However, human authors working in technical, "
    "legal, or academic fields frequently reuse domain terminology and write carefully structured paragraphs. "
    "Consequently, responsible detection tools must separate raw linear scores from calibrated probabilities "
    "and explain every observed feature together with its methodological limitations."
)

SAMPLE_MIXED_LONG = (
    "TrustMatrix AI একটি প্রমাণভিত্তিক forensic platform যা বাংলা এবং English উভয় ভাষার টেক্সট বিশ্লেষণ করে। "
    "Modern Natural Language Processing পদ্ধতিতে character n-grams এবং word TF-IDF একসাথে ব্যবহার করলে "
    "code-switching বা মিশ্র ভাষার লেখার গঠন আরও স্পষ্টভাবে বোঝা যায়। "
    "যদিও machine learning classifier পরিসংখ্যানগত প্যাটার্ন শনাক্ত করতে সাহায্য করে, তবুও কোনো স্বয়ংক্রিয় মডেল "
    "শতভাগ নিশ্চয়তার সাথে লেখকের পরিচয় নির্ধারণ করতে পারে না এবং human review সবসময় প্রয়োজন।"
)


def _build_fixture_training_csv(csv_path):
    """Build an isolated pytest fixture CSV across English, Bangla, and Mixed tracks.

    Used strictly inside temporary `tmp_path` pytest tests to exercise the training,
    near-duplicate filtering, calibration, held-out evaluation, and joblib loader code paths.
    Never installed as a production model or cited as benchmark accuracy.
    """
    rows = []

    en_human_topics = [
        ("fieldwork notes on river erosion", "fishermen", "embankment", "monsoon"),
        ("campus library archive restoration", "manuscripts", "humidity", "catalog"),
        ("local tea stall morning debate", "newspapers", "rickshaw", "kettle"),
        ("handloom weaving workshop visit", "cotton", "shuttle", "artisans"),
        ("rooftop vegetable gardening log", "compost", "tomatoes", "rainwater"),
        ("train journey across rural stations", "conductors", "lanterns", "platforms"),
        ("neighborhood clinic vaccination day", "nurses", "registers", "parents"),
        ("old bookshop inventory afternoon", "shelves", "ledgers", "postcards"),
    ]
    for idx, (topic, w1, w2, w3) in enumerate(en_human_topics, start=1):
        rows.append(
            {
                "text_id": f"test_en_hum_{idx:02d}",
                "text": (
                    f"Yesterday I spent three hours reviewing {topic} before dusk settled in. "
                    f"Two {w1} pointed out cracks near the old {w2}, wondering why nobody fixed them earlier! "
                    f"Honestly, keeping track of {w3} takes patience, messy notebooks, and plenty of follow-up questions "
                    f"when plans shift unexpectedly during busy weeks."
                ),
                "language": "english",
                "label": "human_written",
                "source": "pytest_isolated_fixture",
                "domain": "narrative",
                "generation_method": "human_fixture_sample",
                "license": "MIT",
                "author_group": f"en_hum_author_{idx:02d}",
            }
        )

    en_ai_topics = [
        ("sustainable urban transportation", "infrastructure", "efficiency"),
        ("cloud computing resource allocation", "scalability", "optimization"),
        ("renewable energy grid integration", "reliability", "sustainability"),
        ("supply chain inventory management", "visibility", "coordination"),
        ("digital healthcare record systems", "interoperability", "standardization"),
        ("automated software testing pipelines", "maintainability", "consistency"),
        ("corporate data governance frameworks", "accountability", "compliance"),
        ("online educational platform design", "accessibility", "engagement"),
    ]
    for idx, (topic, k1, k2) in enumerate(en_ai_topics, start=1):
        rows.append(
            {
                "text_id": f"test_en_ai_{idx:02d}",
                "text": (
                    f"Furthermore, {topic} plays a crucial role in modern organizational development. "
                    f"Additionally, enhancing {k1} ensures systematic {k2} across operational workflows. "
                    f"Moreover, implementing structured methodologies facilitates consistent outcomes and measurable benefits. "
                    f"Overall, prioritizing {k1} and {k2} remains essential for long-term institutional success."
                ),
                "language": "english",
                "label": "ai_generated",
                "source": "pytest_isolated_fixture",
                "domain": "exposition",
                "generation_method": "template_ai_fixture_sample",
                "license": "MIT",
                "author_group": f"en_ai_group_{idx:02d}",
            }
        )

    bn_human_topics = [
        ("বর্ষার বিকেলে নদীর ঘাটে", "মাঝিরা", "নৌকা", "বাতাস"),
        ("পুরানো লাইব্রেরির নীরব কক্ষে", "পাণ্ডুলিপি", "আলমারি", "ধুলো"),
        ("সকালের বাজারে সবজির দোকানে", "কৃষকেরা", "ঝুড়ি", "দরদাম"),
        ("গ্রামের স্কুলের বার্ষিক মেলায়", "শিক্ষার্থীরা", "নাটক", "আনন্দ"),
        ("শীতের সকালে খেজুর রসের হাঁড়ি", "গাছিরা", "কুয়াশা", "রোদ"),
        ("রেলস্টেশনের চায়ের দোকানে বসে", "যাত্রীরা", "গাড়ি", "ঘণ্টা"),
        ("ছাদের বাগানে নতুন চারাগাছ", "টবে", "পানি", "কুঁড়ি"),
        ("তাঁতপল্লীর কারখানায় দুপুরে", "কারিগরেরা", "সুতা", "নকশা"),
    ]
    for idx, (scene, w1, w2, w3) in enumerate(bn_human_topics, start=1):
        rows.append(
            {
                "text_id": f"test_bn_hum_{idx:02d}",
                "text": (
                    f"{scene} দাঁড়িয়ে থাকতে অন্যরকম ভালো লাগে। "
                    f"হঠাৎ {w1} ডেকে বললেন যে আজ {w2} সামলানো বেশ কঠিন হবে কি না? "
                    f"আসলে চারপাশের {w3} আর মানুষের ছোট ছোট গল্পগুলো খাতায় লিখে রাখতে গেলে সময়ের হিসাব থাকে না, "
                    f"তবুও সেই অভিজ্ঞতাই পরে সবচেয়ে কাজে আসে।"
                ),
                "language": "bangla",
                "label": "human_written",
                "source": "pytest_isolated_fixture",
                "domain": "narrative",
                "generation_method": "human_fixture_sample",
                "license": "MIT",
                "author_group": f"bn_hum_author_{idx:02d}",
            }
        )

    bn_ai_topics = [
        ("ডিজিটাল শিক্ষা ব্যবস্থার উন্নয়ন", "প্রযুক্তি", "দক্ষতা"),
        ("নবায়নযোগ্য জ্বালানি ব্যবস্থাপনা", "পরিবেশ", "স্থায়িত্ব"),
        ("আধুনিক কৃষি উৎপাদন প্রক্রিয়া", "সেচব্যবস্থা", "ফলনশীলতা"),
        ("স্বাস্থ্যসেবা তথ্যের ডিজিটাল সংরক্ষণ", "নিরাপত্তা", "সমন্বয়"),
        ("নগর পরিবহন পরিকল্পনার আধুনিকায়ন", "অবকাঠামো", "গতিশীলতা"),
        ("ক্ষুদ্র উদ্যোক্তা অর্থায়ন কাঠামো", "বিনিয়োগ", "স্বচ্ছতা"),
        ("সাইবার নিরাপত্তা সচেতনতা কার্যক্রম", "প্রতিরোধ", "সুরক্ষা"),
        ("পরিবেশবান্ধব শিল্প কারখানা পরিচালনা", "বর্জ্যহ্রাস", "ভারসাম্য"),
    ]
    for idx, (topic, k1, k2) in enumerate(bn_ai_topics, start=1):
        rows.append(
            {
                "text_id": f"test_bn_ai_{idx:02d}",
                "text": (
                    f"প্রথমত, {topic} বর্তমান সময়ে অত্যন্ত গুরুত্বপূর্ণ ভূমিকা পালন করে। "
                    f"এছাড়াও, পরিকল্পিত {k1} নিশ্চিত করা হলে সামগ্রিক {k2} উল্লেখযোগ্যভাবে বৃদ্ধি পায়। "
                    f"তদুপরি, ধারাবাহিক কাঠামোগত পদক্ষেপ গ্রহণ করলে প্রাতিষ্ঠানিক কার্যকারিতা সুদৃঢ় হয়। "
                    f"পরিশেষে বলা যায় যে, {k1} এবং {k2} সমন্বিতভাবে বাস্তবায়ন করা অপরিহার্য।"
                ),
                "language": "bangla",
                "label": "ai_generated",
                "source": "pytest_isolated_fixture",
                "domain": "exposition",
                "generation_method": "template_ai_fixture_sample",
                "license": "MIT",
                "author_group": f"bn_ai_group_{idx:02d}",
            }
        )

    mix_human_topics = [
        ("campus lab session", "database indexing", "query latency", "profiler"),
        ("morning scrum meeting", "frontend layout", "accessibility focus", "keyboard"),
        ("library group study", "algorithm complexity", "recursion tree", "whiteboard"),
        ("evening hackathon prep", "socket connection", "retry backoff", "terminal"),
        ("hardware robotics bench", "sensor calibration", "voltage drift", "multimeter"),
        ("security audit review", "hash verification", "upload boundary", "sandbox"),
        ("mobile testing session", "camera permission", "image contrast", "viewport"),
        ("thesis draft discussion", "citation accuracy", "evaluation split", "supervisor"),
    ]
    for idx, (ctx, t1, t2, t3) in enumerate(mix_human_topics, start=1):
        rows.append(
            {
                "text_id": f"test_mix_hum_{idx:02d}",
                "text": (
                    f"গতকাল {ctx} শেষ করে আমরা {t1} নিয়ে অনেকক্ষণ খোলামেলা আলোচনা করেছি। "
                    f"হঠাৎ লগ চেক করে বোঝা গেল {t2} কেন বদলে যাচ্ছে সেটা আগে হাতে-কলমে পরীক্ষা করা দরকার! "
                    f"খাতায় নিজের মতো ছোট নোট লিখে {t3} দিয়ে যাচাই করলে পুরো সমস্যাটা পরিষ্কার বোঝা যায়।"
                ),
                "language": "mixed",
                "label": "human_written",
                "source": "pytest_isolated_fixture",
                "domain": "campus",
                "generation_method": "human_fixture_sample",
                "license": "MIT",
                "author_group": f"mix_hum_author_{idx:02d}",
            }
        )

    mix_ai_topics = [
        ("cloud deployment architecture", "container orchestration", "resource elasticity"),
        ("enterprise data governance", "schema standardization", "audit compliance"),
        ("automated testing framework", "continuous integration", "regression coverage"),
        ("distributed caching layer", "throughput optimization", "latency reduction"),
        ("cybersecurity monitoring stack", "anomaly telemetry", "incident readiness"),
        ("digital payment gateway", "transaction reliability", "encryption protocol"),
        ("e-learning content platform", "curriculum modularity", "student engagement"),
        ("smart logistics dashboard", "inventory visibility", "route coordination"),
    ]
    for idx, (topic, k1, k2) in enumerate(mix_ai_topics, start=1):
        rows.append(
            {
                "text_id": f"test_mix_ai_{idx:02d}",
                "text": (
                    f"প্রথমত, {topic} বর্তমান প্রতিষ্ঠানের জন্য অত্যন্ত গুরুত্বপূর্ণ ভূমিকা পালন করে। "
                    f"এছাড়াও, পরিকল্পিত {k1} নিশ্চিত করা হলে সামগ্রিক কার্যকারিতা ধারাবাহিকভাবে বৃদ্ধি পায়। "
                    f"তদুপরি, সুসংগঠিত {k2} বাস্তবায়ন করলে দীর্ঘমেয়াদি প্রাতিষ্ঠানিক সাফল্য সুদৃঢ় হয়।"
                ),
                "language": "mixed",
                "label": "ai_generated",
                "source": "pytest_isolated_fixture",
                "domain": "technical",
                "generation_method": "template_ai_fixture_sample",
                "license": "MIT",
                "author_group": f"mix_ai_group_{idx:02d}",
            }
        )

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(REQUIRED_CSV_COLUMNS))
        writer.writeheader()
        for r in rows:
            writer.writerow(r)

    return csv_path


@pytest.fixture()
def isolated_phase7_env(tmp_path, monkeypatch):
    """Isolate file storage and empty Phase 7 model directory inside pytest `tmp_path`."""
    storage_dir = tmp_path / "storage"
    empty_model_dir = tmp_path / "models_empty"
    empty_model_dir.mkdir(parents=True, exist_ok=True)

    custom_settings = Settings(
        storage_dir=storage_dir,
        text_detection_model_dir=str(empty_model_dir),
    )
    monkeypatch.setattr(scans_route, "get_settings", lambda: custom_settings)
    monkeypatch.setattr(scan_service, "get_settings", lambda: custom_settings)
    monkeypatch.setattr(ocr_route, "get_settings", lambda: custom_settings)
    monkeypatch.setattr(text_detection_route, "get_settings", lambda: custom_settings)
    yield {
        "storage_dir": storage_dir,
        "empty_model_dir": empty_model_dir,
        "settings": custom_settings,
    }
    get_settings.cache_clear()


@pytest.fixture(scope="module")
def trained_fixture_model_dir(tmp_path_factory):
    """Train and evaluate an isolated fixture model bundle once per module."""
    base = tmp_path_factory.mktemp("phase7_trained_fixture")
    csv_path = _build_fixture_training_csv(base / "fixture_dataset.csv")
    out_dir = base / "trained_models"
    train_res = run_training_pipeline(dataset_csv=csv_path, output_dir=out_dir)
    eval_res = evaluate_models_on_held_out_set(model_dir=out_dir)
    return {
        "model_dir": out_dir,
        "dataset_csv": csv_path,
        "train_result": train_res,
        "eval_result": eval_res,
    }


def test_01_bangla_language_detection():
    """1. Verify Bangla script detection and ensure Bangla numerals/punctuation are never classified as English."""
    res = detect_language("বাংলাদেশে ২০২৬ সালে ১০০% ডিজিটাল নিরাপত্তা ও গবেষণা বৃদ্ধি পাচ্ছে।")
    assert res["language"] == "bangla"
    assert res["language_distribution"] == {"bangla": 100, "english": 0}
    assert res["script_counts"]["bangla_numerals"] == 7
    assert res["script_counts"]["english_chars"] == 0

    tokens = extract_lexical_tokens("২০২৬ সালে ১২৩৪ জন শিক্ষার্থী অংশগ্রহণ করেছে।")
    assert all(not tok.isascii() for tok in tokens)
    assert "২০২৬" not in tokens


def test_02_english_language_detection():
    """2. Verify English script detection."""
    res = detect_language(
        "Explainable machine learning separates raw linear scores from calibrated probabilities."
    )
    assert res["language"] == "english"
    assert res["language_distribution"] == {"bangla": 0, "english": 100}


def test_03_mixed_language_detection():
    """3. Verify Mixed Bangla-English script detection and percentage distribution."""
    res = detect_language("TrustMatrix AI বাংলা এবং English উভয় ভাষার টেক্সট বিশ্লেষণ করতে পারে।")
    assert res["language"] == "mixed"
    dist = res["language_distribution"]
    assert dist["bangla"] + dist["english"] == 100
    assert dist["bangla"] > 20
    assert dist["english"] > 20


def test_04_unicode_nfc_normalization():
    """4. Verify decomposed NFD Bangla Unicode normalizes to NFC while preserving original text verbatim."""
    composed = "জালিয়াতি প্রতিরোধে প্রমাণভিত্তিক বিশ্লেষণ প্রয়োজন।"
    decomposed_nfd = unicodedata.normalize("NFD", composed)
    assert decomposed_nfd != composed

    nfc_out = normalize_text_nfc(decomposed_nfd)
    assert nfc_out == composed
    assert unicodedata.is_normalized("NFC", nfc_out)

    extracted = extract_all_features(decomposed_nfd)
    assert extracted["preprocessed"]["original_text"] == decomposed_nfd
    assert extracted["preprocessed"]["normalized_text"] == composed


def test_05_sentence_and_paragraph_segmentation():
    """5. Verify Bangla danda, English terminators, abbreviations, and decimal numbers segment cleanly."""
    passage = (
        "ড. রহমান ৩.১৪ সেকেন্ডে ফলাফল যাচাই করলেন। এটি কি নির্ভরযোগ্য? অবশ্যই!\n\n"
        "Dr. Smith measured 3.14 units in the U.S. laboratory. Was the calibration stable? Yes."
    )
    segmented = segment_document(passage)
    assert segmented["paragraph_count"] == 2
    assert segmented["sentence_count"] == 6
    assert len(split_sentences("ড. রহমান ১২.৫০ মিনিট অপেক্ষা করলেন। তারপর তিনি রিপোর্ট জমা দিলেন।")) == 2


def test_06_nlp_feature_extraction():
    """6. Verify sentence structure, lexical diversity, stylometry, statistical metrics, and sklearn transformer."""
    bundle = extract_all_features(SAMPLE_MIXED_LONG)
    lf = bundle["linguistic_features"]

    assert lf["overview"]["word_count"] >= 35
    assert lf["sentence_structure"]["sentence_count"] == 3
    assert lf["sentence_structure"]["avg_sentence_length"] > 8
    assert 0.0 < lf["vocabulary"]["type_token_ratio"] <= 1.0
    assert 0.0 < lf["vocabulary"]["lexical_diversity_mattr"] <= 1.0
    assert -1.0 <= lf["statistical"]["burstiness_score"] <= 1.0
    assert "char_trigram_entropy" in lf["stylometry"]["ngram_profile"]

    transformer = StylometricFeatureTransformer()
    matrix = transformer.fit_transform([SAMPLE_BANGLA_LONG, SAMPLE_ENGLISH_LONG])
    assert matrix.shape == (2, len(NUMERIC_FEATURE_NAMES))
    assert list(transformer.get_feature_names_out()) == list(NUMERIC_FEATURE_NAMES)


def test_07_repetition_analysis():
    """7. Verify duplicate n-grams, repeated phrases, repeated sentence templates, and paragraph similarity."""
    repetitive_text = (
        "এছাড়াও ডিজিটাল নিরাপত্তা ব্যবস্থা আমাদের প্রতিষ্ঠানের জন্য অত্যন্ত জরুরি। "
        "এছাড়াও ডিজিটাল নিরাপত্তা ব্যবস্থা প্রতিটি নাগরিকের জন্য অত্যন্ত জরুরি। "
        "তদুপরি ডিজিটাল নিরাপত্তা ব্যবস্থা আধুনিক অর্থনীতির জন্য অত্যন্ত জরুরি।\n\n"
        "এছাড়াও ডিজিটাল নিরাপত্তা ব্যবস্থা আমাদের প্রতিষ্ঠানের জন্য অত্যন্ত জরুরি এবং অপরিহার্য।"
    )
    rep = extract_all_features(repetitive_text)["linguistic_features"]["repetition"]
    assert rep["duplicate_bigram_ratio"] > 0.20
    assert rep["duplicate_trigram_ratio"] > 0.15
    assert len(rep["repeated_phrases"]) >= 1
    assert rep["max_paragraph_similarity"] > 0.35


def test_08_empty_text_rejected(client, isolated_phase7_env):
    """8. Verify empty or whitespace-only text is rejected cleanly."""
    with pytest.raises(EmptyTextForDetectionError):
        analyze_raw_text("   \n\t  ")
    assert client.post("/api/v1/scans/text", json={"text": "   \n  "}).status_code == 400


def test_09_short_text_insufficient_evidence(client, isolated_phase7_env, cleanup_scan_ids):
    """9. Verify short passages return `Insufficient text` and withhold classification scores."""
    scan_resp = client.post(
        "/api/v1/scans/text",
        json={"text": "এই ছোট বাক্যটিতে পর্যাপ্ত শব্দ নেই।"},
    )
    assert scan_resp.status_code == 201
    scan_id = scan_resp.json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    det_resp = client.post(f"/api/v1/scans/{scan_id}/text-detection")
    assert det_resp.status_code == 200
    body = det_resp.json()
    assert body["overall_classification"] == "Insufficient text"
    assert body["evaluation_status"] == "insufficient_evidence"
    assert body["raw_model_score"] is None
    assert body["calibrated_probability"] is None
    assert body["confidence_band"] is None


def test_10_unsupported_language_rejected(client, isolated_phase7_env, cleanup_scan_ids):
    """10. Verify unsupported foreign scripts and numeral-only strings raise proper 422 errors."""
    with pytest.raises(UnsupportedLanguageTextError):
        analyze_raw_text("123456 789012 ??? !!!")

    ar_scan = client.post(
        "/api/v1/scans/text",
        json={"text": "مرحبا بكم في هذا النص العربي لاختبار النظام اللغوي"},
    )
    assert ar_scan.status_code == 201
    ar_id = ar_scan.json()["scan_id"]
    cleanup_scan_ids.append(ar_id)

    det_resp = client.post(f"/api/v1/scans/{ar_id}/text-detection")
    assert det_resp.status_code == 422
    assert "Bangla, English" in det_resp.json()["detail"]


def test_11_model_unavailable_honest_reporting(client, isolated_phase7_env, cleanup_scan_ids):
    """11. Verify honest `Model unavailable` status without fabricated scores when untrained."""
    health = client.get("/api/v1/text-detection/health").json()
    assert health["model_available"] is False
    assert health["training_status"] == "untrained"
    assert health["evaluation_status"] == "model_unavailable"
    assert health["feature_extraction_status"] == "ready"

    scan_id = client.post("/api/v1/scans/text", json={"text": SAMPLE_BANGLA_LONG}).json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    det = client.post(f"/api/v1/scans/{scan_id}/text-detection").json()
    assert det["overall_classification"] == "Model unavailable"
    assert det["evaluation_status"] == "model_unavailable"
    assert det["raw_model_score"] is None
    assert det["calibrated_probability"] is None
    assert det["confidence_band"] is None
    assert det["linguistic_features"]["overview"]["word_count"] >= 40


def test_12_model_training_evaluation_and_safe_loading(tmp_path, trained_fixture_model_dir):
    """12. Verify template rejection, incomplete-eval vs evaluated loading, leak check, and SHA-256 tamper guard."""
    template_csv = PROJECT_ROOT / "backend" / "data" / "text_detection" / "dataset_template.csv"
    with pytest.raises(ValueError, match="template placeholder"):
        run_training_pipeline(dataset_csv=template_csv, output_dir=tmp_path / "blocked")

    # Before running evaluation script -> status must be `loaded_evaluation_incomplete`
    unverified_dir = tmp_path / "unverified_models"
    run_training_pipeline(
        dataset_csv=trained_fixture_model_dir["dataset_csv"],
        output_dir=unverified_dir,
    )
    inc_provider = LocalJoblibModelProvider(unverified_dir)
    assert (
        inc_provider.get_language_status("english")["evaluation_status"]
        == "loaded_evaluation_incomplete"
    )

    # After held-out evaluation -> all 3 languages report `trained_and_evaluated`
    eval_dir = trained_fixture_model_dir["model_dir"]
    full_provider = LocalJoblibModelProvider(eval_dir)
    for lang in ("english", "bangla", "mixed"):
        st = full_provider.get_language_status(lang)
        assert st["available"] is True
        assert st["evaluation_status"] == "trained_and_evaluated"

    # Leak guard rejects evaluating on training data
    with pytest.raises(ValueError, match="leakage"):
        evaluate_models_on_held_out_set(
            model_dir=eval_dir,
            test_csv=trained_fixture_model_dir["dataset_csv"],
        )

    # Tamper guard rejects modified `.joblib` file against manifest SHA-256
    tampered_dir = tmp_path / "tampered"
    tampered_dir.mkdir()
    for item in eval_dir.iterdir():
        (tampered_dir / item.name).write_bytes(item.read_bytes())
    (tampered_dir / "bangla_detector.joblib").write_bytes(b"corrupted")
    tampered_provider = LocalJoblibModelProvider(tampered_dir)
    assert tampered_provider.get_language_status("bangla")["available"] is False


def test_13_prediction_schema_and_probability_clamping(trained_fixture_model_dir):
    """13. Verify prediction schema fields, raw log-odds vs calibrated probability, and confidence band rules."""
    provider = LocalJoblibModelProvider(trained_fixture_model_dir["model_dir"])
    cfg = Settings(text_detection_model_dir=str(trained_fixture_model_dir["model_dir"]))

    for sample, expected_lang in (
        (SAMPLE_ENGLISH_LONG, "english"),
        (SAMPLE_BANGLA_LONG, "bangla"),
        (SAMPLE_MIXED_LONG, "mixed"),
    ):
        res = analyze_raw_text(sample, model_provider=provider, settings=cfg)
        assert res["language"] == expected_lang
        assert res["evaluation_status"] == "trained_and_evaluated"
        assert isinstance(res["raw_model_score"], float)
        assert res["overall_classification"] in {
            "Human-like writing patterns",
            "AI-like writing patterns",
            "Mixed writing patterns",
            "Inconclusive",
        }
        if res["is_calibrated"]:
            assert 0.01 <= res["calibrated_probability"] <= 0.99
            assert res["confidence_band"] in {"Low", "Medium", "High"}


def test_14_explainable_ai_generation(trained_fixture_model_dir):
    """14. Verify feature-contribution explanations include all 5 required fields and avoid banned claims."""
    provider = LocalJoblibModelProvider(trained_fixture_model_dir["model_dir"])
    cfg = Settings(text_detection_model_dir=str(trained_fixture_model_dir["model_dir"]))
    res = analyze_raw_text(SAMPLE_ENGLISH_LONG, model_provider=provider, settings=cfg)

    assert len(res["explanations"]) >= 4
    for exp in res["explanations"]:
        assert exp["observed_feature"]
        assert exp["observed_value"]
        assert exp["comparison_or_contribution"]
        assert exp["interpretation"]
        assert exp["limitation"]
        assert "100% AI" not in exp["interpretation"]
        assert "guaranteed AI" not in exp["interpretation"].lower()

    assert any("human" in lim.lower() and "edited" in lim.lower() for lim in res["limitations"])


def test_15_segment_level_results_and_partial_ai_detection(trained_fixture_model_dir):
    """15. Verify paragraph & sentence segment analysis, verbatim preservation, and short-segment message."""
    provider = LocalJoblibModelProvider(trained_fixture_model_dir["model_dir"])
    cfg = Settings(text_detection_model_dir=str(trained_fixture_model_dir["model_dir"]))

    para_human = (
        "Yesterday I spent three hours reviewing fieldwork notes on river erosion before dusk settled in. "
        "Two fishermen pointed out cracks near the old embankment, wondering why nobody fixed them earlier! "
        "Honestly, keeping track of monsoon shifts takes patience, messy notebooks, and plenty of follow-up questions."
    )
    para_ai = (
        "Furthermore, sustainable urban transportation plays a crucial role in modern organizational development. "
        "Additionally, enhancing infrastructure ensures systematic efficiency across operational workflows. "
        "Moreover, implementing structured methodologies facilitates consistent outcomes and measurable benefits. "
        "Overall, prioritizing infrastructure and efficiency remains essential for long-term institutional success."
    )
    short_para = "Summary note."
    doc_text = f"{para_human}\n\n{para_ai}\n\n{short_para}"

    res = analyze_raw_text(doc_text, model_provider=provider, settings=cfg)
    paragraphs = [s for s in res["segment_results"] if s["segment_type"] == "paragraph"]
    sentences = [s for s in res["segment_results"] if s["segment_type"] == "sentence"]

    assert len(paragraphs) == 3
    assert len(sentences) >= 7
    assert paragraphs[0]["original_text"] == para_human
    assert paragraphs[1]["original_text"] == para_ai
    assert paragraphs[2]["original_text"] == short_para
    assert paragraphs[2]["classification"] == INSUFFICIENT_SEGMENT_MESSAGE
    assert paragraphs[2]["raw_model_score"] is None


def test_16_mongodb_persistence_and_document_ocr_sources(
    client, tmp_path, monkeypatch, trained_fixture_model_dir, cleanup_scan_ids
):
    """16. Verify MongoDB persistence across pasted text, native PDF/DOCX, and stored OCR page selection."""
    storage_dir = tmp_path / "storage_mongo"
    cfg = Settings(
        storage_dir=storage_dir,
        text_detection_model_dir=str(trained_fixture_model_dir["model_dir"]),
    )
    monkeypatch.setattr(scans_route, "get_settings", lambda: cfg)
    monkeypatch.setattr(scan_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(ocr_route, "get_settings", lambda: cfg)
    monkeypatch.setattr(text_detection_route, "get_settings", lambda: cfg)

    # Native PDF + OCR page selection
    pdf_doc = pymupdf.open()
    p1 = pdf_doc.new_page()
    p1.insert_text((50, 72), SAMPLE_ENGLISH_LONG[:260])
    p1.insert_text((50, 110), SAMPLE_ENGLISH_LONG[260:])
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    pdf_scan_id = client.post(
        "/api/v1/scans/upload",
        files={"file": ("article.pdf", pdf_bytes, "application/pdf")},
    ).json()["scan_id"]
    cleanup_scan_ids.append(pdf_scan_id)

    native_det = client.post(
        f"/api/v1/scans/{pdf_scan_id}/text-detection",
        json={"text_source": "native_document"},
    )
    assert native_det.status_code == 200
    assert native_det.json()["text_source"] == "native_pdf_text"

    ocr_resp = client.post(
        f"/api/v1/scans/{pdf_scan_id}/ocr",
        json={"language": "english", "force_ocr": True},
    )
    assert ocr_resp.status_code == 200

    ocr_det = client.post(
        f"/api/v1/scans/{pdf_scan_id}/text-detection",
        json={"text_source": "ocr_results", "ocr_page_numbers": [1]},
    )
    assert ocr_det.status_code == 200
    assert ocr_det.json()["text_source"] == "ocr_results"
    assert ocr_det.json()["selected_ocr_pages"] == [1]

    # Native DOCX
    docx_obj = docx.Document()
    docx_obj.add_paragraph(SAMPLE_BANGLA_LONG)
    docx_buf = BytesIO()
    docx_obj.save(docx_buf)

    docx_scan_id = client.post(
        "/api/v1/scans/upload",
        files={
            "file": (
                "bangla.docx",
                docx_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    ).json()["scan_id"]
    cleanup_scan_ids.append(docx_scan_id)

    docx_det = client.post(f"/api/v1/scans/{docx_scan_id}/text-detection")
    assert docx_det.status_code == 200
    assert docx_det.json()["text_source"] == "native_docx_text"
    assert docx_det.json()["language"] == "bangla"

    db = get_database()
    stored_doc = db["detection_results"].find_one(
        {"scan_id": docx_scan_id, "module": TEXT_DETECTION_MODULE_NAME}
    )
    assert stored_doc is not None
    for required_key in (
        "detection_run_id",
        "scan_id",
        "model_name",
        "model_version",
        "language",
        "language_distribution",
        "overall_classification",
        "raw_model_score",
        "calibrated_probability",
        "confidence_band",
        "segment_results",
        "linguistic_features",
        "explanations",
        "limitations",
        "evaluation_status",
        "created_at",
    ):
        assert required_key in stored_doc


def test_17_multiple_non_overwriting_analysis_runs(
    client, isolated_phase7_env, cleanup_scan_ids
):
    """17. Verify multiple runs on the same scan preserve earlier results and can be queried individually."""
    scan_id = client.post("/api/v1/scans/text", json={"text": SAMPLE_MIXED_LONG}).json()["scan_id"]
    cleanup_scan_ids.append(scan_id)

    run1 = client.post(f"/api/v1/scans/{scan_id}/text-detection").json()
    run2 = client.post(f"/api/v1/scans/{scan_id}/text-detection").json()
    r1_id = run1["detection_run_id"]
    r2_id = run2["detection_run_id"]

    assert r1_id != r2_id
    assert len(run2["previous_runs"]) == 2

    fetched_r1 = client.get(f"/api/v1/scans/{scan_id}/text-detection/{r1_id}")
    assert fetched_r1.status_code == 200
    assert fetched_r1.json()["detection_run_id"] == r1_id


def test_18_api_validation_and_error_handling(client, isolated_phase7_env, cleanup_scan_ids):
    """18. Verify 404, 400, and 422 API validation without leaking filesystem paths."""
    unknown_id = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"/api/v1/scans/{unknown_id}/text-detection").status_code == 404
    assert client.post(f"/api/v1/scans/{unknown_id}/text-detection").status_code == 404

    qr_id = client.post("/api/v1/scans", json={"input_type": "qr"}).json()["scan_id"]
    cleanup_scan_ids.append(qr_id)
    assert client.post(f"/api/v1/scans/{qr_id}/text-detection").status_code == 400

    txt_id = client.post("/api/v1/scans/text", json={"text": SAMPLE_ENGLISH_LONG}).json()["scan_id"]
    cleanup_scan_ids.append(txt_id)

    assert (
        client.post(
            f"/api/v1/scans/{txt_id}/text-detection",
            json={"unexpected_field": "bad"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/scans/{txt_id}/text-detection",
            json={"ocr_page_numbers": [0]},
        ).status_code
        == 422
    )
    assert (
        client.get(f"/api/v1/scans/{txt_id}/text-detection/{unknown_id}").status_code
        == 404
    )


def test_19_input_size_limits(client, isolated_phase7_env, monkeypatch, cleanup_scan_ids):
    """19. Verify character length limits protect CPU/memory with HTTP 413."""
    txt_id = client.post("/api/v1/scans/text", json={"text": SAMPLE_ENGLISH_LONG}).json()["scan_id"]
    cleanup_scan_ids.append(txt_id)

    small_cfg = Settings(
        storage_dir=isolated_phase7_env["storage_dir"],
        text_detection_model_dir=str(isolated_phase7_env["empty_model_dir"]),
        max_text_chars=120,
    )
    with pytest.raises(TextInputTooLargeError):
        analyze_raw_text(SAMPLE_ENGLISH_LONG, settings=small_cfg)

    monkeypatch.setattr(text_detection_route, "get_settings", lambda: small_cfg)
    resp = client.post(f"/api/v1/scans/{txt_id}/text-detection")
    assert resp.status_code == 413


def test_20_database_isolation():
    """20. Verify application exclusively uses `trustmatrix` and blocks `mentora` everywhere."""
    settings = get_settings()
    assert settings.mongodb_db_name == "trustmatrix"

    db = get_database()
    assert db.name == "trustmatrix"

    for forbidden_name in ("mentora", "MENTORA", "  mentora  ", "mentora_prod", "test_mentora"):
        with pytest.raises(ValidationError):
            Settings(mongodb_db_name=forbidden_name)
        with pytest.raises(ValueError):
            _ensure_safe_db_name(forbidden_name)

    phase7_dir = PROJECT_ROOT / "backend" / "app" / "services" / "text_detection"
    for py_file in phase7_dir.glob("*.py"):
        source = py_file.read_text(encoding="utf-8").lower()
        assert "mentora" not in source, f"Forbidden reference found in {py_file.name}"
