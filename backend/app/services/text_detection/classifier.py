"""Lightweight CPU-friendly ML classifier combining Word TF-IDF, Char TF-IDF, and Stylometry.

Provides separate language configurations for:
- `english`
- `bangla`
- `mixed`
"""

from datetime import datetime, timezone
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.preprocessing import StandardScaler

from app.services.text_detection.calibration import (
    clamp_calibrated_probability,
    fit_optional_calibrator,
)
from app.services.text_detection.feature_extractor import StylometricFeatureTransformer

SUPPORTED_MODEL_LANGUAGES: tuple[str, ...] = ("english", "bangla", "mixed")
MODEL_ARCHITECTURE_NAME = "tfidf_stylometric_logreg"
DEFAULT_MODEL_VERSION = "1.0.0"

# Unicode-aware word token pattern covering Bangla letters/conjuncts and English words
MULTILINGUAL_WORD_TOKEN_PATTERN = (
    r"(?:[\u0980-\u09E5\u09F0-\u09F1][\u0980-\u09FF\u200c\u200d]*|[A-Za-z]+(?:['’\-][A-Za-z]+)*)"
)

DEFAULT_LANGUAGE_MODEL_CONFIGS: dict[str, dict[str, Any]] = {
    "english": {
        "word_ngram_range": (1, 2),
        "word_max_features": 6000,
        "char_ngram_range": (3, 5),
        "char_max_features": 8000,
        "min_df": 1,
        "logreg_c": 1.0,
        "max_iter": 1000,
    },
    "bangla": {
        "word_ngram_range": (1, 2),
        "word_max_features": 6000,
        "char_ngram_range": (2, 5),
        "char_max_features": 9000,
        "min_df": 1,
        "logreg_c": 1.0,
        "max_iter": 1000,
    },
    "mixed": {
        "word_ngram_range": (1, 2),
        "word_max_features": 7000,
        "char_ngram_range": (3, 5),
        "char_max_features": 9000,
        "min_df": 1,
        "logreg_c": 1.0,
        "max_iter": 1000,
    },
}


def build_language_pipeline(
    language: str,
    config_overrides: dict[str, Any] | None = None,
) -> Pipeline:
    """Construct an untrained scikit-learn pipeline tailored to `english`, `bangla`, or `mixed`."""
    if language not in DEFAULT_LANGUAGE_MODEL_CONFIGS:
        raise ValueError(
            f"Unsupported model language '{language}'. Choose from {SUPPORTED_MODEL_LANGUAGES}."
        )

    cfg = dict(DEFAULT_LANGUAGE_MODEL_CONFIGS[language])
    if config_overrides:
        cfg.update(config_overrides)

    word_ngram = tuple(cfg["word_ngram_range"])
    char_ngram = tuple(cfg["char_ngram_range"])

    word_vectorizer = TfidfVectorizer(
        analyzer="word",
        token_pattern=MULTILINGUAL_WORD_TOKEN_PATTERN,
        lowercase=True,
        ngram_range=word_ngram,
        max_features=int(cfg["word_max_features"]),
        min_df=int(cfg["min_df"]),
        sublinear_tf=True,
    )
    char_vectorizer = TfidfVectorizer(
        analyzer="char_wb",
        lowercase=True,
        ngram_range=char_ngram,
        max_features=int(cfg["char_max_features"]),
        min_df=int(cfg["min_df"]),
        sublinear_tf=True,
    )
    stylometric_branch = Pipeline(
        [
            ("extract", StylometricFeatureTransformer()),
            ("scale", StandardScaler()),
        ]
    )

    union = FeatureUnion(
        transformer_list=[
            ("word_tfidf", word_vectorizer),
            ("char_tfidf", char_vectorizer),
            ("stylometric", stylometric_branch),
        ]
    )

    classifier = LogisticRegression(
        C=float(cfg["logreg_c"]),
        class_weight="balanced",
        max_iter=int(cfg["max_iter"]),
        random_state=42,
    )

    return Pipeline(
        [
            ("features", union),
            ("clf", classifier),
        ]
    )


