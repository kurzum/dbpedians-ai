from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from rdflib import Graph, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import OWL

from dbpedians import cli

ROOT = Path(__file__).resolve().parents[2]


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.local = set()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name in {"href", "src"} and value:
                url = urlsplit(value)
                if not url.scheme and not url.netloc and url.path:
                    self.local.add(url.path)


def test_same_graph_and_usable_local_links(tmp_path):
    registry = ROOT / "examples/profiles/profiles.tsv"
    assert cli.main(["crawl", "--fixtures", "--registry", str(registry), "--out", str(tmp_path)]) == 0
    site = tmp_path / "site"
    merged = Graph()
    for slug in ("ada-demo", "lin-demo", "sam-demo"):
        profile = site / "id" / slug
        turtle = Graph().parse(profile / "profile.ttl", format="turtle")
        jsonld = Graph().parse(profile / "profile.jsonld", format="json-ld")
        assert isomorphic(turtle, jsonld)
        person = URIRef(f"https://dbpedians.dbpedia.org/id/{slug}#me")
        assert len(list(turtle.objects(person, OWL.sameAs))) == 1
        merged += turtle
    assert isomorphic(merged, Graph().parse(tmp_path / "profiles.nt", format="nt"))
    for page in site.rglob("*.html"):
        links = Links()
        links.feed(page.read_text(encoding="utf-8"))
        for href in links.local:
            target = page.parent / href
            if target.is_dir():
                target /= "index.html"
            assert target.resolve().is_relative_to(site)
            assert target.is_file(), (page, href)
