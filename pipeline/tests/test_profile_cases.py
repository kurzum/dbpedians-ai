"""Run fictional profiles through the normal source checks, isolated from live state."""
import csv
import json
import os
from pathlib import Path
from urllib.request import urlopen

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import FOAF, OWL, RDFS

from dbpedians import cli
from dbpedians.extract.crawler import fetch
from dbpedians.extract.rdfio import CANONICAL_CONTEXT
from dbpedians.extract.registry import canonical, read_registry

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
    if "warnings" not in row:
        pytest.xfail("#21: private crawl report does not yet explain discarded fields")
    assert case["diagnostic"] in json.dumps(row["warnings"])
