"""Paragraph-level and sentence-level segment analysis and careful document combination.

Rules enforced:
- Preserves original segment text verbatim.
- Short segments return `"Insufficient text for reliable classification."`
- Overall document probability/classification is NEVER calculated by simply averaging sentence probabilities.
"""

import math
from typing import Any

from app.services.text_detection.language_detector import detect_language
from app.services.text_detection.model_provider import BaseTextDetectionModelProvider
from app.services.text_detection.repetition_analyzer import analyze_repetition
from app.services.text_detection.statistical_features import compute_statistical_features
from app.services.text_detection.stylometric_analyzer import analyze_stylometry
from app.services.text_detection.text_preprocessor import preprocess_text_for_analysis

INSUFFICIENT_SEGMENT_MESSAGE = "Insufficient text for reliable classification."
MAX_ANALYZED_PARAGRAPHS = 60
MAX_ANALYZED_SENTENCES = 120

# Thresholds for calibrated probabilities vs uncalibrated raw linear log-odds scores
CALIBRATED_AI_THRESHOLD = 0.65
CALIBRATED_HUMAN_THRESHOLD = 0.35
RAW_LOG_ODDS_AI_THRESHOLD = 0.62
RAW_LOG_ODDS_HUMAN_THRESHOLD = -0.62


def classify_score(
    raw_model_score: float | None,
    calibrated_probability: float | None,
    is_calibrated: bool,
) -> str:
    """Map a single prediction's score to a conservative classification label."""
    if raw_model_score is None:
        return "Model unavailable"

    if is_calibrated and calibrated_probability is not None:
        if calibrated_probability >= CALIBRATED_AI_THRESHOLD:
            return "AI-like writing patterns"
        if calibrated_probability <= CALIBRATED_HUMAN_THRESHOLD:
            return "Human-like writing patterns"
        return "Inconclusive"

    if raw_model_score >= RAW_LOG_ODDS_AI_THRESHOLD:
        return "AI-like writing patterns"
    if raw_model_score <= RAW_LOG_ODDS_HUMAN_THRESHOLD:
        return "Human-like writing patterns"
    return "Inconclusive"


