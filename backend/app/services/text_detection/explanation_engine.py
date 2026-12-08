"""Explainable AI (XAI) engine generating transparent feature-contribution findings.

Rules enforced:
- Every explanation includes: observed_feature, observed_value, comparison_or_contribution,
  interpretation, and limitation.
- Never claims grammar correctness or formal writing proves AI authorship.
- Never generates explanations that contradict the classifier's output.
- Never invents synthetic ML scores when the model is unavailable.
"""

from typing import Any

STYLOMETRIC_DISPLAY_NAMES: dict[str, str] = {
    "avg_sentence_length": "Average sentence length",
    "sentence_length_std": "Sentence length standard deviation",
    "sentence_length_cv": "Sentence length variation (CV)",
    "clauses_per_sentence": "Clause punctuation & subordination density",
    "sentence_complexity_index": "Sentence structural complexity index",
    "paragraph_length_cv": "Paragraph length variation (CV)",
    "type_token_ratio": "Type-token ratio (TTR)",
    "root_type_token_ratio": "Guiraud root type-token ratio",
    "lexical_diversity_mattr": "Moving-average lexical diversity (MATTR)",
    "rare_word_frequency": "Single-occurrence (hapax) word ratio",
    "word_frequency_entropy": "Vocabulary Shannon entropy",
    "avg_word_length_chars": "Average word character length",
    "burstiness_score": "Sentence-length burstiness score",
    "writing_consistency_score": "Cross-paragraph writing consistency",
    "duplicate_bigram_ratio": "Duplicate word bigram ratio",
    "duplicate_trigram_ratio": "Duplicate word trigram ratio",
    "content_word_repetition_ratio": "Content vocabulary repetition ratio",
    "repeated_structure_ratio": "Repeated sentence structure template ratio",
    "punctuation_density": "Punctuation marks per word",
    "function_word_ratio": "Function word frequency ratio",
    "repeated_opening_ratio": "Repeated sentence opening ratio",
    "transition_starter_ratio": "Discourse transition starter ratio",
    "char_trigram_diversity": "Character 3-gram diversity",
    "word_bigram_diversity": "Word 2-gram diversity",
}


def build_standard_limitations(
    *,
    language: str,
    overall_classification: str,
    evaluation_status: str,
    word_count: int,
    recommended_words: int = 100,
    text_source: str = "stored_text",
) -> list[str]:
    """Compile explicit methodological limitations required for responsible academic and forensic reporting."""
    limitations: list[str] = [
        (
            "Text-only statistical and machine learning analysis cannot reliably determine whether a human "
            "edited, paraphrased, or co-authored an AI-generated draft, nor whether AI tools edited human text."
        ),
        (
            "Linguistic indicators such as repetition, burstiness, lexical diversity, formal tone, or grammatical "
            "accuracy are observational signals—none of them independently proves AI or human authorship."
        ),
        (
            "Calibrated probabilities and confidence bands measure statistical resemblance to benchmark datasets "
            "(clamped between 1% and 99%) and must never be treated as proof of authenticity or misconduct."
        ),
    ]

    if evaluation_status == "model_unavailable":
        limitations.insert(
            0,
            (
                f"No trained ML classifier artifact is currently installed for '{language}'. "
                "Only measured linguistic features are shown; heuristic metrics are never substituted for ML predictions."
            ),
        )
    elif evaluation_status == "loaded_evaluation_incomplete":
        limitations.insert(
            0,
            (
                f"The '{language}' classifier artifact is loaded, but independent held-out evaluation metrics are "
                "incomplete. ML predictions and confidence bands are withheld until held-out evaluation is verified."
            ),
        )

    if word_count < recommended_words:
        limitations.append(
            f"This passage contains {word_count} lexical words (below the {recommended_words}-word recommended length), "
            "which increases statistical variance in n-gram and sentence-pacing features."
        )

    if language in {"bangla", "mixed"}:
        limitations.append(
            "Bangla naturally follows Subject-Object-Verb (SOV) word order, so recurring sentence-final verb endings "
            "(such as 'করে', 'হয়', 'হয়েছে') reflect standard Bangla syntax rather than proof of AI generation."
        )

    if text_source in {"ocr_results", "tesseract_ocr"}:
        limitations.append(
            "Input text originated from OCR extraction; character recognition errors or layout line-breaks can alter "
            "character n-gram distributions and sentence segmentation."
        )

    if overall_classification == "Mixed writing patterns":
        limitations.append(
            "Segment-level differences across paragraphs may reflect genuine multi-section document structure "
            "(for example, technical definitions followed by narrative discussion) rather than partial AI authorship."
        )

    return limitations


