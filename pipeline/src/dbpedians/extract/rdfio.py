"""Parse supported RDF formats without implicit network access."""
import json
import logging
import warnings as python_warnings
import rdflib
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


def inline_contexts(document, context):
    """Use only the bundled canonical context or self-contained inline contexts."""
    if isinstance(document, list):
        return [inline_contexts(x, context) for x in document]
    if not isinstance(document, dict):
        return document

    def resolve(value):
        if isinstance(value, str):
            if value != CANONICAL_CONTEXT:
                raise ValueError(f"Unsupported remote JSON-LD context; use {CANONICAL_CONTEXT} "
                                 "or embed a self-contained inline context")
            return inline_contexts(context, {})
        if isinstance(value, list):
            return [resolve(item) for item in value]
        return inline_contexts(value, context)
    if "@import" in document:
        raise ValueError("JSON-LD context imports are not supported; embed a self-contained inline context")
    return {k: resolve(v) if k == "@context" else inline_contexts(v, context)
            for k, v in document.items()}


def check_removed_term(document, warnings, inherited=None):
    """Note an unmapped candidateLinks before JSON-LD expansion can drop it."""
    inherited = inherited or {}
    if isinstance(document, list):
        for value in document:
            check_removed_term(value, warnings, inherited)
    if not isinstance(document, dict):
        return
    terms = inherited.copy()
    local = document.get("@context", [])
    for context in local if isinstance(local, list) else [local]:
        if context is None:
            terms.clear()
        elif isinstance(context, dict):
            terms.update(context)
    if "candidateLinks" in document and not (terms.get("candidateLinks") or terms.get("@vocab")):
        values = document["candidateLinks"]
        for _ in values if isinstance(values, list) else [values]:
            warnings.append({
                "field": "candidateLinks",
                "reason": "Term has no mapping in this JSON-LD context",
                "action": "Use rdfs:seeAlso with an HTTP(S) URL instead",
            })
    for name, value in document.items():
        if name != "@context":
            check_removed_term(value, warnings, terms)


def parse(data: bytes, source: str, media: str, context: dict, *, warnings: list | None = None,
          preserve_literal_spelling=False) -> Graph:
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
        document = inline_contexts(json.loads(data), context)
        if warnings is not None:
            check_removed_term(document, warnings)
        data = json.dumps(document).encode()
    # RDFLib logs rejected IRIs verbatim; diagnostics must expose only our safe
    # codes. Keep parser exceptions for maintainer preflight, not log payloads.
    logger = logging.getLogger("rdflib")
    old_level = logger.level
    old_normalize = rdflib.NORMALIZE_LITERALS
    logger.setLevel(logging.CRITICAL + 1)
    if preserve_literal_spelling:
        rdflib.NORMALIZE_LITERALS = False
    try:
        # RDFLib UserWarnings can include rejected literal/IRI values verbatim.
        # The profile processor reports only stable safe codes.
        with python_warnings.catch_warnings():
            python_warnings.simplefilter("ignore", UserWarning)
            return Graph().parse(data=data, format=fmt, publicID=source)
    finally:
        rdflib.NORMALIZE_LITERALS = old_normalize
        logger.setLevel(old_level)
