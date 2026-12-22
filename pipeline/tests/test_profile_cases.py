"""Run fictional profiles through the normal source checks, isolated from live state."""
import csv
import json
import os
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import urlopen

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import FOAF, OWL, PROV, RDFS

from dbpedians import cli
from dbpedians.extract.crawler import fetch
from dbpedians.extract.rdfio import CANONICAL_CONTEXT, parse
from dbpedians.extract.registry import canonical, read_registry
from dbpedians.publish.report import write_report

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "test-profiles"
BASE = "https://dbpedians.dbpedia.org/tests/"
LIVE = os.getenv("DBPEDIANS_LIVE_TESTS") == "1"
with (CASES / "manifest.tsv").open(encoding="utf-8") as stream:
    ROWS = list(csv.DictReader(stream, delimiter="\t"))


def test_manifest():
    files = {str(p.relative_to(CASES)) for p in CASES.rglob("*")
             if p.suffix in {".ttl", ".jsonld"}}
    from dbpedians.publish.test_profiles import consent_manifest
    consent = consent_manifest(CASES)
    assert {r["file"] for r in ROWS + consent} == files
    assert len(ROWS) == len({r["slug"] for r in ROWS})
    assert len(consent) == len({r["slug"] for r in consent})
    for entry in read_registry(ROOT / "profiles.tsv"):
        assert entry.slug not in {r["slug"] for r in ROWS + consent}
        assert not entry.url.startswith(BASE)
    for row in ROWS:
        assert row["outcome"] in {"accept", "partial", "reject"}
        if row["file"].endswith(".jsonld"):
            assert CANONICAL_CONTEXT in (CASES / row["file"]).read_text(encoding="utf-8")


@pytest.mark.skipif(not LIVE, reason="opt-in Pages check")
def test_published_context():
    # Check the published document independently of the parser's bundled context.
    with urlopen(CANONICAL_CONTEXT, timeout=15) as response:
        assert response.status == 200 and response.url == CANONICAL_CONTEXT
        assert response.headers.get_content_type() in {"application/json", "application/ld+json"}
        assert json.load(response) == json.loads((ROOT / "vocabulary/context.json").read_bytes())


@pytest.mark.parametrize("filename", ["valid/minimal.jsonld", "partial/removed-term.jsonld"])
def test_standard_jsonld_context_matches_crawler(filename, monkeypatch):
    body = (CASES / filename).read_bytes()
    source = BASE + filename
    bundled = cli.context_from(ROOT)
    document = json.loads(body)
    assert document["@context"] == CANONICAL_CONTEXT
    context_requests = []

    def open_context(request):
        assert LIVE and request.full_url == CANONICAL_CONTEXT, "Unexpected context fetch"
        response = urlopen(request, timeout=15)
        assert response.status == 200 and response.url == CANONICAL_CONTEXT
        context_requests.append(request.full_url)
        return response

    monkeypatch.setattr("rdflib.parser._urlopen", open_context)
    # The crawler expands its bundled context offline, even in live mode.
    warnings = []
    actual = parse(body, source, "application/ld+json", bundled, warnings=warnings)
    assert not context_requests
    # In live mode, standard RDFLib resolves the canonical URL over HTTPS. In
    # normal CI it processes the same authoritative context embedded inline.
    if not LIVE:
        document["@context"] = json.loads((ROOT / "vocabulary/context.json").read_bytes())["@context"]
    expected = Graph().parse(data=json.dumps(document), format="json-ld", publicID=source)
    assert context_requests == ([CANONICAL_CONTEXT] if LIVE else [])
    assert isomorphic(expected, actual)
    if filename.startswith("partial/"):
        subject = URIRef(source + "#me")
        assert (subject, RDFS.seeAlso, URIRef("https://example.org/kept")) in actual
        assert not list(actual.triples((subject, None, URIRef("https://example.org/ignored"))))
        assert [warning["field"] for warning in warnings] == ["candidateLinks"]
    else:
        assert not warnings


@pytest.fixture(scope="module")
def crawl(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("fictional-profiles")
    registry = tmp / "registry.tsv"
    registry.write_text("slug\tprofile_url\tenabled\tcomment\n" + "".join(
        f"{r['slug']}\t{BASE}{r['file']}\ttrue\ttest\n" for r in ROWS
    ), encoding="utf-8")

    def get_profile(url):
        assert url.startswith(BASE)
        path = (CASES / url.removeprefix(BASE)).resolve()
        assert path.is_relative_to(CASES)
        data = path.read_bytes()
        media = "text/turtle" if path.suffix == ".ttl" else "application/ld+json"
        if LIVE:
            body, resolved, content_type = fetch(url)
            assert resolved == url
            assert content_type.split(";")[0] == media
            assert body == data
            return body, resolved, content_type
        return data, url, media

    # Only replace transport. --fixtures would bypass the WebID source check.
    out = tmp / "build"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cli, "fetch", get_profile)
        assert cli.main(["crawl", "--registry", str(registry), "--out", str(out),
                         "--state", str(tmp / "state.json"), "--initialize-state"]) == 0
    report = json.loads((out / "crawl-report.json").read_bytes())
    graph = Graph().parse(out / "profiles.nt", format="nt")
    return {r["slug"]: r for r in report["profiles"]}, graph


