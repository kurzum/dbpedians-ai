"""Run several independent CLI crawls against a changing, local registry."""
import json
import shutil
import sys
import subprocess
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, FOAF

from dbpedians.publish.release_check import decision
from dbpedians.extract.registry import canonical

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def workspace(tmp_path):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(ROOT / "examples" / "profiles", fixtures)
    registry = fixtures / "profiles.tsv"
    registry.write_text("\n".join(registry.read_text().splitlines()[:3]) + "\n")
    build = tmp_path / "build"
    state = tmp_path / "private" / "sources.json"

    def crawl(*flags, out=build):
        return subprocess.run(
            [sys.executable, "-m", "dbpedians", "crawl", "--fixtures",
             "--registry", str(registry), "--out", str(out), "--state", str(state), *flags],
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
    first = crawl("--initialize-state")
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
    assert crawl("--initialize-state").returncode == 0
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
    assert crawl("--initialize-state").returncode == 0
    previous = baseline(build, state.parent / "release.json")
    registry.write_text("\n".join(registry.read_text().splitlines()[:2]) + "\n")
    assert crawl().returncode == 0
    assert "lin-demo" not in json.loads(state.read_text())["profiles"]
    assert (URIRef(canonical("lin-demo")), None, None) not in graph(build)
    assert decision(build, 0, previous)["decision"] == "changed"


def test_corrupt_snapshot_will_not_be_silently_discarded(workspace):
    fixtures, _, build, state, crawl = workspace
    assert crawl("--initialize-state").returncode == 0
    persisted = json.loads(state.read_text())
    persisted["profiles"]["lin-demo"]["rdf_nt"] += "# corrupt\n"
    state.write_text(json.dumps(persisted))
    before = (build / "profiles.nt").read_bytes()
    (fixtures / "lin.ttl").unlink()
    result = crawl()
    assert result.returncode == 1
    assert "Unusable saved snapshot for lin-demo" in result.stderr
    assert (build / "profiles.nt").read_bytes() == before


def test_missing_checkpoint_blocks_fresh_runner_until_restored(workspace, tmp_path):
    fixtures, _, build, state, crawl = workspace
    assert crawl("--initialize-state").returncode == 0
    before = state.read_bytes()
    previous = baseline(build, state.parent / "release.json")
    original_graph = (build / "profiles.nt").read_bytes()
    accidental_reset = crawl("--initialize-state")
    assert accidental_reset.returncode == 1
    assert "already exists" in accidental_reset.stderr
    assert state.read_bytes() == before

    (fixtures / "lin.ttl").unlink()
    ada = fixtures / "ada.jsonld"
    ada.write_text(ada.read_text().replace("Builds developer tools", "Builds open developer tools"))
    state.unlink()
    new_build = tmp_path / "fresh-runner"
    failed = crawl(out=new_build)
    assert failed.returncode == 1
    assert "Expected source state is missing" in failed.stderr
    assert not state.exists()
    assert not new_build.exists()
    assert (build / "profiles.nt").read_bytes() == original_graph
    assert decision(new_build, failed.returncode, previous)["decision"] == "failed-crawl"

    state.write_bytes(before)
    assert crawl(out=new_build).returncode == 0
    assert records(new_build)["lin-demo"]["status"] == "stale"
    assert (URIRef(canonical("lin-demo")), FOAF.name, Literal("Lin Demo")) in graph(new_build)
    assert decision(new_build, 0, previous)["decision"] == "changed"


def test_unchanged_graph_still_refreshes_checkpoint(workspace):
    _, _, build, state, crawl = workspace
    assert crawl("--initialize-state").returncode == 0
    previous = baseline(build, state.parent / "release.json")
    first = json.loads(state.read_bytes())["profiles"]["ada-demo"]
    assert crawl().returncode == 0
    refreshed = json.loads(state.read_bytes())["profiles"]["ada-demo"]
    assert refreshed["last_validated_at"] > first["last_validated_at"]
    assert refreshed["rdf_sha256"] == first["rdf_sha256"]
    assert decision(build, 0, previous)["decision"] == "unchanged"


def test_checkpoint_survives_fresh_git_workspaces(workspace, tmp_path):
    fixtures, _, build, state, crawl = workspace
    remote = tmp_path / "private.git"

    def git(*args):
        return subprocess.check_output(["git", *map(str, args)], text=True).strip()

    def checkpoint(reader, *args, dest=remote):
        return subprocess.run(
            [sys.executable, "-m", "dbpedians.checkpoint", "--remote", str(dest), *map(str, args)],
            cwd=reader, text=True, capture_output=True,
        )

    git("init", "--bare", "--object-format=sha256", remote)
    first_runner, second_runner = tmp_path / "runner-1", tmp_path / "runner-2"
    for runner in (first_runner, second_runner):
        git("init", "--object-format=sha256", runner)
        git("-C", runner, "config", "user.name", "Fixture Runner")
        git("-C", runner, "config", "user.email", "fixture@example.test")

    assert checkpoint(first_runner, "restore", state).returncode == 1
    assert checkpoint(first_runner, "restore", state, "--initialize").stdout.strip() == "uninitialized"
    assert crawl("--initialize-state").returncode == 0
    before = state.read_bytes()
    first = checkpoint(first_runner, "advance", state, "--expect", "uninitialized", "--report", build / "crawl-report.json", "--fixtures")
    assert first.returncode == 0, first.stderr
    old_tip = first.stdout.strip()
    assert len(old_tip) == 64
    state.unlink()
    assert checkpoint(second_runner, "restore", state, "--initialize").returncode == 1
    assert checkpoint(second_runner, "restore", state).stdout.strip() == old_tip
    assert json.loads(state.read_bytes()) == json.loads(before)
    assert git("--git-dir", remote, "ls-tree", "-r", "--name-only", old_tip).splitlines() == [
        "checkpoint.json", "crawl-report.json", "sources/ada-demo/last-good.nt",
        "sources/ada-demo/meta.json", "sources/lin-demo/last-good.nt", "sources/lin-demo/meta.json"]

    prior = baseline(build, state.parent / "release.json")
    assert crawl(out=tmp_path / "second-build").returncode == 0
    assert decision(tmp_path / "second-build", 0, prior)["decision"] == "unchanged"
    assert state.read_bytes() != before
    second = checkpoint(second_runner, "advance", state, "--expect", old_tip, "--report", tmp_path / "second-build" / "crawl-report.json", "--fixtures")
    assert second.returncode == 0, second.stderr
    new_tip = second.stdout.strip()
    ref = "refs/heads/dbpedians-source-state"
    assert new_tip != old_tip
    assert git("--git-dir", remote, "rev-parse", f"{ref}^") == old_tip
    late_writer = checkpoint(first_runner, "advance", state, "--expect", old_tip, "--report", tmp_path / "second-build" / "crawl-report.json", "--fixtures")
    assert late_writer.returncode == 1
    assert git("--git-dir", remote, "rev-parse", ref) == new_tip


def test_fixture_branch_keeps_stale_rdf_and_report_together(workspace, tmp_path, monkeypatch):
    from dbpedians import checkpoint

    fixtures, _, build, state, crawl = workspace
    remote = tmp_path / "private.git"
    workstation = tmp_path / "writer"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", str(workstation)], check=True)
    monkeypatch.chdir(workstation)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Fixture")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "fixture@example.test")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Fixture")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "fixture@example.test")
    remote = str(remote)
    report = build / "crawl-report.json"

    assert checkpoint.restore(remote, state, initialize=True, fixture_run="123") == "uninitialized"
    assert crawl("--initialize-state").returncode == 0
    with pytest.raises(ValueError, match="only"):
        checkpoint.advance(remote, state, "uninitialized", report=report, fixture_run="123")
    first = checkpoint.advance(remote, state, "uninitialized", report=report, fixtures=True, fixture_run="123")
    assert checkpoint.tip(remote) is None
    with pytest.raises(ValueError, match="missing"):
        checkpoint.restore(remote, tmp_path / "missing.json", fixture_run="124")

    (fixtures / "lin.ttl").unlink()
    assert crawl().returncode == 0
    incompatible = tmp_path / "wrong-report.json"
    d = json.loads(report.read_bytes())
    d["profiles"][1]["rdf_sha256"] = "0" * 64
    incompatible.write_text(json.dumps(d))
    with pytest.raises(ValueError, match="report does not match"):
        checkpoint.advance(remote, state, first, report=incompatible, fixtures=True, fixture_run="123")
    assert checkpoint.tip(remote, checkpoint.state_ref("123")) == first

    second = checkpoint.advance(remote, state, first, report=report, fixtures=True, fixture_run="123")
    assert second != first
    assert checkpoint.git("show", f"{second}:sources/lin-demo/last-good.nt") == checkpoint.git(
        "show", f"{first}:sources/lin-demo/last-good.nt")
    diagnostics = json.loads(checkpoint.git("show", f"{second}:crawl-report.json"))
    assert diagnostics["profiles"][1]["status"] == "stale"
    assert diagnostics["profiles"][1]["reason"]
    restored = tmp_path / "restored.json"
    assert checkpoint.restore(remote, restored, fixture_run="123") == second
    assert json.loads(restored.read_bytes()) == json.loads(state.read_bytes())


