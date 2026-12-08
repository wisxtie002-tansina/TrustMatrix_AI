"""Stylometric analysis for Bangla, English, and Mixed text.

Measures punctuation distribution, function-word frequency, discourse transition starters,
sentence opening/ending patterns, and character/word n-gram diversity indicators.
"""

from collections import Counter
import math

from app.services.text_detection.text_preprocessor import (
    classify_token_script,
    extract_lexical_tokens,
    normalize_token_for_frequency,
)

ENGLISH_FUNCTION_WORDS = frozenset(
    {
        "the",
        "of",
        "and",
        "to",
        "in",
        "a",
        "is",
        "that",
        "for",
        "it",
        "with",
        "as",
        "was",
        "on",
        "are",
        "by",
        "be",
        "this",
        "from",
        "or",
        "at",
        "an",
        "which",
        "but",
        "not",
        "have",
        "has",
        "had",
        "were",
        "they",
        "their",
        "its",
        "can",
        "will",
        "would",
        "should",
        "could",
        "may",
        "might",
        "also",
        "into",
        "than",
        "these",
        "those",
        "such",
        "while",
        "where",
        "when",
        "who",
        "how",
        "between",
        "through",
        "about",
    }
)

BANGLA_FUNCTION_WORDS = frozenset(
    {
        "এবং",
        "ও",
        "বা",
        "অথবা",
        "কিন্তু",
        "তবে",
        "যদি",
        "তাহলে",
        "যে",
        "যা",
        "এই",
        "সেই",
        "ঐ",
        "একটি",
        "একজন",
        "কোনো",
        "কোন",
        "জন্য",
        "থেকে",
        "হতে",
        "করে",
        "করা",
        "হয়",
        "হয়েছে",
        "হবে",
        "হলো",
        "ছিল",
        "আছে",
        "নেই",
        "না",
        "নি",
        "নয়",
        "মধ্যে",
        "সাথে",
        "সঙ্গে",
        "দ্বারা",
        "দিয়ে",
        "উপর",
        "ওপর",
        "নিচে",
        "কাছে",
        "বলে",
        "তার",
        "তাদের",
        "আমাদের",
        "আমার",
        "আপনার",
        "তুমি",
        "সে",
        "তারা",
        "আমরা",
        "কি",
        "কী",
        "কেন",
        "কখন",
        "কোথায়",
        "যেমন",
        "অর্থাৎ",
        "কারণ",
        "ফলে",
        "এছাড়া",
        "এছাড়াও",
        "আরও",
        "অনেক",
        "খুব",
        "সব",
        "প্রতিটি",
    }
)

ENGLISH_TRANSITION_STARTERS = frozenset(
    {
        "furthermore",
        "moreover",
        "additionally",
        "however",
        "nevertheless",
        "consequently",
        "therefore",
        "overall",
        "ultimately",
        "notably",
        "importantly",
        "firstly",
        "secondly",
        "thirdly",
        "finally",
    }
)

BANGLA_TRANSITION_STARTERS = frozenset(
    {
        "এছাড়াও",
        "এছাড়া",
        "তদুপরি",
        "সর্বোপরি",
        "পরিশেষে",
        "সংক্ষেপে",
        "প্রথমত",
        "দ্বিতীয়ত",
        "তৃতীয়ত",
        "অন্যদিকে",
        "ফলস্বরূপ",
        "সুতরাং",
        "অতএব",
        "উল্লেখ্য",
        "বিশেষত",
        "মূলত",
    }
)


def _shannon_entropy_normalized(counter: Counter) -> float:
    """Compute normalized Shannon entropy in [0.0, 1.0] for an n-gram frequency distribution."""
    total = sum(counter.values())
    unique = len(counter)
    if total <= 0 or unique <= 1:
        return 0.0

    entropy = -sum((cnt / total) * math.log2(cnt / total) for cnt in counter.values() if cnt > 0)
    max_entropy = math.log2(unique)
    return round(entropy / max_entropy, 4) if max_entropy > 0 else 0.0


