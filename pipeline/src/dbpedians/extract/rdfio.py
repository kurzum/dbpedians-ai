"""Parse supported RDF formats without implicit network access."""
import json
from pathlib import Path
from urllib.parse import urlsplit

from defusedxml.ElementTree import fromstring as safe_xml
from rdflib import Graph

FORMATS = {
    "application/ld+json": "json-ld", "application/json": "json-ld",
    "text/turtle": "turtle", "application/x-turtle": "turtle",
    "application/n-triples": "nt", "application/rdf+xml": "xml",
}
SUFFIXES = {".jsonld": "json-ld", ".json": "json-ld", ".ttl": "turtle", ".nt": "nt", ".rdf": "xml", ".xml": "xml"}
CANONICAL_CONTEXT = "https://dbpedians.dbpedia.org/v/context.json"
# Previously published preview URL; resolve offline for existing profiles only.
RETIRED_PREVIEW_CONTEXT = "https://dbpedians-gh.dbpedia.io/v/context.json"
LEGACY_CONTEXTS = {
    "https://dbpedians.dbpedia.org/context.json",
    "https://kurzum.github.io/dbpedians/context.json",
}
CONTEXTS = LEGACY_CONTEXTS | {CANONICAL_CONTEXT, RETIRED_PREVIEW_CONTEXT}
# These old URL-only coercions are not part of the clean published context.
# Retain the expansion previously used for already-registered profiles.
LEGACY_TERMS = {
    "candidateLinks": {"@id": "dbpedians:candidateLinks", "@type": "@id"},
    "dbpedians:candidateLinks": {"@id": "dbpedians:candidateLinks", "@type": "@id"},
    "dbpedians:dbpediaCanUseMyEmailToContactMe": {
        "@id": "dbpedians:dbpediaCanUseMyEmailToContactMe", "@type": "xsd:boolean",
    },
}


def inline_contexts(document, context):
    if isinstance(document, list):
        return [inline_contexts(x, context) for x in document]
    if not isinstance(document, dict):
        return document
    def resolve(value):
        if isinstance(value, str):
            if value not in CONTEXTS:
                raise ValueError("Unsupported remote JSON-LD context; embed it instead")
            bundled = {**context, **LEGACY_TERMS} if value in LEGACY_CONTEXTS else context
            return inline_contexts(bundled, {})
        if isinstance(value, list):
            return [resolve(item) for item in value]
        return inline_contexts(value, context)
    if "@import" in document:
        raise ValueError("JSON-LD context imports are not supported")
    return {k: resolve(v) if k == "@context" else inline_contexts(v, context)
            for k, v in document.items()}


def parse(data: bytes, source: str, media: str, context: dict) -> Graph:
    media = media.partition(";")[0].strip().lower()
    suffix = Path(urlsplit(source).path).suffix.lower()
    fmt = FORMATS.get(media)
    if not fmt and media in {"", "text/plain", "application/octet-stream"}:
        fmt = SUFFIXES.get(suffix)
        if not fmt:
            first = data.lstrip()[:1]
            fmt = "json-ld" if first in {b"{", b"["} else "turtle"
    if not fmt:
        raise ValueError("Unsupported RDF format; use JSON-LD, Turtle, RDF/XML or N-Triples")
    if fmt == "xml":
        safe_xml(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if fmt == "json-ld":
        data = json.dumps(inline_contexts(json.loads(data), context)).encode()
    return Graph().parse(data=data, format=fmt, publicID=source)
