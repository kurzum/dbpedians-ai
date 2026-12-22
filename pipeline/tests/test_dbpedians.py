import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import FOAF, OWL, PROV

from dbpedians import cli
from dbpedians.extract import crawler
from dbpedians.transform.export import export_person
from dbpedians.extract.rdfio import parse
from dbpedians.extract.registry import canonical, read_registry
from dbpedians.transform.validator import D, validate

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT
EXAMPLES = ROOT / "examples" / "profiles"
CONTEXT = cli.context_from(ASSETS)


@pytest.mark.parametrize(("filename", "slug"), [("ada.jsonld", "ada-demo"), ("lin.ttl", "lin-demo"),
                                                ("sam.jsonld", "sam-demo")])
def test_examples(filename, slug):
    path = EXAMPLES / filename
    graph = parse(path.read_bytes(), "https://example.test/" + filename, "", CONTEXT)
    assert str(validate(graph, slug)) == f"https://example.test/{filename}#me"


def test_invalid_identity():
    graph = parse((ROOT / "pipeline" / "tests" / "invalid.ttl").read_bytes(),
                  "https://example.test/wrong.ttl", "", CONTEXT)
    with pytest.raises(ValueError, match="Expected one"):
        validate(graph, "ada-demo")


def test_two_candidate_dbpids_rejected():
    graph = parse((EXAMPLES / "ada.jsonld").read_bytes(), "https://example.test/ada.jsonld", "", CONTEXT)
    person = validate(graph, "ada-demo")
    graph.add((person, OWL.sameAs, URIRef(canonical("extra"))))
    with pytest.raises(ValueError, match="Expected one"):
        validate(graph, "ada-demo")


def test_context_policy():
    value = b'{"@context":{"name":"http://xmlns.com/foaf/0.1/name","@import":"https://example.test/other.jsonld"}}'
    with pytest.raises(ValueError, match="imports"):
        parse(value, "https://example.test/profile.jsonld", "", CONTEXT)
    with pytest.raises(ValueError, match="Unsupported remote"):
        parse(b'{"@context":"https://example.test/other.jsonld"}', "https://example.test/profile.jsonld", "", CONTEXT)


def test_projection_has_no_email_no_inferred_identity():
    source = "https://example.test/ada.jsonld"
    g = parse((EXAMPLES / "ada.jsonld").read_bytes(), source, "", CONTEXT)
    person = validate(g, "ada-demo")
    g.add((person, FOAF.mbox, URIRef("mailto:test@example.test")))
    g.add((person, D.dbpediaCanUseMyEmailToContactMe, Literal(True)))
    registered = "https://example.test/registered.jsonld#profile"
    out, info = export_person(g, person, "ada-demo", source, registered_source=registered)
    assert not list(out.triples((None, FOAF.mbox, None)))
    assert not list(out.triples((None, D.dbpediaCanUseMyEmailToContactMe, None)))
    assert list(out.subject_objects(OWL.sameAs)) == [(URIRef(canonical("ada-demo")), person)]
    projection = URIRef(canonical("ada-demo").partition("#")[0] + "/profile.ttl")
    assert list(out.subject_objects(PROV.wasDerivedFrom)) == [
        (projection, URIRef("https://example.test/registered.jsonld"))
    ]
    assert any(x["labels"] == ["Account"] for x in info["links"])


def test_registry_duplicates(tmp_path):
    p = tmp_path / "profiles.tsv"
    p.write_text("slug\tprofile_url\tenabled\tcomment\nada\thttps://example.test/p\ttrue\t\nADA\thttps://example.test/q\tfalse\t\n")
    with pytest.raises(ValueError, match="Duplicate"):
        read_registry(p)


def test_public_address_validation(monkeypatch):
    def result(ip):
        return [(None, None, None, None, (ip, 443))]
    monkeypatch.setattr(crawler.socket, "getaddrinfo", lambda *_, **__: result("192.0.2.1"))
    with pytest.raises(ValueError, match="public"):
        crawler.public_addresses("example.test", 443)


