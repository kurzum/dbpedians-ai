from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from dbpedians.publish.dataset_bundle import AGGREGATE, MANIFEST, SOURCES, make_bundle, verify_bundle
from dbpedians.publish.release_check import decision

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "d" * 64


def crawl(tmp_path, registry):
    build = tmp_path / "build"
    state = tmp_path / "private" / "state.json"
    subprocess.run([sys.executable, "-m", "dbpedians", "crawl", "--fixtures", "--registry", str(registry),
                    "--out", str(build), "--state", str(state), "--initialize-state"], cwd=ROOT, check=True)
    return build, state


def test_bundle_matches_and_replays(tmp_path):
    build, state = crawl(tmp_path, ROOT / "examples/profiles/profiles.tsv")
    bundle = tmp_path / "bundle"
    manifest = make_bundle(build, state, bundle, COMMIT, fixtures=True)
    version = manifest["data_version"]
    assert verify_bundle(bundle, version, COMMIT, fixtures=True) == manifest
    assert manifest["profile_count"] == 3
    assert manifest["tag"] == f"dbpedians-kg-{version}"
    assert manifest["dataset"] == "dbpedians-kg"
    assert datetime.strptime(version, "%Y-%m-%dT%H%M%SZ")
    sources = json.loads((build / "crawl-report.json").read_bytes())["profiles"]
    assert {row["slug"]: row["source_url"] for row in manifest["sources"]} == {
        row["slug"]: row["source"] for row in sources
    }
    assert decision(build, 0, bundle / MANIFEST)["decision"] == "unchanged"
    assert set(p.name for p in bundle.iterdir()) == {AGGREGATE, SOURCES, MANIFEST}
    with ZipFile(bundle / SOURCES) as archive:
        assert set(archive.namelist()) == {"coverage.json", "ada-demo/profile.nt",
                                         "lin-demo/profile.nt", "sam-demo/profile.nt"}
        assert "reason" not in archive.read("coverage.json").decode()
        assert json.loads(archive.read("coverage.json"))["profiles"] == manifest["sources"]
    with pytest.raises(ValueError, match="exact software"):
        verify_bundle(bundle, version, "a" * 64, fixtures=True)
    path = bundle / MANIFEST
    original = path.read_bytes()
    manifest["sources"][0]["source_url"] = "https://example.com/not-the-source"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="source list"):
        verify_bundle(bundle, version, COMMIT, fixtures=True)
    path.write_bytes(original)
    (bundle / SOURCES).write_bytes((bundle / SOURCES).read_bytes() + b"x")
    with pytest.raises(ValueError, match="Asset integrity"):
        verify_bundle(bundle, version, COMMIT, fixtures=True)


def test_partial_baseline_not_published(tmp_path):
    registry = tmp_path / "profiles.tsv"
    (tmp_path / "ada.jsonld").write_bytes((ROOT / "examples/profiles/ada.jsonld").read_bytes())
    registry.write_bytes((ROOT / "examples/profiles/profiles.tsv").read_bytes())
    build, state = crawl(tmp_path, registry)
    assert json.loads((build / "crawl-report.json").read_bytes())["counts"]["missing"] == 2
    with pytest.raises(ValueError, match="all enabled sources"):
        make_bundle(build, state, tmp_path / "bundle", COMMIT, fixtures=True)
    assert not (tmp_path / "bundle").exists()
