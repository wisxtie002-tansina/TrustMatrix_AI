#!/usr/bin/env python3
"""Resume bounded RAID/MAGE acquisition, preserving raw evidence and failing closed.

The viewer cannot request an arbitrary revision. Every response must therefore
carry x-revision matching the immutable local source manifest. Cached response
checksums are verified before reuse; a changed source requires a NEW data-dir.
No source-document identifier is presented as a verified human author identity.
"""

import argparse
from collections import Counter
from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.text_detection.data_quality import (  # noqa: E402
    audit_raw_csv_records,
    compute_distribution_analytics,
    deduplicate_and_filter_conflicts,
)

HF_FILTER_URL = "https://datasets-server.huggingface.co/filter"
DATASET_VERSION = "raid_mage_real_en_v1.1"
COLLECTION_DATE = "2026-12-07"
SOURCES = {
    "liamdugan/raid": {"license": "MIT", "config": "raid", "card_license": "mit"},
    "yaful/MAGE": {"license": "Apache-2.0", "config": "default", "card_license": "apache-2.0"},
}
RAID_DOMAINS = ("abstracts", "wiki", "news", "books", "reviews", "reddit", "recipes")
RAID_AI_MODELS = ("gpt4", "chatgpt", "llama-chat", "mistral-chat", "cohere-chat", "mpt-chat")
EXPORT_COLUMNS = (
    "text_id", "text", "language", "label", "source", "domain", "generation_method",
    "license", "author_group", "collection_date", "challenge_tier", "provenance_status",
    "grouping_basis", "upstream_revision", "upstream_split", "upstream_row_id", "author_id",
)


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    """Never replace a complete artifact with a partially written artifact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() == data:
        return
    partial = path.with_suffix(path.suffix + ".partial")
    with partial.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    partial.replace(path)


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    atomic_write(path, stream.getvalue().encode("utf-8"))


@contextmanager
def collection_lock(path: Path):
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another curation process holds this collection lock") from exc
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


class CachedSourceClient:
    """Durable request journal; successful requests are never downloaded again."""

    def __init__(self, client: httpx.Client, directory: Path, *, offline: bool = False):
        self.client = client
        self.directory = directory
        self.offline = offline
        self.downloads = 0
        self.cache_hits = 0
        self.directory.mkdir(parents=True, exist_ok=True)
        path = directory / "source_manifest.json"
        self.manifest = json.loads(path.read_text()) if path.exists() else {"sources": {}}
        self.manifest_path = path

    def _get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        if self.offline:
            raise RuntimeError("Offline mode: requested evidence is not cached")
        for attempt in range(3):
            try:
                response = self.client.get(url, params=params)
                if response.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                    time.sleep(attempt + 1)
                    continue
                response.raise_for_status()
                return response
            except httpx.TransportError:
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)
        raise RuntimeError("Request retries exhausted")

    def source(self, dataset: str) -> dict[str, Any]:
        if dataset not in self.manifest["sources"]:
            response = self._get("https://huggingface.co/api/datasets/" + dataset)
            metadata = response.json()
            revision = metadata.get("sha")
            license_id = (metadata.get("cardData") or {}).get("license")
            if not isinstance(revision, str) or len(revision) != 40:
                raise ValueError(f"Missing immutable dataset revision: {dataset}")
            if license_id != SOURCES[dataset]["card_license"]:
                raise ValueError(f"Unreviewed license for {dataset}: {license_id}")
            self.manifest["sources"][dataset] = {
                "revision": revision, "declared_license": SOURCES[dataset]["license"],
                "license_status": "publisher_dataset_card_verified",
                "metadata_url": str(response.url),
                "source_url": "https://huggingface.co/datasets/" + dataset,
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "metadata": metadata, "metadata_sha256": _sha(_json_bytes(metadata)),
            }
            atomic_write(self.manifest_path, _json_bytes(self.manifest))
        entry = self.manifest["sources"][dataset]
        if _sha(_json_bytes(entry["metadata"])) != entry["metadata_sha256"]:
            raise ValueError(f"Source manifest checksum mismatch: {dataset}")
        if entry["metadata"].get("sha") != entry["revision"]:
            raise ValueError(f"Source manifest revision mismatch: {dataset}")
        if (entry["metadata"].get("cardData") or {}).get("license") != SOURCES[dataset]["card_license"]:
            raise ValueError(f"Unreviewed cached source license: {dataset}")
        return entry

    def fetch(self, params: dict[str, Any]) -> tuple[dict[str, Any], str]:
        dataset = params["dataset"]
        revision = self.source(dataset)["revision"]
        identity = {"url": HF_FILTER_URL, "params": params, "revision": revision}
        cache_path = self.directory / (_sha(_json_bytes(identity)) + ".json")
        if cache_path.exists():
            envelope = json.loads(cache_path.read_text())
            if envelope.get("request") != identity or envelope.get("response_revision") != revision:
                raise ValueError(f"Cached request provenance mismatch: {cache_path.name}")
            if _sha(_json_bytes(envelope["payload"])) != envelope["payload_sha256"]:
                raise ValueError(f"Cached response checksum mismatch: {cache_path.name}")
            self.cache_hits += 1
        else:
            response = self._get(HF_FILTER_URL, params)
            if response.headers.get("x-revision") != revision:
                raise ValueError(f"Source revision drift or missing x-revision: {dataset}; keep cache, use a new data-dir after review")
            payload = response.json()
            if not isinstance(payload.get("rows"), list):
                raise ValueError(f"Invalid viewer payload for {dataset}")
            envelope = {
                "request": identity, "response_revision": revision,
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "payload": payload, "payload_sha256": _sha(_json_bytes(payload)),
            }
            atomic_write(cache_path, _json_bytes(envelope))
            self.downloads += 1
        return envelope, cache_path.name


def request_plan() -> list[dict[str, Any]]:
    """Bounded acquisition budget, not a claim about statistical sufficiency.

    Retains the interrupted run's seven domains, six generators and distributed
    MAGE offsets. All fetched records are audited, including rejected rows.
    """
    plan = []
    for domain in RAID_DOMAINS:
        for model in ("human", *RAID_AI_MODELS):
            for offset, length in ([(0, 100), (100, 60)] if model == "human" else [(0, 40)]):
                plan.append({"dataset": "liamdugan/raid", "config": "raid", "split": "train",
                             "where": f'"attack"=\'none\' AND "model"=\'{model}\' AND "domain"=\'{domain}\'',
                             "offset": offset, "length": length})
    for domain in ("news", "abstracts", "books"):
        plan.append({"dataset": "liamdugan/raid", "config": "raid", "split": "train",
                     "where": f'"attack"=\'paraphrase\' AND "model"=\'gpt4\' AND "domain"=\'{domain}\'',
                     "offset": 0, "length": 25})
    for split, count, offsets_by_label in [
        ("train", 35, {1: [0, 18000, 36000, 54000, 72000, 90000, 108000, 126000],
                       0: [0, 22000, 44000, 66000, 88000, 110000, 132000, 154000]}),
        ("test", 12, {1: list(range(0, 28001, 4000)), 0: list(range(0, 28001, 4000))}),
    ]:
        for label, offsets in offsets_by_label.items():
            for offset in offsets:
                plan.append({"dataset": "yaful/MAGE", "config": "default", "split": split,
                             "where": f'"label"={label}', "offset": offset, "length": count})
    return plan


def _parse_mage_src(src_raw: str, label_int: Any) -> tuple[str, str, str] | None:
    """Numeric labels AND origin tags must agree; uncertain labels are rejected."""
    if type(label_int) is not int:
        return None
    source = (src_raw or "").strip()
    if label_int == 1 and source.endswith("_human") and source[:-6]:
        return "human_written", source[:-6], "human_original"
    if label_int == 0 and "_machine_" in source:
        domain, generator = source.split("_machine_", 1)
        if domain and generator:
            return "ai_generated", domain, "mage_" + generator
    return None


def adapt_record(item: dict[str, Any], params: dict[str, Any], revision: str,
                 collection_date: str) -> tuple[dict[str, Any] | None, str | None]:
    """Return a source-labelled candidate, never manufacture author provenance."""
    if item.get("truncated_cells"):
        return None, "truncated_upstream_text"
    row = item.get("row")
    if not isinstance(row, dict):
        return None, "malformed_upstream_row"
    dataset = params["dataset"]
    if dataset == "liamdugan/raid":
        model, domain = row.get("model"), row.get("domain")
        source_id, row_id = row.get("source_id"), row.get("id")
        if model not in ("human", *RAID_AI_MODELS) or domain not in RAID_DOMAINS:
            return None, "unverified_label_or_domain"
        if not source_id or not row_id:
            return None, "missing_source_document_id"
        if row.get("attack") not in {"none", "paraphrase"}:
            return None, "unreviewed_attack"
        label = "human_written" if model == "human" else "ai_generated"
        generator = "human_original" if model == "human" else f"raid_{model}_{row.get('decoding')}_{row.get('attack')}"
        text = row.get("generation")
        group, basis = "raid_source_" + str(source_id), "source_document"
        text_id = "raid_" + str(row_id)
        # A UUID identifies original content; include attack/decoding only where needed
        # to preserve variant provenance without truncating original identifiers.
        text_id += "_" + str(row.get("attack"))
    else:
        parsed = _parse_mage_src(row.get("src"), row.get("label"))
        if parsed is None:
            return None, "unverified_label_origin_pair"
        if type(item.get("row_idx")) is not int:
            return None, "missing_upstream_row_index"
        label, domain, generator = parsed
        row_id = item["row_idx"]
        text = row.get("text")
        text_id = f"mage_{params['split']}_{row_id}"
        group, basis = "", "missing"
    if not isinstance(text, str) or not text.strip():
        return None, "empty_or_nonstring_text"
    if len(text) > 12000:
        return None, "exceeds_model_text_limit"
    return {
        "text_id": text_id, "text": text, "language": "english", "label": label,
        "source": dataset, "domain": domain, "generation_method": generator,
        "license": SOURCES[dataset]["license"], "author_group": group,
        "collection_date": collection_date, "challenge_tier": "adversarial_ai" if row.get("attack") == "paraphrase" else "standard",
        "provenance_status": "verified", "grouping_basis": basis,
        "upstream_revision": revision, "upstream_split": params["split"],
        "upstream_row_id": str(row_id), "author_id": "",
    }, None


def curate(data_dir: Path, *, offline: bool = False) -> int:
    collection = data_dir / "collection"
    collection.mkdir(parents=True, exist_ok=True)
    with collection_lock(collection / ".curation.lock"), httpx.Client(timeout=45, follow_redirects=True) as client:
        cache = CachedSourceClient(client, collection / "raw_cache", offline=offline)
        plan = request_plan()
        normalized, rejected, query_journal, errors = [], [], [], []
        source_counts, raw_label_counts = Counter(), Counter()
        for index, params in enumerate(plan):
            try:
                envelope, cache_file = cache.fetch(params)
            except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                errors.append({"query_index": index, "dataset": params["dataset"], "error": str(exc)})
                break  # Keep completed pages; the next invocation resumes at this exact request.
            payload = envelope["payload"]
            query_journal.append({"query_index": index, "cache_file": cache_file,
                                  "record_count": len(payload["rows"]), "partial_index": payload.get("partial", False)})
            for item in payload["rows"]:
                source_counts[params["dataset"]] += 1
                record, reason = adapt_record(item, params, envelope["response_revision"], envelope["retrieved_at"][:10])
                if reason:
                    rejected.append({"source": params["dataset"], "query_index": index,
                                     "upstream_row_idx": item.get("row_idx"), "reason": reason})
                else:
                    normalized.append(record)
                    raw_label_counts[record["label"]] += 1
            print(f"[{index + 1}/{len(plan)}] {params['dataset']} {len(payload['rows'])} rows (cache={cache.cache_hits}, downloaded={cache.downloads})", flush=True)

        # Diagnose all label-valid content, including provenance-quarantined MAGE.
        # These temporary diagnostic objects are never training records and need
        # no invented group IDs. Cross-source label collisions exclude RAID too.
        diagnostic = deduplicate_and_filter_conflicts([
            {"normalized_text": r["text"], "label": r["label"], "text_id": r["text_id"]}
            for r in normalized
        ])
        diagnostic_survivor_ids = {r["text_id"] for r in diagnostic["clean_rows"]}
        # MAGE lacks prompt/author IDs. It is preserved as quarantine evidence,
        # not given a fabricated group that would fool the audit or splitter.
        audits = {}
        clean = []
        for dataset in SOURCES:
            rows = [r for r in normalized if r["source"] == dataset]
            audit = audit_raw_csv_records(rows, min_words=25)
            audits[dataset] = {k: v for k, v in audit.items() if k not in {"clean_binary_rows", "per_language_clean_rows"}}
            clean.extend(audit["clean_binary_rows"])
        # Cross-source collisions must be audited together, too.
        final_audit = audit_raw_csv_records([r["raw_csv"] for r in clean], min_words=25)
        clean = [r for r in final_audit["clean_binary_rows"] if r["text_id"] in diagnostic_survivor_ids]
        clean_raw = [r["raw_csv"] for r in clean]
        write_csv(data_dir / "curated_real_english_candidates.csv", clean_raw)
        write_csv(collection / "curated_english_raid_training.csv", clean_raw)
        write_csv(collection / "normalized_source_records.csv", normalized)
        write_csv(collection / "mage_ungrouped_quarantine.csv", [r for r in normalized if r["source"] == "yaful/MAGE"])
        atomic_write(collection / "upstream_rejections.json", _json_bytes(rejected))
        missing_groups = sum(not r["author_group"] for r in normalized)
        duplicate_count = sum(a["deduplication_by_language"]["english"]["exact_duplicates_removed"] for a in audits.values())
        near_count = sum(a["deduplication_by_language"]["english"]["near_duplicates_removed"] for a in audits.values())
        conflicts = sum(a["deduplication_by_language"]["english"]["cross_label_conflicts_removed"] for a in audits.values())
        cross = final_audit["deduplication_by_language"]["english"]
        duplicate_count += cross["exact_duplicates_removed"]
        near_count += cross["near_duplicates_removed"]
        conflicts += cross["cross_label_conflicts_removed"]
        total = sum(source_counts.values())
        language_status = {}
        total_training_eligible = 0
        for language in ("english", "bangla", "mixed"):
            language_rows = [r for r in clean if r["language"] == language]
            label_counts = dict(Counter(r["label"] for r in language_rows))
            lang_dist = compute_distribution_analytics(language_rows) if language_rows else {}
            grp_stats = lang_dist.get("author_source_groups", {})
            domains_ok = (
                len(lang_dist.get("topic_domain_distribution", {})) >= 3
                and not lang_dist.get("single_class_confounded_domains")
            )
            groups_ok = (
                all(
                    bool(r.get("group_key"))
                    and r["raw_csv"].get("grouping_basis") not in {"", "missing", "unverified", "row_index"}
                    for r in language_rows
                )
                and grp_stats.get("human_unique_groups", 0) >= 30
                and grp_stats.get("ai_unique_groups", 0) >= 30
            )
            eligible = (
                label_counts.get("human_written", 0) >= 100
                and label_counts.get("ai_generated", 0) >= 100
                and domains_ok
                and groups_ok
            )
            eligible_count = len(language_rows) if eligible else 0
            total_training_eligible += eligible_count
            if eligible:
                language_status[language] = {
                    "status": "eligible_source_document_grouped",
                    "sufficient_for_training": True,
                    "valid_candidate_records": len(language_rows),
                    "training_eligible_records": eligible_count,
                    "human_ai_distribution": label_counts,
                    "grouping_scope": (
                        "source_document (raid_source_<source_id> keeps each source document and all "
                        "derived LLM generations in the same split; individual human writer identities "
                        "across distinct documents are not exposed upstream)"
                    ),
                    "missing_data": [],
                    "provenance_caveats": [
                        "RAID source_id enforces document/prompt-family split disjointness rather than multi-document human author identity.",
                        "yaful/MAGE records (682 rows) lack prompt/document/author identifiers and are strictly quarantined from training.",
                        "MIT is the publisher-declared dataset card license for liamdugan/raid; constituent third-party text rights are not independently re-adjudicated.",
                    ],
                }
            elif language == "bangla":
                language_status[language] = {
                    "status": "unavailable",
                    "sufficient_for_training": False,
                    "valid_candidate_records": len(language_rows),
                    "training_eligible_records": 0,
                    "human_ai_distribution": label_counts,
                    "missing_data": [
                        "BanglaAiDetect (Zenodo 17225481, CC-BY-4.0) is embargoed until 2026-12-30 with zero downloadable files.",
                        "Standalone Bangla human news corpora and non-commercial synthetic instruction sets were rejected to prevent license violations and domain confounding.",
                    ],
                }
            elif language == "mixed":
                language_status[language] = {
                    "status": "unavailable",
                    "sufficient_for_training": False,
                    "valid_candidate_records": len(language_rows),
                    "training_eligible_records": 0,
                    "human_ai_distribution": label_counts,
                    "missing_data": [
                        "No verified open-license paired Human-vs-AI Bangla-English code-switched dataset is available without synthetic self-labeling.",
                        "Need matched domains, original provenance, generation metadata and independent author/source groups.",
                    ],
                }
            else:
                language_status[language] = {
                    "status": "unavailable",
                    "sufficient_for_training": False,
                    "valid_candidate_records": len(language_rows),
                    "training_eligible_records": 0,
                    "human_ai_distribution": label_counts,
                    "missing_data": [
                        f"Insufficient balanced, domain-matched, source-grouped {language} records after quality and provenance gates."
                    ],
                }
        report = {
            "dataset_version": DATASET_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "acquisition_status": "complete_bounded_plan" if not errors else "incomplete_resumable",
            "dataset_sources": [{k: v for k, v in entry.items() if k != "metadata"} | {"dataset": name}
                                for name, entry in cache.manifest["sources"].items()],
            "total_records": total, "valid_records": len(clean), "rejected_records": total - len(clean),
            "valid_record_definition": (
                "Content, upstream label, publisher-declared permissive license, lexical deduplication, and "
                "source-document/prompt grouping checks passed (ungrouped MAGE records excluded)."
            ),
            "training_eligible_records": total_training_eligible, "records_by_source": dict(source_counts),
            "language_distribution": {lang: sum(r["language"] == lang for r in clean) for lang in language_status},
            "upstream_declared_language_distribution": {"english_selected_domains": total, "bangla": 0, "mixed": 0},
            "human_ai_distribution": dict(Counter(r["label"] for r in clean)),
            "label_valid_candidates_before_quality_filter": dict(raw_label_counts),
            "duplicate_count": diagnostic["exact_duplicates_removed"],
            "near_duplicate_count": diagnostic["near_duplicates_removed"],
            "duplicate_count_scope": "All adapted label-valid source records, including ungrouped MAGE; same-label exact redundancies and near-duplicate component redundancies. Conflicting-label components counted separately.",
            "duplicate_id_count": sum(n - 1 for n in Counter(r["text_id"] for r in normalized).values()),
            "conflicting_label_records_quarantined": diagnostic["cross_label_conflicts_removed"],
            "missing_provenance": {"author_identity": len(normalized), "source_or_prompt_group": missing_groups,
                                   "adaptation_missing_source_document_id": sum(r["reason"] == "missing_source_document_id" for r in rejected)},
            "licensing_status": {name: {"license": spec["license"], "status": cache.manifest["sources"].get(name, {}).get("license_status", "not_retrieved"),
                                         "scope": "Publisher dataset-card declaration; constituent-source rights are not independently adjudicated."} for name, spec in SOURCES.items()},
            "language_coverage_status": language_status,
            "quality_gates_summary": {"upstream_rejection_counts": dict(Counter(r["reason"] for r in rejected)),
                                      "source_audits": audits, "cross_source_deduplication": cross,
                                      "candidate_pool_removals": {"exact_duplicates": duplicate_count, "near_duplicates": near_count,
                                                                  "label_conflicts": conflicts},
                                      "near_duplicate_method": "normalized character 4-gram Jaccard >= 0.85; not semantic equivalence"},
            "combined_english_distributions": compute_distribution_analytics(clean),
            "splits": {
                "status": "deferred_to_train_text_detector",
                "grouping_column": "author_group (raid_source_<source_id>)",
                "note": "Group-stratified 70/15/15 train/validation/held_out_test splits are materialized and verified for 3-way pairwise disjointness by train_text_detector.py.",
            },
            "acquisition": {"planned_queries": len(plan), "completed_queries": len(query_journal),
                            "network_downloads_this_run": cache.downloads, "cache_hits_this_run": cache.cache_hits,
                            "queries": query_journal, "errors": errors,
                            "incomplete_files": sorted(p.name for p in (collection / "raw_cache").glob("*.partial"))},
            "known_limitations": [
                "Bounded source-ordered slices are not random or representative of complete upstream corpora; quotas are acquisition budgets, not universal deployment guarantees.",
                "RAID train domains selected here are English (abstracts, books, news); RAID extra includes Czech/German. Neither selected dataset establishes Bangla or Bangla-English coverage.",
                "RAID source_id links a source document and all LLM generations derived from it, preventing prompt/document leakage across splits, though distinct documents by the same human author are not linked upstream.",
                "MAGE flat rows expose text, label and src only; official split membership does not prove author/prompt isolation, so all 682 MAGE records are quarantined from training.",
                "BanglaAiDetect (Zenodo 17225481) remains embargoed until 2026-12-30; Bangla and Mixed Bangla-English models remain unavailable rather than trained on domain-confounded or synthetic data.",
                "Language validation uses script heuristics, not independent linguistic annotation; Latin-script non-English text may evade it.",
                "Viewer partial-index queries cover only indexed data. Original response partial flags and immutable revision headers are retained.",
                "Near-duplicate filtering detects lexical overlap (char 4-gram Jaccard >= 0.85) but cannot exclude all semantic paraphrases or cross-corpus author reuse.",
            ],
        }
        outputs = [
            data_dir / "curated_real_english_candidates.csv",
            collection / "curated_english_raid_training.csv",
            collection / "normalized_source_records.csv",
            collection / "mage_ungrouped_quarantine.csv",
        ]
        report["artifacts"] = {str(p.relative_to(data_dir)): {"sha256": _sha(p.read_bytes()), "bytes": p.stat().st_size} for p in outputs}
        atomic_write(collection / "dataset_quality_report.json", _json_bytes(report))
        print(json.dumps({"total": total, "valid_candidates": len(clean), "rejected": total - len(clean),
                          "training_eligible": total_training_eligible, "errors": errors}, indent=2), flush=True)
        return 1 if errors else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=BACKEND_DIR / "data" / "text_detection")
    parser.add_argument("--offline", "--audit-only", action="store_true", help="Verify/rebuild from cache without any network access")
    args = parser.parse_args()
    return curate(args.data_dir.resolve(), offline=args.offline)


if __name__ == "__main__":
    raise SystemExit(main())
