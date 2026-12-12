import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from dbpedians.dataset_bundle import AGGREGATE, MANIFEST, SOURCES, make_bundle, verify_bundle
from dbpedians.release_check import decision

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2026-12-12"
COMMIT = "d" * 64


def crawl(tmp_path, registry):
    build = tmp_path / "build"
    state = tmp_path / "private" / "state.json"
    subprocess.run([sys.executable, "-m", "dbpedians", "crawl", "--fixtures", "--registry", str(registry),
                    "--out", str(build), "--state", str(state), "--initialize-state"], cwd=ROOT, check=True)
    return build, state


def test_bundle_matches_and_replays(tmp_path):
    build, state = crawl(tmp_path, ROOT / "docs/examples/profiles.tsv")
    bundle = tmp_path / "bundle"
    make_bundle(build, state, bundle, VERSION, COMMIT, fixtures=True)
    manifest = verify_bundle(bundle, VERSION, COMMIT)
    assert manifest["profile_count"] == 3
    assert manifest["tag"] == "dbpedians-data-2026-12-12"
    assert decision(build, 0, bundle / MANIFEST)["decision"] == "unchanged"
    assert set(p.name for p in bundle.iterdir()) == {AGGREGATE, SOURCES, MANIFEST}
    with ZipFile(bundle / SOURCES) as archive:
        assert set(archive.namelist()) == {"coverage.json", "ada-demo/profile.nt",
                                         "lin-demo/profile.nt", "sam-demo/profile.nt"}
        assert "reason" not in archive.read("coverage.json").decode()
    with pytest.raises(ValueError, match="exact software"):
        verify_bundle(bundle, VERSION, "a" * 64)
    (bundle / SOURCES).write_bytes((bundle / SOURCES).read_bytes() + b"x")
    with pytest.raises(ValueError, match="Asset integrity"):
        verify_bundle(bundle, VERSION, COMMIT)


def test_partial_baseline_not_published(tmp_path):
    registry = tmp_path / "profiles.tsv"
    (tmp_path / "ada.jsonld").write_bytes((ROOT / "docs/examples/ada.jsonld").read_bytes())
    registry.write_bytes((ROOT / "docs/examples/profiles.tsv").read_bytes())
    build, state = crawl(tmp_path, registry)
    assert json.loads((build / "crawl-report.json").read_bytes())["counts"]["missing"] == 2
    with pytest.raises(ValueError, match="all enabled sources"):
        make_bundle(build, state, tmp_path / "bundle", VERSION, COMMIT, fixtures=True)
    assert not (tmp_path / "bundle").exists()