def analyze_stylometry(
    normalized_text: str,
    normalized_tokens: list[str],
    sentences: list[dict],
) -> dict:
    """Extract measurable stylometric features across Bangla, English, and Mixed text."""
    word_count = len(normalized_tokens)
    char_count = len(normalized_text)
    scale_per_100_words = (100.0 / word_count) if word_count > 0 else 0.0

    # 1. Punctuation distribution
    punct_counts = {
        "comma": normalized_text.count(","),
        "period": normalized_text.count("."),
        "bangla_danda": normalized_text.count("।") + normalized_text.count("॥"),
        "question": normalized_text.count("?"),
        "exclamation": normalized_text.count("!"),
        "semicolon_colon": normalized_text.count(";") + normalized_text.count(":"),
        "dash_hyphen": (
            normalized_text.count("—")
            + normalized_text.count("–")
            + normalized_text.count("-")
        ),
        "quotes": sum(normalized_text.count(q) for q in ('"', "'", "“", "”", "‘", "’")),
        "parentheses": sum(normalized_text.count(p) for p in ("(", ")", "[", "]")),
    }
    total_punct = sum(punct_counts.values())
    punct_per_100_words = {
        key: round(val * scale_per_100_words, 3) for key, val in punct_counts.items()
    }
    punctuation_density = round(total_punct / max(word_count, 1), 4)
    punctuation_char_ratio = round(total_punct / max(char_count, 1), 4)

    # 2. Function word frequency (Bangla + English supported lists)
    fn_matches = 0
    supported_tokens = 0
    for tok in normalized_tokens:
        script = classify_token_script(tok)
        if script == "english":
            supported_tokens += 1
            if tok in ENGLISH_FUNCTION_WORDS:
                fn_matches += 1
        elif script == "bangla":
            supported_tokens += 1
            if tok in BANGLA_FUNCTION_WORDS:
                fn_matches += 1

    function_word_ratio = (
        round(fn_matches / supported_tokens, 4) if supported_tokens > 0 else 0.0
    )

    # 3. Sentence beginning and ending patterns
    openings: list[str] = []
    endings: list[str] = []
    transition_starter_count = 0
    declarative_count = 0
    interrogative_count = 0
    exclamatory_count = 0

    for sent in sentences:
        s_text = sent["text"].strip()
        if not s_text:
            continue
        if s_text.endswith("?") or s_text.endswith('?"') or s_text.endswith("?'"):
            interrogative_count += 1
        elif s_text.endswith("!") or s_text.endswith('!"') or s_text.endswith("!'"):
            exclamatory_count += 1
        else:
            declarative_count += 1

        s_tokens = [
            normalize_token_for_frequency(t) for t in extract_lexical_tokens(s_text)
        ]
        if s_tokens:
            first_tok = s_tokens[0]
            last_tok = s_tokens[-1]
            openings.append(first_tok)
            endings.append(last_tok)
            if (
                first_tok in ENGLISH_TRANSITION_STARTERS
                or first_tok in BANGLA_TRANSITION_STARTERS
            ):
                transition_starter_count += 1

    sent_total = len(openings)
    opening_counter = Counter(openings)
    ending_counter = Counter(endings)

    unique_opening_ratio = (
        round(len(opening_counter) / sent_total, 4) if sent_total > 0 else 1.0
    )
    repeated_opening_ratio = round(1.0 - unique_opening_ratio, 4)
    unique_ending_ratio = (
        round(len(ending_counter) / sent_total, 4) if sent_total > 0 else 1.0
    )
    repeated_ending_ratio = round(1.0 - unique_ending_ratio, 4)
    transition_starter_ratio = (
        round(transition_starter_count / sent_total, 4) if sent_total > 0 else 0.0
    )

    top_openings = [
        {"token": tok, "count": cnt}
        for tok, cnt in opening_counter.most_common(5)
        if cnt >= 2
    ]
    top_endings = [
        {"token": tok, "count": cnt}
        for tok, cnt in ending_counter.most_common(5)
        if cnt >= 2
    ]

    # 4. Character n-grams (3-grams on non-newline collapsed text) & Word bigrams
    compact = " ".join(normalized_text.split())
    char_trigrams = (
        Counter(compact[i : i + 3] for i in range(len(compact) - 2))
        if len(compact) >= 3
        else Counter()
    )
    word_bigrams = (
        Counter(
            f"{normalized_tokens[i]} {normalized_tokens[i + 1]}"
            for i in range(len(normalized_tokens) - 1)
        )
        if len(normalized_tokens) >= 2
        else Counter()
    )

    char_trigram_diversity = (
        round(len(char_trigrams) / sum(char_trigrams.values()), 4)
        if char_trigrams
        else 0.0
    )
    char_trigram_entropy = _shannon_entropy_normalized(char_trigrams)
    word_bigram_diversity = (
        round(len(word_bigrams) / sum(word_bigrams.values()), 4)
        if word_bigrams
        else 0.0
    )

    return {
        "punctuation_counts": punct_counts,
        "punctuation_per_100_words": punct_per_100_words,
        "punctuation_density": punctuation_density,
        "punctuation_char_ratio": punctuation_char_ratio,
        "function_word_count": fn_matches,
        "function_word_ratio": function_word_ratio,
        "sentence_openings": {
            "unique_opening_ratio": unique_opening_ratio,
            "repeated_opening_ratio": repeated_opening_ratio,
            "transition_starter_count": transition_starter_count,
            "transition_starter_ratio": transition_starter_ratio,
            "repeated_starters": top_openings,
        },
        "sentence_endings": {
            "unique_ending_ratio": unique_ending_ratio,
            "repeated_ending_ratio": repeated_ending_ratio,
            "declarative_ratio": round(declarative_count / max(len(sentences), 1), 4),
            "interrogative_ratio": round(interrogative_count / max(len(sentences), 1), 4),
            "exclamatory_ratio": round(exclamatory_count / max(len(sentences), 1), 4),
            "repeated_endings": top_endings,
        },
        "ngram_profile": {
            "unique_char_trigrams": len(char_trigrams),
            "char_trigram_diversity": char_trigram_diversity,
            "char_trigram_entropy": char_trigram_entropy,
            "unique_word_bigrams": len(word_bigrams),
            "word_bigram_diversity": word_bigram_diversity,
        },
    }
