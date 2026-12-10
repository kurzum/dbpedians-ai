"""Run several independent CLI crawls against a changing, local registry."""
import json
import shutil
import sys
import subprocess
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, FOAF

from dbpedians.release_check import decision
from dbpedians.registry import canonical

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def workspace(tmp_path):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(ROOT / "docs" / "examples", fixtures)
    registry = fixtures / "profiles.tsv"
    registry.write_text("\n".join(registry.read_text().splitlines()[:3]) + "\n")
    build = tmp_path / "build"
    state = tmp_path / "private" / "sources.json"

    def crawl():
        return subprocess.run(
            [sys.executable, "-m", "dbpedians", "crawl", "--fixtures",
             "--registry", str(registry), "--out", str(build), "--state", str(state)],
            cwd=ROOT, capture_output=True, text=True,
        )

    return fixtures, registry, build, state, crawl


def records(build):
    return {entry["slug"]: entry for entry in json.loads(
        (build / "crawl-report.json").read_text())["profiles"]}


def graph(build):
    return Graph().parse(build / "profiles.nt", format="nt")


def baseline(build, path):
    d = decision(build, 0)
    path.write_text(json.dumps({"schema_version": 1, "dataset_sha256": d["dataset_sha256"]}))
    return path


def test_a_changes_b_fails_then_recovers(workspace):
    fixtures, _, build, state, crawl = workspace
    first = crawl()
    assert first.returncode == 0, first.stderr
    old = records(build)
    previous = baseline(build, state.parent / "release.json")
    saved_b = (fixtures / "lin.ttl").read_bytes()
    (fixtures / "lin.ttl").unlink()
    ada = fixtures / "ada.jsonld"
    ada.write_text(ada.read_text().replace("Builds developer tools", "Builds open developer tools"))
    next_run = crawl()
    assert next_run.returncode == 0, next_run.stderr
    status = records(build)
    assert status["ada-demo"]["rdf_sha256"] != old["ada-demo"]["rdf_sha256"]
    assert status["lin-demo"]["rdf_sha256"] == old["lin-demo"]["rdf_sha256"]
    assert status["lin-demo"]["last_validated_at"] == old["lin-demo"]["last_validated_at"]
    assert status["lin-demo"]["status"] == "stale"
    assert "FileNotFoundError" in status["lin-demo"]["reason"]
    assert "FileNotFoundError" in (build / "summary.md").read_text()
    assert not (build / "site" / "crawl-report.json").exists()
    assert (URIRef(canonical("lin-demo")), FOAF.name, Literal("Lin Demo")) in graph(build)
    assert (URIRef(canonical("ada-demo")), DCTERMS.description,
            Literal("Builds open developer tools for multilingual knowledge graphs.")) in graph(build)
    assert decision(build, 0, previous)["decision"] == "changed"
    current = baseline(build, state.parent / "new-release.json")
    assert crawl().returncode == 0
    assert decision(build, 0, current)["decision"] == "unchanged"
    (fixtures / "lin.ttl").write_bytes(saved_b)
    assert crawl().returncode == 0
    assert records(build)["lin-demo"]["status"] == "valid"
    assert decision(build, 0, current)["decision"] == "unchanged"


def test_first_partial_is_missing_not_removed_and_all_failed_preserves_build(workspace):
    fixtures, _, build, state, crawl = workspace
    (fixtures / "lin.ttl").unlink()
    assert crawl().returncode == 0
    assert records(build)["lin-demo"]["status"] == "missing"
    assert decision(build, 0)["missing_count"] == 1
    assert decision(build, 0)["decision"] == "first-snapshot"
    old_dump = (build / "profiles.nt").read_bytes()
    old_state = state.read_bytes()
    (fixtures / "ada.jsonld").unlink()
    failed = crawl()
    assert failed.returncode == 1
    assert records(build)["ada-demo"]["status"] == "stale"
    assert (build / "profiles.nt").read_bytes() == old_dump
    assert state.read_bytes() == old_state
    assert decision(build, failed.returncode)["decision"] == "failed-crawl"
    assert decision(build, 0)["decision"] == "failed-crawl"


def test_deliberate_registry_removal_drops_cached_graph(workspace):
    _, registry, build, state, crawl = workspace
    assert crawl().returncode == 0
    previous = baseline(build, state.parent / "release.json")
    registry.write_text("\n".join(registry.read_text().splitlines()[:2]) + "\n")
    assert crawl().returncode == 0
    assert "lin-demo" not in json.loads(state.read_text())["profiles"]
    assert (URIRef(canonical("lin-demo")), None, None) not in graph(build)
    assert decision(build, 0, previous)["decision"] == "changed"


def test_corrupt_snapshot_will_not_be_silently_discarded(workspace):
    fixtures, _, build, state, crawl = workspace
    assert crawl().returncode == 0
    persisted = json.loads(state.read_text())
    persisted["profiles"]["lin-demo"]["rdf_nt"] += "# corrupt\n"
    state.write_text(json.dumps(persisted))
    before = (build / "profiles.nt").read_bytes()
    (fixtures / "lin.ttl").unlink()
    result = crawl()
    assert result.returncode == 1
    assert "Unusable saved snapshot for lin-demo" in result.stderr
    assert (build / "profiles.nt").read_bytes() == before
