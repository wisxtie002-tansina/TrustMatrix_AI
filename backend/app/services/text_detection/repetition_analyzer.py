"""Phrase, n-gram, sentence-structure, and cross-paragraph repetition analyzer."""

from collections import Counter

from app.services.text_detection.stylometric_analyzer import (
    BANGLA_FUNCTION_WORDS,
    ENGLISH_FUNCTION_WORDS,
)
from app.services.text_detection.text_preprocessor import (
    extract_lexical_tokens,
    normalize_token_for_frequency,
)


def _extract_ngrams(tokens: list[str], n: int) -> list[str]:
    """Build contiguous space-joined word n-grams of length `n`."""
    if len(tokens) < n:
        return []
    return [" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)]


def _duplicate_ngram_stats(tokens: list[str], n: int, top_k: int = 6) -> tuple[float, list[dict]]:
    """Compute fraction of duplicate n-gram occurrences and return repeated phrases."""
    ngrams = _extract_ngrams(tokens, n)
    total = len(ngrams)
    if total == 0:
        return 0.0, []

    counts = Counter(ngrams)
    duplicate_occurrences = sum(cnt - 1 for cnt in counts.values() if cnt > 1)
    ratio = round(duplicate_occurrences / total, 4)

    repeated = [
        {"phrase": phrase, "count": cnt, "n": n}
        for phrase, cnt in counts.most_common(top_k)
        if cnt >= 2
    ]
    return ratio, repeated


def _sentence_structure_signature(sentence_text: str) -> str:
    """Create a coarse structural template signature for detecting repeated sentence scaffolding."""
    tokens = [
        normalize_token_for_frequency(t) for t in extract_lexical_tokens(sentence_text)
    ]
    n = len(tokens)
    if n == 0:
        return "empty"

    if n <= 7:
        len_bucket = "S"
    elif n <= 16:
        len_bucket = "M"
    elif n <= 26:
        len_bucket = "L"
    else:
        len_bucket = "XL"

    first_tok = tokens[0]
    has_comma = "C1" if ("," in sentence_text or ";" in sentence_text) else "C0"
    end_mark = (
        "Q"
        if "?" in sentence_text[-2:]
        else ("E" if "!" in sentence_text[-2:] else "D")
    )
    return f"{len_bucket}:{first_tok}:{has_comma}:{end_mark}"


def analyze_repetition(
    normalized_tokens: list[str],
    paragraphs: list[dict],
    sentences: list[dict],
) -> dict:
    """Measure duplicate n-grams, repeated phrases, repeated sentence templates, and paragraph overlap."""
    bigram_dup_ratio, rep_bigrams = _duplicate_ngram_stats(normalized_tokens, 2, top_k=6)
    trigram_dup_ratio, rep_trigrams = _duplicate_ngram_stats(normalized_tokens, 3, top_k=6)
    fourgram_dup_ratio, rep_fourgrams = _duplicate_ngram_stats(normalized_tokens, 4, top_k=5)

    # Combine repeated phrases prioritizing longer 4-grams/3-grams over bigrams
    seen_phrases: set[str] = set()
    repeated_phrases: list[dict] = []
    for item in rep_fourgrams + rep_trigrams + rep_bigrams:
        phrase = item["phrase"]
        if any(phrase in existing for existing in seen_phrases):
            continue
        seen_phrases.add(phrase)
        repeated_phrases.append(item)
        if len(repeated_phrases) >= 10:
            break

    # Repeated content vocabulary (excluding high-frequency function words)
    content_tokens = [
        tok
        for tok in normalized_tokens
        if tok not in ENGLISH_FUNCTION_WORDS
        and tok not in BANGLA_FUNCTION_WORDS
        and len(tok) >= 3
    ]
    content_counter = Counter(content_tokens)
    repeated_content_occurrences = sum(
        cnt - 1 for cnt in content_counter.values() if cnt > 1
    )
    content_repetition_ratio = (
        round(repeated_content_occurrences / len(content_tokens), 4)
        if content_tokens
        else 0.0
    )
    repeated_vocabulary = [
        {"word": word, "count": cnt}
        for word, cnt in content_counter.most_common(8)
        if cnt >= 2
    ]

    # Exact/near-exact sentence duplication and structural template repetition
    normalized_sent_strings: list[str] = []
    signatures: list[str] = []
    for sent in sentences:
        s_toks = [
            normalize_token_for_frequency(t) for t in extract_lexical_tokens(sent["text"])
        ]
        if s_toks:
            normalized_sent_strings.append(" ".join(s_toks))
            signatures.append(_sentence_structure_signature(sent["text"]))

    sent_counter = Counter(normalized_sent_strings)
    duplicate_sentence_count = sum(cnt - 1 for cnt in sent_counter.values() if cnt > 1)

    sig_counter = Counter(signatures)
    repeated_sig_count = sum(cnt - 1 for cnt in sig_counter.values() if cnt > 1)
    repeated_structure_ratio = (
        round(repeated_sig_count / len(signatures), 4) if signatures else 0.0
    )

    # Cross-paragraph lexical Jaccard similarity
    para_sets: list[tuple[str, set[str]]] = []
    for para in paragraphs:
        p_toks = {
            normalize_token_for_frequency(t)
            for t in extract_lexical_tokens(para["text"])
            if len(t) >= 2
        }
        if len(p_toks) >= 5:
            para_sets.append((para["paragraph_id"], p_toks))

    pair_similarities: list[float] = []
    high_similarity_pairs: list[dict] = []
    for i in range(len(para_sets)):
        pid_a, set_a = para_sets[i]
        for j in range(i + 1, len(para_sets)):
            pid_b, set_b = para_sets[j]
            union_len = len(set_a | set_b)
            if union_len == 0:
                continue
            jaccard = len(set_a & set_b) / union_len
            pair_similarities.append(jaccard)
            if jaccard >= 0.40:
                high_similarity_pairs.append(
                    {
                        "paragraph_a": pid_a,
                        "paragraph_b": pid_b,
                        "jaccard_similarity": round(jaccard, 4),
                    }
                )

    mean_para_sim = (
        round(sum(pair_similarities) / len(pair_similarities), 4)
        if pair_similarities
        else 0.0
    )
    max_para_sim = round(max(pair_similarities), 4) if pair_similarities else 0.0

    composite_repetition = round(
        0.35 * bigram_dup_ratio
        + 0.35 * trigram_dup_ratio
        + 0.15 * repeated_structure_ratio
        + 0.15 * content_repetition_ratio,
        4,
    )

    return {
        "duplicate_bigram_ratio": bigram_dup_ratio,
        "duplicate_trigram_ratio": trigram_dup_ratio,
        "duplicate_fourgram_ratio": fourgram_dup_ratio,
        "content_word_repetition_ratio": content_repetition_ratio,
        "duplicate_sentence_count": duplicate_sentence_count,
        "repeated_structure_ratio": repeated_structure_ratio,
        "mean_paragraph_similarity": mean_para_sim,
        "max_paragraph_similarity": max_para_sim,
        "high_similarity_paragraph_pairs": high_similarity_pairs,
        "repeated_phrases": repeated_phrases,
        "repeated_vocabulary": repeated_vocabulary,
        "composite_repetition_ratio": composite_repetition,
    }
