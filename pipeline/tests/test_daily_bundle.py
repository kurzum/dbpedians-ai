"""Rehearse releases locally with fixture profiles, never with a publishing token."""
import gzip
import json
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from zipfile import ZipFile

import pytest
from rdflib import Graph, URIRef
from rdflib.namespace import OWL, PROV

from dbpedians import cli, source_state
from dbpedians.publish.dataset_bundle import AGGREGATE, MANIFEST, SOURCES, make_bundle, verify_bundle
from dbpedians.publish.release_check import decision

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "e" * 64
A, B = "ada-demo", "lin-demo"


def crawl(work, name, *, initialize=False, in_process=False):
    out = work / name
    cmd = [sys.executable, "-m", "dbpedians", "crawl", "--fixtures", "--registry", str(work / "profiles.tsv"),
           "--out", str(out), "--state", str(work / "state.json")]
    if initialize:
        cmd.append("--initialize-state")
    if in_process:
        return out, cli.main(cmd[3:])
    return out, subprocess.run(cmd, cwd=ROOT, check=False).returncode


def prepare(tmp_path):
    examples = ROOT / "examples/profiles"
    for filename in ("ada.jsonld", "lin.ttl"):
        copyfile(examples / filename, tmp_path / filename)
    (tmp_path / "profiles.tsv").write_text(
        f"slug\tprofile_url\tenabled\tcomment\n{A}\t./ada.jsonld\ttrue\tfixture\n"
        f"{B}\t./lin.ttl\ttrue\tfixture\n", encoding="utf-8")
    initial, status = crawl(tmp_path, "initial", initialize=True)
    assert status == 0
    published = tmp_path / "published"
    first = make_bundle(initial, tmp_path / "state.json", published, COMMIT, fixtures=True)
    return published, first


@pytest.mark.parametrize("failure,reason", [("timeout", "timed out"), ("syntax", "invalid RDF syntax")])
def test_a_changes_b_stays_in_both_downloads(tmp_path, monkeypatch, failure, reason):
    published, first = prepare(tmp_path)
    real_payload = cli.local_payload

    def timeout_b(path):
        if path.name == "lin.ttl":
            if failure == "timeout":
                raise TimeoutError("simulated source timeout")
            return b'@prefix invalid turtle .'
        return real_payload(path)

    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(cli, "local_payload", timeout_b)
    timeout_only, code = crawl(tmp_path, "timeout-only", in_process=True)
    assert decision(timeout_only, code, published / MANIFEST)["decision"] == "unchanged"

    profile = tmp_path / "ada.jsonld"
    profile.write_text(profile.read_text().replace("Ada Demo", "Ada Updated 東京"), encoding="utf-8")
    changed, code = crawl(tmp_path, "changed", in_process=True)
    assert decision(changed, code, published / MANIFEST)["decision"] == "changed"
    state = tmp_path / "state.json"
    with pytest.raises(ValueError, match="all enabled sources"):
        make_bundle(changed, state, tmp_path / "strict", COMMIT, fixtures=True)
    report = json.loads((changed / "crawl-report.json").read_bytes())
    stale = next(row for row in report["profiles"] if row["slug"] == B)
    assert stale["status"] == "stale" and reason in stale["reason"]

    new = tmp_path / "candidate"
    candidate = make_bundle(changed, state, new, COMMIT, fixtures=True, daily=True)
    assert candidate["coverage"] == {"fresh": 1, "stale": 1, "missing": 0}
    assert candidate == verify_bundle(new, candidate["data_version"], COMMIT, fixtures=True)
    first_b = next(row for row in first["sources"] if row["slug"] == B)
    assert next(row for row in candidate["sources"] if row["slug"] == B) == dict(first_b, status="stale")
    with ZipFile(published / SOURCES) as old, ZipFile(new / SOURCES) as archive:
        kept = archive.read(f"{B}/profile.nt")
        assert kept == old.read(f"{B}/profile.nt")
        assert "Ada Updated 東京".encode() in archive.read(f"{A}/profile.nt")
        assert "reason" not in archive.read("coverage.json").decode()
    aggregate = gzip.decompress((new / AGGREGATE).read_bytes())
    assert set(kept.split(b"\n")) <= set(aggregate.split(b"\n"))
    assert "Ada Updated 東京".encode() in aggregate
    assert "reason" not in (new / MANIFEST).read_text()
    assert not (new / "crawl-report.json").exists()