def test_public_status_reports_outages_without_diagnostics(workspace):
    from dbpedians.checkpoint_folder import pack, unpack

    fixtures, _, build, state, crawl = workspace
    assert crawl("--initialize-state", "--public-status").returncode == 0
    before = records(build)
    previous = baseline(build, state.parent / "release.json")
    (fixtures / "lin.ttl").unlink()
    result = crawl("--public-status")
    assert result.returncode == 0, result.stderr
    status = records(build)
    assert status["lin-demo"]["status"] == "stale"
    assert status["lin-demo"]["rdf_sha256"] == before["lin-demo"]["rdf_sha256"]
    assert all("reason" not in row and "resolved_source" not in row for row in status.values())
    assert "FileNotFoundError" not in result.stderr
    assert "FileNotFoundError" not in (build / "summary.md").read_text()
    saved, _ = unpack(pack(state, build / "crawl-report.json", fixtures=True), fixture_ref=True)
    assert len(saved) == 2
    assert decision(build, 0, previous)["decision"] == "unchanged"

    old = state.read_bytes()
    (fixtures / "ada.jsonld").unlink()
    failed = crawl("--public-status")
    assert failed.returncode == 1
    assert state.read_bytes() == old
    assert all(row["status"] == "stale" and "reason" not in row for row in records(build).values())
    assert "FileNotFoundError" not in failed.stderr
