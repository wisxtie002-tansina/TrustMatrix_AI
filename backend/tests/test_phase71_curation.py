"""Offline recovery regressions; fabricated test fixtures never enter collected data."""
import json

import httpx
import pytest

from scripts.curate_real_dataset import CachedSourceClient, _parse_mage_src, adapt_record

REVISION = "a" * 40
PARAMS = {"dataset": "liamdugan/raid", "config": "raid", "split": "train", "offset": 0, "length": 1}


def fake_server(request):
    if request.url.path.startswith("/api/datasets/"):
        return httpx.Response(200, json={"sha": REVISION, "cardData": {"license": "mit"}})
    return httpx.Response(200, json={"rows": [], "partial": True}, headers={"x-revision": REVISION})


def test_cache_reuses_complete_response_and_supports_offline(tmp_path):
    requests = []

    def handle(request):
        requests.append(request)
        return fake_server(request)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        first = CachedSourceClient(client, tmp_path)
        payload, name = first.fetch(PARAMS)
        assert payload["payload"]["partial"] is True
        assert first.downloads == 1
        # An interrupted temporary file must never replace the complete page.
        (tmp_path / (name + ".partial")).write_text("interrupted")
        offline = CachedSourceClient(client, tmp_path, offline=True)
        again, same_name = offline.fetch(PARAMS)
        assert again == payload and name == same_name
        assert offline.cache_hits == 1 and offline.downloads == 0
        assert len(requests) == 2


def test_cache_rejects_modified_payload_without_redownloading(tmp_path):
    with httpx.Client(transport=httpx.MockTransport(fake_server)) as client:
        cache = CachedSourceClient(client, tmp_path)
        _, name = cache.fetch(PARAMS)
        path = tmp_path / name
        changed = json.loads(path.read_text())
        changed["payload"]["rows"] = [{"row": {"label": "untrusted"}}]
        path.write_text(json.dumps(changed))
        with pytest.raises(ValueError, match="checksum"):
            cache.fetch(PARAMS)
        assert cache.downloads == 1


def test_revision_drift_is_not_cached(tmp_path):
    def drift(request):
        if request.url.path.startswith("/api/datasets/"):
            return fake_server(request)
        return httpx.Response(200, json={"rows": []}, headers={"x-revision": "b" * 40})

    with httpx.Client(transport=httpx.MockTransport(drift)) as client:
        cache = CachedSourceClient(client, tmp_path)
        with pytest.raises(ValueError, match="revision drift"):
            cache.fetch(PARAMS)
        assert list(tmp_path.glob("*.json")) == [tmp_path / "source_manifest.json"]


def test_mage_labels_require_numeric_and_origin_agreement():
    assert _parse_mage_src("sci_gen_human", 1) == ("human_written", "sci_gen", "human_original")
    assert _parse_mage_src("sci_gen_machine_gpt4", 0) == ("ai_generated", "sci_gen", "mage_gpt4")
    for source, label in [("sci_gen_human", 0), ("sci_gen_machine_gpt4", 1), ("unknown", 1),
                          ("sci_gen_human", "1"), ("sci_gen_human", True), ("_machine_gpt4", 0)]:
        assert _parse_mage_src(source, label) is None


def test_source_document_ids_are_never_fabricated_author_ids():
    row = {"id": "original-uuid", "source_id": "document-uuid", "model": "human",
           "domain": "news", "attack": "none", "generation": "Test fixture content."}
    record, rejection = adapt_record({"row": row}, PARAMS, REVISION, "2026-12-07")
    assert rejection is None
    assert record["author_group"] == "raid_source_document-uuid"
    assert record["grouping_basis"] == "source_document"
    assert record["author_id"] == ""
    del row["source_id"]
    assert adapt_record({"row": row}, PARAMS, REVISION, "2026-12-07")[1] == "missing_source_document_id"


def test_mage_retains_unavailable_grouping_and_rejects_truncated_cells():
    params = dict(PARAMS, dataset="yaful/MAGE", config="default")
    item = {"row_idx": 18, "row": {"text": "Test fixture content.", "label": 0, "src": "xsum_machine_gpt4"}}
    record, rejection = adapt_record(item, params, REVISION, "2026-12-07")
    assert rejection is None and record["author_group"] == ""
    assert record["grouping_basis"] == "missing"
    item["truncated_cells"] = ["text"]
    assert adapt_record(item, params, REVISION, "2026-12-07")[1] == "truncated_upstream_text"
