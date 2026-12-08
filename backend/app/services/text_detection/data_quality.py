"""Phase 7.1 data quality, provenance validation, deduplication, and anti-leakage audit utilities."""

from collections import Counter
from datetime import date
import hashlib
import statistics
from typing import Any

from app.services.text_detection.language_detector import detect_language
from app.services.text_detection.text_preprocessor import (
    extract_lexical_tokens,
    normalize_text_nfc,
)

APPROVED_DATASET_LICENSES: frozenset[str] = frozenset(
    {
        "mit",
        "apache-2.0",
        "cc-by-4.0",
        "cc-by-sa-4.0",
        "cc0-1.0",
        "public-domain",
        "institutional_written_consent",
        "institutional_consent",
    }
)

ALLOWED_PROVENANCE_LABELS: frozenset[str] = frozenset(
    {
        "human_written",
        "ai_generated",
        "ai_assisted_or_edited",
    }
)

BINARY_TRAINING_LABELS: dict[str, int] = {
    "human_written": 0,
    "ai_generated": 1,
}


def compact_normalized_text(raw_text: str) -> str:
    """Return NFC-normalized, lowercase, single-space collapsed text for duplicate hashing."""
    nfc = normalize_text_nfc(raw_text or "")
    return " ".join(nfc.lower().split())


def text_fingerprint_sha256(raw_text: str) -> str:
    """Compute SHA-256 fingerprint of compact normalized text."""
    compact = compact_normalized_text(raw_text)
    return hashlib.sha256(compact.encode("utf-8")).hexdigest()


def char_4gram_shingles(raw_text: str) -> set[str]:
    """Build character 4-gram set on compact normalized text."""
    compact = compact_normalized_text(raw_text)
    if not compact:
        return set()
    if len(compact) < 4:
        return {compact}
    return {compact[i : i + 4] for i in range(len(compact) - 3)}


def is_valid_iso_date(value: str | None) -> bool:
    """Return True when `value` is a valid `YYYY-MM-DD` ISO date string."""
    if not value or not value.strip():
        return False
    cleaned = value.strip()
    if len(cleaned) != 10:
        return False
    try:
        date.fromisoformat(cleaned)
        return True
    except ValueError:
        return False


def is_approved_license(license_str: str | None) -> bool:
    """Check whether `license_str` belongs to TrustMatrix AI's approved permissive license set."""
    if not license_str:
        return False
    normalized = license_str.strip().lower().replace(" ", "-")
    return normalized in APPROVED_DATASET_LICENSES


def classify_length_bucket(word_count: int) -> str:
    """Categorize passage word count into short, medium, or long evaluation buckets."""
    if word_count <= 60:
        return "short_15_60w"
    if word_count <= 150:
        return "medium_61_150w"
    return "long_151w_plus"


def _quantiles_summary(values: list[int]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "min": 0, "p25": 0, "median": 0, "mean": 0.0, "p75": 0, "max": 0}
    ordered = sorted(values)
    n = len(ordered)

    def _pct(p: float) -> int:
        idx = min(n - 1, max(0, int(round((n - 1) * p))))
        return int(ordered[idx])

    return {
        "count": n,
        "min": int(ordered[0]),
        "p25": _pct(0.25),
        "median": int(statistics.median(ordered)),
        "mean": round(float(statistics.mean(ordered)), 2),
        "p75": _pct(0.75),
        "max": int(ordered[-1]),
    }


