#!/usr/bin/env python3
"""Train Phase 7 / 7.1 Bangla, English, and Mixed-language AI text detection classifiers.

Enforces:
- Verified schema, source, and permissive license provenance validation.
- Refusal to train on `TEMPLATE_EXAMPLE_ONLY` placeholder rows.
- Exact SHA-256 duplicate, near-duplicate (4-gram Jaccard), and cross-label conflict filtering.
- Unicode script / declared language consistency verification.
- Group-aware train / validation / held-out test splitting by `author_group` (or `source`).
- Strict isolation of the held-out test set (`held_out_test_split.csv`) from training and calibration.
- Versioned non-overwriting Model Registry (`model_registry.json`) with SHA-256 checksums.
"""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import shutil
import sys
from typing import Any

import joblib

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.text_detection.classifier import (  # noqa: E402
    DEFAULT_MODEL_VERSION,
    MODEL_ARCHITECTURE_NAME,
    SUPPORTED_MODEL_LANGUAGES,
    train_language_bundle,
)
from app.services.text_detection.data_quality import (  # noqa: E402
    deduplicate_and_filter_conflicts,
    is_approved_license,
    is_valid_iso_date,
    text_fingerprint_sha256,
    verify_split_disjointness,
)
from app.services.text_detection.language_detector import detect_language  # noqa: E402
from app.services.text_detection.model_provider import (  # noqa: E402
    ARTIFACT_FILENAMES,
    MANIFEST_FILENAME,
)
from app.services.text_detection.model_registry import (  # noqa: E402
    build_versioned_artifact_relpath,
    record_unavailable_language_reason,
    register_trained_model_artifact,
    resolve_confined_registry_path,
)
from app.services.text_detection.text_preprocessor import (  # noqa: E402
    extract_lexical_tokens,
    normalize_text_nfc,
)

REQUIRED_CSV_COLUMNS: tuple[str, ...] = (
    "text_id",
    "text",
    "language",
    "label",
    "source",
    "domain",
    "generation_method",
    "license",
    "author_group",
)
OPTIONAL_CSV_COLUMNS: tuple[str, ...] = (
    "collection_date",
    "challenge_tier",
    "provenance_status",
    "grouping_basis",
    "upstream_revision",
    "upstream_split",
    "upstream_row_id",
    "author_id",
)
BINARY_LABELS = {"human_written": 0, "ai_generated": 1}
HELD_OUT_TEST_FILENAME = "held_out_test_split.csv"
TRAIN_SPLIT_FILENAME = "train_split.csv"
VALIDATION_SPLIT_FILENAME = "validation_split.csv"

DEFAULT_UNAVAILABLE_REASONS: dict[str, str] = {
    "bangla": (
        "No verified, non-embargoed, permissively licensed Bangla Human-vs-AI dataset was available "
        "(BanglaAiDetect Zenodo 17225481 is currently embargoed; pairing standalone human news corpora "
        "with non-commercial synthetic instruction sets was rejected to avoid domain confounding). "
        "AI authorship classification cannot currently be performed for Bangla."
    ),
    "mixed": (
        "No verified open-license Bangla-English code-switched Human-vs-AI benchmark dataset is currently "
        "available without synthetic self-labeling. AI authorship classification cannot currently be "
        "performed for Mixed Bangla-English text."
    ),
    "english": (
        "Insufficient balanced verified English samples were provided to train the English classifier."
    ),
}


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65_536):
            h.update(chunk)
    return h.hexdigest()


def filter_near_duplicates(
    rows: list[dict[str, Any]],
    jaccard_threshold: float = 0.85,
) -> tuple[list[dict[str, Any]], int]:
    """Remove exact, near-duplicate, and cross-label conflicting samples prior to splitting."""
    res = deduplicate_and_filter_conflicts(rows, jaccard_threshold=jaccard_threshold)
    dropped = (
        res["exact_duplicates_removed"]
        + res["near_duplicates_removed"]
        + res["cross_label_conflicts_removed"]
    )
    return res["clean_rows"], dropped


