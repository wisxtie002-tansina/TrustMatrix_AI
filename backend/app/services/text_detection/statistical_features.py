"""Quantitative sentence-structure, vocabulary-diversity, consistency, and statistical features.

Note: Individual metrics such as burstiness, sentence length variance, or type-token ratio
do not independently prove AI or human authorship; they are evaluated collectively.
"""

from collections import Counter
import math
import statistics

from app.services.text_detection.text_preprocessor import (
    extract_lexical_tokens,
    normalize_token_for_frequency,
)

SUBORDINATE_MARKERS = frozenset(
    {
        # English clause/subordination markers
        "because",
        "although",
        "though",
        "whereas",
        "while",
        "unless",
        "whether",
        "which",
        "whose",
        "whom",
        "whereby",
        "provided",
        # Bangla clause/subordination markers
        "কারণ",
        "যদিও",
        "যাতে",
        "যখন",
        "যেহেতু",
        "যেন",
        "যার",
        "যাদের",
        "তথাপি",
        "নচেৎ",
    }
)


def _moving_average_ttr(tokens: list[str], window: int = 25) -> float:
    """Compute Moving-Average Type-Token Ratio (MATTR) to reduce passage-length bias."""
    n = len(tokens)
    if n == 0:
        return 0.0
    if n <= window:
        return round(len(set(tokens)) / n, 4)

    distinct_counts: list[float] = []
    freq: Counter = Counter(tokens[:window])
    distinct_counts.append(len(freq) / window)

    for idx in range(window, n):
        outgoing = tokens[idx - window]
        incoming = tokens[idx]
        freq[outgoing] -= 1
        if freq[outgoing] <= 0:
            del freq[outgoing]
        freq[incoming] += 1
        distinct_counts.append(len(freq) / window)

    return round(sum(distinct_counts) / len(distinct_counts), 4)


