"""Regression tests for group isolation and provenance safeguards (fixtures only)."""

import csv
from pathlib import Path

import numpy as np
import pytest

from app.services.text_detection import data_quality
from app.services.text_detection.calibration import fit_optional_calibrator
from scripts.train_text_detector import (
    REQUIRED_CSV_COLUMNS,
    load_and_validate_dataset,
    split_by_group_stratified,
)


def row(text_id, text, label="human_written", group=None):
    return {"text_id": text_id, "normalized_text": text, "label": label,
            "binary_label": int(label == "ai_generated"), "group_key": group or text_id}


def test_near_duplicate_conflict_quarantines_entire_connected_component(monkeypatch):
    # A~B and B~C, but A!~C: a first-match algorithm can incorrectly retain A.
    sets = {"A": {"1", "2", "3"}, "B": {"1", "2", "3", "4"},
            "C": {"2", "3", "4"}}
    monkeypatch.setattr(data_quality, "char_4gram_shingles", lambda text: sets[text])
    result = data_quality.deduplicate_and_filter_conflicts([
        row("a", "A"), row("b", "B"), row("c", "C", "ai_generated")],
        jaccard_threshold=0.7)
    assert result["clean_rows"] == []
    assert result["cross_label_conflicts_removed"] == 3
    assert result["near_duplicates_removed"] == 0


def test_exact_conflict_cannot_escape_via_later_near_duplicate(monkeypatch):
    monkeypatch.setattr(data_quality, "char_4gram_shingles", lambda _: {"shared"})
    result = data_quality.deduplicate_and_filter_conflicts([
        row("a", "same"), row("b", "same", "ai_generated"), row("c", "near")])
    assert result["clean_rows"] == []
    assert result["cross_label_conflicts_removed"] == 3


def test_singleton_group_is_never_split_to_fill_partitions():
    rows = [row(str(i), f"example {i}", group="same-source") for i in range(10)]
    train, val, test = split_by_group_stratified(rows)
    assert len(train) == 10
    assert val == test == []


def test_all_pairs_check_rejects_train_validation_group_leak():
    result = data_quality.verify_split_disjointness(
        [row("a", "alpha bravo charlie delta", group="author")],
        [row("b", "echo foxtrot golf hotel", group="author")],
        [row("c", "india juliet kilo lima")])
    assert not result["passed"]
    assert result["shared_author_groups"] == ["author"]
    assert not result["pairwise"]["train_vs_validation"]["passed"]
    assert result["pairwise"]["train_vs_test"]["passed"]


def test_all_pairs_check_rejects_train_validation_near_dup():
    text = "A long passage about a quiet afternoon in the garden, where birds return each spring."
    result = data_quality.verify_split_disjointness(
        [row("a", text)], [row("b", text + "!")], [])
    assert not result["passed"]
    assert result["near_duplicate_leaks"][0]["right_split"] == "validation"


def test_dedup_accounting_is_exhaustive():
    records = [row("a", "same text"), row("b", "same text"),
               row("c", "entirely distinct words"), row("d", "entirely distinct words", "ai_generated")]
    result = data_quality.deduplicate_and_filter_conflicts(records)
    assert len(result["clean_rows"]) + sum(result[k] for k in (
        "exact_duplicates_removed", "near_duplicates_removed", "cross_label_conflicts_removed")) == len(records)
    assert result["exact_duplicates_removed"] == 1
    assert result["cross_label_conflicts_removed"] == 2


def write_sample(path: Path, **overrides):
    record = {"text_id": "fixture", "text": " ".join(["document"] * 20),
        "language": "english", "label": "human_written", "source": "isolated_unit_test",
        "domain": "notes", "generation_method": "fixture", "license": "MIT", "author_group": "author"}
    record.update(overrides)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(record))
        writer.writeheader()
        writer.writerow(record)
    return path


@pytest.mark.parametrize("field", ["domain", "generation_method", "author_group"])
def test_training_loader_rejects_missing_provenance(tmp_path, field):
    path = write_sample(tmp_path / "fixture.csv", **{field: ""})
    with pytest.raises(ValueError, match="Missing.*provenance"):
        load_and_validate_dataset(path)


def test_training_loader_rejects_explicit_unverified_provenance(tmp_path):
    path = write_sample(tmp_path / "fixture.csv", provenance_status="uncertain")
    with pytest.raises(ValueError, match="Unverified provenance"):
        load_and_validate_dataset(path)


def test_validation_shortfall_does_not_fall_back_to_group_unaware_cv():
    result = fit_optional_calibrator(object(), ["fixture"] * 20,
        np.array([0, 1] * 10), val_texts=["human", "ai"], val_y=np.array([0, 1]))
    assert result[0] is None
    assert result[1] is False
    assert "group-unaware" in result[2]


def test_iso_collection_date_rejects_trailing_garbage():
    assert data_quality.is_valid_iso_date("2026-12-07")
    assert not data_quality.is_valid_iso_date("2026-12-07not-a-date")
