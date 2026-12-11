#!/usr/bin/env python3
"""Evaluate Phase 7 / 7.1 Bangla, English, and Mixed AI text detectors on an independent held-out test set.

Enforces:
- Strict check that zero held-out test `text_id`s or normalized text hashes appeared in training/validation.
- Separate metrics by language (`bangla`, `english`, `mixed`):
  Accuracy, Precision, Recall, F1-score, ROC-AUC, Confusion Matrix, FPR, FNR, Brier score, and Calibration ECE.
- Granular sliced performance breakdowns across:
  Topics (`by_domain`), Writing lengths (`by_length_bucket`), Sources (`by_source`),
  AI generation models (`by_generation_method`), Human author groups/domains (`by_human_domain`),
  and Difficult boundary cases (`difficult_cases`).
- Updates `model_registry.json` with verified evaluation metrics.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.text_detection.calibration import compute_calibration_metrics  # noqa: E402
from app.services.text_detection.classifier import (  # noqa: E402
    SUPPORTED_MODEL_LANGUAGES,
    predict_with_bundle,
)
from app.services.text_detection.data_quality import (  # noqa: E402
    classify_length_bucket, deduplicate_and_filter_conflicts, verify_split_disjointness,
)
from app.services.text_detection.model_provider import (  # noqa: E402
    EVALUATION_FILENAME,
    LocalJoblibModelProvider,
    MANIFEST_FILENAME,
)
from app.services.text_detection.model_registry import (  # noqa: E402
    load_model_registry,
    update_registry_evaluation_metrics,
)
from app.services.text_detection.segment_analyzer import (  # noqa: E402
    CALIBRATED_AI_THRESHOLD,
    RAW_LOG_ODDS_AI_THRESHOLD,
)
from scripts.train_text_detector import (  # noqa: E402
    HELD_OUT_TEST_FILENAME,
    TRAIN_SPLIT_FILENAME,
    VALIDATION_SPLIT_FILENAME,
    _compute_sha256,
    load_and_validate_dataset,
)

FORMAL_HUMAN_DOMAINS = frozenset({"abstracts", "sci_gen", "wiki", "academic", "scientific"})
CONVERSATIONAL_OR_CREATIVE_DOMAINS = frozenset(
    {"books", "wp", "roct", "reddit", "eli5", "reviews", "yelp", "poetry", "cmv"}
)


def _compute_slice_metrics(
    indices: list[int],
    y_true: np.ndarray,
    y_pred: np.ndarray,
    scores: np.ndarray,
) -> dict[str, Any]:
    """Compute classification metrics on a subset of test samples."""
    sub_y = y_true[indices]
    sub_p = y_pred[indices]
    sub_s = scores[indices]
    cm = confusion_matrix(sub_y, sub_p, labels=[0, 1])
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))
    hum_n = int((sub_y == 0).sum())
    ai_n = int((sub_y == 1).sum())

    fpr = round(fp / (fp + tn), 4) if (fp + tn) > 0 else None
    fnr = round(fn / (fn + tp), 4) if (fn + tp) > 0 else None
    auc = (
        round(float(roc_auc_score(sub_y, sub_s)), 4)
        if len(set(sub_y.tolist())) == 2
        else None
    )

    return {
        "sample_count": len(indices),
        "human_count": hum_n,
        "ai_count": ai_n,
        "accuracy": round(float(accuracy_score(sub_y, sub_p)), 4),
        "precision": round(float(precision_score(sub_y, sub_p, zero_division=0)), 4)
        if ai_n > 0
        else None,
        "recall": round(float(recall_score(sub_y, sub_p, zero_division=0)), 4)
        if ai_n > 0
        else None,
        "f1_score": round(float(f1_score(sub_y, sub_p, zero_division=0)), 4)
        if (ai_n > 0 and hum_n > 0)
        else None,
        "roc_auc": auc,
        "false_positive_rate": fpr,
        "false_negative_rate": fnr,
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
    }


def _build_sliced_breakdowns(
    lang_rows: list[dict[str, Any]],
    y_true: np.ndarray,
    y_pred: np.ndarray,
    scores: np.ndarray,
) -> dict[str, Any]:
    """Evaluate detector reliability across topics, lengths, sources, AI generators, human authors, and hard cases."""
    by_domain: dict[str, Any] = {}
    for dom in sorted({r.get("domain") or "unspecified" for r in lang_rows}):
        idxs = [i for i, r in enumerate(lang_rows) if (r.get("domain") or "unspecified") == dom]
        by_domain[dom] = _compute_slice_metrics(idxs, y_true, y_pred, scores)

    by_length: dict[str, Any] = {}
    for bkt in ("short_15_60w", "medium_61_150w", "long_151w_plus"):
        idxs = [
            i
            for i, r in enumerate(lang_rows)
            if classify_length_bucket(int(r["word_count"])) == bkt
        ]
        if idxs:
            by_length[bkt] = _compute_slice_metrics(idxs, y_true, y_pred, scores)

    by_source: dict[str, Any] = {}
    for src in sorted({r["source"] for r in lang_rows}):
        idxs = [i for i, r in enumerate(lang_rows) if r["source"] == src]
        by_source[src] = _compute_slice_metrics(idxs, y_true, y_pred, scores)

    by_ai_generator: dict[str, Any] = {}
    ai_gens = sorted(
        {
            r.get("generation_method") or "unspecified"
            for r in lang_rows
            if r["binary_label"] == 1
        }
    )
    for gen in ai_gens:
        idxs = [
            i
            for i, r in enumerate(lang_rows)
            if r["binary_label"] == 1 and (r.get("generation_method") or "unspecified") == gen
        ]
        by_ai_generator[gen] = _compute_slice_metrics(idxs, y_true, y_pred, scores)

    human_author_groups = {
        r["group_key"] for r in lang_rows if r["binary_label"] == 0 and r.get("group_key")
    }
    human_idxs = [i for i, r in enumerate(lang_rows) if r["binary_label"] == 0]
    human_summary = (
        _compute_slice_metrics(human_idxs, y_true, y_pred, scores) if human_idxs else None
    )
    if human_summary is not None:
        human_summary["unique_human_author_groups"] = len(human_author_groups)

    # Difficult boundary cases:
    # 1) Formal/academic/encyclopedic human writing that resembles structured AI prose
    hard_human_idxs = [
        i
        for i, r in enumerate(lang_rows)
        if r["binary_label"] == 0
        and (
            r.get("challenge_tier") == "human_resembling_ai"
            or (r.get("domain") or "").lower() in FORMAL_HUMAN_DOMAINS
        )
    ]
    # 2) Narrative/conversational/adversarial AI generations that resemble informal human writing
    hard_ai_idxs = [
        i
        for i, r in enumerate(lang_rows)
        if r["binary_label"] == 1
        and (
            r.get("challenge_tier") in {"ai_resembling_human", "adversarial_ai"}
            or (r.get("domain") or "").lower() in CONVERSATIONAL_OR_CREATIVE_DOMAINS
        )
    ]
    combined_hard_idxs = sorted(set(hard_human_idxs + hard_ai_idxs))

    difficult_cases = {
        "formal_human_resembling_ai": (
            _compute_slice_metrics(hard_human_idxs, y_true, y_pred, scores)
            if hard_human_idxs
            else None
        ),
        "conversational_or_creative_ai_resembling_human": (
            _compute_slice_metrics(hard_ai_idxs, y_true, y_pred, scores)
            if hard_ai_idxs
            else None
        ),
        "combined_difficult_boundary_set": (
            _compute_slice_metrics(combined_hard_idxs, y_true, y_pred, scores)
            if combined_hard_idxs
            else None
        ),
    }

    return {
        "by_domain": by_domain,
        "by_length_bucket": by_length,
        "by_source": by_source,
        "by_ai_generation_method": by_ai_generator,
        "human_authors_overview": human_summary,
        "difficult_cases": difficult_cases,
    }


def evaluate_models_on_held_out_set(
    *,
    model_dir: Path,
    test_csv: Path | None = None,
    min_words: int = 10,
) -> dict[str, Any]:
    """Run independent held-out test evaluation per language and persist `evaluation_report.json`."""
    resolved_dir = model_dir.resolve()
    manifest_path = resolved_dir / MANIFEST_FILENAME
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"Model manifest not found at {manifest_path}. Run train_text_detector.py first."
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    registry = load_model_registry(resolved_dir)
    unavail_map = registry.get("unavailable_languages", {})

    target_test_csv = (
        test_csv.resolve()
        if test_csv is not None
        else (resolved_dir / HELD_OUT_TEST_FILENAME)
    )
    effective_min_words = int(manifest.get("min_words_per_sample", min_words))
    loaded = load_and_validate_dataset(target_test_csv, min_words=effective_min_words)
    test_rows = loaded["rows"]
    if not test_rows:
        raise ValueError("Held-out test CSV contains zero valid evaluation rows.")

    # Strict anti-leakage checks: text_id and normalized text SHA-256
    seen_train_ids: set[str] = set()
    seen_train_hashes: set[str] = set()
    for lang_meta in manifest.get("models", {}).values():
        seen_train_ids.update(lang_meta.get("train_and_val_text_ids", []))
        seen_train_hashes.update(lang_meta.get("train_and_val_text_hashes", []))

    leaked_ids = [r["text_id"] for r in test_rows if r["text_id"] in seen_train_ids]
    if leaked_ids:
        raise ValueError(
            f"Train/test leakage detected! {len(leaked_ids)} test sample IDs appeared in training/validation: "
            f"{leaked_ids[:5]}"
        )

    leaked_hashes = [
        r["text_id"] for r in test_rows if r["text_sha256"] in seen_train_hashes
    ]
    if leaked_hashes:
        raise ValueError(
            f"Train/test text content leakage detected! {len(leaked_hashes)} test texts match training texts: "
            f"{leaked_hashes[:5]}"
        )

    # Reconstruct every split from integrity-checked evidence. ID/hash lists alone
    # cannot detect paraphrase or shared-source leakage in a newly supplied test CSV.
    split_artifacts = manifest.get("split_artifacts", {})
    evidence_rows = {}
    for split_name, expected_filename in (("train", TRAIN_SPLIT_FILENAME),
            ("validation", VALIDATION_SPLIT_FILENAME), ("test", HELD_OUT_TEST_FILENAME)):
        metadata = split_artifacts.get(split_name, {})
        path = resolved_dir / expected_filename
        if metadata.get("filename") != expected_filename or path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing trustworthy {split_name} split evidence; independence cannot be verified.")
        if _compute_sha256(path) != metadata.get("sha256"):
            raise ValueError(f"{split_name} split evidence SHA-256 mismatch.")
        evidence_rows[split_name] = load_and_validate_dataset(path, min_words=effective_min_words)["rows"]
        if len(evidence_rows[split_name]) != metadata.get("record_count"):
            raise ValueError(f"{split_name} split record count differs from manifest.")
    threshold = float(manifest.get("near_duplicate_threshold", 0.85))
    disjointness = verify_split_disjointness(evidence_rows["train"],
        evidence_rows["validation"], test_rows, jaccard_threshold=threshold)
    if not disjointness["passed"]:
        raise ValueError(f"Train/validation/test leakage detected: {disjointness}")
    dedup = deduplicate_and_filter_conflicts(test_rows, jaccard_threshold=threshold)
    if len(dedup["clean_rows"]) != len(test_rows):
        raise ValueError("Held-out evaluation contains duplicated or conflicting text; audit before evaluation.")

    provider = LocalJoblibModelProvider(resolved_dir)
    evaluated_at = datetime.now(timezone.utc).isoformat()
    languages_report: dict[str, Any] = {}

    total_dataset_train = 0
    total_dataset_val = 0
    for lang_meta in manifest.get("models", {}).values():
        total_dataset_train += int(lang_meta.get("train_count", 0))
        total_dataset_val += int(lang_meta.get("validation_count", 0))

    for lang in SUPPORTED_MODEL_LANGUAGES:
        bundle, _err = provider.load_bundle(lang)
        lang_rows = [r for r in test_rows if r["language"] == lang]
        if bundle is None or not lang_rows:
            gap_msg = (
                unavail_map.get(lang, {}).get("reason")
                if isinstance(unavail_map.get(lang), dict)
                else None
            )
            languages_report[lang] = {
                "language": lang,
                "status": "not_evaluated",
                "model_available": bundle is not None,
                "test_sample_count": len(lang_rows),
                "message": (
                    gap_msg
                    or (
                        f"No trained '{lang}' model found."
                        if bundle is None
                        else f"No held-out '{lang}' test samples provided."
                    )
                ),
            }
            continue

        y_true = np.asarray([r["binary_label"] for r in lang_rows], dtype=np.int32)
        raw_scores: list[float] = []
        cal_probs: list[float] = []
        probability_scores: list[float] = []
        y_pred_list: list[int] = []

        is_calibrated = bool(bundle.get("is_calibrated")) and (
            bundle.get("calibrated_model") is not None
        )

        for row in lang_rows:
            pred = predict_with_bundle(
                bundle,
                row["normalized_text"],
                include_contributions=False,
            )
            r_score = float(pred["raw_model_score"])
            raw_scores.append(r_score)
            if is_calibrated and pred["calibrated_probability"] is not None:
                c_prob = float(pred["calibrated_probability"])
                cal_probs.append(c_prob)
                probability_scores.append(c_prob)
                y_pred_list.append(1 if c_prob >= 0.5 else 0)
            else:
                probability_scores.append(float(bundle["base_pipeline"].predict_proba(
                    [row["normalized_text"]])[0][1]))
                y_pred_list.append(1 if r_score >= 0.0 else 0)

        y_pred = np.asarray(y_pred_list, dtype=np.int32)
        cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
        tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))

        fpr = round(fp / (fp + tn), 4) if (fp + tn) > 0 else None
        fnr = round(fn / (fn + tp), 4) if (fn + tp) > 0 else None

        score_series = np.asarray(
            cal_probs if cal_probs else raw_scores, dtype=np.float64
        )
        roc_auc: float | None = None
        if len(set(y_true.tolist())) == 2:
            roc_auc = round(float(roc_auc_score(y_true, score_series)), 4)

        cal_metrics = compute_calibration_metrics(y_true,
            np.asarray(probability_scores, dtype=np.float64))
        cal_metrics["probability_source"] = (
            "calibrated_model" if is_calibrated else "uncalibrated_logistic_regression")
        cal_metrics["is_calibrated"] = is_calibrated
        if not is_calibrated:
            cal_metrics["note"] = "Brier/ECE assess raw classifier probabilities; no fitted calibration is claimed."

        sliced = _build_sliced_breakdowns(lang_rows, y_true, y_pred, score_series)
        lang_manifest = manifest.get("models", {}).get(lang, {})

        lang_metrics = {
            "language": lang,
            "status": "evaluated",
            "model_name": bundle.get("model_name"),
            "model_version": bundle.get("model_version"),
            "dataset_version": lang_manifest.get("dataset_version")
            or manifest.get("dataset_version"),
            "evaluated_at": evaluated_at,
            "is_calibrated": is_calibrated,
            "artifact_sha256": lang_manifest.get("sha256"),
            "independent_evaluation": True,
            "test_dataset_sha256": _compute_sha256(target_test_csv),
            "decision_threshold_note": (
                f"Binary test metrics evaluated at 0.50 calibrated threshold "
                f"(production conservative band uses >= {CALIBRATED_AI_THRESHOLD} for AI-like)."
                if is_calibrated
                else f"Binary test metrics evaluated at 0.00 log-odds "
                f"(production conservative band uses >= +{RAW_LOG_ODDS_AI_THRESHOLD} for AI-like)."
            ),
            "train_sample_count": int(lang_manifest.get("train_count", 0)),
            "validation_sample_count": int(lang_manifest.get("validation_count", 0)),
            "test_sample_count": len(lang_rows),
            "human_sample_count": int((y_true == 0).sum()),
            "ai_sample_count": int((y_true == 1).sum()),
            "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
            "precision": round(
                float(precision_score(y_true, y_pred, zero_division=0)), 4
            ),
            "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
            "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
            "roc_auc": roc_auc,
            "brier_score": cal_metrics.get("brier_score"),
            "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
            "false_positive_rate": fpr,
            "false_negative_rate": fnr,
            "calibration": cal_metrics,
            "sliced_evaluation": sliced,
        }
        languages_report[lang] = lang_metrics

        # Sync evaluation metrics into model_registry.json
        if bundle.get("model_version"):
            update_registry_evaluation_metrics(
                model_dir=resolved_dir,
                supported_language=lang,
                model_version=str(bundle["model_version"]),
                evaluation_metrics={
                    k: v for k, v in lang_metrics.items() if k != "sliced_evaluation"
                },
            )

    total_test = len(test_rows)
    lang_dist = {
        lang: sum(1 for r in test_rows if r["language"] == lang)
        for lang in SUPPORTED_MODEL_LANGUAGES
    }

    report = {
        "model_version": manifest.get("model_version"),
        "dataset_version": manifest.get("dataset_version"),
        "architecture": manifest.get("architecture"),
        "evaluated_at": evaluated_at,
        "test_dataset_filename": target_test_csv.name,
        "test_dataset_sha256": _compute_sha256(target_test_csv),
        "split_disjointness": disjointness,
        "dataset_summary": {
            "total_dataset_size": total_dataset_train + total_dataset_val + total_test,
            "train_split_count": total_dataset_train,
            "validation_split_count": total_dataset_val,
            "held_out_test_count": total_test,
            "test_human_sample_count": sum(
                1 for r in test_rows if r["binary_label"] == 0
            ),
            "test_ai_sample_count": sum(1 for r in test_rows if r["binary_label"] == 1),
            "test_language_distribution": lang_dist,
        },
        "languages": languages_report,
        "academic_notice": (
            "All metrics above are measured strictly on the untouched held-out test set and reported "
            "separately by language, domain, length, source, AI generator, and difficult boundary slices. "
            "Training accuracy is never reported as test accuracy."
        ),
    }

    report_path = resolved_dir / EVALUATION_FILENAME
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate Phase 7.1 Bangla & English AI text detectors on a held-out test set."
    )
    parser.add_argument(
        "--model-dir",
        type=Path,
        default=BACKEND_DIR / "models" / "text_detection",
        help="Directory containing trained .joblib artifacts, model_registry.json, and model_manifest.json.",
    )
    parser.add_argument(
        "--test-csv",
        type=Path,
        default=None,
        help="Path to held-out test CSV (defaults to <model-dir>/held_out_test_split.csv).",
    )
    args = parser.parse_args()

    report = evaluate_models_on_held_out_set(
        model_dir=args.model_dir,
        test_csv=args.test_csv,
    )
    print(f"Evaluation Date: {report['evaluated_at']} | Model v{report['model_version']}")
    for lang, stats in report["languages"].items():
        if stats.get("status") != "evaluated":
            print(f"  [{lang.upper()}] UNAVAILABLE / NOT EVALUATED — {stats.get('message')}")
            continue
        print(
            f"  [{lang.upper()}] n_test={stats['test_sample_count']} "
            f"(human={stats['human_sample_count']}, ai={stats['ai_sample_count']}) | "
            f"Acc={stats['accuracy']:.4f} | Prec={stats['precision']:.4f} | "
            f"Rec={stats['recall']:.4f} | F1={stats['f1_score']:.4f} | "
            f"ROC-AUC={stats['roc_auc']} | Brier={stats['brier_score']} | "
            f"FPR={stats['false_positive_rate']} | FNR={stats['false_negative_rate']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
