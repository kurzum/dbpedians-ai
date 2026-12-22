"""M4.5 acceptance: raw lifecycle, phase checks and exact offline publication."""
import gzip
import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import FOAF, PROV

from dbpedians import replay, source_state
from dbpedians.cli import context_from
from dbpedians.extract.registry import Entry, canonical, canonical_turtle
from dbpedians.extract.snapshots import MARKER, RETENTION_DAYS, SnapshotError, SnapshotStore
from dbpedians.publish.dataset_bundle import AGGREGATE, MANIFEST, SOURCES, make_bundle
from dbpedians.publish.release_check import decision
from dbpedians.transform import export
from dbpedians.transform.checks import skipped_after

ROOT = Path(__file__).resolve().parents[2]
A, B, C = "test-minimal", "test-unicode", "test-links"
ALLOW = {A, B}
ENTRIES = [e for e in replay.fixture_registry(ROOT) if e.slug in {A, B, C}]
NOW = datetime.now(timezone.utc)
CONTEXT = context_from(ROOT)
COMMIT = "a" * 64
NICK = (URIRef(canonical(A)), FOAF.nick, Literal("Fictional Nick"))


def eligible(entry, graph, person):
    return entry.slug in ALLOW


def run(store, out, *, retrieve=None, allow=ALLOW, entries=ENTRIES, now=NOW, **kwargs):
    return replay.project(entries, store, out, CONTEXT, retrieve=retrieve,
                          eligible=eligible, approved_slugs=allow, now=now, **kwargs)


def rows(out):
    return {r["slug"]: r for r in json.loads((out / "crawl-report.json").read_bytes())["profiles"]}


def graph(out):
    return Graph().parse(out / "profiles.nt", format="nt")


def no_network(*args, **kwargs):
    raise AssertionError("Offline replay tried to use network")


def check(out, slug, identifier):
    return next(c for c in rows(out)[slug]["checks"] if c["id"] == identifier)


def proof(store, tmp_path, monkeypatch, *, now):
    monkeypatch.setattr("socket.create_connection", no_network)
    monkeypatch.setattr("socket.getaddrinfo", no_network)
    monkeypatch.setattr("rdflib.parser._urlopen", no_network)
    first, revised, again = (tmp_path / name for name in ("first", "revised", "again"))
    run(store, first, now=now)
    assert NICK not in graph(first)
    before = tmp_path / "before-bundle"
    make_bundle(first, first / "state.json", before, COMMIT, fixtures=True, daily=True)
    # A test-only rule change, not a production nickname publication decision.
    with patch.dict(export.TEXT, {"nickname": (FOAF.nick,)}), patch.dict(export.OUTPUT, {"nickname": FOAF.nick}):
        run(store, revised, now=now + timedelta(seconds=1))
        run(store, again, now=now + timedelta(seconds=2))
    old, new = graph(first), graph(revised)
    assert set(new) - set(old) == {NICK} and not set(old) - set(new)
    assert check(revised, A, "snapshot.integrity")["outcome"] == "pass"
    assert decision(revised, 0, before / MANIFEST)["decision"] == "changed"
    after = tmp_path / "after-bundle"
    make_bundle(revised, revised / "state.json", after, COMMIT, fixtures=True, daily=True)
    assert decision(again, 0, after / MANIFEST)["decision"] == "unchanged"
    assert rows(first)[A]["retrieved_at"] == rows(revised)[A]["retrieved_at"]
    assert rows(first)[A]["transformed_at"] != rows(revised)[A]["transformed_at"]
    aggregate = Graph().parse(data=gzip.decompress((after / AGGREGATE).read_bytes()), format="nt")
    assert isomorphic(aggregate, new)
    for entry in ENTRIES[:]:
        if entry.slug not in ALLOW:
            continue
        slug = entry.slug
        provenance = (URIRef(canonical_turtle(slug)), PROV.wasDerivedFrom, URIRef(entry.url))
        with ZipFile(after / SOURCES) as archive:
            rdf = Graph().parse(data=archive.read(f"{slug}/profile.nt"), format="nt")
        site = revised / "site" / "id"
        ttl = Graph().parse(site / f"{slug}.ttl", format="turtle")
        jsonld = Graph().parse(site / f"{slug}.jsonld", format="json-ld")
        html = (site / f"{slug}.html").read_text()
        embedded = Graph().parse(data=re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)[1],
                                 format="json-ld")
        for result in (aggregate, rdf, ttl, jsonld, embedded):
            assert provenance in result
            assert not list(result.triples((URIRef(canonical(slug).removesuffix("#me") + "/profile.ttl"), None, None)))
        assert all(isomorphic(rdf, result) for result in (ttl, jsonld, embedded))
        assert not list(site.rglob("document"))
    assert NICK in aggregate
    print("Offline fetches: 0; graph diff: +1 foaf:nick, -0; changed then unchanged; HTML/RDF/bundle equivalent.")
    print("Before SHA256:", decision(first, 0)["dataset_sha256"])
    print("After SHA256:", decision(revised, 0)["dataset_sha256"])