def split_by_group_stratified(
    rows: list[dict[str, Any]],
    *,
    train_ratio: float = 0.70,
    val_ratio: float = 0.15,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Partition rows into train, validation, and held-out test splits keeping `group_key` intact."""
    if not (0 < train_ratio < 1 and 0 <= val_ratio < 1 and train_ratio + val_ratio <= 1):
        raise ValueError("Split ratios must be nonnegative with a positive training share and sum <= 1.")
    rng = random.Random(seed)

    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        gkey = row.get("group_key")
        if not gkey:
            raise ValueError("Every sample requires a documented source/author group.")
        groups.setdefault(gkey, []).append(row)

    pos_groups: list[list[dict[str, Any]]] = []
    neg_groups: list[list[dict[str, Any]]] = []
    mixed_groups: list[list[dict[str, Any]]] = []

    for g_rows in groups.values():
        pos_count = sum(1 for r in g_rows if r["binary_label"] == 1)
        neg_count = len(g_rows) - pos_count
        if pos_count > 0 and neg_count > 0:
            mixed_groups.append(g_rows)
        elif pos_count > 0:
            pos_groups.append(g_rows)
        else:
            neg_groups.append(g_rows)

    rng.shuffle(pos_groups)
    rng.shuffle(neg_groups)
    rng.shuffle(mixed_groups)

    def _allocate(bucket_groups: list[list[dict[str, Any]]]):
        if not bucket_groups:
            return [], [], []
        total = sum(len(g) for g in bucket_groups)
        n_groups = len(bucket_groups)
        tr: list[dict[str, Any]] = []
        va: list[dict[str, Any]] = []
        te: list[dict[str, Any]] = []

        if n_groups == 1:
            # An indivisible source cannot produce independent evaluation evidence.
            return list(bucket_groups[0]), [], []

        test_share = max(0.0, 1.0 - train_ratio - val_ratio)
        target_test = max(1, int(round(total * test_share))) if test_share > 0 else 0
        target_val = int(round(total * val_ratio)) if n_groups >= 3 else 0

        for idx, grp in enumerate(bucket_groups):
            remaining = n_groups - idx
            if target_test > 0 and len(te) < target_test and remaining > 1:
                te.extend(grp)
            elif target_val > 0 and len(va) < target_val and remaining > 1:
                va.extend(grp)
            else:
                tr.extend(grp)

        return tr, va, te

    tr_pos, va_pos, te_pos = _allocate(pos_groups)
    tr_neg, va_neg, te_neg = _allocate(neg_groups)
    tr_mix, va_mix, te_mix = _allocate(mixed_groups)

    train_rows = tr_pos + tr_neg + tr_mix
    val_rows = va_pos + va_neg + va_mix
    test_rows = te_pos + te_neg + te_mix
    rng.shuffle(train_rows)
    rng.shuffle(val_rows)
    rng.shuffle(test_rows)
    return train_rows, val_rows, test_rows


def load_and_validate_dataset(
    csv_path: Path,
    *,
    min_words: int = 15,
    group_col: str = "author_group",
    fallback_group_col: str = "source",
    enforce_language_match: bool = True,
) -> dict[str, Any]:
    """Load, validate, and normalize rows from a labeled training or evaluation CSV."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"Dataset CSV not found: {csv_path}")

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        missing_cols = [c for c in REQUIRED_CSV_COLUMNS if c not in fieldnames]
        if missing_cols:
            raise ValueError(
                f"Dataset CSV is missing required columns: {missing_cols}. "
                f"Expected: {list(REQUIRED_CSV_COLUMNS)}"
            )

        export_columns = list(REQUIRED_CSV_COLUMNS) + [
            c for c in OPTIONAL_CSV_COLUMNS if c in fieldnames
        ]

        valid_rows: list[dict[str, Any]] = []
        skipped_short = 0
        skipped_non_binary = 0
        skipped_script_mismatch = 0
        seen_ids: set[str] = set()

        for line_num, raw in enumerate(reader, start=2):
            source = (raw.get("source") or "").strip()
            license_val = (raw.get("license") or "").strip()
            text_id = (raw.get("text_id") or "").strip()
            lang = (raw.get("language") or "").strip().lower()
            label = (raw.get("label") or "").strip().lower()
            raw_text = raw.get("text") or ""

            if source == "TEMPLATE_EXAMPLE_ONLY" or text_id.startswith("TEMPLATE_"):
                raise ValueError(
                    f"Line {line_num}: Refusing to train on template placeholder row '{text_id}'. "
                    "Provide a real verified dataset CSV."
                )

            if not text_id or text_id in seen_ids:
                raise ValueError(f"Line {line_num}: Duplicate or empty text_id '{text_id}'.")
            seen_ids.add(text_id)

            if not source or not license_val:
                raise ValueError(
                    f"Line {line_num} ('{text_id}'): Both 'source' and 'license' provenance fields are mandatory."
                )

            if not is_approved_license(license_val):
                raise ValueError(
                    f"Line {line_num} ('{text_id}'): Unapproved or restrictive license '{license_val}'."
                )

            if lang not in SUPPORTED_MODEL_LANGUAGES:
                raise ValueError(
                    f"Line {line_num} ('{text_id}'): Unsupported language '{lang}'. "
                    f"Must be one of {SUPPORTED_MODEL_LANGUAGES}."
                )

            if label == "ai_assisted_or_edited":
                skipped_non_binary += 1
                continue
            if label not in BINARY_LABELS:
                raise ValueError(
                    f"Line {line_num} ('{text_id}'): Invalid label '{label}'. "
                    "Allowed: human_written, ai_generated, ai_assisted_or_edited."
                )

            normalized = normalize_text_nfc(raw_text)
            words = extract_lexical_tokens(normalized)
            if len(words) < min_words:
                skipped_short += 1
                continue

            detected_lang = detect_language(normalized)["language"]
            if enforce_language_match and detected_lang != lang:
                skipped_script_mismatch += 1
                continue

            generation_method = (raw.get("generation_method") or "").strip()
            domain = (raw.get("domain") or "").strip()
            grp = (raw.get(group_col) or "").strip()
            if not grp or not generation_method or not domain:
                raise ValueError(f"Line {line_num}: Missing author/source grouping, domain, or generation provenance.")
            if raw.get("provenance_status") and raw["provenance_status"] != "verified":
                raise ValueError(f"Line {line_num}: Unverified provenance cannot be used for training.")
            if raw.get("grouping_basis") in {"missing", "unverified", "row_index"}:
                raise ValueError(f"Line {line_num}: Unverified source/author grouping.")
            if "collection_date" in fieldnames and not is_valid_iso_date(raw.get("collection_date")):
                raise ValueError(f"Line {line_num}: Invalid or missing collection date.")
            valid_rows.append(
                {
                    "raw_csv": {col: (raw.get(col) or "") for col in export_columns},
                    "text_id": text_id,
                    "normalized_text": normalized,
                    "text_sha256": text_fingerprint_sha256(normalized),
                    "word_count": len(words),
                    "language": lang,
                    "label": label,
                    "binary_label": BINARY_LABELS[label],
                    "source": source,
                    "domain": (raw.get("domain") or "").strip(),
                    "generation_method": (raw.get("generation_method") or "").strip(),
                    "license": license_val,
                    "group_key": grp,
                    "collection_date": (raw.get("collection_date") or "").strip() or None,
                    "challenge_tier": (raw.get("challenge_tier") or "").strip() or None,
                }
            )

    return {
        "rows": valid_rows,
        "export_columns": export_columns,
        "skipped_short": skipped_short,
        "skipped_non_binary": skipped_non_binary,
        "skipped_script_mismatch": skipped_script_mismatch,
    }


def load_quality_approval(dataset_csv: Path, rows: list[dict[str, Any]],
                          explicit_path: Path | None = None) -> tuple[dict[str, Any] | None, Path | None]:
    """Bind curated data to its curation decision; fail closed on missing/stale evidence."""
    candidates = ([explicit_path] if explicit_path is not None else [
        dataset_csv.parent / "collection" / "dataset_quality_report.json",
        dataset_csv.parent / "dataset_quality_report.json"])
    path = next((p for p in candidates if p.is_file()), None)
    requires_report = any(r["source"] in {"liamdugan/raid", "yaful/MAGE"} for r in rows)
    requires_report = requires_report or dataset_csv.name.startswith("curated_real_")
    if path is None:
        if explicit_path is not None or requires_report:
            raise ValueError("Curated RAID/MAGE data requires a matching dataset_quality_report.json before training.")
        return None, None
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report.get("language_coverage_status"), dict):
        raise ValueError("Quality report is missing per-language training sufficiency decisions.")
    root = path.parent.parent if path.parent.name == "collection" else path.parent
    matching = [value for key, value in report.get("artifacts", {}).items()
                if (root / key).resolve() == dataset_csv.resolve()]
    if len(matching) != 1 or matching[0].get("sha256") != _compute_sha256(dataset_csv):
        raise ValueError("Quality report does not bind this dataset's exact SHA-256; rerun the audit.")
    return report, path


