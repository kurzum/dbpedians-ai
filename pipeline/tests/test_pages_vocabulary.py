import json
import subprocess
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

from pyshacl import validate as validate_shapes
from rdflib import Graph, Literal, RDF, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import DCTERMS, FOAF, OWL, RDFS, SH

from dbpedians import cli
from dbpedians.extract.rdfio import CANONICAL_CONTEXT, parse
from dbpedians.transform.validator import D, validate_source

ROOT = Path(__file__).resolve().parents[2]
VOCABULARY = ROOT / "vocabulary"
SOURCE = "https://example.test/modern.jsonld"
PERSON = URIRef(SOURCE + "#me")
DBPID = URIRef("https://dbpedians.dbpedia.org/id/modern#me")


class VocabularyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.context = cli.context_from(ROOT)
        self.profile = {
            "@id": str(PERSON), "@type": "Person", "name": "Modern Example",
            "owl:sameAs": str(DBPID), "rdfs:seeAlso": "https://example.test/more",
        }

    def parse_profile(self, context, **fields):
        raw = json.dumps({"@context": context, **self.profile, **fields}).encode()
        with patch("rdflib.parser._urlopen", side_effect=AssertionError("Unexpected context fetch")):
            return parse(raw, SOURCE, "application/ld+json", self.context)

    def test_canonical_context_is_offline_and_matches_inline_expansion(self):
        clean = self.parse_profile(self.context)
        expected = Graph()
        expected.add((PERSON, RDF.type, FOAF.Person))
        expected.add((PERSON, FOAF.name, Literal("Modern Example")))
        expected.add((PERSON, OWL.sameAs, DBPID))
        expected.add((PERSON, RDFS.seeAlso, URIRef("https://example.test/more")))
        self.assertTrue(isomorphic(clean, expected))
        graph = self.parse_profile(CANONICAL_CONTEXT)
        self.assertTrue(isomorphic(clean, graph))
        self.assertEqual(validate_source(graph, "modern", SOURCE, SOURCE), PERSON)

        extended = self.parse_profile([CANONICAL_CONTEXT, {"label": "rdfs:label"}], label="Inline")
        self.assertIn((PERSON, RDFS.label, Literal("Inline")), extended)

    def test_unsupported_context_urls_and_imports_are_never_loaded(self):
        for context in ("https://example.test/context.json", "/context.json",
                        CANONICAL_CONTEXT.removesuffix("/v/context.json") + "/context.json",
                        [CANONICAL_CONTEXT, "https://example.test/context.json"]):
            with self.subTest(context=context):
                with self.assertRaisesRegex(ValueError, "Unsupported remote JSON-LD context; use "):
                    self.parse_profile(context)
        with self.assertRaisesRegex(ValueError, "context imports are not supported"):
            self.parse_profile({"@import": CANONICAL_CONTEXT})

    def test_canonical_context_does_not_inject_retired_coercions(self):
        graph = self.parse_profile(CANONICAL_CONTEXT, **{
            "candidateLinks": "https://example.test/unmapped",
            "dbpedians:candidateLinks": "https://example.test/qualified",
            "dbpedians:dbpediaCanUseMyEmailToContactMe": "true",
        })
        self.assertEqual(set(graph.objects(PERSON, D.candidateLinks)), {Literal("https://example.test/qualified")})
        self.assertEqual(set(graph.objects(PERSON, D.dbpediaCanUseMyEmailToContactMe)), {Literal("true")})
        for term in ("candidateLinks", "dbpedians:candidateLinks", "dbpedians:dbpediaCanUseMyEmailToContactMe"):
            self.assertNotIn(term, self.context)

    def test_pages_http_sources_and_generated_documentation(self):
        report = self.root / "crawl-report.json"
        report.write_text('{"stateful":true,"profiles":[]}', encoding="utf-8")
        out = self.root / "site"
        result = subprocess.run(
            [sys.executable, "-m", "dbpedians.pages_preview", "--public-report", str(report),
             "--revision", "a" * 64, "--state-revision", "b" * 64, "--output", str(out)],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = {
            "index.html", "v/index.html", "v/dbpedians.html", "v/dbpedians.ttl",
            "v/context.json", "v/shapes.html", "v/shapes.ttl",
        }
        actual = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
        self.assertEqual({p for p in actual if not p.startswith("tests/")}, expected)
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=out)) as server:
            runner = threading.Thread(target=server.serve_forever)
            runner.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                observed = {}
                for path, mime in {
                    "/": "text/html", "/v/": "text/html", "/v/dbpedians.html": "text/html",
                    "/v/dbpedians.ttl": "text/turtle", "/v/context.json": "application/json",
                    "/v/shapes.html": "text/html", "/v/shapes.ttl": "text/turtle",
                }.items():
                    with urlopen(base + path, timeout=5) as response:
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.headers.get_content_type(), mime)
                        observed[path] = response.read()
            finally:
                server.shutdown()
                runner.join()
        for name in ("dbpedians.ttl", "context.json", "shapes.ttl"):
            self.assertEqual(observed["/v/" + name], (VOCABULARY / name).read_bytes())
        ontology = Graph().parse(data=observed["/v/dbpedians.ttl"], format="turtle")
        self.assertIn((URIRef("https://dbpedians.dbpedia.org/v/dbpedians.ttl"), RDF.type, OWL.Ontology), ontology)
        shapes = Graph().parse(data=observed["/v/shapes.ttl"], format="turtle")
        self.assertIn((D.PublishedPersonShape, SH.targetClass, D.DBpID), shapes)
        self.assertIn(b"DBpID", observed["/v/dbpedians.html"])
        self.assertIn(b"foaf:name", observed["/v/shapes.html"])
        self.assertIn(b"sh:minCount", observed["/v/shapes.html"])
        self.assertIn(b"Vocabulary overview", observed["/"])
        self.assertIn("DBpedians KG · Development dashboard", observed["/"].decode("utf-8"))
        self.assertIn(b"only supported remote JSON-LD context", observed["/v/"])
        self.assertNotIn(b"preview host", observed["/v/"])

    def test_crawler_outputs_a_conforming_graph_and_shacl_rejects_a_typed_invalid_node(self):
        profile = self.root / "modern.jsonld"
        profile.write_text(json.dumps({"@context": CANONICAL_CONTEXT, **self.profile}), encoding="utf-8")
        registry = self.root / "profiles.tsv"
        registry.write_text(
            "slug\tprofile_url\tenabled\tcomment\nmodern\t./modern.jsonld\ttrue\t\n", encoding="utf-8",
        )
        out = self.root / "crawl"
        self.assertEqual(cli.main(["crawl", "--fixtures", "--registry", str(registry), "--out", str(out)]), 0)
        data = Graph().parse(out / "profiles.nt", format="nt")
        self.assertIn((DBPID, RDF.type, D.DBpID), data)
        self.assertIn((DBPID, RDFS.seeAlso, URIRef("https://example.test/more")), data)
        shapes = Graph().parse(VOCABULARY / "shapes.ttl", format="turtle")
        conforms, _, report = validate_shapes(data, shacl_graph=shapes)
        self.assertTrue(conforms, report)

        invalid = Graph()
        invalid.add((DBPID, RDF.type, D.DBpID))
        invalid.add((DBPID, DCTERMS.source, URIRef(SOURCE)))
        invalid.add((DBPID, FOAF.mbox, URIRef("mailto:synthetic@example.test")))
        invalid.add((DBPID, D.dbpediaCanUseMyEmailToContactMe, Literal(True)))
        conforms, findings, report = validate_shapes(invalid, shacl_graph=shapes)
        self.assertFalse(conforms, report)
        self.assertEqual(set(findings.objects(None, SH.focusNode)), {DBPID})
        self.assertEqual(set(findings.objects(None, SH.resultPath)),
                         {FOAF.name, FOAF.mbox, D.dbpediaCanUseMyEmailToContactMe})

    def test_source_validator_rejects_a_wrong_identity_before_projection(self):
        graph = self.parse_profile(CANONICAL_CONTEXT, **{"owl:sameAs": str(DBPID) + "-wrong"})
        with self.assertRaisesRegex(ValueError, "Expected one"):
            validate_source(graph, "modern", SOURCE, SOURCE)
