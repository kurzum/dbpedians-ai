"""Publish the authoritative vocabulary and build HTML from its RDF."""

import json
from html import escape
from pathlib import Path

from rdflib import Graph, URIRef
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, SH, SKOS

from ..assets import default_assets, template

VOCABULARY = URIRef("https://dbpedians.dbpedia.org/v/dbpedians.ttl")
SOURCE_FILES = ("dbpedians.ttl", "context.json", "shapes.ttl")


def code(value):
    return f"<code>{escape(str(value))}</code>"


def compact(graph, value):
    if isinstance(value, URIRef):
        return code(graph.namespace_manager.normalizeUri(value))
    return escape(str(value))


def text_property(graph, subject, *predicates):
    for predicate in predicates:
        options = sorted(map(str, graph.objects(subject, predicate)))
        if options:
            return escape(options[0])
    return ""


def ontology_html(graph):
    title = text_property(graph, VOCABULARY, RDFS.label, DCTERMS.title) or "DBpedians ontology"
    description = text_property(graph, VOCABULARY, DCTERMS.description)
    types = (OWL.Class, RDF.Property, OWL.DatatypeProperty, OWL.ObjectProperty)
    subjects = sorted({term for class_ in types for term in graph.subjects(RDF.type, class_)
                       if isinstance(term, URIRef)})
    rows = []
    for term in subjects:
        label = text_property(graph, term, RDFS.label) or escape(str(term).rsplit("#", 1)[-1])
        definition = text_property(graph, term, SKOS.definition, RDFS.comment)
        term_types = ", ".join(compact(graph, t) for t in types if (term, RDF.type, t) in graph)
        rows.append(f'<tr><th scope="row">{label}<br>{code(term)}</th><td>{term_types}</td>'
                    f"<td>{definition or 'No description supplied.'}</td></tr>")
    return (
        title,
        f"<p>{description}</p><p>Canonical ontology: {code(VOCABULARY)}</p>"
        "<table><thead><tr><th>Term</th><th>Type</th><th>Description</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>",
    )


def constraints(graph, shape, skip):
    return ", ".join(
        f"{compact(graph, predicate)}: {compact(graph, obj)}"
        for predicate, obj in sorted(graph.predicate_objects(shape), key=lambda po: tuple(map(str, po)))
        if str(predicate).startswith(str(SH)) and predicate not in skip
    ) or "None"


def shapes_html(graph):
    sections = []
    for shape in sorted(set(graph.subjects(RDF.type, SH.NodeShape)), key=str):
        targets = ", ".join(compact(graph, value) for value in sorted(graph.objects(shape, SH.targetClass)))
        rows = []
        props = sorted(graph.objects(shape, SH.property), key=lambda p: str(graph.value(p, SH.path) or ""))
        for prop in props:
            path = graph.value(prop, SH.path)
            rows.append(f"<tr><th scope=\"row\">{compact(graph, path)}</th>"
                        f"<td>{constraints(graph, prop, {SH.path})}</td></tr>")
        focus = ("Explicit verified source WebID (no implicit target)" if str(shape).endswith("#SourceStorageConsentShape")
                 else f"Target class: {targets or 'Not specified'}")
        sections.append(
            f"<h2>{compact(graph, shape)}</h2><p>{focus}</p>"
            f"<p>Node constraints: {constraints(graph, shape, {SH.targetClass, SH.property})}</p>"
            "<table><thead><tr><th>Property path</th><th>Constraints</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
    return (
        "Source and published graph SHACL shapes",
        "<p>The published shape checks projected DBpedians RDF. The source storage consent shape "
        "must be evaluated separately on the verified source WebID as its explicit focus node; it is "
        "a fictional prototype and does not enable real raw retention. The crawler separately checks "
        "source reachability, parsing and identity.</p>" + "".join(sections),
    )


def build_vocabulary(output: Path) -> None:
    sources = default_assets() / "vocabulary"
    payloads = {name: (sources / name).read_bytes() for name in SOURCE_FILES}
    context = json.loads(payloads["context.json"])
    if not isinstance(context.get("@context"), dict):
        raise ValueError("Expected a JSON-LD context object")
    ontology = Graph().parse(data=payloads["dbpedians.ttl"], format="turtle")
    shapes = Graph().parse(data=payloads["shapes.ttl"], format="turtle")
    if (VOCABULARY, RDF.type, OWL.Ontology) not in ontology or not list(shapes.subjects(RDF.type, SH.NodeShape)):
        raise ValueError("Expected the canonical ontology and a SHACL node shape")

    output.mkdir()
    for name, payload in payloads.items():
        (output / name).write_bytes(payload)
    (output / "index.html").write_text(template("website/templates/vocabulary/index.html") + "\n", encoding="utf-8")
    for name, render, graph, raw_file in (
        ("dbpedians.html", ontology_html, ontology, "dbpedians.ttl"),
        ("shapes.html", shapes_html, shapes, "shapes.ttl"),
    ):
        title, body = render(graph)
        html = template("website/templates/vocabulary/reference.html", title=title, body=body, raw_file=raw_file)
        (output / name).write_text(html + "\n", encoding="utf-8")