def test_fetch_once_rule_change_replay(tmp_path, monkeypatch):
    store = SnapshotStore(tmp_path / "raw")
    counts = Counter()
    fetch = replay.fixture_transport(ROOT)

    def retrieve(url):
        counts[url] += 1
        return fetch(url)

    seed = tmp_path / "seed"
    run(store, seed, retrieve=retrieve)
    assert counts == {e.url: 1 for e in ENTRIES}
    assert sorted(p.name for p in store.root.iterdir() if p.name != MARKER) == sorted(ALLOW)
    assert rows(seed)[C]["checks"] == [{
        "phase": 2, "id": "storage.opt_in", "priority": "P0", "outcome": "fail",
        "reason": "storage.denied", "action": "review-storage-permission",
    }]
    assert all(c["outcome"] == "skipped" for c in skipped_after(rows(seed)[C]["checks"], replay=False)
               if c["id"] != "storage.opt_in")
    for e in ENTRIES:
        if e.slug in ALLOW:
            assert store.load(e, allowed=True, now=NOW).payload == fetch(e.url)[0]
    assert NICK not in graph(seed)
    proof(store, tmp_path, monkeypatch, now=NOW)
    assert counts == {e.url: 1 for e in ENTRIES}


def test_downloaded_artifact_replay(tmp_path, monkeypatch):
    """The hosted second job runs the same proof against actual artifact bytes."""
    directory = os.getenv("DBPEDIANS_FIXTURE_ARTIFACTS")
    if not directory:
        pytest.skip("Hosted artifact download only")
    store = SnapshotStore(Path(directory), downloaded=True)
    assert {p.name for p in store.root.iterdir() if p.name != MARKER} == ALLOW
    proof(store, tmp_path, monkeypatch, now=datetime.now(timezone.utc))


def test_replace_delete_expire_and_integrity_independent(tmp_path):
    store = SnapshotStore(tmp_path / "raw")
    fetch = replay.fixture_transport(ROOT)
    run(store, tmp_path / "seed", retrieve=fetch)
    a, b = [next(e for e in ENTRIES if e.slug == slug) for slug in (A, B)]
    original_a, original_b = (store.load(e, allowed=True, now=NOW) for e in (a, b))

    def replacement(url):
        payload, resolved, media = fetch(url)
        if url == a.url:
            payload = payload.replace(b"Demo One", b"Updated demo")
        return payload, resolved, media

    later = NOW + timedelta(hours=1)
    run(store, tmp_path / "replace", retrieve=replacement, entries=[a, b], now=later)
    assert store.load(a, allowed=True, now=later).payload != original_a.payload
    assert store.load(b, allowed=True, now=later).payload == original_b.payload
    assert {p.name for p in store.path(A).iterdir()} == {"document", "meta.json"}
    store.remove(A)
    assert not store.path(A).exists() and store.path(B).exists()
    run(store, tmp_path / "deleted", now=later)
    assert rows(tmp_path / "deleted")[A]["status"] == "missing"
    assert check(tmp_path / "deleted", A, "snapshot.integrity")["reason"] == "snapshot.missing"
    assert rows(tmp_path / "deleted")[B]["status"] == "valid"
    # Restore A only, so B has an older expiry. At B's expiry A is still eligible.
    snap = replay.Snapshot(original_a.payload, a.url, a.url, later + timedelta(hours=1), original_a.media_type)
    store.save(a, snap, allowed=True)
    # Retention is 30 days from the successful fetch, not the replay.
    assert RETENTION_DAYS == 30
    old_stamp = store.load(b, allowed=True, now=later + timedelta(days=29)).retrieved_at
    assert old_stamp == later
    expired = later + timedelta(days=RETENTION_DAYS)
    run(store, tmp_path / "expired", now=expired)
    assert check(tmp_path / "expired", B, "snapshot.integrity")["reason"] == "snapshot.expired"
    assert rows(tmp_path / "expired")[A]["status"] == "valid"
    assert not store.path(B).exists()
    (store.path(A) / "document").write_bytes(b"corrupt")
    run(store, tmp_path / "corrupt", now=expired)
    assert check(tmp_path / "corrupt", A, "snapshot.integrity")["reason"] == "snapshot.invalid"
    assert not store.path(A).exists()