def compute_statistical_features(
    normalized_tokens: list[str],
    paragraphs: list[dict],
    sentences: list[dict],
) -> dict:
    """Compute measurable sentence structure, vocabulary diversity, consistency, and burstiness metrics."""
    word_count = len(normalized_tokens)

    # Per-sentence word counts
    sentence_lengths: list[int] = []
    clause_marker_total = 0
    for sent in sentences:
        s_tokens = [
            normalize_token_for_frequency(t) for t in extract_lexical_tokens(sent["text"])
        ]
        if s_tokens:
            sentence_lengths.append(len(s_tokens))
            clause_marker_total += sum(1 for t in s_tokens if t in SUBORDINATE_MARKERS)
            clause_marker_total += (
                sent["text"].count(",")
                + sent["text"].count(";")
                + sent["text"].count(":")
            )

    sent_n = len(sentence_lengths)
    if sent_n > 0:
        avg_sent_len = sum(sentence_lengths) / sent_n
        min_sent_len = min(sentence_lengths)
        max_sent_len = max(sentence_lengths)
        median_sent_len = float(statistics.median(sentence_lengths))
        if sent_n >= 2:
            sent_var = statistics.pvariance(sentence_lengths)
            sent_std = math.sqrt(sent_var)
        else:
            sent_var = 0.0
            sent_std = 0.0
    else:
        avg_sent_len = 0.0
        min_sent_len = 0
        max_sent_len = 0
        median_sent_len = 0.0
        sent_var = 0.0
        sent_std = 0.0

    sent_cv = (sent_std / avg_sent_len) if avg_sent_len > 0 else 0.0

    # Goh & Barabasi burstiness parameter B = (sigma - mu) / (sigma + mu) in [-1, 1]
    # Near -1 => periodic/uniform sentence lengths; higher values => burstier variation.
    if (sent_std + avg_sent_len) > 0 and sent_n >= 2:
        burstiness = (sent_std - avg_sent_len) / (sent_std + avg_sent_len)
    else:
        burstiness = 0.0

    # Sentence length distribution buckets
    dist_buckets = {
        "short_1_8": sum(1 for ln in sentence_lengths if 1 <= ln <= 8),
        "medium_9_18": sum(1 for ln in sentence_lengths if 9 <= ln <= 18),
        "long_19_30": sum(1 for ln in sentence_lengths if 19 <= ln <= 30),
        "very_long_31_plus": sum(1 for ln in sentence_lengths if ln >= 31),
    }

    # Paragraph length variation & writing consistency across paragraphs
    para_lengths: list[int] = []
    para_mattrs: list[float] = []
    para_avg_sent_lens: list[float] = []

    for para in paragraphs:
        p_tokens = [
            normalize_token_for_frequency(t) for t in extract_lexical_tokens(para["text"])
        ]
        if p_tokens:
            para_lengths.append(len(p_tokens))
            para_mattrs.append(_moving_average_ttr(p_tokens, window=20))
            p_sent_count = max(int(para.get("sentence_count", 1)), 1)
            para_avg_sent_lens.append(len(p_tokens) / p_sent_count)

    if para_lengths:
        avg_para_len = sum(para_lengths) / len(para_lengths)
        para_std = (
            math.sqrt(statistics.pvariance(para_lengths)) if len(para_lengths) >= 2 else 0.0
        )
        para_cv = (para_std / avg_para_len) if avg_para_len > 0 else 0.0
    else:
        avg_para_len = 0.0
        para_std = 0.0
        para_cv = 0.0

    # Writing consistency across paragraphs (1.0 = nearly identical TTR/pacing across paragraphs)
    if len(para_mattrs) >= 2:
        mattr_std = math.sqrt(statistics.pvariance(para_mattrs))
        pacing_mean = sum(para_avg_sent_lens) / len(para_avg_sent_lens)
        pacing_cv = (
            math.sqrt(statistics.pvariance(para_avg_sent_lens)) / pacing_mean
            if pacing_mean > 0
            else 0.0
        )
        writing_consistency = max(0.0, min(1.0, 1.0 - (0.5 * mattr_std + 0.5 * min(pacing_cv, 1.0))))
    else:
        mattr_std = 0.0
        writing_consistency = 1.0 if para_mattrs else 0.0

    # Vocabulary metrics
    freq = Counter(normalized_tokens)
    unique_words = len(freq)
    ttr = (unique_words / word_count) if word_count > 0 else 0.0
    root_ttr = (unique_words / math.sqrt(word_count)) if word_count > 0 else 0.0
    mattr = _moving_average_ttr(normalized_tokens, window=25)

    hapax_once = sum(1 for cnt in freq.values() if cnt == 1)
    hapax_twice = sum(1 for cnt in freq.values() if cnt == 2)
    rare_word_ratio = (hapax_once / word_count) if word_count > 0 else 0.0
    dislegomena_ratio = (hapax_twice / word_count) if word_count > 0 else 0.0

    if word_count > 0 and unique_words > 1:
        raw_entropy = -sum(
            (cnt / word_count) * math.log2(cnt / word_count) for cnt in freq.values()
        )
        vocab_entropy = raw_entropy / math.log2(unique_words)
    else:
        vocab_entropy = 0.0

    avg_word_len = (
        sum(len(tok) for tok in normalized_tokens) / word_count if word_count > 0 else 0.0
    )

    # Sentence complexity indicator (clauses/subordinators per sentence + scaled word length)
    clauses_per_sentence = (clause_marker_total / sent_n) if sent_n > 0 else 0.0
    complexity_index = round(clauses_per_sentence + (avg_word_len / 5.0), 4)

    top_words = [
        {"word": w, "count": c, "share": round(c / word_count, 4)}
        for w, c in freq.most_common(10)
    ]

    return {
        "sentence_structure": {
            "sentence_count": sent_n,
            "paragraph_count": len(para_lengths),
            "avg_sentence_length": round(avg_sent_len, 3),
            "median_sentence_length": round(median_sent_len, 3),
            "min_sentence_length": min_sent_len,
            "max_sentence_length": max_sent_len,
            "sentence_length_std": round(sent_std, 3),
            "sentence_length_variance": round(sent_var, 3),
            "sentence_length_cv": round(sent_cv, 4),
            "sentence_length_distribution": dist_buckets,
            "clauses_per_sentence": round(clauses_per_sentence, 3),
            "sentence_complexity_index": complexity_index,
            "avg_paragraph_length": round(avg_para_len, 3),
            "paragraph_length_std": round(para_std, 3),
            "paragraph_length_cv": round(para_cv, 4),
        },
        "vocabulary": {
            "word_count": word_count,
            "unique_word_count": unique_words,
            "type_token_ratio": round(ttr, 4),
            "root_type_token_ratio": round(root_ttr, 4),
            "lexical_diversity_mattr": mattr,
            "rare_word_frequency": round(rare_word_ratio, 4),
            "hapax_legomena_count": hapax_once,
            "dislegomena_ratio": round(dislegomena_ratio, 4),
            "word_frequency_entropy": round(vocab_entropy, 4),
            "avg_word_length_chars": round(avg_word_len, 3),
            "top_frequent_words": top_words,
        },
        "consistency_and_statistics": {
            "burstiness_score": round(burstiness, 4),
            "sentence_length_variance": round(sent_var, 3),
            "paragraph_lexical_std": round(mattr_std, 4),
            "writing_consistency_score": round(writing_consistency, 4),
        },
    }