def deduplicate_and_filter_conflicts(
    rows: list[dict[str, Any]],
    *,
    jaccard_threshold: float = 0.85,
) -> dict[str, Any]:
    """Remove exact duplicates, near-duplicates, and cross-label collisions safely.

    If identical or near-identical text appears with conflicting ground-truth labels
    (`human_written` vs `ai_generated`), BOTH conflicting samples are quarantined so
    ambiguous labels never poison training or evaluation.
    """
    if not 0 < jaccard_threshold <= 1:
        raise ValueError("jaccard_threshold must be in (0, 1].")
    # Build connected components, including every exact bucket. Greedy first-match
    # deduplication misses A~B~C chains and can retain a contradictory label.
    by_hash: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        fp = text_fingerprint_sha256(row["normalized_text"])
        row["text_sha256"] = fp
        by_hash.setdefault(fp, []).append(row)
    buckets = list(by_hash.values())
    shingles = [char_4gram_shingles(bucket[0]["normalized_text"]) for bucket in buckets]
    parents = list(range(len(buckets)))

    def root(i: int) -> int:
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    order = sorted(range(len(buckets)), key=lambda i: len(shingles[i]))
    for pos, i in enumerate(order):
        left = shingles[i]
        if not left:
            continue
        for j in order[pos + 1:]:
            right = shingles[j]
            if len(left) / len(right) < jaccard_threshold:
                break
            overlap = len(left & right)
            union = len(left) + len(right) - overlap
            if union and overlap / union >= jaccard_threshold:
                parents[root(j)] = root(i)

    components: dict[int, list[int]] = {}
    for i in range(len(buckets)):
        components.setdefault(root(i), []).append(i)
    clean_rows: list[dict[str, Any]] = []
    exact_removed = near_removed = conflicts_removed = 0
    for indices in components.values():
        members = [row for i in indices for row in buckets[i]]
        if len({row["label"] for row in members}) > 1:
            conflicts_removed += len(members)
            continue
        clean_rows.append(members[0])
        exact_removed += sum(len(buckets[i]) - 1 for i in indices)
        near_removed += len(indices) - 1
    return {
        "clean_rows": clean_rows,
        "exact_duplicates_removed": exact_removed,
        "near_duplicates_removed": near_removed,
        "cross_label_conflicts_removed": conflicts_removed,
    }


def verify_split_disjointness(
    train_rows: list[dict[str, Any]],
    val_rows: list[dict[str, Any]],
    test_rows: list[dict[str, Any]],
    *,
    jaccard_threshold: float = 0.85,
    enforce_group_disjointness: bool = True,
) -> dict[str, Any]:
    """Verify all three split pairs, including training versus calibration data."""
    if not 0 < jaccard_threshold <= 1:
        raise ValueError("jaccard_threshold must be in (0, 1].")
    split_rows = {"train": train_rows, "validation": val_rows, "test": test_rows}
    prepared = {
        name: [(r, text_fingerprint_sha256(r["normalized_text"]),
                char_4gram_shingles(r["normalized_text"])) for r in records]
        for name, records in split_rows.items()
    }
    pairwise: dict[str, Any] = {}
    all_ids: set[str] = set()
    all_groups: set[str] = set()
    all_exact: set[str] = set()
    all_near: list[dict[str, Any]] = []
    missing_groups = sorted(r["text_id"] for records in split_rows.values()
                            for r in records if not r.get("group_key"))
    for left_name, right_name in (("train", "validation"), ("train", "test"), ("validation", "test")):
        left, right = prepared[left_name], prepared[right_name]
        ids = {r["text_id"] for r, _, _ in left} & {r["text_id"] for r, _, _ in right}
        groups = {r["group_key"] for r, _, _ in left if r.get("group_key")} & {
            r["group_key"] for r, _, _ in right if r.get("group_key")}
        hashes = {fp for _, fp, _ in left}
        exact = {r["text_id"] for r, fp, _ in right if fp in hashes}
        near = []
        for right_row, _, right_shingles in right:
            for left_row, _, left_shingles in left:
                n, m = len(right_shingles), len(left_shingles)
                if not n or not m or min(n, m) / max(n, m) < jaccard_threshold:
                    continue
                overlap = len(right_shingles & left_shingles)
                similarity = overlap / (n + m - overlap)
                if similarity >= jaccard_threshold:
                    near.append({"test_text_id": right_row["text_id"],
                                 "train_or_val_text_id": left_row["text_id"],
                                 "left_split": left_name, "right_split": right_name,
                                 "jaccard_similarity": round(similarity, 4)})
                    break
        passed = not (ids or exact or near or (enforce_group_disjointness and groups))
        pairwise[f"{left_name}_vs_{right_name}"] = {
            "passed": passed, "leaked_text_ids": sorted(ids),
            "shared_author_groups": sorted(groups), "exact_text_leaks": sorted(exact),
            "near_duplicate_leaks": near,
        }
        all_ids.update(ids)
        all_groups.update(groups)
        all_exact.update(exact)
        all_near.extend(near)
    return {
        "passed": all(pair["passed"] for pair in pairwise.values())
                  and not (enforce_group_disjointness and missing_groups),
        "leaked_text_ids": sorted(all_ids),
        "shared_author_groups": sorted(all_groups),
        "exact_text_leaks": sorted(all_exact),
        "near_duplicate_leaks": all_near,
        "missing_group_text_ids": missing_groups,
        "pairwise": pairwise,
    }