@pytest.mark.parametrize("case", ROWS, ids=lambda r: r["file"])
def test_profile(case, crawl):
    reports, graph = crawl
    slug = case["slug"]
    row = reports[slug]
    subject = URIRef(canonical(slug))
    webid = URIRef(BASE + case["file"] + "#me")
    if case["outcome"] == "reject":
        assert row["status"] == "missing"
        assert case["diagnostic"] in row["reason"]
        assert not list(graph.triples((subject, None, None)))
        assert not list(graph.subjects(OWL.sameAs, webid))
        return

    assert row["status"] == "valid", row
    assert set(graph.objects(subject, OWL.sameAs)) == {webid}
    assert graph.value(subject, FOAF.name) is not None
    if slug == "test-unicode":
        assert (subject, FOAF.name, Literal("Zoë 示例")) in graph
    if slug == "test-links":
        assert set(graph.objects(subject, FOAF.homepage)) == {URIRef("https://example.org/kept")}
    if slug == "test-term":
        assert (subject, RDFS.seeAlso, URIRef("https://example.org/kept")) in graph
        assert not list(graph.triples((subject, None, URIRef("https://example.org/ignored"))))


@pytest.mark.parametrize("case", [r for r in ROWS if r["outcome"] == "partial"],
                         ids=lambda r: r["slug"])
def test_author_warning(case, crawl):
    row = crawl[0][case["slug"]]
    warning = next(w for w in row["warnings"] if w["field"] == case["diagnostic"])
    assert warning["reason"] and warning["action"]
    assert set(warning) == {"field", "reason", "action"}


def test_private_diagnostics_are_actionable_and_not_in_public_report(crawl, tmp_path):
    reports, _ = crawl
    assert "line" in reports["test-syntax"]["reason"] and "column" in reports["test-syntax"]["reason"]
    assert "line" in reports["test-turtle"]["reason"]
    out = tmp_path / "public.json"
    write_report(out, list(reports.values()), 4, 0, stateful=True, public=True)
    public = out.read_text(encoding="utf-8")
    assert '"warnings"' not in public
    assert all("reason" not in row for row in json.loads(public)["profiles"])
    assert '"reason": "rdf.parse.failed"' in public
    assert "candidateLinks" not in public and "not a URL" not in public


