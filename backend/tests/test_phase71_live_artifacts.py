"""End-to-end verification of curated Phase 7.1 dataset reports, split disjointness, and registered models."""

import csv
import hashlib
import json
from pathlib import Path

from app.config import PROJECT_ROOT
from app.services.text_detection import LocalJoblibModelProvider, analyze_raw_text
from app.services.text_detection.data_quality import verify_split_disjointness
from scripts.train_text_detector import load_and_validate_dataset

DATA_DIR = PROJECT_ROOT / "backend" / "data" / "text_detection"
COLLECTION_DIR = DATA_DIR / "collection"
MODEL_DIR = PROJECT_ROOT / "backend" / "models" / "text_detection"

ENGLISH_PASSAGE = (
    "Digital document verification combines structural metadata checks with quantitative linguistic analysis. "
    "When a reviewer inspects an unfamiliar submission, looking at sentence pacing alongside lexical diversity "
    "provides concrete measurements instead of opaque guesswork. However, human authors working in technical, "
    "legal, or academic fields frequently reuse domain terminology and write carefully structured paragraphs. "
    "Consequently, responsible detection tools must separate raw linear scores from calibrated probabilities "
    "and explain every observed feature together with its methodological limitations."
)

BANGLA_PASSAGE = (
    "বাংলাদেশে ডিজিটাল নিরাপত্তা এবং নথিপত্র যাচাইকরণের গুরুত্ব প্রতিদিন বৃদ্ধি পাচ্ছে। "
    "বিশ্ববিদ্যালয়, ব্যাংক এবং সরকারি প্রতিষ্ঠানে প্রতিদিন হাজার হাজার পিডিএফ ও ওয়ার্ড ফাইল জমা পড়ে। "
    "তাই ভাষাগত বৈশিষ্ট্য, বাক্যের গঠন এবং মেটাডেটা একসাথে বিশ্লেষণ করলে পরীক্ষকের জন্য প্রমাণভিত্তিক ধারণা পাওয়া সহজ হয়। "
    "তবে শুধুমাত্র একটি পরিসংখ্যান দেখে চূড়ান্ত সিদ্ধান্ত নেওয়া উচিত নয়, বরং মানুষের প্রত্যক্ষ পর্যালোচনা অপরিহার্য।"
)

MIXED_PASSAGE = (
    "TrustMatrix AI একটি প্রমাণভিত্তিক forensic platform যা বাংলা এবং English উভয় ভাষার টেক্সট বিশ্লেষণ করে। "
    "Modern Natural Language Processing পদ্ধতিতে character n-grams এবং word TF-IDF একসাথে ব্যবহার করলে "
    "code-switching বা মিশ্র ভাষার লেখার গঠন আরও স্পষ্টভাবে বোঝা যায় এবং human review সবসময় প্রয়োজন।"
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65_536):
            digest.update(chunk)
    return digest.hexdigest()


def test_curated_quality_report_and_artifacts_integrity():
    report_path = COLLECTION_DIR / "dataset_quality_report.json"
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert report["acquisition_status"] == "complete_bounded_plan"
    assert report["acquisition"]["errors"] == []
    assert report["acquisition"]["incomplete_files"] == []
    assert report["training_eligible_records"] == 1270

    for rel_path, meta in report["artifacts"].items():
        target = DATA_DIR / rel_path
        assert target.is_file(), f"Missing curated artifact {rel_path}"
        assert _sha256(target) == meta["sha256"]

    coverage = report["language_coverage_status"]
    assert coverage["english"]["sufficient_for_training"] is True
    assert coverage["bangla"]["sufficient_for_training"] is False
    assert coverage["mixed"]["sufficient_for_training"] is False

    curated_csv = COLLECTION_DIR / "curated_english_raid_training.csv"
    with curated_csv.open("r", encoding="utf-8", newline="") as handle:
        curated_rows = list(csv.DictReader(handle))
    assert len(curated_rows) == 1270
    assert {r["source"] for r in curated_rows} == {"liamdugan/raid"}
    assert {r["license"] for r in curated_rows} == {"MIT"}
    assert {r["grouping_basis"] for r in curated_rows} == {"source_document"}
    assert all(r["author_group"].startswith("raid_source_") for r in curated_rows)
    assert all(r["author_id"] == "" for r in curated_rows)

    quarantine_csv = COLLECTION_DIR / "mage_ungrouped_quarantine.csv"
    with quarantine_csv.open("r", encoding="utf-8", newline="") as handle:
        mage_rows = list(csv.DictReader(handle))
    assert len(mage_rows) == 682
    assert {r["source"] for r in mage_rows} == {"yaful/MAGE"}
    assert {r["grouping_basis"] for r in mage_rows} == {"missing"}


def test_trained_splits_and_registered_model_live_inference():
    manifest = json.loads((MODEL_DIR / "model_manifest.json").read_text(encoding="utf-8"))
    registry = json.loads((MODEL_DIR / "model_registry.json").read_text(encoding="utf-8"))
    eval_report = json.loads((MODEL_DIR / "evaluation_report.json").read_text(encoding="utf-8"))

    assert registry["active_models"] == {"english": "english::v1.0.0"}
    assert set(registry["unavailable_languages"].keys()) == {"bangla", "mixed"}
    assert eval_report["split_disjointness"]["passed"] is True

    splits = {}
    for split_name, meta in manifest["split_artifacts"].items():
        split_path = MODEL_DIR / meta["filename"]
        assert split_path.is_file()
        assert _sha256(split_path) == meta["sha256"]
        splits[split_name] = load_and_validate_dataset(split_path, min_words=15)["rows"]
        assert len(splits[split_name]) == meta["record_count"]

    disjoint = verify_split_disjointness(
        splits["train"],
        splits["validation"],
        splits["test"],
        jaccard_threshold=float(manifest["near_duplicate_threshold"]),
        enforce_group_disjointness=True,
    )
    assert disjoint["passed"] is True

    provider = LocalJoblibModelProvider(MODEL_DIR)
    health = provider.get_health_summary()
    assert health["model_available"] is True
    assert health["training_status"] == "partially_trained"
    assert health["evaluation_status"] == "trained_and_evaluated"
    assert health["available_model_languages"] == ["english"]
    assert health["evaluated_model_languages"] == ["english"]
    assert health["per_language_models"]["bangla"]["evaluation_status"] == "model_unavailable"
    assert health["per_language_models"]["mixed"]["evaluation_status"] == "model_unavailable"

    en_res = analyze_raw_text(ENGLISH_PASSAGE, model_provider=provider)
    assert en_res["language"] == "english"
    assert en_res["evaluation_status"] == "trained_and_evaluated"
    assert en_res["overall_classification"] != "Model unavailable"
    assert en_res["raw_model_score"] is not None
    assert en_res["is_calibrated"] is True
    assert 0.01 <= float(en_res["calibrated_probability"]) <= 0.99

    for sample_text, expected_lang in (
        (BANGLA_PASSAGE, "bangla"),
        (MIXED_PASSAGE, "mixed"),
    ):
        res = analyze_raw_text(sample_text, model_provider=provider)
        assert res["language"] == expected_lang
        assert res["overall_classification"] == "Model unavailable"
        assert res["evaluation_status"] == "model_unavailable"
        assert res["raw_model_score"] is None
        assert res["calibrated_probability"] is None
        assert res["linguistic_features"]["overview"]["word_count"] > 20
        assert len(res["linguistic_features"]["numeric_feature_map"]) == 24
