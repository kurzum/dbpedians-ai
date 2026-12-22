from copy import deepcopy

import pytest

from dbpedians.checkpoint_baseline import compare


def baseline():
    return {"profile_count": 2, "dataset_sha256": "a" * 64, "sources": [
        {"slug": "one", "status": "fresh", "source_url": "https://example.test/one",
         "rdf_sha256": "b" * 64, "retrieved_at": "2026-12-12T08:49:32Z"},
        {"slug": "two", "status": "fresh", "source_url": "https://example.test/two",
         "rdf_sha256": "c" * 64, "retrieved_at": "2026-12-12T08:49:32Z"},
    ]}


def test_order_and_retrieval_times_are_not_identity():
    original = baseline()
    changed = deepcopy(original)
    changed["sources"].reverse()
    changed["sources"][0]["retrieved_at"] = "2026-12-13T08:49:32Z"
    compare(changed, original)


@pytest.mark.parametrize("difference, message", [
    ("url", "one: registered URL differs"),
    ("hash", "one: normalized RDF differs"),
    ("coverage", "source coverage differs"),
    ("aggregate", "aggregate RDF differs"),
])
def test_checkpoint_requires_aggregate_and_per_source_match(difference, message):
    original = baseline()
    changed = deepcopy(original)
    if difference == "url":
        changed["sources"][0]["source_url"] = "https://example.test/replacement"
    elif difference == "hash":
        changed["sources"][0]["rdf_sha256"], changed["sources"][1]["rdf_sha256"] = (
            changed["sources"][1]["rdf_sha256"], changed["sources"][0]["rdf_sha256"])
    elif difference == "coverage":
        changed["sources"][0]["slug"] = "replacement"
    else:
        changed["dataset_sha256"] = "d" * 64
    with pytest.raises(ValueError, match=message):
        compare(changed, original)
