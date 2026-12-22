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
    assert {r["file"] for r in ROWS} == files
    assert len(files) == len(ROWS) == len({r["slug"] for r in ROWS})
    for entry in read_registry(ROOT / "profiles.tsv"):
        assert entry.slug not in {r["slug"] for r in ROWS}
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