def _measure_segment_compact_features(
    seg_text: str,
    seg_type: str,
    nested_sentences: list[dict],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute concise measurable features for an individual paragraph or sentence segment."""
    pre = preprocess_text_for_analysis(seg_text)
    lang_info = detect_language(pre["normalized_text"])
    word_count = pre["word_count"]

    fake_para = [
        {
            "paragraph_id": "seg",
            "index": 1,
            "text": pre["normalized_text"],
            "sentence_count": max(len(nested_sentences), 1),
        }
    ]
    sents = (
        nested_sentences
        if nested_sentences
        else [{"sentence_id": "seg_s1", "text": pre["normalized_text"]}]
    )

    stats = compute_statistical_features(pre["normalized_tokens"], fake_para, sents)
    rep = analyze_repetition(pre["normalized_tokens"], fake_para, sents)
    stylo = analyze_stylometry(pre["normalized_text"], pre["normalized_tokens"], sents)

    measured = {
        "word_count": word_count,
        "unique_word_count": stats["vocabulary"]["unique_word_count"],
        "type_token_ratio": stats["vocabulary"]["type_token_ratio"],
        "lexical_diversity_mattr": stats["vocabulary"]["lexical_diversity_mattr"],
        "avg_word_length_chars": stats["vocabulary"]["avg_word_length_chars"],
        "punctuation_density": stylo["punctuation_density"],
        "function_word_ratio": stylo["function_word_ratio"],
        "duplicate_bigram_ratio": rep["duplicate_bigram_ratio"],
    }
    if seg_type == "paragraph":
        measured["sentence_count"] = stats["sentence_structure"]["sentence_count"]
        measured["avg_sentence_length"] = stats["sentence_structure"]["avg_sentence_length"]
        measured["sentence_length_cv"] = stats["sentence_structure"]["sentence_length_cv"]

    return pre, {
        "language_info": lang_info,
        "measured": measured,
    }


def _analyze_single_segment(
    *,
    segment_id: str,
    segment_type: str,
    index: int,
    original_text: str,
    nested_sentences: list[dict],
    document_language: str,
    min_words: int,
    model_provider: BaseTextDetectionModelProvider,
    allow_ml_scoring: bool = True,
) -> dict[str, Any]:
    """Analyze one paragraph or sentence segment with honest short-text and model-availability checks."""
    pre, compact = _measure_segment_compact_features(
        original_text, segment_type, nested_sentences
    )
    lang_info = compact["language_info"]
    seg_lang = lang_info["language"]
    measured = compact["measured"]
    word_count = pre["word_count"]

    if word_count < min_words or not allow_ml_scoring:
        return {
            "segment_id": segment_id,
            "segment_type": segment_type,
            "index": index,
            "original_text": original_text,
            "language": seg_lang,
            "language_distribution": lang_info["language_distribution"],
            "word_count": word_count,
            "character_count": len(original_text),
            "sufficient_text": False,
            "measured_features": measured,
            "raw_model_score": None,
            "calibrated_probability": None,
            "classification": INSUFFICIENT_SEGMENT_MESSAGE,
            "potentially_ai_like": False,
            "explanation": (
                f"{INSUFFICIENT_SEGMENT_MESSAGE} Segment has {word_count} lexical word(s) "
                f"(minimum {min_words} words required for {segment_type}-level scoring)."
                if word_count < min_words
                else f"{INSUFFICIENT_SEGMENT_MESSAGE} Overall document length is below the minimum threshold."
            ),
            "limitations": (
                "Short text fragments lack reliable n-gram coverage and stylistic stability."
            ),
        }

    # Resolve language track for segment inference
    target_lang = seg_lang if seg_lang in {"english", "bangla", "mixed"} else document_language
    prediction = model_provider.predict(
        target_lang,
        pre["normalized_text"],
        include_contributions=False,
    )
    if prediction is None and target_lang != document_language:
        prediction = model_provider.predict(
            document_language,
            pre["normalized_text"],
            include_contributions=False,
        )

    if prediction is None:
        return {
            "segment_id": segment_id,
            "segment_type": segment_type,
            "index": index,
            "original_text": original_text,
            "language": seg_lang,
            "language_distribution": lang_info["language_distribution"],
            "word_count": word_count,
            "character_count": len(original_text),
            "sufficient_text": True,
            "measured_features": measured,
            "raw_model_score": None,
            "calibrated_probability": None,
            "classification": "Model unavailable",
            "potentially_ai_like": False,
            "explanation": (
                f"Measured {word_count} lexical words (TTR = {measured['type_token_ratio']:.2f}, "
                f"duplicate bigrams = {measured['duplicate_bigram_ratio']:.1%}); no trained '{target_lang}' model is loaded."
            ),
            "limitations": (
                "Segment classification requires a trained ML reference model; measured features alone do not assign authorship."
            ),
        }

    raw_score = prediction["raw_model_score"]
    cal_prob = prediction["calibrated_probability"]
    is_cal = prediction["is_calibrated"]
    seg_class = classify_score(raw_score, cal_prob, is_cal)
    potentially_ai = seg_class == "AI-like writing patterns"

    score_desc = (
        f"raw decision score = {raw_score:+.3f}, calibrated probability = {cal_prob:.3f}"
        if (is_cal and cal_prob is not None)
        else f"raw decision score = {raw_score:+.3f} (uncalibrated)"
    )

    return {
        "segment_id": segment_id,
        "segment_type": segment_type,
        "index": index,
        "original_text": original_text,
        "language": seg_lang,
        "language_distribution": lang_info["language_distribution"],
        "word_count": word_count,
        "character_count": len(original_text),
        "sufficient_text": True,
        "measured_features": measured,
        "raw_model_score": raw_score,
        "calibrated_probability": cal_prob,
        "classification": seg_class,
        "potentially_ai_like": potentially_ai,
        "explanation": (
            f"Segment evaluated using '{prediction['model_name']}' ({score_desc}; "
            f"TTR = {measured['type_token_ratio']:.2f})."
        ),
        "limitations": (
            "Single-sentence predictions carry elevated variance and are exploratory indicators rather than standalone proof."
            if segment_type == "sentence"
            else "Paragraph-level scores have smaller sample size than full-document inference and cannot confirm partial human editing."
        ),
    }


def analyze_document_segments(
    *,
    segmented: dict[str, Any],
    document_language: str,
    model_provider: BaseTextDetectionModelProvider,
    min_paragraph_words: int = 20,
    min_sentence_words: int = 12,
    allow_ml_scoring: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    """Analyze paragraph and sentence segments while capping excessive counts for CPU responsiveness."""
    paragraphs = segmented["paragraphs"]
    sentences = segmented["sentences"]
    warnings: list[str] = []

    analyzed_segments: list[dict[str, Any]] = []

    capped_paragraphs = paragraphs[:MAX_ANALYZED_PARAGRAPHS]
    if len(paragraphs) > MAX_ANALYZED_PARAGRAPHS:
        warnings.append(
            f"Document contains {len(paragraphs)} paragraphs; segment-level analysis inspected the first {MAX_ANALYZED_PARAGRAPHS} paragraphs."
        )

    for para in capped_paragraphs:
        analyzed_segments.append(
            _analyze_single_segment(
                segment_id=para["paragraph_id"],
                segment_type="paragraph",
                index=para["index"],
                original_text=para["text"],
                nested_sentences=para.get("sentences", []),
                document_language=document_language,
                min_words=min_paragraph_words,
                model_provider=model_provider,
                allow_ml_scoring=allow_ml_scoring,
            )
        )

    capped_sentences = sentences[:MAX_ANALYZED_SENTENCES]
    if len(sentences) > MAX_ANALYZED_SENTENCES:
        warnings.append(
            f"Document contains {len(sentences)} sentences; sentence-level breakdown inspected the first {MAX_ANALYZED_SENTENCES} sentences."
        )

    for sent in capped_sentences:
        analyzed_segments.append(
            _analyze_single_segment(
                segment_id=sent["sentence_id"],
                segment_type="sentence",
                index=sent["index"],
                original_text=sent["text"],
                nested_sentences=[sent],
                document_language=document_language,
                min_words=min_sentence_words,
                model_provider=model_provider,
                allow_ml_scoring=allow_ml_scoring,
            )
        )

    para_results = [s for s in analyzed_segments if s["segment_type"] == "paragraph"]
    sent_results = [s for s in analyzed_segments if s["segment_type"] == "sentence"]

    summary = {
        "total_paragraphs": len(paragraphs),
        "analyzed_paragraphs": len(para_results),
        "scored_paragraphs": sum(
            1 for s in para_results if s["raw_model_score"] is not None
        ),
        "insufficient_paragraphs": sum(
            1 for s in para_results if not s["sufficient_text"]
        ),
        "potentially_ai_like_paragraphs": sum(
            1 for s in para_results if s["potentially_ai_like"]
        ),
        "total_sentences": len(sentences),
        "analyzed_sentences": len(sent_results),
        "scored_sentences": sum(
            1 for s in sent_results if s["raw_model_score"] is not None
        ),
        "insufficient_sentences": sum(
            1 for s in sent_results if not s["sufficient_text"]
        ),
        "potentially_ai_like_sentences": sum(
            1 for s in sent_results if s["potentially_ai_like"]
        ),
    }

    return analyzed_segments, summary, warnings


def combine_document_and_segment_results(
    *,
    document_prediction: dict[str, Any] | None,
    segment_results: list[dict[str, Any]],
    word_count: int,
    min_document_words: int = 25,
) -> str:
    """Determine overall document classification WITHOUT averaging sentence probabilities.

    Uses the full-document ML pipeline score as the primary holistic judgment, and inspects
    multi-paragraph divergence across eligible paragraphs to detect partial/mixed patterns.
    """
    if word_count < min_document_words:
        return "Insufficient text"

    if document_prediction is None:
        return "Model unavailable"

    doc_class = classify_score(
        document_prediction["raw_model_score"],
        document_prediction["calibrated_probability"],
        document_prediction["is_calibrated"],
    )

    # Check paragraph-level divergence across sufficiently long paragraphs (>= 2 scored paragraphs)
    scored_paragraphs = [
        seg
        for seg in segment_results
        if seg["segment_type"] == "paragraph"
        and seg["sufficient_text"]
        and seg["raw_model_score"] is not None
    ]
    if len(scored_paragraphs) >= 2:
        has_ai_para = any(
            seg["classification"] == "AI-like writing patterns" for seg in scored_paragraphs
        )
        has_human_para = any(
            seg["classification"] == "Human-like writing patterns" for seg in scored_paragraphs
        )
        if has_ai_para and has_human_para:
            return "Mixed writing patterns"

        # Also check large raw log-odds dispersion across paragraphs
        raw_scores = [float(seg["raw_model_score"]) for seg in scored_paragraphs]
        if max(raw_scores) >= RAW_LOG_ODDS_AI_THRESHOLD and min(raw_scores) <= 0.0:
            if math.isfinite(max(raw_scores) - min(raw_scores)) and (
                max(raw_scores) - min(raw_scores) >= 1.25
            ):
                return "Mixed writing patterns"

    return doc_class
