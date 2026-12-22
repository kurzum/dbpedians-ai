"""Offline publication checks; no profile fetch or local HTTP server."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from rdflib import Graph, Literal, RDF, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import DCTERMS, FOAF, OWL, PROV

from dbpedians import checkpoint_folder, source_state
from dbpedians.extract.registry import canonical
from dbpedians.publish.pages_preview import main
from dbpedians.transform.validator import D

STAMP = "2026-12-22T09:00:00+00:00"
DESCRIPTION = 'Unicode café & "quotes" \\ line\n</code><mark>long line</mark> ' + "x" * 300


class SourceCode(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_code = False
        self.chunks = []
        self.tags = []
        self.classes = set()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "code" and values.get("id") == "jsonld-source":
            self.in_code = True
        elif self.in_code:
            self.tags.append(tag)
            self.classes.add(values.get("class"))

    def handle_endtag(self, tag):
        if tag == "code":
            self.in_code = False

    def handle_data(self, data):
        if self.in_code:
            self.chunks.append(data)


def fixture_state(tmp_path):
    registry = tmp_path / "profiles.tsv"
    entries = {"current": "https://example.test/one.ttl", "stale": "https://example.test/last.ttl",
               "removed": "https://example.test/removed.ttl", "switched": "https://example.test/old.ttl",
               "disabled": "https://example.test/disabled.ttl"}
    registry.write_text("slug\tprofile_url\tenabled\tcomment\n" + "".join(
        f"{slug}\t{'https://example.test/new.ttl' if slug == 'switched' else url}"
        f"\t{str(slug != 'disabled').lower()}\t\n"
        for slug, url in entries.items() if slug != "removed"
    ), encoding="utf-8")
    profiles, statuses = {}, []
    for slug, url in entries.items():
        identity, webid = URIRef(canonical(slug)), URIRef(url + "#me")
        graph = Graph()
        graph.add((identity, RDF.type, D.DBpID))
        graph.add((identity, OWL.sameAs, webid))
        graph.add((identity, FOAF.name, Literal('Zoë 示例 </script><script>')))
        graph.add((identity, DCTERMS.source, URIRef(url)))
        graph.add((identity, DCTERMS.description, Literal(DESCRIPTION)))
        graph.add((URIRef(canonical(slug).removesuffix("#me") + "/profile.ttl"),
                   PROV.wasDerivedFrom, URIRef(url)))
        record = {"slug": slug, "id": str(identity), "name": "Unbound metadata should never render",
                  "source": url, "webid": str(webid)}
        item = profiles[slug] = source_state.snapshot(slug, url, STAMP, graph, record)
        statuses.append({"slug": slug, "source": url, "status": "stale" if slug == "stale" else "valid",
                         "checked_at": STAMP, "last_validated_at": STAMP, "rdf_sha256": item["rdf_sha256"]})
    state = tmp_path / "state.json"
    report = tmp_path / "report.json"
    source_state.save(state, profiles, fixtures=False)
    report.write_text(json.dumps({"stateful": True, "accepted": len(profiles), "profiles": statuses}), encoding="utf-8")
    checkpoint = tmp_path / "checkpoint"
    for path, data in checkpoint_folder.pack(state, report, fixtures=False).items():
        target = checkpoint / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return registry, checkpoint


def build(registry, checkpoint, out):
    main(["--registry", str(registry), "--public-report", str(checkpoint / "crawl-report.json"),
          "--checkpoint", str(checkpoint), "--revision", "a" * 64, "--state-revision", "b" * 64,
          "--output", str(out)])


def test_publishes_only_exact_enabled_profiles_and_safe_graph(tmp_path):
    registry, checkpoint = fixture_state(tmp_path)
    (checkpoint / ".git").mkdir()
    (checkpoint / ".git/config").write_text("outside the public tree", encoding="utf-8")
    out = tmp_path / "site"
    build(registry, checkpoint, out)
    assert {p.name for p in (out / "id").iterdir()} == {
        f"{slug}.{suffix}" for slug in ("current", "stale") for suffix in ("html", "ttl", "jsonld")
    }
    page = (out / "id/current.html").read_text(encoding="utf-8")
    assert "Zoë 示例 &lt;/script&gt;&lt;script&gt;" in page
    assert "Unbound metadata" not in page
    assert "</script><script>" not in page
    assert 'href="current.ttl" type="text/turtle"' in page
    assert "2026-12-22T09:00:00Z" in page
    assert "Last-good data" in (out / "id/stale.html").read_text()
    script = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)[1]
    inline = Graph().parse(data=script, format="json-ld")
    turtle = Graph().parse(out / "id/current.ttl", format="turtle")
    jsonld = Graph().parse(out / "id/current.jsonld", format="json-ld")
    assert isomorphic(inline, turtle) and isomorphic(turtle, jsonld)
    assert (URIRef(canonical("current")), FOAF.name, Literal("Zoë 示例 </script><script>")) in turtle
    assert (URIRef("https://dbpedians.dbpedia.org/id/current.ttl"),
            PROV.wasDerivedFrom, URIRef("https://example.test/one.ttl")) in turtle
    home = (out / "index.html").read_text(encoding="utf-8")
    assert 'href="id/current"' in home and 'href="id/stale.ttl"' in home
    assert 'href="id/removed' not in home and 'href="id/switched' not in home and 'href="id/disabled' not in home
    assert "4 registered profiles" in home and 'href="tests/"' in home
    result = (out / "tests/index.html").read_text(encoding="utf-8")
    assert result.count("As expected") == 8 and "Unexpected result" not in result
    assert result.count(">Verified<") == 18 and 'id="storage-consent"' in result
    assert 'href="tests/#storage-consent"' in home
    assert "PRIVATE-OPTIN-INVALID-LINK" not in result
    assert not (out / "tests" / "consent").exists()
    assert "Expecting property name" not in result and "not a URL" not in result
    assert len(list((out / "tests").rglob("*.ttl"))) + len(list((out / "tests").rglob("*.jsonld"))) == 8
    assert not list(out.rglob("crawl-report.json")) and not (out / "data").exists()
    assert not list(out.rglob("profiles.nt"))


def test_visible_jsonld_is_highlighted_copyable_and_matches_rdf(tmp_path):
    registry, checkpoint = fixture_state(tmp_path)
    out = tmp_path / "site"
    build(registry, checkpoint, out)
    page = (out / "id/current.html").read_text(encoding="utf-8")
    assert re.search(r'<pre class="json-source"><code id="jsonld-source">.*</code></pre>', page, re.S)
    assert page.index("JSON-LD source</h2>") > page.index("Last validated (UTC)")
    parser = SourceCode()
    parser.feed(page)
    parser.close()
    assert parser.tags and set(parser.tags) == {"span"}
    assert {"json-key", "json-string"} <= parser.classes
    visible = "".join(parser.chunks)
    sibling = (out / "id/current.jsonld").read_text(encoding="utf-8")
    embedded = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)[1]
    assert visible == sibling
    assert json.loads(visible) == json.loads(embedded)
    graph = Graph().parse(data=visible, format="json-ld")
    assert (URIRef(canonical("current")), DCTERMS.description, Literal(DESCRIPTION)) in graph
    assert isomorphic(graph, Graph().parse(out / "id/current.ttl", format="turtle"))


def test_corrupt_checkpoint_does_not_replace_site(tmp_path):
    registry, checkpoint = fixture_state(tmp_path)
    (checkpoint / "sources/current/last-good.nt").write_text("not the approved RDF", encoding="utf-8")
    out = tmp_path / "site"
    with pytest.raises(SystemExit):
        build(registry, checkpoint, out)
    assert not out.exists()


def test_changed_registry_url_cannot_revive_last_good_state(tmp_path):
    from dbpedians import cli

    registry = tmp_path / "profiles.tsv"
    stable, old, new = (
        "https://example.test/keep.ttl", "https://example.test/changed-old.ttl", "https://example.test/changed-new.ttl"
    )

    def save_registry(url):
        registry.write_text(
            "slug\tprofile_url\tenabled\tcomment\n" + f"keep\t{stable}\ttrue\t\nchanged\t{url}\ttrue\t\n",
            encoding="utf-8",
        )

    def retrieve(url):
        if url == new:
            raise OSError("replacement not readable")
        slug = "keep" if url == stable else "changed"
        return (
            f'<#me> a <{FOAF.Person}> ; <{FOAF.name}> "Fictional" ; <{OWL.sameAs}> <{canonical(slug)}> .'.encode(),
            url, "text/turtle",
        )

    state, out = tmp_path / "state.json", tmp_path / "build"
    args = ["crawl", "--registry", str(registry), "--state", str(state), "--out", str(out)]
    save_registry(old)
    assert cli.main([*args, "--initialize-state"], retrieve=retrieve) == 0
    save_registry(new)
    assert cli.main(args, retrieve=retrieve) == 0
    report = json.loads((out / "crawl-report.json").read_bytes())
    assert {row["slug"]: row["status"] for row in report["profiles"]} == {"keep": "valid", "changed": "missing"}
    assert "changed" not in source_state.load(state, fixtures=False)