class EmbeddedGraph(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_jsonld = False
        self.graph = ""
        self.links = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script" and values.get("type") == "application/ld+json":
            self.in_jsonld = True
        if tag == "link" and values.get("rel") == "alternate":
            self.links[values["type"]] = values["href"]

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_jsonld = False

    def handle_data(self, data):
        if self.in_jsonld:
            self.graph += data


@pytest.mark.skipif(not LIVE, reason="opt-in Pages check")
def test_canonical_profile_representations():
    base = "https://dbpedians.dbpedia.org/id/kurzum"

    def get(path, media):
        with urlopen(path, timeout=15) as response:
            assert response.status == 200 and response.url == path
            assert response.headers.get_content_type() == media
            return response.read().decode("utf-8")

    html = get(base, "text/html")
    assert html == get(base + ".html", "text/html")
    assert 'id="me"' in html
    assert 'href="../v/"' in html and 'href="../"' in html
    parser = EmbeddedGraph()
    parser.feed(html)
    assert parser.links == {"text/turtle": "kurzum.ttl", "application/ld+json": "kurzum.jsonld"}
    embedded = Graph().parse(data=parser.graph, format="json-ld")
    jsonld = Graph().parse(data=get(base + ".jsonld", "application/ld+json"), format="json-ld")
    turtle = Graph().parse(data=get(base + ".ttl", "text/turtle"), format="turtle")
    assert isomorphic(embedded, jsonld) and isomorphic(jsonld, turtle)
    assert turtle.value(URIRef(base + "#me"), FOAF.name) is not None
    assert turtle.value(URIRef(base + ".ttl"), PROV.wasDerivedFrom) is not None


def test_storage_opt_in_context_turtle_jsonld_and_shape():
    from rdflib.namespace import XSD
    from pyshacl import validate as validate_shapes
    from dbpedians.transform.consent import CONSENT, SOURCE_CONSENT_SHAPE, consent_to_store
    from dbpedians.extract.registry import Entry

    context = cli.context_from(ROOT)
    assert context["consentToStoreAndProcess"] == "dbpedians:consentToStoreAndProcess"
    graphs = []
    person = URIRef("https://example.test/profile#me")
    for filename, media in (("true-turtle.ttl", "text/turtle"), ("true-jsonld.jsonld", "application/ld+json")):
        path = CASES / "consent" / filename
        source = "https://example.test/profile"
        slug = "test-opt-" + path.stem
        graph = parse(path.read_bytes(), source, media, context)
        if media == "application/ld+json":
            standard = json.loads(path.read_bytes())
            standard["@context"] = context
            assert isomorphic(graph, Graph().parse(data=json.dumps(standard), format="json-ld", publicID=source))
        assert set(graph.objects(person, CONSENT)) == {Literal(True, datatype=XSD.boolean)}
        assert consent_to_store(Entry(slug, source, True), graph, person)
        shape = Graph().parse(ROOT / "vocabulary/shapes.ttl", format="turtle")
        conforms, _, report = validate_shapes(graph, shacl_graph=shape,
                                              focus_nodes=[str(person)], use_shapes=[str(SOURCE_CONSENT_SHAPE)])
        assert conforms, report
        for obj in list(graph.objects(person, OWL.sameAs)):
            graph.remove((person, OWL.sameAs, obj))
        graphs.append(graph)
    assert isomorphic(graphs[0], graphs[1])
    # A true statement on another subject cannot authorize the verified WebID;
    # explicitly selecting the shape and focus node avoids a vacuous pass.
    graph = Graph()
    graph.add((URIRef("https://example.test/profile#other"), CONSENT, Literal(True)))
    conforms, results, _ = validate_shapes(graph, shacl_graph=shape,
                                           focus_nodes=[str(person)], use_shapes=[str(SOURCE_CONSENT_SHAPE)])
    assert not conforms and set(results.objects(None, URIRef("http://www.w3.org/ns/shacl#focusNode"))) == {person}


def _consent_rows():
    from dbpedians.publish.test_profiles import consent_manifest
    return consent_manifest(CASES)


def _consent_report(out):
    return {r["slug"]: r for r in json.loads((out / "crawl-report.json").read_bytes())["profiles"]}


def _consent_check(row, identifier):
    return next(c for c in row["checks"] if c["id"] == identifier)


@pytest.mark.parametrize("case", _consent_rows(), ids=lambda r: r["slug"])
def test_storage_opt_in_shape_matches_policy_on_verified_subject(case):
    from pyshacl import validate as validate_shapes
    from rdflib.namespace import SH
    from dbpedians.transform.consent import SOURCE_CONSENT_SHAPE, consent_to_store
    from dbpedians.transform.validator import verify_identity
    from dbpedians.extract.registry import Entry
    from dbpedians.publish.test_profiles import MEDIA
    path = CASES / case["file"]
    url = BASE + case["file"]
    if case["check"] == "rdf.parse":
        with pytest.raises(Exception):
            parse(path.read_bytes(), url, MEDIA[path.suffix], cli.context_from(ROOT))
        return
    graph = parse(path.read_bytes(), url, MEDIA[path.suffix], cli.context_from(ROOT), preserve_literal_spelling=True)
    if case["check"] == "identity.webid":
        with pytest.raises(ValueError):
            verify_identity(graph, case["slug"], url, url)
        return
    person = verify_identity(graph, case["slug"], url, url)
    allowed = consent_to_store(Entry(case["slug"], url, True), graph, person)
    assert allowed == (case["storage"] == "allow")
    shape = Graph().parse(ROOT / "vocabulary/shapes.ttl", format="turtle")
    conforms, results, _ = validate_shapes(graph, shacl_graph=shape,
                                           focus_nodes=[str(person)], use_shapes=[str(SOURCE_CONSENT_SHAPE)])
    assert conforms == allowed
    if not allowed:
        assert set(results.objects(None, SH.focusNode)) == {person}


def test_storage_opt_in_mixed_batch_actual_writes_projection_and_safe_reports(tmp_path, caplog, capsys):
    from dbpedians import replay, source_state
    from dbpedians.extract.snapshots import SnapshotStore
    from dbpedians.transform.consent import CONSENT, consent_to_store
    from dbpedians.extract.registry import Entry
    from dbpedians.publish.test_profiles import consent_inputs
    from rdflib.namespace import FOAF
    cases, sources = consent_inputs(CASES)
    entries = [Entry(r["slug"], BASE+r["file"], True) for r in cases]
    slugs = {e.slug for e in entries}
    registry = tmp_path / "registry.tsv"
    registry.write_text("slug\tprofile_url\tenabled\tcomment\n" + "".join(
        f"{e.slug}\t{e.url}\ttrue\tfictional\n" for e in entries))
    marker = b"PRIVATE-DENIED-PAYLOAD"
    def retrieve(url):
        data, media = sources[url]
        if url.endswith("/false.ttl"):
            data = data.replace(b"Fictional Opt-In", marker)
        return data, url, media

    live_store, replay_store = (SnapshotStore(tmp_path / name) for name in ("live-raw", "replay-raw"))
    live, offline = (tmp_path / name for name in ("live", "offline"))
    state = tmp_path / "state.json"
    assert cli.main(["crawl", "--registry", str(registry), "--state", str(state), "--initialize-state",
                     "--out", str(live), "--public-status"], retrieve=retrieve,
                    policy=consent_to_store, approved_slugs=slugs, raw_store=live_store) == 0
    replay.project(entries, replay_store, offline, cli.context_from(ROOT), retrieve=retrieve,
                   approved_slugs=slugs, eligible=consent_to_store)
    allowed = {r["slug"] for r in cases if r["storage"] == "allow"}
    expected_current = {r["slug"] for r in cases if r["status"] == "valid"}
    for store, out in ((live_store, live), (replay_store, offline)):
        actual = {p.name for p in store.root.iterdir() if p.is_dir()}
        assert actual == allowed
        report = _consent_report(out)
        rdf = Graph().parse(out / "profiles.nt", format="nt")
        assert not list(rdf.triples((None, CONSENT, None)))
        assert json.loads((out / "crawl-report.json").read_text())["accepted"] == len(expected_current)
        for case in cases:
            slug = case["slug"]
            row = report[slug]
            assert row["status"] == case["status"]
            result = _consent_check(row, case["check"])
            assert result["outcome"] == case["outcome"]
            if slug in allowed:
                path = store.path(slug)
                assert {p.name for p in path.iterdir()} == {"document", "meta.json"}
                assert (path / "document").read_bytes() == retrieve(row["source"])[0]
                assert _consent_check(row, "storage.opt_in")["outcome"] == "pass"
            else:
                assert not store.path(slug).exists()
                if case["check"] == "storage.opt_in":
                    assert row["checks"] == [{"phase": 2, "id": "storage.opt_in", "priority": "P0",
                                              "outcome": "fail", "reason": "storage.denied",
                                              "action": "review-storage-permission"}]
                    assert row["served"] == "unavailable" and "retrieved_at" not in row
                else:
                    assert _consent_check(row, "storage.opt_in")["outcome"] == "skipped"
            assert bool(list(rdf.triples((URIRef(canonical(slug)), None, None)))) == (slug in expected_current)
        partial = report["test-opt-links"]
        link = _consent_check(partial, "link.iri")
        assert link["priority"] == "P2" and link["accepted"] == 9 and link["rejected"] == 1
        assert set(rdf.objects(URIRef(canonical("test-opt-links")), FOAF.homepage)) == {
            URIRef(f"https://example.test/link-{i}") for i in range(1, 10)}
        required = report["test-opt-no-name"]
        assert _consent_check(required, "person.name")["priority"] == "P1"
        assert not list(rdf.triples((URIRef(canonical("test-opt-no-name")), None, None)))
        for path in [*store.root.rglob("*"), *out.rglob("*")]:
            if path.is_file():
                assert marker not in path.read_bytes()
    assert isomorphic(Graph().parse(live / "profiles.nt", format="nt"),
                      Graph().parse(offline / "profiles.nt", format="nt"))
    assert marker.decode() not in caplog.text
    captured = capsys.readouterr()
    assert marker.decode() not in captured.err and marker.decode() not in captured.out
    # Ordinary production publication is unchanged: no raw retention policy is
    # installed and the consent check is skipped, including for a true fixture.
    ordinary = tmp_path / "ordinary"
    assert cli.main(["crawl", "--registry", str(registry), "--state", str(tmp_path / "ordinary-state.json"),
                     "--initialize-state", "--out", str(ordinary), "--public-status"], retrieve=retrieve) == 0
    assert _consent_check(_consent_report(ordinary)["test-opt-true-jsonld"], "storage.opt_in")["outcome"] == "skipped"
    assert _consent_report(ordinary)["test-opt-false"]["status"] == "valid"


@pytest.mark.parametrize("change", ["false-with-invalid-required", "removed-with-invalid-optional", "deregister"])
def test_storage_opt_in_withdrawal_cannot_restore_previous_projection(tmp_path, change):
    from dbpedians import replay, source_state
    from dbpedians.extract.registry import Entry
    from dbpedians.extract.snapshots import SnapshotStore
    from dbpedians.transform.consent import consent_to_store
    from dbpedians.publish.test_profiles import consent_inputs
    from datetime import datetime, timedelta, timezone
    cases, sources = consent_inputs(CASES)
    rows = [r for r in cases if r["slug"] in {"test-opt-true-jsonld", "test-opt-true-turtle"}]
    a, b = (next(Entry(r["slug"], BASE+r["file"], True) for r in rows if r["slug"].endswith(suffix))
            for suffix in ("-jsonld", "-turtle"))
    entries = [a, b]
    store = SnapshotStore(tmp_path / "raw")
    now = datetime.now(timezone.utc)
    def fetch_fixture(url):
        data, media = sources[url]
        return data, url, media
    seed = tmp_path / "seed"
    replay.project(entries, store, seed, cli.context_from(ROOT), retrieve=fetch_fixture,
                   eligible=consent_to_store, approved_slugs={a.slug, b.slug}, now=now)
    sibling = store.load(b, allowed=True, now=now).payload
    # Transient outage still uses the eligible prior raw source and approved projection.
    def outage(url):
        if url == a.url:
            raise TimeoutError("PRIVATE-TIMEOUT")
        return fetch_fixture(url)
    stale = tmp_path / "stale"
    replay.project(entries, store, stale, cli.context_from(ROOT), retrieve=outage,
                   eligible=consent_to_store, approved_slugs={a.slug, b.slug}, now=now+timedelta(seconds=1),
                   previous_state=seed / "state.json")
    assert _consent_report(stale)[a.slug]["status"] == "stale"
    # Withdraw even when the changed profile also has invalid required/optional data.
    marker = "PRIVATE-WITHDRAWN-MARKER"
    def changed(url):
        data, resolved, media = fetch_fixture(url)
        if url == a.url:
            doc = json.loads(data)
            if change == "false-with-invalid-required":
                doc["consentToStoreAndProcess"] = False
                del doc["name"]
                doc["nick"] = marker
            else:
                del doc["consentToStoreAndProcess"]
                doc["homepage"] = marker + " space"
            data = json.dumps(doc).encode()
        return data, resolved, media
    output = tmp_path / "withdrawn"
    active = entries if change != "deregister" else [b]
    approved = {e.slug for e in active}
    replay.project(active, store, output, cli.context_from(ROOT), retrieve=changed, now=now+timedelta(seconds=2),
                   eligible=consent_to_store, approved_slugs=approved, previous_state=stale / "state.json",
                   complete_registry=True)
    assert not store.path(a.slug).exists()
    assert store.load(b, allowed=True, now=now+timedelta(seconds=2)).payload == sibling
    assert a.slug not in source_state.load(output / "state.json", fixtures=True)
    assert not (output / "site" / "id" / f"{a.slug}.ttl").exists()
    if change != "deregister":
        assert _consent_report(output)[a.slug]["checks"] == [
            {"phase": 2, "id": "storage.opt_in", "priority": "P0", "outcome": "fail",
             "reason": "storage.denied", "action": "review-storage-permission"}]
    for path in output.rglob("*"):
        if path.is_file():
            assert marker.encode() not in path.read_bytes()
    # Restoring an older approved state cannot recreate withdrawn raw data.
    later = tmp_path / "later"
    replay.project(active, store, later, cli.context_from(ROOT), eligible=consent_to_store,
                   approved_slugs=approved, now=now+timedelta(seconds=3), previous_state=seed / "state.json")
    assert a.slug not in source_state.load(later / "state.json", fixtures=True)


def test_storage_opt_in_cli_single_source_withdrawal_updates_current_state(tmp_path):
    from dbpedians.extract.snapshots import SnapshotStore
    from dbpedians.transform.consent import consent_to_store
    from dbpedians.publish.test_profiles import consent_inputs
    from dbpedians import source_state
    rows, sources = consent_inputs(CASES)
    case = next(r for r in rows if r["slug"] == "test-opt-true-jsonld")
    url = BASE+case["file"]
    slug = case["slug"]
    registry = tmp_path / "registry.tsv"
    registry.write_text("slug\tprofile_url\tenabled\tcomment\n"+f"{slug}\t{url}\ttrue\tfictional\n")
    state, out, store = tmp_path/"state.json", tmp_path/"out", SnapshotStore(tmp_path/"raw")
    argv = ["crawl", "--registry", str(registry), "--out", str(out), "--state", str(state), "--public-status"]
    def fetch_fixture(_url):
        data, media = sources[url]
        return data, url, media
    assert cli.main(argv+["--initialize-state"], retrieve=fetch_fixture, policy=consent_to_store,
                    raw_store=store, approved_slugs={slug}) == 0
    assert store.path(slug).exists() and source_state.load(state, fixtures=False)
    def withdraw(_url):
        data, final, media = fetch_fixture(_url)
        doc = json.loads(data)
        doc["consentToStoreAndProcess"] = False
        del doc["name"]
        return json.dumps(doc).encode(), final, media
    assert cli.main(argv, retrieve=withdraw, policy=consent_to_store,
                    raw_store=store, approved_slugs={slug}) == 0
    assert not store.path(slug).exists() and source_state.load(state, fixtures=False) == {}
    assert not Graph().parse(out/"profiles.nt", format="nt")
    assert _consent_report(out)[slug]["served"] == "unavailable"

def test_storage_opt_in_published_shape_excludes_consent():
    from rdflib.namespace import DCTERMS, RDF, SH
    from pyshacl import validate as validate_shapes
    from dbpedians.transform.consent import CONSENT
    from dbpedians.transform.validator import D
    graph = Graph()
    person = URIRef(canonical("test-opt-true-jsonld"))
    graph.add((person, RDF.type, D.DBpID))
    graph.add((person, FOAF.name, Literal("Fictional Opt-In")))
    graph.add((person, DCTERMS.source, URIRef("https://example.test/profile")))
    shape = Graph().parse(ROOT / "vocabulary/shapes.ttl", format="turtle")
    assert validate_shapes(graph, shacl_graph=shape)[0]
    graph.add((person, CONSENT, Literal(True)))
    conforms, results, _ = validate_shapes(graph, shacl_graph=shape)
    assert not conforms and set(results.objects(None, SH.resultPath)) == {CONSENT}


def test_storage_opt_in_fixture_replay_cli(tmp_path):
    import subprocess
    import sys
    from dbpedians.extract.snapshots import SnapshotStore
    store = SnapshotStore(tmp_path / "raw")
    slugs = ["test-opt-true-jsonld", "test-opt-true-turtle", "test-opt-false"]
    seed, replayed = tmp_path / "seed", tmp_path / "replay"
    args = [sys.executable, "-m", "dbpedians.replay"]
    common = ["--consent-fixtures", "--store", str(store.root), "--allow", *slugs]
    for action, out in (("seed", seed), ("replay", replayed)):
        result = subprocess.run([*args, action, *common, "--out", str(out)],
                                cwd=ROOT, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert _consent_report(out)["test-opt-false"]["status"] == "missing"
        assert not store.path("test-opt-false").exists()
        assert {p.name for p in store.root.iterdir() if p.is_dir()} == set(slugs[:2])
    assert (seed/"profiles.nt").read_bytes() == (replayed/"profiles.nt").read_bytes()
    delete = subprocess.run([*args, "delete", "--consent-fixtures", "--store", str(store.root),
                             "--allow", slugs[0]], cwd=ROOT, capture_output=True, text=True)
    assert delete.returncode == 0, delete.stderr
    assert not store.path(slugs[0]).exists() and store.path(slugs[1]).exists()

def test_storage_opt_in_ill_typed_lexical_is_never_normalized_into_consent(recwarn):
    from rdflib.namespace import XSD
    from dbpedians.transform.consent import CONSENT, consent_to_store
    from dbpedians.extract.registry import Entry
    url = "https://example.test/typed.ttl"
    person = URIRef(url+"#me")
    data = b'<#me> <' + str(CONSENT).encode() + b'> "TRUE"^^<http://www.w3.org/2001/XMLSchema#boolean>, true .'
    graph = parse(data, url, "text/turtle", cli.context_from(ROOT), preserve_literal_spelling=True)
    values = list(graph.objects(person, CONSENT))
    assert {str(v) for v in values} == {"TRUE", "true"}
    assert any(v.ill_typed for v in values)
    assert not consent_to_store(Entry("test-opt-lexical", url, True), graph, person)
    assert not any("TRUE" in str(w.message) for w in recwarn)
    doc = {"@context": CANONICAL_CONTEXT, "@id": "#me",
           "consentToStoreAndProcess": [True, {"@value": "TRUE", "@type": "xsd:boolean"}]}
    graph = parse(json.dumps(doc).encode(), url, "application/ld+json", cli.context_from(ROOT),
                  preserve_literal_spelling=True)
    assert {str(v) for v in graph.objects(person, CONSENT)} == {"TRUE", "true"}
    assert not consent_to_store(Entry("test-opt-lexical-json", url, True), graph, person)
    assert not any("TRUE" in str(w.message) for w in recwarn)


def test_m5_field_mapping_type_workplace_nickname():
    from rdflib import RDF
    from dbpedians.transform.validator import DBPEDIAN, D, verify_identity
    from dbpedians.transform.export import export_person
    path = CASES / "consent/fields.ttl"
    url = BASE + "consent/fields.ttl"
    slug = "test-opt-fields"
    source = parse(path.read_bytes(), url, "text/turtle", cli.context_from(ROOT))
    webid = verify_identity(source, slug, url, url)
    graph, record = export_person(source, webid, slug, url)
    canonical_person = URIRef(canonical(slug))
    assert {FOAF.Person, D.DBpID, DBPEDIAN} <= set(graph.objects(canonical_person, RDF.type))
    assert (canonical_person, FOAF.workplaceHomepage, URIRef("https://example.test/workplace")) in graph
    assert set(graph.objects(canonical_person, D.organization)) == {Literal("Fictional organization")}
    assert not list(graph.objects(canonical_person, FOAF.nick))
    assert record["asserted_dbpedian"] is True


def test_m5_four_groups_warning_only_refresh_and_safe_mapping(tmp_path):
    """Same projected graph: warning-only update is not a new release candidate."""
    from datetime import datetime, timedelta, timezone
    from dbpedians import replay, source_state
    from dbpedians.extract.registry import Entry
    from dbpedians.extract.snapshots import SnapshotStore
    from dbpedians.transform.consent import consent_to_store
    from dbpedians.transform.checks import warning_count
    from dbpedians.publish.pages_preview import profile_rows, summary_counts
    from dbpedians.publish.release_check import decision
    from dbpedians.publish.test_profiles import consent_inputs
    from dbpedians.publish.diagnostics import check_details
    from dbpedians.publish.dataset_bundle import make_bundle, MANIFEST
    rows, sources = consent_inputs(CASES)
    case = next(r for r in rows if r["slug"] == "test-opt-links")
    entry = Entry(case["slug"], BASE+case["file"], True)
    payload, media = sources[entry.url]
    store = SnapshotStore(tmp_path/"raw")
    now = datetime.now(timezone.utc)
    first, second = tmp_path/"first", tmp_path/"second"
    def run(out, data, stamp, prior=None):
        replay.project([entry], store, out, cli.context_from(ROOT), eligible=consent_to_store,
                       approved_slugs={entry.slug}, now=stamp, retrieve=lambda url:(data,url,media),
                       previous_state=prior)
    run(first, payload, now)
    before = _consent_report(first)[entry.slug]
    assert warning_count(before["checks"]) == 1
    assert _consent_check(before, "link.iri")["accepted"] == 9
    assert _consent_check(before, "output.link-mapping")["outcome"] == "pass"
    assert _consent_check(before, "output.link-mapping")["accepted"] == 9
    assert _consent_check(before, "output.shacl")["outcome"] == "pass"
    baseline = tmp_path/"bundle"
    make_bundle(first, first/"state.json", baseline, "a"*64, fixtures=True, daily=True)
    revised = payload.replace(b',\n        "PRIVATE-OPTIN-INVALID-LINK"', b"")
    assert revised != payload
    run(second, revised, now+timedelta(seconds=1), first/"state.json")
    after = _consent_report(second)[entry.slug]
    assert warning_count(after["checks"]) == 0
    assert decision(second, 0, baseline/MANIFEST)["decision"] == "unchanged"
    assert (first/"profiles.nt").read_bytes() == (second/"profiles.nt").read_bytes()
    graph = source_state.restore(entry.slug, source_state.load(second/"state.json", fixtures=True)[entry.slug])[0]
    html, first_counts = profile_rows([before], [entry], {entry.slug}, {entry.slug: graph}, fictional=True)
    html2, after_counts = profile_rows([after], [entry], {entry.slug}, {entry.slug: graph}, fictional=True)
    assert "Usable with 1 warning" in html and "9 accepted, 1 rejected" in html
    assert "Use an absolute HTTP(S) IRI." in html
    assert "Usable with 1 warning" not in html2
    for heading in ("Profile readiness", "Identity verification", "Linking", "Transformation transparency"):
        assert heading in html
    assert "awaiting manual Keycloak review" in html
    assert first_counts["valid"] == 1 and first_counts["with_warnings"] == 1 and after_counts["with_warnings"] == 0
    assert "Successful: 1" in summary_counts(first_counts)
    # A hostile unknown predicate, reason/action string or extra field cannot
    # become public check detail; denied rows cannot display other group records.
    malicious = {"checks": [{"id":"link.iri","outcome":"fail","predicate":"https://example.test/PRIVATE-PRED",
                             "reason":"PRIVATE-REASON","action":"PRIVATE-ACTION","rejected":1,
                             "raw":"PRIVATE-RAW"}]}
    assert "PRIVATE" not in check_details(malicious)
    malicious["checks"].append({"id":"storage.opt_in","outcome":"fail","reason":"storage.denied","raw":"PRIVATE"})
    minimal = check_details(malicious)
    assert "Storage permission denied" in minimal and "Linking" not in minimal and "PRIVATE" not in minimal


def test_m5_source_field_audit_and_output_type_defect_stales(tmp_path):
    from datetime import datetime, timedelta, timezone
    from rdflib import RDF
    from dbpedians import replay, source_state
    from dbpedians.transform.consent import consent_to_store
    from dbpedians.transform.validator import DBPEDIAN
    from dbpedians.transform.export import export_person
    from dbpedians.extract.registry import Entry
    from dbpedians.extract.snapshots import SnapshotStore
    from dbpedians.publish.diagnostics import check_details
    from dbpedians.publish.test_profiles import consent_inputs
    from dbpedians.publish.release_check import decision
    from dbpedians.publish.dataset_bundle import make_bundle, MANIFEST
    rows, sources = consent_inputs(CASES)
    cases = [r for r in rows if r["slug"] in {"test-opt-fields", "test-opt-true-jsonld"}]
    entries = [Entry(r["slug"], BASE+r["file"], True) for r in cases]
    slugs = {e.slug for e in entries}
    store = SnapshotStore(tmp_path/"raw")
    now = datetime.now(timezone.utc)
    def retrieve(url):
        data, media = sources[url]
        # Unknown field with private predicate/value; retained raw only in local fiction.
        if url.endswith("/fields.ttl"):
            data += b'\n<#me> <https://example.test/PRIVATE-ARBITRARY-PRED> "PRIVATE-OMITTED-VALUE" .'
        return data, url, media
    seed = tmp_path/"seed"
    replay.project(entries, store, seed, cli.context_from(ROOT), retrieve=retrieve,
                   approved_slugs=slugs, eligible=consent_to_store, now=now)
    row = _consent_report(seed)["test-opt-fields"]
    assert _consent_check(row, "person.dbpedian")["outcome"] == "pass"
    assert _consent_check(row, "license.source")["reason"] == "license.recognized"
    assert _consent_check(row, "person.nick")["outcome"] == "pass"
    assert "intentionally omitted" in check_details(row)
    assert "unclassified related link" in check_details(row)
    assert "PRIVATE" not in check_details(row)
    assert "PRIVATE" not in (seed/"crawl-report.json").read_text()
    state = source_state.load(seed/"state.json", fixtures=True)
    out, _ = source_state.restore("test-opt-fields", state["test-opt-fields"])
    identity = URIRef(canonical("test-opt-fields"))
    assert (identity, RDF.type, DBPEDIAN) in out
    baseline = tmp_path/"bundle"
    make_bundle(seed, seed/"state.json", baseline, "a"*64, fixtures=True, daily=True)
    def defective(graph, person, slug, *args, **kwargs):
        out, record = export_person(graph, person, slug, *args, **kwargs)
        out.remove((URIRef(canonical(slug)), RDF.type, DBPEDIAN))
        return out, record
    stalled = tmp_path/"stalled"
    replay.project(entries, store, stalled, cli.context_from(ROOT), eligible=consent_to_store,
                   approved_slugs=slugs, now=now+timedelta(seconds=1), projection=defective,
                   previous_state=seed/"state.json")
    latest = _consent_report(stalled)["test-opt-fields"]
    assert latest["status"] == "stale"
    assert latest["served_transformed_at"] == row["transformed_at"]
    assert _consent_check(latest, "output.person-type")["outcome"] == "fail"
    assert decision(stalled, 0, baseline/MANIFEST)["decision"] == "unchanged"
    assert "Maintainer: inspect the failing output check" in check_details(latest)
    # Even isomorphic serializers of a corrupted output cannot pass an
    # asserted-source type checkpoint guard.
    out.remove((identity, RDF.type, DBPEDIAN))
    bad = source_state.snapshot("test-opt-fields", state["test-opt-fields"]["registry_source"],
                                now.isoformat(), out, state["test-opt-fields"]["record"])
    with pytest.raises(ValueError):
        source_state.restore("test-opt-fields", bad)