def test_denial_withdrawal_changed_registration_and_missing_required_field(tmp_path):
    store = SnapshotStore(tmp_path / "raw")
    fetch = replay.fixture_transport(ROOT)
    a, b = [next(e for e in ENTRIES if e.slug == slug) for slug in (A, B)]
    # Real/default path denies even a syntactically valid and identified input.
    replay.project([a], store, tmp_path / "denied", CONTEXT, retrieve=fetch, approved_slugs={A}, now=NOW)
    assert not store.path(A).exists()
    assert rows(tmp_path / "denied")[A]["checks"][0]["id"] == "storage.opt_in"
    run(store, tmp_path / "seed", retrieve=fetch)
    # Withdrawal before replay deletes retained bytes and blocks old projection.
    run(store, tmp_path / "withdrawn", allow={B})
    assert not store.path(A).exists() and store.path(B).exists()
    assert not list(graph(tmp_path / "withdrawn").triples((URIRef(canonical(A)), None, None)))
    assert check(tmp_path / "withdrawn", A, "storage.opt_in")["reason"] == "storage.denied"
    # A registration URL change cannot reuse a previous eligible snapshot.
    changed = Entry(B, b.url.replace("unicode.ttl", "replacement.ttl"), True)
    run(store, tmp_path / "changed", entries=[changed], allow={B})
    assert check(tmp_path / "changed", B, "snapshot.integrity")["reason"] == "snapshot.invalid"
    assert not store.path(B).exists()
    def no_name(url):
        data = json.loads(fetch(url)[0])
        del data["name"]
        return json.dumps(data).encode(), url, "application/ld+json"
    run(store, tmp_path / "no-name", entries=[a], retrieve=no_name)
    assert store.path(A).exists()
    assert check(tmp_path / "no-name", A, "person.name")["priority"] == "P1"
    assert check(tmp_path / "no-name", A, "person.name")["outcome"] == "fail"
    assert rows(tmp_path / "no-name")[A]["status"] == "missing"


def test_transient_failure_preserves_permitted_last_good_only(tmp_path):
    store = SnapshotStore(tmp_path / "raw")
    fetch = replay.fixture_transport(ROOT)
    seed = tmp_path / "seed"
    run(store, seed, retrieve=fetch)

    def fail_a(url):
        if A in url or url.endswith("minimal.jsonld"):
            raise TimeoutError("PRIVATE-MARKER")
        return fetch(url)

    out = tmp_path / "stale"
    run(store, out, retrieve=fail_a, now=NOW + timedelta(hours=1), previous_state=seed / "state.json")
    assert rows(out)[A]["status"] == "stale"
    assert rows(out)[A]["last_validated_at"] == rows(seed)[A]["last_validated_at"]
    assert "PRIVATE-MARKER" not in (out / "crawl-report.json").read_text()
    assert check(out, A, "source.fetch")["outcome"] == "fail"
    assert check(out, A, "rdf.parse")["outcome"] == "skipped"
    assert (out / "site" / "id" / f"{A}.ttl").exists()
    withdrawn = tmp_path / "stale-withdrawn"
    run(store, withdrawn, retrieve=fail_a, now=NOW + timedelta(hours=2),
        previous_state=seed / "state.json", allow={B})
    assert not store.path(A).exists()
    assert rows(withdrawn)[A]["status"] == "missing"
    assert not (withdrawn / "site" / "id" / f"{A}.ttl").exists()


