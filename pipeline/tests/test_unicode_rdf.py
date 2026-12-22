"""Interoperability and no-loss checks for line-oriented RDF exports."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest
from pyoxigraph import Literal as OxLiteral, NamedNode, RdfFormat, parse
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS, FOAF

from dbpedians.publish.dataset_bundle import AGGREGATE, SOURCES, make_bundle
from dbpedians.extract.registry import canonical
from dbpedians.source_state import normalized_nt

ROOT = Path(__file__).resolve().parents[2]
NAME = "Müller • Muñoz • 東京 • العربية • 👩🏽‍💻 • é/e\u0301"
DESCRIPTION = 'NEL:\u0085 LS:\u2028 PS:\u2029 quote:" slash:\\ tab:\t LF:\n CR:\r end'
HOMEPAGE = "https://example.test/東京"
PERSON = canonical("unicode-demo")


def unicode_escapes(text):
    return "".join(char if ord(char) < 128 else (
        f"\\u{ord(char):04X}" if ord(char) <= 0xFFFF else f"\\U{ord(char):08X}"
    ) for char in text)


def assert_both_parsers(payload, terms):
    for fmt in ("nt", "turtle"):
        data = Graph().parse(data=payload, format=fmt)
        assert all(triple in data for triple in terms)
    ox_expected = {
        (NamedNode(str(s)), NamedNode(str(p)),
         OxLiteral(str(o), language=o.language) if isinstance(o, Literal) and o.language else
         OxLiteral(str(o)) if isinstance(o, Literal) else NamedNode(str(o)))
        for s, p, o in terms
    }
    for fmt in (RdfFormat.N_TRIPLES, RdfFormat.TURTLE):
        actual = {(q.subject, q.predicate, q.object) for q in parse(payload, fmt)}
        assert ox_expected <= actual


@pytest.mark.parametrize("escaped", [False, True], ids=["native-utf8", "unicode-escapes"])
def test_line_rdf_preserves_exact_terms(escaped):
    graph = Graph()
    terms = [
        (URIRef(PERSON), FOAF.name, Literal(NAME, lang="de")),
        (URIRef(PERSON), DCTERMS.description, Literal(DESCRIPTION)),
        (URIRef(PERSON), FOAF.homepage, URIRef(HOMEPAGE)),
    ]
    for triple in terms:
        graph.add(triple)
    line_rdf = normalized_nt(graph)
    assert line_rdf.count("\n") == len(terms)
    assert NAME in line_rdf and HOMEPAGE in line_rdf
    assert "\u0085" in line_rdf and "\u2028" in line_rdf and "\u2029" in line_rdf
    source = unicode_escapes(line_rdf) if escaped else line_rdf
    assert_both_parsers(source.encode("utf-8"), terms)
    for syntax in ("nt", "turtle"):
        assert normalized_nt(Graph().parse(data=source, format=syntax)) == line_rdf


def test_crawl_to_release_unicode_in_aggregate_and_per_source(tmp_path):
    registry = tmp_path / "profiles.tsv"
    registry.write_text(
        "slug\tprofile_url\tenabled\tcomment\nunicode-demo\t./unicode.ttl\ttrue\tfixture\n",
        encoding="utf-8",
    )
    source = tmp_path / "unicode.ttl"
    quoted = json.dumps(DESCRIPTION, ensure_ascii=False)
    text = (
        f'<https://example.test/unicode.ttl#me> a <{FOAF.Person}> ;\n'
        f'  <http://www.w3.org/2002/07/owl#sameAs> <{PERSON}> ;\n'
        f'  <{FOAF.name}> "{NAME}" ;\n'
        f'  <{DCTERMS.description}> {quoted} ;\n'
        f'  <{FOAF.homepage}> <{HOMEPAGE}> .\n'
    )
    expected = [
        (URIRef(PERSON), FOAF.name, Literal(NAME)),
        (URIRef(PERSON), DCTERMS.description, Literal(DESCRIPTION)),
        (URIRef(PERSON), FOAF.homepage, URIRef(HOMEPAGE)),
    ]
    outputs = []
    for mode, payload in (("native", text), ("escaped", unicode_escapes(text))):
        source.write_text(payload, encoding="utf-8")
        build = tmp_path / mode / "build"
        state = tmp_path / mode / "state.json"
        bundle = tmp_path / mode / "bundle"
        subprocess.run(
            [sys.executable, "-m", "dbpedians", "crawl", "--fixtures", "--registry", str(registry),
             "--out", str(build), "--state", str(state), "--initialize-state"], cwd=ROOT, check=True,
        )
        manifest = make_bundle(build, state, bundle, "d" * 64, fixtures=True)
        aggregate = gzip.decompress((bundle / AGGREGATE).read_bytes())
        with ZipFile(bundle / SOURCES) as archive:
            individual = archive.read("unicode-demo/profile.nt")
        assert_both_parsers(aggregate, expected)
        assert_both_parsers(individual, expected)
        assert NAME.encode("utf-8") in aggregate and NAME.encode("utf-8") in individual
        outputs.append((aggregate, individual, manifest["dataset_sha256"]))
    assert outputs[0] == outputs[1]