def generate_explanations(
    *,
    linguistic_features: dict[str, Any],
    prediction: dict[str, Any] | None,
    overall_classification: str,
    evaluation_status: str,
    language: str,
) -> list[dict[str, Any]]:
    """Build truthful, non-contradictory feature-contribution and linguistic explanations."""
    explanations: list[dict[str, Any]] = []

    overview = linguistic_features["overview"]
    sent = linguistic_features["sentence_structure"]
    vocab = linguistic_features["vocabulary"]
    rep = linguistic_features["repetition"]
    stylo = linguistic_features["stylometry"]
    stat = linguistic_features["statistical"]
    numeric_map = linguistic_features.get("numeric_feature_map", {})

    word_count = overview["word_count"]
    sent_count = sent["sentence_count"]

    if overall_classification == "Insufficient text":
        explanations.append(
            {
                "explanation_id": "exp_insufficient_length",
                "observed_feature": "Lexical word count",
                "observed_value": f"{word_count} lexical word(s) across {sent_count} sentence(s)",
                "comparison_or_contribution": "Below minimum reliable classification threshold",
                "direction": "neutral_observation",
                "interpretation": (
                    "Short passages do not provide stable sentence-length variance, lexical diversity, "
                    "or n-gram distributions for reliable AI text classification."
                ),
                "limitation": "Classification is intentionally withheld on short passages to avoid false accusations.",
            }
        )
        return explanations

    # 1. When a verified, evaluated ML model ran, surface calibration & mathematical feature contributions first!
    if prediction is not None and prediction.get("raw_model_score") is not None:
        raw_score = float(prediction["raw_model_score"])
        cal_prob = prediction.get("calibrated_probability")
        is_cal = bool(prediction.get("is_calibrated")) and cal_prob is not None
        eval_metrics = prediction.get("evaluation_metrics") or {}
        brier = eval_metrics.get("brier_score")
        ece = (eval_metrics.get("calibration") or {}).get("expected_calibration_error")
        cal_ref = (
            f"; held-out Brier = {brier:.4f}, ECE = {ece:.4f}"
            if isinstance(brier, (int, float)) and isinstance(ece, (int, float))
            else ""
        )
        cal_dir = (
            "ai_like_indicator"
            if (is_cal and cal_prob >= 0.65) or (not is_cal and raw_score >= 0.62)
            else (
                "human_like_indicator"
                if (is_cal and cal_prob <= 0.35) or (not is_cal and raw_score <= -0.62)
                else "neutral_observation"
            )
        )
        explanations.append(
            {
                "explanation_id": "exp_calibration_and_confidence",
                "observed_feature": "Calibrated probability & decision boundary context",
                "observed_value": (
                    f"Raw linear log-odds = {raw_score:+.4f}; "
                    + (
                        f"Platt/sigmoid calibrated probability = {cal_prob * 100.0:.1f}% (clamped 1%–99%{cal_ref})"
                        if is_cal
                        else "Probability calibration unavailable (raw log-odds only)"
                    )
                ),
                "comparison_or_contribution": (
                    "Conservative thresholds: <= 35.0% Human-like, 35.0%–65.0% Inconclusive neutral zone, >= 65.0% AI-like"
                ),
                "direction": cal_dir,
                "interpretation": (
                    "The calibrated probability maps the linear TF-IDF + stylometric decision score onto an empirical "
                    "held-out validation scale, separating borderline 35%–65% passages into an explicit Inconclusive band."
                    if is_cal
                    else "Raw log-odds reflect linear feature weights without validation-fitted probability scaling."
                ),
                "limitation": (
                    "Calibrated probability reflects benchmark distribution likelihood—not factual proof of human "
                    "authenticity or AI authorship. Formal human writing (e.g., academic abstracts) can yield false positives."
                ),
            }
        )

    if prediction is not None and prediction.get("contributions"):
        contribs = prediction["contributions"]
        raw_score = prediction["raw_model_score"]
        model_favors_ai = raw_score >= 0.0
        group_totals = contribs.get("group_log_odds_totals", {})

        # Character n-gram group contribution
        top_chars = contribs.get("top_char_ngram_contributions", [])
        if top_chars:
            char_total = group_totals.get("char_tfidf", 0.0)
            sample_ngrams = ", ".join(
                f"'{item['feature']}' ({item['log_odds_contribution']:+.3f})"
                for item in top_chars[:4]
            )
            char_dir = (
                "ai_like_indicator"
                if char_total > 0.02
                else ("human_like_indicator" if char_total < -0.02 else "neutral_observation")
            )
            consistency_clause = (
                "aligning with the classifier's overall score"
                if (char_total >= 0) == model_favors_ai
                else "acting as a counter-balancing signal against other feature groups"
            )
            explanations.append(
                {
                    "explanation_id": "exp_ml_char_ngrams",
                    "observed_feature": "Character n-gram TF-IDF profile",
                    "observed_value": (
                        f"{stylo['ngram_profile']['unique_char_trigrams']} unique character 3-grams "
                        f"(entropy = {stylo['ngram_profile']['char_trigram_entropy']:.3f}); top active n-grams: {sample_ngrams}"
                    ),
                    "comparison_or_contribution": (
                        f"Net linear log-odds contribution = {char_total:+.4f} "
                        f"({'toward AI-like class' if char_total >= 0 else 'toward Human-like class'})"
                    ),
                    "direction": char_dir,
                    "interpretation": (
                        f"Subword character n-gram patterns contributed {char_total:+.4f} to the linear decision score, "
                        f"{consistency_clause}."
                    ),
                    "limitation": (
                        "Character n-grams can also reflect topic vocabulary, morphological suffixes, or domain jargon "
                        "present in the training corpus."
                    ),
                }
            )

        # Word n-gram group contribution
        top_words = contribs.get("top_word_ngram_contributions", [])
        if top_words:
            word_total = group_totals.get("word_tfidf", 0.0)
            sample_words = ", ".join(
                f"'{item['feature']}' ({item['log_odds_contribution']:+.3f})"
                for item in top_words[:4]
            )
            word_dir = (
                "ai_like_indicator"
                if word_total > 0.02
                else ("human_like_indicator" if word_total < -0.02 else "neutral_observation")
            )
            consistency_clause = (
                "reinforcing the overall decision direction"
                if (word_total >= 0) == model_favors_ai
                else "partially offsetting signals from other feature branches"
            )
            explanations.append(
                {
                    "explanation_id": "exp_ml_word_ngrams",
                    "observed_feature": "Word & phrase n-gram TF-IDF profile",
                    "observed_value": (
                        f"{stylo['ngram_profile']['unique_word_bigrams']} unique word bigrams; "
                        f"top active terms: {sample_words}"
                    ),
                    "comparison_or_contribution": (
                        f"Net linear log-odds contribution = {word_total:+.4f} "
                        f"({'toward AI-like class' if word_total >= 0 else 'toward Human-like class'})"
                    ),
                    "direction": word_dir,
                    "interpretation": (
                        f"Word and bigram frequencies contributed {word_total:+.4f} in log-odds space, "
                        f"{consistency_clause}."
                    ),
                    "limitation": (
                        "Lexical n-gram weights depend strongly on domain coverage between training data and the evaluated passage."
                    ),
                }
            )

        # Top individual stylometric model contributions
        top_stylo = contribs.get("top_stylometric_contributions", [])
        for idx, item in enumerate(top_stylo[:2], start=1):
            fname = item["feature"]
            display_label = STYLOMETRIC_DISPLAY_NAMES.get(fname, fname)
            raw_measured = numeric_map.get(fname, 0.0)
            c_val = item["log_odds_contribution"]
            explanations.append(
                {
                    "explanation_id": f"exp_ml_stylo_{idx}_{fname}",
                    "observed_feature": display_label,
                    "observed_value": f"Measured value = {raw_measured:.4f} (standardized z-score = {item['transformed_value']:+.2f})",
                    "comparison_or_contribution": (
                        f"Classifier log-odds contribution = {c_val:+.4f} (weight = {item['weight']:+.4f})"
                    ),
                    "direction": item["direction"],
                    "interpretation": (
                        f"{display_label} differed from the training baseline mean and shifted the classifier score "
                        f"{'toward AI-like patterns' if c_val > 0 else 'toward Human-like patterns'}."
                    ),
                    "limitation": (
                        "No single stylometric metric proves authorship; human writers and prompted AI models overlap across every stylistic dimension."
                    ),
                }
            )

    # 2. Measurable linguistic explanations (always grounded in exact observed values, never contradicting model output)
    sent_cv = sent["sentence_length_cv"]
    burstiness = stat["burstiness_score"]
    explanations.append(
        {
            "explanation_id": "exp_sentence_pacing",
            "observed_feature": "Sentence length distribution & burstiness",
            "observed_value": (
                f"Mean = {sent['avg_sentence_length']:.1f} words, Std = {sent['sentence_length_std']:.1f} words, "
                f"CV = {sent_cv:.3f}, Burstiness = {burstiness:+.3f} across {sent_count} sentence(s)"
            ),
            "comparison_or_contribution": (
                "Low variation (CV < 0.22) indicates uniform sentence pacing; higher variation (CV >= 0.45) indicates varied pacing"
                if prediction is None
                else f"Evaluated jointly with classifier raw decision score ({prediction['raw_model_score']:+.4f})"
            ),
            "direction": (
                "ai_like_indicator"
                if (sent_count >= 4 and sent_cv < 0.22)
                else ("human_like_indicator" if (sent_count >= 4 and sent_cv >= 0.45) else "neutral_observation")
            ),
            "interpretation": (
                "Sentence lengths are relatively uniform across the passage."
                if (sent_count >= 4 and sent_cv < 0.22)
                else (
                    "Sentence lengths show noticeable variation between shorter and longer clauses."
                    if (sent_count >= 4 and sent_cv >= 0.45)
                    else "Sentence length variation lies within an intermediate range common to both human and AI prose."
                )
            ),
            "limitation": (
                "Burstiness and sentence-length variance alone cannot reliably detect AI writing: humans write uniform technical summaries, "
                "and modern LLMs can generate varied sentence lengths."
            ),
        }
    )

    # Repetition & repeated phrase patterns
    rep_phrases = rep["repeated_phrases"]
    phrase_preview = (
        "; ".join(f"'{p['phrase']}' ({p['count']}x)" for p in rep_phrases[:3])
        if rep_phrases
        else "No repeated multi-word phrases"
    )
    dup_bi = rep["duplicate_bigram_ratio"]
    dup_tri = rep["duplicate_trigram_ratio"]
    explanations.append(
        {
            "explanation_id": "exp_repetition_patterns",
            "observed_feature": "Phrase & n-gram repetition",
            "observed_value": (
                f"Duplicate bigrams = {dup_bi:.1%}, Duplicate trigrams = {dup_tri:.1%}, "
                f"Repeated sentence structures = {rep['repeated_structure_ratio']:.1%} ({phrase_preview})"
            ),
            "comparison_or_contribution": (
                "Observational linguistic repetition measurement (no ML baseline loaded)"
                if evaluation_status == "model_unavailable"
                else "Combined with word/character TF-IDF and stylometric classifier weights"
            ),
            "direction": (
                "ai_like_indicator"
                if (dup_tri >= 0.06 or dup_bi >= 0.14)
                else "neutral_observation"
            ),
            "interpretation": (
                "Recurring multi-word phrases and structural repetition were observed in the text."
                if (dup_tri >= 0.06 or dup_bi >= 0.14)
                else "Multi-word n-gram repetition is low to moderate across the submitted passage."
            ),
            "limitation": (
                "Domain terminology, legal clauses, educational definitions, and Bangla compound verb constructions "
                "frequently repeat phrases in authentic human writing."
            ),
        }
    )

    # Vocabulary diversity & sentence openings
    openings = stylo["sentence_openings"]
    mattr = vocab["lexical_diversity_mattr"]
    explanations.append(
        {
            "explanation_id": "exp_vocabulary_and_openings",
            "observed_feature": "Vocabulary diversity & sentence opening patterns",
            "observed_value": (
                f"MATTR = {mattr:.3f}, TTR = {vocab['type_token_ratio']:.3f}, Rare words = {vocab['rare_word_frequency']:.1%}, "
                f"Repeated sentence openings = {openings['repeated_opening_ratio']:.1%}, "
                f"Transition starters = {openings['transition_starter_ratio']:.1%}"
            ),
            "comparison_or_contribution": (
                "Windowed lexical diversity (25-word MATTR) and sentence starter distribution"
            ),
            "direction": (
                "ai_like_indicator"
                if (sent_count >= 4 and (openings["repeated_opening_ratio"] >= 0.35 or openings["transition_starter_ratio"] >= 0.30))
                else ("human_like_indicator" if (word_count >= 35 and mattr >= 0.84) else "neutral_observation")
            ),
            "interpretation": (
                f"Out of {vocab['word_count']} lexical words, {vocab['unique_word_count']} are distinct, "
                f"with {openings['unique_opening_ratio']:.1%} unique sentence starters."
            ),
            "limitation": (
                "Formal structure, transition words, or polished grammar never prove AI authorship; "
                "trained academic and professional writers routinely use structured signposting."
            ),
        }
    )

    return explanations