def test_cross_run_activation_verification_and_targeted_retirement(tmp_path):
    import io
    from dbpedians.extract.fixture_artifacts import (
        ACTIVATION, CANDIDATE, PREFIX, REPOSITORY, WORKFLOW, Artifacts,
    )
    store = SnapshotStore(tmp_path / "raw")
    run(store, tmp_path / "seed", retrieve=replay.fixture_transport(ROOT))
    inventory, archives = {}, {}

    def add(artifact_id, name, rid, files):
        inventory[artifact_id] = {"name": name, "id": artifact_id, "expired": False,
                                  "workflow_run": {"id": rid}}
        data = io.BytesIO()
        with ZipFile(data, "w") as archive:
            for filename, payload in files.items():
                archive.writestr(filename, payload)
        archives[artifact_id] = data.getvalue()

    def files(slug):
        return {p.name: p.read_bytes() for p in store.path(slug).iterdir()}

    def api(*args):
        path = args[-1]
        if args[:2] == ("--method", "DELETE"):
            del inventory[int(path.split("/")[-1])]
            return None
        if "/actions/runs/" in path:
            number = int(path.split("/")[-1])
            return {"path": WORKFLOW, "head_branch": "untrusted-pr" if number == 94 else "main",
                    "head_repository": {"full_name": REPOSITORY}, "event": "push",
                    "run_attempt": 1, "run_number": number}
        return [{"artifacts": list(inventory.values())}]

    add(11, PREFIX + A, 91, files(A))
    add(12, PREFIX + B, 91, files(B))
    add(13, CANDIDATE + "92-1-" + A, 92, {"document": b"incomplete"})
    add(14, CANDIDATE + "94-1-" + A, 94, files(A))
    add(15, "production-raw-test-minimal", 91, files(A))
    client = Artifacts(api, archives.__getitem__)
    assert client.selection(A)[1]["id"] == 11
    with pytest.raises(ValueError):
        client.prepare_activation(A, CANDIDATE + "92-1-" + A, store.path(A))
    assert client.selection(A)[1]["id"] == 11 and client.selection(B)[1]["id"] == 12
    assert {11, 12, 13, 14, 15} == set(inventory)
    # Valid upload without an activation is still not current.
    add(16, CANDIDATE + "93-1-" + A, 93, files(A))
    assert client.selection(A)[1]["id"] == 11
    record = client.prepare_activation(A, CANDIDATE + "93-1-" + A, store.path(A))
    add(17, ACTIVATION + "93-1-" + A, 93, {"activation.json": json.dumps(record).encode()})
    assert client.selection(A)[1]["id"] == 16
    assert client.retire(A, 93, 1) == {"slug": A, "current": 16, "removed": [11, 13]}
    assert 12 in inventory and 14 in inventory and 15 in inventory
    assert client.selection(B)[1]["id"] == 12
    # Withdrawal is durable before target deletion, and does not fall back.
    add(18, ACTIVATION + "95-1-" + A, 95, {"activation.json": json.dumps({
        "schema_version": 1, "slug": A, "withdrawn": True}).encode()})
    assert client.selection(A)[1] is None
    assert client.retire(A, 95, 1) == {"slug": A, "current": None, "removed": [16]}
    assert client.selection(A)[1] is None and client.selection(B)[1]["id"] == 12
    assert client.eligible([A, B]) == [B]
    # Even after marker expiry and loss, automatic push cannot reauthorize absent raw.
    del inventory[17], inventory[18]
    assert client.eligible([A, B]) == [B]
    assert {12, 14, 15} == set(inventory)
    print("Fixture artifact ID proof: incomplete 13 rejected, prior 11 and sibling 12 preserved; "
          "verified activation selects 16 before retiring 11 and 13; withdrawal removes 16, sibling 12 intact.")