def test_never_validated_is_listed_without_an_rdf_file_and_all_failed_cannot_bundle(tmp_path):
    prepare(tmp_path)
    state = tmp_path / "state.json"
    state.unlink()
    (tmp_path / "lin.ttl").unlink()
    initial, code = crawl(tmp_path, "missing", initialize=True)
    assert code == 0
    out = tmp_path / "partial"
    partial = make_bundle(initial, state, out, COMMIT, fixtures=True, daily=True)
    assert partial["coverage"] == {"fresh": 1, "stale": 0, "missing": 1}
    missing = next(row for row in partial["sources"] if row["slug"] == B)
    assert missing["retrieved_at"] is None and missing["rdf_sha256"] is None
    with ZipFile(out / SOURCES) as archive:
        assert set(archive.namelist()) == {f"{A}/profile.nt", "coverage.json"}

    (tmp_path / "ada.jsonld").unlink()
    failed, code = crawl(tmp_path, "failed")
    assert code != 0
    assert decision(failed, code, out / MANIFEST)["decision"] == "failed-crawl"
    with pytest.raises(ValueError, match="valid fresh source"):
        make_bundle(failed, state, tmp_path / "forbidden", COMMIT, fixtures=True, daily=True)


def test_release_upgrades_legacy_stale_projection_without_refetch(tmp_path):
    prepare(tmp_path)
    state = tmp_path / "state.json"
    saved = source_state.load(state, fixtures=True)
    graph, record = source_state.restore(B, saved[B])
    dbpid, webid = URIRef(record["id"]), URIRef(record["webid"])
    legacy = URIRef(str(dbpid).partition("#")[0] + "/profile.ttl")
    projection = URIRef(str(dbpid).partition("#")[0] + ".ttl")
    outbound = (dbpid, OWL.sameAs, webid)
    inbound = (webid, OWL.sameAs, dbpid)
    provenance = (projection, PROV.wasDerivedFrom, URIRef(record["source"]))
    stamp = saved[B]["last_validated_at"]
    graph.remove(outbound).remove(provenance).add(inbound)
    graph.add((legacy, PROV.wasDerivedFrom, URIRef(record["source"])))
    saved[B] = source_state.snapshot(B, saved[B]["registry_source"], stamp, graph, record)
    source_state.save(state, saved, fixtures=True)
    (tmp_path / "lin.ttl").unlink()

    built, code = crawl(tmp_path, "upgrade")
    assert code == 0
    out = tmp_path / "upgraded-bundle"
    manifest = make_bundle(built, state, out, COMMIT, fixtures=True, daily=True)
    assert manifest == verify_bundle(out, manifest["data_version"], COMMIT, fixtures=True)
    source = next(row for row in manifest["sources"] if row["slug"] == B)
    assert source["status"] == "stale" and source["retrieved_at"] == stamp
    with ZipFile(out / SOURCES) as archive:
        parts = {slug: Graph().parse(data=archive.read(f"{slug}/profile.nt"), format="nt") for slug in (A, B)}
    merged = Graph().parse(data=gzip.decompress((out / AGGREGATE).read_bytes()), format="nt")
    for result in (parts[B], merged):
        assert outbound in result and inbound not in result and provenance in result
        assert not list(result.triples((legacy, None, None)))
    assert len(list(parts[A].triples((None, PROV.wasDerivedFrom, None)))) == 1

    replay, code = crawl(tmp_path, "upgrade-replay")
    assert decision(replay, code, out / MANIFEST)["decision"] == "unchanged"
