"""Unified NLP feature extractor and scikit-learn compatible stylometric transformer."""

from typing import Iterable

import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin

from app.services.text_detection.language_detector import detect_language
from app.services.text_detection.repetition_analyzer import analyze_repetition
from app.services.text_detection.sentence_segmenter import segment_document
from app.services.text_detection.statistical_features import compute_statistical_features
from app.services.text_detection.stylometric_analyzer import analyze_stylometry
from app.services.text_detection.text_preprocessor import preprocess_text_for_analysis

FEATURE_EXTRACTOR_VERSION = "1.0.0"

NUMERIC_FEATURE_NAMES: tuple[str, ...] = (
    "avg_sentence_length",
    "sentence_length_std",
    "sentence_length_cv",
    "clauses_per_sentence",
    "sentence_complexity_index",
    "paragraph_length_cv",
    "type_token_ratio",
    "root_type_token_ratio",
    "lexical_diversity_mattr",
    "rare_word_frequency",
    "word_frequency_entropy",
    "avg_word_length_chars",
    "burstiness_score",
    "writing_consistency_score",
    "duplicate_bigram_ratio",
    "duplicate_trigram_ratio",
    "content_word_repetition_ratio",
    "repeated_structure_ratio",
    "punctuation_density",
    "function_word_ratio",
    "repeated_opening_ratio",
    "transition_starter_ratio",
    "char_trigram_diversity",
    "word_bigram_diversity",
)


def build_rule_based_indicators(
    stat_features: dict,
    repetition_features: dict,
    stylometric_features: dict,
    word_count: int,
) -> list[dict]:
    """Summarize observable rule-based linguistic patterns WITHOUT substituting them for ML scores."""
    indicators: list[dict] = []
    if word_count < 15:
        return indicators

    sent_struct = stat_features["sentence_structure"]
    vocab = stat_features["vocabulary"]
    consistency = stat_features["consistency_and_statistics"]
    openings = stylometric_features["sentence_openings"]

    sent_count = sent_struct["sentence_count"]
    sent_cv = sent_struct["sentence_length_cv"]
    burstiness = consistency["burstiness_score"]

    if sent_count >= 4 and sent_cv < 0.22:
        indicators.append(
            {
                "indicator_id": "uniform_sentence_pacing",
                "label": "Uniform sentence length distribution",
                "direction": "ai_like_indicator",
                "measured_value": f"CV = {sent_cv:.2f}, Burstiness = {burstiness:.2f} ({sent_count} sentences)",
                "note": (
                    "Sentence lengths vary relatively little across this passage. "
                    "Both edited human prose and AI-generated outputs can exhibit steady pacing."
                ),
            }
        )
    elif sent_count >= 4 and sent_cv >= 0.48:
        indicators.append(
            {
                "indicator_id": "varied_sentence_pacing",
                "label": "High sentence length variation",
                "direction": "human_like_indicator",
                "measured_value": f"CV = {sent_cv:.2f}, Burstiness = {burstiness:.2f} ({sent_count} sentences)",
                "note": (
                    "Sentence lengths alternate substantially between short and long clauses, "
                    "though prompted AI models can also produce varied sentence lengths."
                ),
            }
        )

    dup_tri = repetition_features["duplicate_trigram_ratio"]
    dup_bi = repetition_features["duplicate_bigram_ratio"]
    if dup_tri >= 0.06 or dup_bi >= 0.14:
        indicators.append(
            {
                "indicator_id": "elevated_phrase_repetition",
                "label": "Repeated multi-word phrase patterns",
                "direction": "ai_like_indicator",
                "measured_value": f"Duplicate bigrams = {dup_bi:.1%}, Duplicate trigrams = {dup_tri:.1%}",
                "note": (
                    "Recurring multi-word phrases were detected. Technical terminology, definitions, "
                    "and rhetorical emphasis by human authors can also raise n-gram repetition."
                ),
            }
        )

    rep_open = openings["repeated_opening_ratio"]
    trans_ratio = openings["transition_starter_ratio"]
    if sent_count >= 4 and (rep_open >= 0.35 or trans_ratio >= 0.30):
        indicators.append(
            {
                "indicator_id": "structured_sentence_openings",
                "label": "Repeated or discourse-marker sentence openings",
                "direction": "ai_like_indicator",
                "measured_value": (
                    f"Repeated openings = {rep_open:.1%}, Transition starters = {trans_ratio:.1%}"
                ),
                "note": (
                    "Multiple sentences begin with identical tokens or formal transition markers. "
                    "Structured academic writing by humans often uses similar signposting."
                ),
            }
        )

    mattr = vocab["lexical_diversity_mattr"]
    rare_freq = vocab["rare_word_frequency"]
    if word_count >= 35 and mattr >= 0.84 and rare_freq >= 0.62:
        indicators.append(
            {
                "indicator_id": "broad_lexical_diversity",
                "label": "High local lexical diversity",
                "direction": "human_like_indicator",
                "measured_value": f"MATTR = {mattr:.2f}, Unique-once words = {rare_freq:.1%}",
                "note": (
                    "Vocabulary rotates rapidly with relatively little local repetition. "
                    "This is an observational metric rather than proof of human authorship."
                ),
            }
        )

    return indicators