def test_read_identity_priority_and_optional_link_counts(tmp_path):
    store = SnapshotStore(tmp_path / "raw")
    a, _, c = [next(e for e in ENTRIES if e.slug == slug) for slug in (A, B, C)]
    fetch = replay.fixture_transport(ROOT)

    def wrong_identity(url):
        data, final, media = fetch(url)
        return data.replace(canonical(A).encode(), canonical(B).encode()), final, media

    out = tmp_path / "identity"
    run(store, out, entries=[a], retrieve=wrong_identity)
    assert check(out, A, "identity.webid")["outcome"] == "fail"
    assert check(out, A, "storage.opt_in")["outcome"] == "skipped"
    assert not store.path(A).exists()

    def bad_syntax(url):
        return b"{ PRIVATE-PARSE-MARKER", url, "application/ld+json"

    out = tmp_path / "syntax"
    run(store, out, entries=[a], retrieve=bad_syntax)
    assert check(out, A, "rdf.parse")["outcome"] == "fail"
    assert check(out, A, "identity.webid")["outcome"] == "skipped"
    assert "PRIVATE-PARSE-MARKER" not in (out / "crawl-report.json").read_text()
    assert not store.path(A).exists()

    out = tmp_path / "optional"
    replay.project([c], store, out, CONTEXT, retrieve=fetch, approved_slugs={C},
                   eligible=lambda *_: True, now=NOW)
    result = check(out, C, "link.iri")
    assert result["priority"] == "P2" and result["outcome"] == "fail"
    assert result["accepted"] == result["rejected"] == 1
    assert rows(out)[C]["status"] == "valid"
    assert store.path(C).exists()
    assert set(graph(out).objects(URIRef(canonical(C)), FOAF.homepage)) == {URIRef("https://example.org/kept")}


def test_store_never_deletes_unrelated_directory(tmp_path):
    root = tmp_path / "unrelated"
    root.mkdir()
    content = root / "keep"
    content.mkdir()
    (content / "important.txt").write_text("do not remove")
    with pytest.raises(SnapshotError, match="store-unrecognized"):
        SnapshotStore(root).retain(set())
    with pytest.raises(SnapshotError, match="store-unrecognized"):
        SnapshotStore(root, downloaded=True).retain(set())
    assert (content / "important.txt").read_text() == "do not remove"


def test_p1_fresh_and_offline_keep_last_approved_projection(tmp_path):
    store = SnapshotStore(tmp_path / "raw")
    seed = tmp_path / "seed"
    fetch = replay.fixture_transport(ROOT)
    run(store, seed, retrieve=fetch)
    baseline = tmp_path / "baseline"
    make_bundle(seed, seed / "state.json", baseline, COMMIT, fixtures=True, daily=True)
    a = next(e for e in ENTRIES if e.slug == A)
    old_bytes = store.load(a, allowed=True, now=NOW).payload
    def no_name(url):
        data, resolved, media = fetch(url)
        if url == a.url:
            value = json.loads(data)
            del value["name"]
            data = json.dumps(value).encode()
        return data, resolved, media
    now = NOW + timedelta(hours=1)
    failure = tmp_path / "failure"
    run(store, failure, retrieve=no_name, previous_state=seed / "state.json", now=now)
    assert rows(failure)[A]["status"] == "stale"
    assert rows(failure)[A]["last_validated_at"] == rows(seed)[A]["last_validated_at"]
    assert store.load(a, allowed=True, now=now).payload != old_bytes
    assert check(failure, A, "person.name")["outcome"] == "fail"
    assert decision(failure, 0, baseline / MANIFEST)["decision"] == "unchanged"
    assert (failure / "site" / "id" / f"{A}.ttl").exists()
    offline = tmp_path / "offline"
    run(store, offline, previous_state=failure / "state.json", now=now)
    assert rows(offline)[A]["status"] == "stale"
    assert decision(offline, 0, baseline / MANIFEST)["decision"] == "unchanged"
    correction = tmp_path / "correction"
    run(store, correction, retrieve=fetch, previous_state=offline / "state.json",
        now=now + timedelta(seconds=1))
    assert rows(correction)[A]["status"] == "valid"
    assert decision(correction, 0, baseline / MANIFEST)["decision"] == "unchanged"
    def defective(graph, person, slug, *args, **kwargs):
        out, record = export.export_person(graph, person, slug, *args, **kwargs)
        if slug == A:
            out.remove((None, PROV.wasDerivedFrom, None))
        return out, record
    for phase in ("fresh", "replay"):
        out = tmp_path / phase
        run(store, out, retrieve=fetch if phase == "fresh" else None,
            projection=defective, previous_state=correction / "state.json",
            now=now + timedelta(seconds=2))
        assert check(out, A, "output.provenance")["outcome"] == "fail"
        assert rows(out)[A]["status"] == "stale"
        assert rows(out)[A]["last_validated_at"] == rows(correction)[A]["last_validated_at"]
        assert decision(out, 0, baseline / MANIFEST)["decision"] == "unchanged"


