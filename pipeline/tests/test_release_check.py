import json

import pytest

from dbpedians.publish.release_check import decision


@pytest.fixture
def build(tmp_path):
    (tmp_path / "profiles.nt").write_text('<https://example.test/p> <https://example.test/name> "first" .\n')
    (tmp_path / "crawl-report.json").write_text(json.dumps({
        "accepted": 1, "invalid": 0, "profiles": [{"status": "valid", "retrieved_at": "yesterday"}],
    }))
    return tmp_path


def test_first_then_unchanged_then_changed(build):
    first = decision(build, 0)
    assert first["decision"] == "first-snapshot"
    assert first["profile_count"] == 1
    manifest = build / "manifest.json"
    manifest.write_text(json.dumps({"schema_version": 1, "dataset_sha256": first["dataset_sha256"]}))
    (build / "crawl-report.json").write_text(json.dumps({
        "accepted": 1, "invalid": 0, "profiles": [{"status": "valid", "retrieved_at": "today"}],
    }))
    assert decision(build, 0, manifest)["decision"] == "unchanged"
    p = build / "profiles.nt"
    p.write_text(p.read_text().replace("first", "second"))
    assert decision(build, 0, manifest)["decision"] == "changed"


def test_failed_crawl_ignores_partial_output(build):
    assert decision(build, 1)["decision"] == "failed-crawl"
    (build / "crawl-report.json").write_text(json.dumps({
        "accepted": 0, "invalid": 0, "profiles": [{"status": "skipped"}],
    }))
    assert decision(build, 0)["decision"] == "failed-crawl"


def test_invalid_manifest_is_not_first_release(build):
    manifest = build / "manifest.json"
    manifest.write_text('{"schema_version":1,"dataset_sha256":"invalid"}')
    with pytest.raises(ValueError, match="SHA-256"):
        decision(build, 0, manifest)