def extract_numeric_feature_map(
    stat_features: dict,
    repetition_features: dict,
    stylometric_features: dict,
) -> dict[str, float]:
    """Assemble the fixed-order numeric stylometric & statistical feature map for ML pipelines."""
    sent = stat_features["sentence_structure"]
    vocab = stat_features["vocabulary"]
    cons = stat_features["consistency_and_statistics"]
    openings = stylometric_features["sentence_openings"]
    ngrams = stylometric_features["ngram_profile"]

    raw_map = {
        "avg_sentence_length": float(sent["avg_sentence_length"]),
        "sentence_length_std": float(sent["sentence_length_std"]),
        "sentence_length_cv": float(sent["sentence_length_cv"]),
        "clauses_per_sentence": float(sent["clauses_per_sentence"]),
        "sentence_complexity_index": float(sent["sentence_complexity_index"]),
        "paragraph_length_cv": float(sent["paragraph_length_cv"]),
        "type_token_ratio": float(vocab["type_token_ratio"]),
        "root_type_token_ratio": float(vocab["root_type_token_ratio"]),
        "lexical_diversity_mattr": float(vocab["lexical_diversity_mattr"]),
        "rare_word_frequency": float(vocab["rare_word_frequency"]),
        "word_frequency_entropy": float(vocab["word_frequency_entropy"]),
        "avg_word_length_chars": float(vocab["avg_word_length_chars"]),
        "burstiness_score": float(cons["burstiness_score"]),
        "writing_consistency_score": float(cons["writing_consistency_score"]),
        "duplicate_bigram_ratio": float(repetition_features["duplicate_bigram_ratio"]),
        "duplicate_trigram_ratio": float(repetition_features["duplicate_trigram_ratio"]),
        "content_word_repetition_ratio": float(
            repetition_features["content_word_repetition_ratio"]
        ),
        "repeated_structure_ratio": float(repetition_features["repeated_structure_ratio"]),
        "punctuation_density": float(stylometric_features["punctuation_density"]),
        "function_word_ratio": float(stylometric_features["function_word_ratio"]),
        "repeated_opening_ratio": float(openings["repeated_opening_ratio"]),
        "transition_starter_ratio": float(openings["transition_starter_ratio"]),
        "char_trigram_diversity": float(ngrams["char_trigram_diversity"]),
        "word_bigram_diversity": float(ngrams["word_bigram_diversity"]),
    }

    safe_map: dict[str, float] = {}
    for key in NUMERIC_FEATURE_NAMES:
        val = raw_map.get(key, 0.0)
        if not np.isfinite(val):
            val = 0.0
        safe_map[key] = round(float(val), 6)
    return safe_map


def extract_all_features(raw_text: str) -> dict:
    """Run full Bangla/English/Mixed language detection, segmentation, and NLP feature extraction."""
    preprocessed = preprocess_text_for_analysis(raw_text)
    normalized_text = preprocessed["normalized_text"]
    normalized_tokens = preprocessed["normalized_tokens"]
    word_count = preprocessed["word_count"]

    lang_info = detect_language(normalized_text)
    segmented = segment_document(normalized_text)

    stat_features = compute_statistical_features(
        normalized_tokens=normalized_tokens,
        paragraphs=segmented["paragraphs"],
        sentences=segmented["sentences"],
    )
    repetition_features = analyze_repetition(
        normalized_tokens=normalized_tokens,
        paragraphs=segmented["paragraphs"],
        sentences=segmented["sentences"],
    )
    stylometric_features = analyze_stylometry(
        normalized_text=normalized_text,
        normalized_tokens=normalized_tokens,
        sentences=segmented["sentences"],
    )

    numeric_map = extract_numeric_feature_map(
        stat_features=stat_features,
        repetition_features=repetition_features,
        stylometric_features=stylometric_features,
    )
    numeric_vector = [numeric_map[name] for name in NUMERIC_FEATURE_NAMES]

    rule_indicators = build_rule_based_indicators(
        stat_features=stat_features,
        repetition_features=repetition_features,
        stylometric_features=stylometric_features,
        word_count=word_count,
    )

    linguistic_features = {
        "feature_extractor_version": FEATURE_EXTRACTOR_VERSION,
        "overview": {
            "character_count": preprocessed["character_count"],
            "normalized_character_count": preprocessed["normalized_character_count"],
            "word_count": word_count,
            "bangla_word_count": preprocessed["bangla_word_count"],
            "english_word_count": preprocessed["english_word_count"],
            "paragraph_count": segmented["paragraph_count"],
            "sentence_count": segmented["sentence_count"],
        },
        "sentence_structure": stat_features["sentence_structure"],
        "vocabulary": stat_features["vocabulary"],
        "repetition": repetition_features,
        "stylometry": stylometric_features,
        "statistical": {
            **stat_features["consistency_and_statistics"],
            "composite_repetition_ratio": repetition_features["composite_repetition_ratio"],
        },
        "numeric_feature_map": numeric_map,
    }

    return {
        "language_info": lang_info,
        "preprocessed": preprocessed,
        "segmented": segmented,
        "linguistic_features": linguistic_features,
        "numeric_feature_map": numeric_map,
        "numeric_feature_vector": numeric_vector,
        "rule_based_indicators": rule_indicators,
    }


class StylometricFeatureTransformer(BaseEstimator, TransformerMixin):
    """Scikit-learn transformer extracting the 24 quantitative stylometric/statistical features."""

    def fit(self, X: Iterable[str], y=None):  # noqa: N803
        self.n_features_in_ = 1
        return self

    def transform(self, X: Iterable[str]) -> np.ndarray:  # noqa: N803
        rows: list[list[float]] = []
        for text in X:
            extracted = extract_all_features(text if isinstance(text, str) else str(text))
            rows.append(extracted["numeric_feature_vector"])
        if not rows:
            return np.zeros((0, len(NUMERIC_FEATURE_NAMES)), dtype=np.float64)
        return np.asarray(rows, dtype=np.float64)

    def get_feature_names_out(self, input_features=None) -> np.ndarray:
        return np.asarray(list(NUMERIC_FEATURE_NAMES), dtype=object)