def run_training_pipeline(
    *,
    dataset_csv: Path,
    output_dir: Path,
    config_path: Path | None = None,
    external_test_csv: Path | None = None,
    dataset_version: str | None = None,
    model_version_override: str | None = None,
    allow_same_version_overwrite: bool = False,
    quality_report_path: Path | None = None,
) -> dict[str, Any]:
    """Execute end-to-end training across verified language tracks and register versioned models."""
    cfg: dict[str, Any] = {}
    if config_path and config_path.is_file():
        cfg = json.loads(config_path.read_text(encoding="utf-8"))

    model_version = str(
        model_version_override or cfg.get("model_version", DEFAULT_MODEL_VERSION)
    )
    resolved_dataset_version = str(
        dataset_version or cfg.get("dataset_version") or dataset_csv.stem
    )
    seed = int(cfg.get("random_seed", 42))
    min_words = int(cfg.get("min_words_per_sample", 15))
    dup_threshold = float(cfg.get("near_duplicate_char_4gram_jaccard_threshold", 0.85))
    split_ratios = cfg.get("split_ratios", {"train": 0.70, "validation": 0.15, "test": 0.15})
    cal_method = str(cfg.get("calibration", {}).get("method", "sigmoid"))
    lang_configs = cfg.get("language_configs", {})

    group_col = str(cfg.get("group_column", "author_group"))
    fallback_group_col = str(cfg.get("fallback_group_column", "source"))

    loaded = load_and_validate_dataset(
        dataset_csv,
        min_words=min_words,
        group_col=group_col,
        fallback_group_col=fallback_group_col,
    )
    quality_report, resolved_quality_path = load_quality_approval(
        dataset_csv, loaded["rows"], quality_report_path)
    if quality_report:
        reported_version = quality_report.get("dataset_version")
        if dataset_version and dataset_version != reported_version:
            raise ValueError("Dataset version does not match the bound quality report.")
        resolved_dataset_version = str(reported_version or resolved_dataset_version)

    external_loaded = (
        load_and_validate_dataset(
            external_test_csv,
            min_words=min_words,
            group_col=group_col,
            fallback_group_col=fallback_group_col,
        )
        if external_test_csv is not None
        else None
    )

    export_columns = list(loaded["export_columns"])
    if external_loaded:
        for col in external_loaded["export_columns"]:
            if col not in export_columns:
                export_columns.append(col)

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    held_out_test_rows: list[dict[str, str]] = []
    all_train_rows: list[dict[str, str]] = []
    all_val_rows: list[dict[str, str]] = []
    manifest_models: dict[str, Any] = {}
    skipped_languages: dict[str, str] = {}
    trained_at_iso = datetime.now(timezone.utc).isoformat()

    for lang in SUPPORTED_MODEL_LANGUAGES:
        if quality_report is not None:
            decision = quality_report["language_coverage_status"].get(lang, {})
            if decision.get("sufficient_for_training") is not True:
                details = decision.get("missing_data") or ["Quality report has not approved this language for training."]
                reason = "; ".join(str(item) for item in details)
                skipped_languages[lang] = reason
                record_unavailable_language_reason(model_dir=output_dir, language=lang,
                    dataset_version=resolved_dataset_version, reason=reason)
                continue
        lang_rows = [r for r in loaded["rows"] if r["language"] == lang]
        if not lang_rows:
            reason = DEFAULT_UNAVAILABLE_REASONS.get(
                lang, f"No verified '{lang}' samples available."
            )
            skipped_languages[lang] = reason
            record_unavailable_language_reason(
                model_dir=output_dir,
                language=lang,
                dataset_version=resolved_dataset_version,
                reason=reason,
            )
            continue

        deduped_rows, dropped_dups = filter_near_duplicates(
            lang_rows, jaccard_threshold=dup_threshold
        )
        classes_present = {r["binary_label"] for r in deduped_rows}
        if classes_present != {0, 1}:
            reason = (
                f"Insufficient verified '{lang}' data after deduplication: "
                f"both human and AI labels are necessary; retained {len(deduped_rows)} samples."
            )
            skipped_languages[lang] = reason
            record_unavailable_language_reason(
                model_dir=output_dir,
                language=lang,
                dataset_version=resolved_dataset_version,
                reason=reason,
            )
            continue

        ext_lang_test: list[dict[str, Any]] = []
        if external_loaded:
            ext_candidates = [r for r in external_loaded["rows"] if r["language"] == lang]
            ext_lang_test, _ = filter_near_duplicates(
                ext_candidates, jaccard_threshold=dup_threshold
            )

        if external_loaded is not None:
            if not ext_lang_test:
                reason = f"Explicit held-out test dataset has no valid '{lang}' records; internal fallback is prohibited."
                skipped_languages[lang] = reason
                record_unavailable_language_reason(model_dir=output_dir, language=lang,
                    dataset_version=resolved_dataset_version, reason=reason)
                continue
            train_share = float(split_ratios.get("train", 0.70))
            val_share = float(split_ratios.get("validation", 0.15))
            if train_share <= 0 or val_share <= 0:
                raise ValueError("Independent training and validation require positive split shares.")
            norm_train = train_share / (train_share + val_share)
            train_rows, val_rows, extra_test = split_by_group_stratified(
                deduped_rows, train_ratio=norm_train, val_ratio=1.0 - norm_train, seed=seed)
            if extra_test:
                raise ValueError("Unexpected internal test rows for explicit external holdout.")
            test_rows = ext_lang_test
        else:
            train_rows, val_rows, test_rows = split_by_group_stratified(
                deduped_rows,
                train_ratio=float(split_ratios.get("train", 0.70)),
                val_ratio=float(split_ratios.get("validation", 0.15)), seed=seed)

        # These are feasibility conditions, not a claim that any row count proves
        # deployment sufficiency. Each independent split must support both classes.
        missing_classes = [name for name, rows in (("train", train_rows),
            ("validation", val_rows), ("test", test_rows))
            if {r["binary_label"] for r in rows} != {0, 1}]
        if missing_classes or len(train_rows) < 4:
            reason = (f"'{lang}' cannot support independent group-disjoint two-class "
                      f"training/validation/test evidence; incomplete splits: {missing_classes}; "
                      f"training samples: {len(train_rows)} (estimator requires 4).")
            skipped_languages[lang] = reason
            record_unavailable_language_reason(model_dir=output_dir, language=lang,
                dataset_version=resolved_dataset_version, reason=reason)
            continue

        disjoint_check = verify_split_disjointness(train_rows, val_rows, test_rows,
            jaccard_threshold=dup_threshold, enforce_group_disjointness=True)
        if not disjoint_check["passed"]:
            raise ValueError(f"Split leakage detected for '{lang}': {disjoint_check}")

        all_train_rows.extend({col: r["raw_csv"].get(col, "") for col in export_columns}
                              for r in train_rows)
        all_val_rows.extend({col: r["raw_csv"].get(col, "") for col in export_columns}
                            for r in val_rows)
        held_out_test_rows.extend(
            {col: r["raw_csv"].get(col, "") for col in export_columns} for r in test_rows
        )
        train_ids = [r["text_id"] for r in train_rows] + [r["text_id"] for r in val_rows]
        train_hashes = [r["text_sha256"] for r in train_rows] + [
            r["text_sha256"] for r in val_rows
        ]
        train_groups = sorted(
            {r["group_key"] for r in train_rows} | {r["group_key"] for r in val_rows}
        )

        provenance = {
            "dataset_version": resolved_dataset_version,
            "sources": sorted({r["source"] for r in (train_rows + val_rows + test_rows)}),
            "licenses": sorted({r["license"] for r in (train_rows + val_rows + test_rows)}),
            "domains": sorted(
                {r["domain"] for r in (train_rows + val_rows + test_rows) if r["domain"]}
            ),
            "near_duplicates_removed": dropped_dups,
            "held_out_test_count": len(test_rows),
        }

        bundle = train_language_bundle(
            language=lang,
            train_texts=[r["normalized_text"] for r in train_rows],
            train_labels=[r["binary_label"] for r in train_rows],
            val_texts=[r["normalized_text"] for r in val_rows] if val_rows else None,
            val_labels=[r["binary_label"] for r in val_rows] if val_rows else None,
            model_version=model_version,
            config_overrides=lang_configs.get(lang),
            calibration_method=cal_method,
            dataset_provenance=provenance,
        )
        bundle["training_summary"]["dataset_version"] = resolved_dataset_version

        # Save versioned immutable artifact first (refusing silent overwrite of an existing version)
        versioned_rel = build_versioned_artifact_relpath(lang, model_version)
        versioned_path = resolve_confined_registry_path(output_dir, versioned_rel)
        if versioned_path.exists() and not allow_same_version_overwrite:
            raise FileExistsError(
                f"Versioned model artifact '{versioned_path.name}' already exists. "
                "Increment model_version to avoid overwriting existing registered models."
            )

        joblib.dump(bundle, versioned_path)
        sha256 = _compute_sha256(versioned_path)

        # Copy verified versioned artifact to active language deployment slot
        active_slot_path = output_dir / ARTIFACT_FILENAMES[lang]
        shutil.copyfile(versioned_path, active_slot_path)

        register_trained_model_artifact(
            model_dir=output_dir,
            model_name=bundle["model_name"],
            model_version=model_version,
            supported_language=lang,
            dataset_version=resolved_dataset_version,
            training_date=trained_at_iso,
            relative_artifact_path=versioned_rel,
            sha256_checksum=sha256,
            calibration_status={
                "is_calibrated": bool(bundle["is_calibrated"]),
                "method": bundle["calibration_method"],
                "note": bundle.get("calibration_note"),
            },
            training_summary=bundle["training_summary"],
            evaluation_metrics=None,
            activate=True,
            allow_same_version_overwrite=allow_same_version_overwrite,
        )

        manifest_models[lang] = {
            "artifact": ARTIFACT_FILENAMES[lang],
            "versioned_artifact": versioned_rel,
            "sha256": sha256,
            "model_name": bundle["model_name"],
            "model_version": model_version,
            "dataset_version": resolved_dataset_version,
            "is_calibrated": bundle["is_calibrated"],
            "calibration_method": bundle["calibration_method"],
            "train_count": len(train_rows),
            "validation_count": len(val_rows),
            "held_out_test_count": len(test_rows),
            "near_duplicates_removed": dropped_dups,
            "train_and_val_text_ids": train_ids,
            "train_and_val_text_hashes": train_hashes,
            "train_and_val_groups": train_groups,
            "split_disjointness": disjoint_check,
            "sufficiency_scope": "independent benchmark feasibility; not evidence of deployment generalization",
        }

    if not manifest_models:
        raise ValueError(
            "No language track had sufficient balanced human_written and ai_generated samples to train."
        )

    held_out_csv_path = output_dir / HELD_OUT_TEST_FILENAME
    split_artifacts = {}
    for split_name, filename, records in (
        ("train", TRAIN_SPLIT_FILENAME, all_train_rows),
        ("validation", VALIDATION_SPLIT_FILENAME, all_val_rows),
        ("test", HELD_OUT_TEST_FILENAME, held_out_test_rows),
    ):
        path = output_dir / filename
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=export_columns)
            writer.writeheader()
            writer.writerows(records)
        split_artifacts[split_name] = {"filename": filename, "sha256": _compute_sha256(path),
                                       "record_count": len(records)}

    manifest = {
        "architecture": MODEL_ARCHITECTURE_NAME,
        "model_version": model_version,
        "dataset_version": resolved_dataset_version,
        "trained_at": trained_at_iso,
        "source_dataset_filename": dataset_csv.name,
        "held_out_test_filename": HELD_OUT_TEST_FILENAME,
        "split_artifacts": split_artifacts,
        "near_duplicate_threshold": dup_threshold,
        "min_words_per_sample": min_words,
        "source_dataset_sha256": _compute_sha256(dataset_csv),
        "quality_report_sha256": _compute_sha256(resolved_quality_path) if resolved_quality_path else None,
        "models": manifest_models,
        "unavailable_languages": skipped_languages,
    }
    manifest_path = output_dir / MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    return {
        "manifest_path": str(manifest_path),
        "held_out_test_csv": str(held_out_csv_path),
        "trained_languages": sorted(manifest_models.keys()),
        "unavailable_languages": skipped_languages,
        "manifest": manifest,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Train Phase 7.1 Bangla, English, and Mixed AI text detectors."
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        required=True,
        help="Path to verified labeled CSV matching dataset_template.csv schema.",
    )
    parser.add_argument(
        "--external-test-csv",
        type=Path,
        default=None,
        help="Optional pre-separated held-out test CSV kept strictly outside training/validation.",
    )
    parser.add_argument(
        "--dataset-version",
        type=str,
        default=None,
        help="Dataset version tag recorded in model_registry.json.",
    )
    parser.add_argument(
        "--model-version",
        type=str,
        default=None,
        help="Optional model version override (prevents overwriting existing versions).",
    )
    parser.add_argument("--quality-report", type=Path, default=None,
        help="Bound curation quality report; automatically discovered beside curated data.")
    parser.add_argument(
        "--config",
        type=Path,
        default=BACKEND_DIR / "data" / "text_detection" / "training_config.json",
        help="Path to training_config.json.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=BACKEND_DIR / "models" / "text_detection",
        help="Target directory for .joblib model bundles, model_registry.json, and model_manifest.json.",
    )
    args = parser.parse_args()

    result = run_training_pipeline(
        dataset_csv=args.dataset,
        external_test_csv=args.external_test_csv,
        dataset_version=args.dataset_version,
        model_version_override=args.model_version,
        output_dir=args.output_dir,
        config_path=args.config,
        quality_report_path=args.quality_report,
    )
    print(
        f"Successfully trained languages: {', '.join(result['trained_languages'])}\n"
        f"Unavailable languages (honestly skipped): {list(result['unavailable_languages'].keys())}\n"
        f"Manifest written to: {result['manifest_path']}\n"
        f"Held-out test set exported to: {result['held_out_test_csv']}\n"
        "Run evaluate_text_detector.py next to verify independent held-out test metrics."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