def train_language_bundle(
    *,
    language: str,
    train_texts: list[str],
    train_labels: list[int],
    val_texts: list[str] | None = None,
    val_labels: list[int] | None = None,
    model_version: str = DEFAULT_MODEL_VERSION,
    config_overrides: dict[str, Any] | None = None,
    calibration_method: str = "sigmoid",
    dataset_provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fit a language-specific ML pipeline and optional probability calibrator."""
    if len(train_texts) != len(train_labels) or len(train_texts) < 4:
        raise ValueError(
            f"Training '{language}' detector requires at least 4 labeled samples with matching labels."
        )

    y_train = np.asarray(train_labels, dtype=np.int32)
    unique_classes = set(np.unique(y_train).tolist())
    if unique_classes != {0, 1}:
        raise ValueError(
            f"Training '{language}' detector requires both human_written (0) and ai_generated (1) samples."
        )

    pipeline = build_language_pipeline(language, config_overrides=config_overrides)
    pipeline.fit(train_texts, y_train)

    y_val = np.asarray(val_labels, dtype=np.int32) if val_labels is not None else None
    calibrator, is_calibrated, calibration_note = fit_optional_calibrator(
        base_pipeline=pipeline,
        train_texts=train_texts,
        train_y=y_train,
        val_texts=val_texts,
        val_y=y_val,
        method=calibration_method,
    )

    feature_names = pipeline.named_steps["features"].get_feature_names_out().tolist()

    return {
        "bundle_format_version": "1.0",
        "model_name": f"{MODEL_ARCHITECTURE_NAME}_{language}",
        "architecture": MODEL_ARCHITECTURE_NAME,
        "model_version": model_version,
        "language": language,
        "positive_class_label": "ai_generated",
        "negative_class_label": "human_written",
        "base_pipeline": pipeline,
        "calibrated_model": calibrator,
        "is_calibrated": is_calibrated,
        "calibration_method": calibration_method if is_calibrated else None,
        "calibration_note": calibration_note,
        "feature_count": len(feature_names),
        "training_summary": {
            "train_sample_count": len(train_texts),
            "train_human_count": int((y_train == 0).sum()),
            "train_ai_count": int((y_train == 1).sum()),
            "validation_sample_count": len(val_texts) if val_texts else 0,
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "dataset_provenance": dataset_provenance or {},
        },
    }


def _extract_linear_contributions(
    base_pipeline: Pipeline,
    normalized_text: str,
    top_k_per_group: int = 5,
) -> dict[str, Any]:
    """Compute exact linear log-odds contributions `w_j * x_j` from the fitted base pipeline."""
    union: FeatureUnion = base_pipeline.named_steps["features"]
    clf: LogisticRegression = base_pipeline.named_steps["clf"]

    x_vec = union.transform([normalized_text])
    feature_names = union.get_feature_names_out()
    weights = clf.coef_[0]
    intercept = float(clf.intercept_[0])

    if hasattr(x_vec, "tocoo"):
        coo = x_vec.tocoo()
        indices = coo.col
        values = coo.data
    else:
        arr = np.asarray(x_vec)[0]
        indices = np.nonzero(arr)[0]
        values = arr[indices]

    group_totals = {
        "word_tfidf": 0.0,
        "char_tfidf": 0.0,
        "stylometric": 0.0,
    }
    stylometric_items: list[dict[str, Any]] = []
    word_items: list[dict[str, Any]] = []
    char_items: list[dict[str, Any]] = []

    for col_idx, val in zip(indices, values):
        weight = float(weights[col_idx])
        contrib = float(val) * weight
        if abs(contrib) < 1e-6:
            continue

        raw_name = str(feature_names[col_idx])
        if "__" in raw_name:
            group, clean_name = raw_name.split("__", 1)
        else:
            group, clean_name = "other", raw_name

        if group in group_totals:
            group_totals[group] += contrib

        entry = {
            "feature": clean_name,
            "group": group,
            "transformed_value": round(float(val), 4),
            "weight": round(weight, 4),
            "log_odds_contribution": round(contrib, 4),
            "direction": "ai_like_indicator" if contrib > 0 else "human_like_indicator",
        }
        if group == "stylometric":
            stylometric_items.append(entry)
        elif group == "word_tfidf":
            word_items.append(entry)
        elif group == "char_tfidf":
            char_items.append(entry)

    stylometric_items.sort(key=lambda item: abs(item["log_odds_contribution"]), reverse=True)
    word_items.sort(key=lambda item: abs(item["log_odds_contribution"]), reverse=True)
    char_items.sort(key=lambda item: abs(item["log_odds_contribution"]), reverse=True)

    return {
        "intercept": round(intercept, 4),
        "group_log_odds_totals": {
            key: round(val, 4) for key, val in group_totals.items()
        },
        "top_stylometric_contributions": stylometric_items[:top_k_per_group],
        "top_word_ngram_contributions": word_items[:top_k_per_group],
        "top_char_ngram_contributions": char_items[:top_k_per_group],
    }


def predict_with_bundle(
    bundle: dict[str, Any],
    normalized_text: str,
    *,
    include_contributions: bool = True,
) -> dict[str, Any]:
    """Run CPU-friendly inference on `normalized_text` and separate raw score from calibrated probability."""
    base_pipeline: Pipeline = bundle["base_pipeline"]
    raw_score = float(base_pipeline.decision_function([normalized_text])[0])

    is_calibrated = bool(bundle.get("is_calibrated")) and (
        bundle.get("calibrated_model") is not None
    )
    calibrated_prob: float | None = None
    if is_calibrated:
        cal_model = bundle["calibrated_model"]
        prob_pos = float(cal_model.predict_proba([normalized_text])[0][1])
        calibrated_prob = clamp_calibrated_probability(prob_pos)

    contributions = (
        _extract_linear_contributions(base_pipeline, normalized_text)
        if include_contributions
        else None
    )

    return {
        "model_name": bundle.get("model_name", MODEL_ARCHITECTURE_NAME),
        "model_version": bundle.get("model_version", DEFAULT_MODEL_VERSION),
        "language": bundle.get("language"),
        "raw_model_score": round(raw_score, 4),
        "calibrated_probability": calibrated_prob,
        "is_calibrated": is_calibrated,
        "contributions": contributions,
    }