@pytest.mark.parametrize("layout", ["canonical", "checkout-docs", "flat", "legacy-grouped"])
def test_registry_to_directory_cli(tmp_path, layout):
    assets = ASSETS / "docs" if layout == "checkout-docs" else ASSETS
    if layout in {"flat", "legacy-grouped"}:
        assets = tmp_path / "assets"
        assets.mkdir()
        shutil.copyfile(ASSETS / "vocabulary/context.json", assets / "context.json")
        (assets / "v").mkdir()
        shutil.copyfile(ASSETS / "vocabulary/dbpedians.ttl", assets / "v/dbpedians.ttl")
        (assets / "shapes").mkdir()
        shutil.copyfile(ASSETS / "vocabulary/shapes.ttl", assets / "shapes/directory.ttl")
        shutil.copytree(EXAMPLES, assets / "examples")
        shutil.copytree(ASSETS / "examples/sparql", assets / "query")
        browser = assets / "website" if layout == "legacy-grouped" else assets
        browser.mkdir(exist_ok=True)
        for path in (*ASSETS.glob("website/css/*.css"), *ASSETS.glob("website/js/*.js")):
            shutil.copyfile(path, browser / path.name)
    output = tmp_path / "site"
    report = tmp_path / "report.json"
    proc = subprocess.run([sys.executable, "-m", "dbpedians", "crawl", "--fixtures",
                           "--registry", str(EXAMPLES / "profiles.tsv"),
                           "--assets", str(assets), "--output", str(output), "--report", str(report)], cwd=ROOT,
                          text=True, capture_output=True)
    assert proc.returncode == 0, proc.stderr
    index = json.loads((output / "data" / "people.json").read_text())
    assert [p["slug"] for p in index] == ["ada-demo", "lin-demo", "sam-demo"]
    assert 'id/ada-demo/#me' in (output / "index.html").read_text()
    assert '<article id="me">' in (output / "id" / "ada-demo" / "index.html").read_text()
    for filename in ("style.css", "directory.js", "template.js"):
        assert (output / filename).read_bytes() == (ASSETS / "website" / ("css" if filename.endswith(".css") else "js") / filename).read_bytes()
    assert not (output / "report.json").exists()
    assert json.loads(report.read_text())["accepted"] == 3
    triples = gzip.decompress((output / "data" / "profiles.nt.gz").read_bytes()).decode()
    graph = Graph().parse(data=triples, format="nt")
    assert (URIRef(canonical("ada-demo")), FOAF.name, Literal("Ada Demo")) in graph


def test_invalid_crawl_keeps_last_build(tmp_path):
    registry = tmp_path / "profiles.tsv"
    registry.write_text("slug\tprofile_url\tenabled\tcomment\nada-demo\t./bad.ttl\ttrue\t\n")
    (tmp_path / "bad.ttl").write_bytes((ROOT / "pipeline" / "tests" / "invalid.ttl").read_bytes())
    existing = tmp_path / "site"
    existing.mkdir()
    (existing / ".dbpedians-build").touch()
    (existing / "index.html").write_text("last good build")
    result = cli.main(["crawl", "--fixtures", "--assets", str(ASSETS), "--registry", str(registry),
                       "--output", str(existing), "--report", str(tmp_path / "report.json")])
    assert result == 1
    assert (existing / "index.html").read_text() == "last good build"


def test_rdf_xml_and_dtd():
    rdf = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
                        xmlns:foaf="http://xmlns.com/foaf/0.1/"
                        xmlns:owl="http://www.w3.org/2002/07/owl#">
      <foaf:Person rdf:about="https://example.test/ada.rdf#me">
        <foaf:name>Ada Demo</foaf:name>
        <owl:sameAs rdf:resource="https://dbpedians.dbpedia.org/id/ada-demo#me"/>
      </foaf:Person>
    </rdf:RDF>"""
    g = parse(rdf, "https://example.test/ada.rdf", "application/rdf+xml", CONTEXT)
    assert str(validate(g, "ada-demo")).endswith("ada.rdf#me")
    from defusedxml.common import DTDForbidden
    with pytest.raises(DTDForbidden):
        parse(b"<!DOCTYPE rdf:RDF>" + rdf, "https://example.test/ada.rdf", "application/rdf+xml", CONTEXT)


def test_documented_cli_and_limit(tmp_path, monkeypatch):
    registry = tmp_path / "profiles.tsv"
    text = "slug\tprofile_url\tenabled\tcomment\nada-demo\thttps://example.test/ada.jsonld\ttrue\t\nlin-demo\thttps://example.test/lin.ttl\ttrue\t\n"
    registry.write_text(text)
    seen = []

    def fixture_fetch(url):
        seen.append(url)
        profile = EXAMPLES / url.rsplit("/", 1)[-1]
        return profile.read_bytes(), url, ""

    monkeypatch.setattr(cli, "fetch", fixture_fetch)
    out = tmp_path / "build"
    assert cli.main(["crawl", "--assets", str(ASSETS), "--registry", str(registry), "--out", str(out), "--limit", "1"]) == 0
    assert seen == ["https://example.test/ada.jsonld"]
    for path in ("profiles.nt", "crawl-report.json", "summary.md", "site/index.html", "site/data/provenance.ttl"):
        assert (out / path).is_file()
    data = json.loads((out / "crawl-report.json").read_text())
    assert [row["status"] for row in data["profiles"]] == ["valid", "skipped"]