def test_missing_policy_is_noop_subset_keeps_other_snapshot(tmp_path, monkeypatch):
    store = SnapshotStore(tmp_path / "raw")
    run(store, tmp_path / "seed", retrieve=replay.fixture_transport(ROOT))
    original = {p.relative_to(store.root): p.read_bytes() for p in store.root.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        replay.project(ENTRIES, store, tmp_path / "missing", CONTEXT, now=NOW)
    assert not (tmp_path / "missing").exists()
    assert original == {p.relative_to(store.root): p.read_bytes() for p in store.root.rglob("*") if p.is_file()}
    a = next(e for e in ENTRIES if e.slug == A)
    run(store, tmp_path / "subset", entries=[a], allow={A})
    assert original == {p.relative_to(store.root): p.read_bytes() for p in store.root.rglob("*") if p.is_file()}
    monkeypatch.setattr("sys.argv", ["replay", "replay", "--store", str(store.root), "--out", str(tmp_path / "cli")])
    with pytest.raises(SystemExit) as exc:
        replay.main()
    assert exc.value.code != 0 and not (tmp_path / "cli").exists()


def test_shared_production_crawl_fixture_policy_parity(tmp_path):
    from dbpedians import cli
    registry = tmp_path / "registry.tsv"
    registry.write_text("slug\tprofile_url\tenabled\tcomment\n" + "".join(
        f"{e.slug}\t{e.url}\ttrue\tfictional\n" for e in ENTRIES))
    fetch = replay.fixture_transport(ROOT)
    live_store, replay_store = (SnapshotStore(tmp_path / name) for name in ("live-raw", "replay-raw"))
    state = tmp_path / "live-state.json"
    baseline = tmp_path / "bundle"
    def live(out, retrieve, init=False, projection=export.export_person):
        args = ["crawl", "--registry", str(registry), "--out", str(out), "--state", str(state), "--public-status"]
        if init:
            args.append("--initialize-state")
        assert cli.main(args, retrieve=retrieve, policy=eligible, raw_store=live_store,
                        approved_slugs=ALLOW, projection=projection) == 0
    a = next(e for e in ENTRIES if e.slug == A)
    def no_name(url):
        data, resolved, media = fetch(url)
        if url == a.url:
            value = json.loads(data)
            del value["name"]
            data = json.dumps(value).encode()
        return data, resolved, media
    def defective(graph, person, slug, *args, **kwargs):
        out, record = export.export_person(graph, person, slug, *args, **kwargs)
        if slug == A:
            out.remove((None, PROV.wasDerivedFrom, None))
        return out, record
    def defective_shape(graph, person, slug, *args, **kwargs):
        from rdflib.namespace import FOAF
        out, record = export.export_person(graph, person, slug, *args, **kwargs)
        if slug == A:
            out.remove((None, FOAF.name, None))
        return out, record
    previous = None
    for i, (transport, projection) in enumerate(((fetch, export.export_person),
                                                (no_name, export.export_person),
                                                (fetch, defective),
                                                (fetch, defective_shape),
                                                (fetch, export.export_person))):
        l, r = tmp_path / f"live{i}", tmp_path / f"replay{i}"
        live(l, transport, init=i==0, projection=projection)
        run(replay_store, r, retrieve=transport, previous_state=previous,
            now=NOW + timedelta(seconds=i), projection=projection)
        previous = r / "state.json"
        offline = tmp_path / f"offline{i}"
        run(replay_store, offline, now=NOW + timedelta(seconds=i), previous_state=previous, projection=projection)
        assert isomorphic(graph(l), graph(r)) and isomorphic(graph(l), graph(offline))
        for slug in (A, B, C):
            assert rows(offline)[slug]["status"] == rows(l)[slug]["status"]
            # Phase 1 transport IDs intentionally distinguish fetch and snapshot.
            def after_read(row):
                return [c for c in row["checks"] if c["id"] not in {"source.fetch", "snapshot.integrity"}]
            assert after_read(rows(offline)[slug]) == after_read(rows(l)[slug])

        for slug in (A, B, C):
            assert rows(l)[slug]["status"] == rows(r)[slug]["status"]
            assert rows(l)[slug]["checks"] == rows(r)[slug]["checks"]
        if i == 3:
            assert rows(l)[A]["status"] == "stale"
            assert check(l, A, "output.shacl")["outcome"] == "fail"
        if i == 0:
            assert check(l, A, "output.shacl")["outcome"] == "pass"
            make_bundle(r, previous, baseline, COMMIT, fixtures=True, daily=True)
        else:
            assert decision(r, 0, baseline / MANIFEST)["decision"] == decision(l, 0, baseline / MANIFEST)["decision"] == "unchanged"
    assert rows(l)[A]["status"] == "valid"
    # Normal production path neither stores raw nor rejects on skipped consent.
    normal = tmp_path / "normal"
    assert cli.main(["crawl", "--registry", str(registry), "--out", str(normal), "--public-status"],
                    retrieve=fetch) == 0
    assert check(normal, A, "storage.opt_in")["outcome"] == "skipped"
    assert rows(normal)[A]["status"] == "valid"


def test_explicit_deregistration_and_interrupted_local_replacement(tmp_path, monkeypatch):
    store = SnapshotStore(tmp_path / "raw")
    fetch = replay.fixture_transport(ROOT)
    run(store, tmp_path / "seed", retrieve=fetch)
    a, b = [next(e for e in ENTRIES if e.slug == slug) for slug in (A, B)]
    old = store.load(a, allowed=True, now=NOW)
    replace = Path.replace
    def fail_pending(path, target):
        if target == store.path(A) and path.name == A:
            raise OSError("interrupted candidate activation")
        return replace(path, target)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_pending)
        with pytest.raises(OSError):
            store.save(a, replay.Snapshot(old.payload, old.source, old.final_url,
                                         NOW + timedelta(hours=1), old.media_type), allowed=True)
    assert store.load(a, allowed=True, now=NOW) == old
    replay.project([b], store, tmp_path / "deregistered", CONTEXT, approved_slugs={B},
                   eligible=eligible, now=NOW, complete_registry=True)
    assert not store.path(A).exists() and store.path(B).exists()


def test_public_shared_processing_does_not_log_rejected_link_value(tmp_path, caplog, capsys):
    from dbpedians import cli
    marker = "PRIVATE-LINK-MARKER"
    c = next(e for e in ENTRIES if e.slug == C)
    registry = tmp_path / "registry.tsv"
    registry.write_text("slug\tprofile_url\tenabled\tcomment\n" + f"{c.slug}\t{c.url}\ttrue\tfictional\n")
    fetch = replay.fixture_transport(ROOT)
    def transport(url):
        payload, final, media = fetch(url)
        payload = payload.replace(b'"not a URL"', f'<https://example.test/{marker} space>'.encode())
        return payload, final, media
    out = tmp_path / "public"
    assert cli.main(["crawl", "--registry", str(registry), "--out", str(out), "--public-status"],
                    retrieve=transport) == 0
    assert check(out, C, "link.iri")["outcome"] == "fail"
    assert marker not in (out / "crawl-report.json").read_text()
    assert marker not in caplog.text
    captured = capsys.readouterr()
    assert marker not in captured.err and marker not in captured.out