def compute_distribution_analytics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute length, topic/domain, source, generator, and author-group distributions."""
    by_label = Counter(r["label"] for r in rows)
    by_source = Counter(r["source"] for r in rows)
    by_domain = Counter(r.get("domain") or "unspecified" for r in rows)
    by_generator = Counter(r.get("generation_method") or "unspecified" for r in rows)
    by_length_bucket = Counter(classify_length_bucket(int(r["word_count"])) for r in rows)
    by_license = Counter(r["license"] for r in rows)

    domain_class_balance: dict[str, dict[str, Any]] = {}
    confounded_domains: list[str] = []
    for dom in sorted(by_domain.keys()):
        dom_rows = [r for r in rows if (r.get("domain") or "unspecified") == dom]
        hum = sum(1 for r in dom_rows if r["label"] == "human_written")
        ai = sum(1 for r in dom_rows if r["label"] == "ai_generated")
        total_bin = hum + ai
        if total_bin >= 5 and (hum == 0 or ai == 0):
            confounded_domains.append(dom)
        domain_class_balance[dom] = {
            "total": len(dom_rows),
            "human_written": hum,
            "ai_generated": ai,
            "human_ratio": round(hum / total_bin, 4) if total_bin > 0 else None,
        }

    human_words = [int(r["word_count"]) for r in rows if r["label"] == "human_written"]
    ai_words = [int(r["word_count"]) for r in rows if r["label"] == "ai_generated"]
    all_words = [int(r["word_count"]) for r in rows]

    unique_groups = {r["group_key"] for r in rows if r.get("group_key")}
    human_groups = {
        r["group_key"]
        for r in rows
        if r["label"] == "human_written" and r.get("group_key")
    }
    ai_groups = {
        r["group_key"]
        for r in rows
        if r["label"] == "ai_generated" and r.get("group_key")
    }

    return {
        "total_samples": len(rows),
        "label_distribution": dict(by_label),
        "license_distribution": dict(by_license),
        "source_distribution": dict(by_source),
        "topic_domain_distribution": dict(by_domain),
        "domain_class_balance": domain_class_balance,
        "single_class_confounded_domains": confounded_domains,
        "generation_method_distribution": dict(by_generator),
        "length_bucket_distribution": dict(by_length_bucket),
        "word_length_quantiles": {
            "overall": _quantiles_summary(all_words),
            "human_written": _quantiles_summary(human_words),
            "ai_generated": _quantiles_summary(ai_words),
        },
        "author_source_groups": {
            "total_unique_groups": len(unique_groups),
            "human_unique_groups": len(human_groups),
            "ai_unique_groups": len(ai_groups),
        },
    }


def audit_raw_csv_records(
    raw_records: list[dict[str, str]],
    *,
    min_words: int = 15,
    jaccard_threshold: float = 0.85,
    require_collection_date: bool = True,
    enforce_language_match: bool = True,
) -> dict[str, Any]:
    """Run complete Task 4 quality audit on raw CSV rows and return clean rows + rejection counts."""
    rejection_counts: Counter[str] = Counter()
    seen_ids: set[str] = set()
    validated_rows: list[dict[str, Any]] = []
    provenance_only_assisted: list[dict[str, Any]] = []

    for raw in raw_records:
        text_id = (raw.get("text_id") or "").strip()
        raw_text = raw.get("text") or ""
        declared_lang = (raw.get("language") or "").strip().lower()
        label = (raw.get("label") or "").strip().lower()
        source = (raw.get("source") or "").strip()
        domain = (raw.get("domain") or "").strip()
        gen_method = (raw.get("generation_method") or "").strip()
        license_val = (raw.get("license") or "").strip()
        author_group = (raw.get("author_group") or "").strip()
        collection_date = (raw.get("collection_date") or "").strip()

        if not text_id or text_id.startswith("TEMPLATE_") or source == "TEMPLATE_EXAMPLE_ONLY":
            rejection_counts["template_or_missing_id"] += 1
            continue
        if text_id in seen_ids:
            rejection_counts["duplicate_text_id"] += 1
            continue
        seen_ids.add(text_id)

        if not raw_text.strip():
            rejection_counts["empty_text"] += 1
            continue

        if label not in ALLOWED_PROVENANCE_LABELS:
            rejection_counts["invalid_label"] += 1
            continue

        if not source or not domain or not gen_method or not author_group:
            rejection_counts["missing_provenance_fields"] += 1
            continue

        if raw.get("provenance_status") and raw["provenance_status"] != "verified":
            rejection_counts["unverified_provenance"] += 1
            continue
        if raw.get("grouping_basis") in {"missing", "unverified", "row_index"}:
            rejection_counts["unverified_grouping"] += 1
            continue

        if not is_approved_license(license_val):
            rejection_counts["unapproved_or_missing_license"] += 1
            continue

        if require_collection_date and not is_valid_iso_date(collection_date):
            rejection_counts["invalid_or_missing_collection_date"] += 1
            continue

        if declared_lang not in {"english", "bangla", "mixed"}:
            rejection_counts["unsupported_declared_language"] += 1
            continue

        normalized = normalize_text_nfc(raw_text)
        words = extract_lexical_tokens(normalized)
        if len(words) < min_words:
            rejection_counts["below_min_word_count"] += 1
            continue

        detected_lang_info = detect_language(normalized)
        detected_lang = detected_lang_info["language"]
        if enforce_language_match and detected_lang != declared_lang:
            rejection_counts["script_language_mismatch"] += 1
            continue

        record = {
            "raw_csv": dict(raw),
            "text_id": text_id,
            "normalized_text": normalized,
            "text_sha256": text_fingerprint_sha256(normalized),
            "word_count": len(words),
            "language": declared_lang,
            "detected_language": detected_lang,
            "label": label,
            "binary_label": BINARY_TRAINING_LABELS.get(label),
            "source": source,
            "domain": domain or "unspecified",
            "generation_method": gen_method,
            "license": license_val,
            "group_key": author_group,
            "collection_date": collection_date or None,
        }

        if label == "ai_assisted_or_edited":
            provenance_only_assisted.append(record)
        else:
            validated_rows.append(record)

    per_language_clean: dict[str, list[dict[str, Any]]] = {}
    dedup_stats_by_lang: dict[str, dict[str, int]] = {}
    analytics_by_lang: dict[str, Any] = {}

    for lang in ("english", "bangla", "mixed"):
        lang_candidates = [r for r in validated_rows if r["language"] == lang]
        dedup_res = deduplicate_and_filter_conflicts(
            lang_candidates, jaccard_threshold=jaccard_threshold
        )
        clean_lang = dedup_res["clean_rows"]
        per_language_clean[lang] = clean_lang
        dedup_stats_by_lang[lang] = {
            "input_validated_count": len(lang_candidates),
            "clean_retained_count": len(clean_lang),
            "exact_duplicates_removed": dedup_res["exact_duplicates_removed"],
            "near_duplicates_removed": dedup_res["near_duplicates_removed"],
            "cross_label_conflicts_removed": dedup_res["cross_label_conflicts_removed"],
        }
        analytics_by_lang[lang] = compute_distribution_analytics(clean_lang)

    all_clean = (
        per_language_clean["english"]
        + per_language_clean["bangla"]
        + per_language_clean["mixed"]
    )

    return {
        "raw_input_count": len(raw_records),
        "clean_binary_rows": all_clean,
        "per_language_clean_rows": per_language_clean,
        "provenance_only_ai_assisted_count": len(provenance_only_assisted),
        "rejection_counts": dict(rejection_counts),
        "deduplication_by_language": dedup_stats_by_lang,
        "distributions_by_language": analytics_by_lang,
        "overall_distributions": compute_distribution_analytics(all_clean),
    }
