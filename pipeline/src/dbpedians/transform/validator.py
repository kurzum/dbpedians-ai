"""Identity validation is not authentication: the registry is reviewed."""
from urllib.parse import urldefrag

from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import FOAF, OWL, Namespace

from ..extract.registry import ID_BASE, canonical, web_url

D = Namespace("https://dbpedians.dbpedia.org/v/dbpedians.ttl#")
S = Namespace("https://schema.org/")
SH = Namespace("http://schema.org/")
DBPEDIAN = URIRef("http://dbpedia.org/ontology/DBpedian")
NAMES = (FOAF.name, S.name, SH.name)


def verify_identity(graph: Graph, slug: str, registered=None, resolved=None) -> URIRef:
    expected = URIRef(canonical(slug))
    candidates = [(s, o) for s, o in graph.subject_objects(OWL.sameAs)
                  if str(o).startswith(ID_BASE)]
    if len(candidates) != 1 or candidates[0][1] != expected:
        raise ValueError("Expected one owl:sameAs statement to " + str(expected))
    subject = candidates[0][0]
    if not isinstance(subject, URIRef) or not web_url(str(subject)) or str(subject).startswith(ID_BASE):
        raise ValueError("DBpID link must come from a distinct HTTP(S) WebID")
    topics = set(graph.objects(None, FOAF.primaryTopic))
    if topics and subject not in topics:
        raise ValueError("The identity link does not belong to the profile's primary topic")
    if registered is not None and urldefrag(str(subject))[0] not in {urldefrag(registered)[0], resolved}:
        raise ValueError("The subject WebID must be anchored in the registered source document")
    return subject


def validate_person(graph: Graph, subject: URIRef) -> None:
    person_types = {FOAF.Person, S.Person, SH.Person, DBPEDIAN, D.DBpID}
    if not person_types.intersection(graph.objects(subject, RDF.type)):
        raise ValueError("The WebID must be typed as a person")
    if not any(isinstance(v, Literal) and str(v).strip()
               for pred in NAMES for v in graph.objects(subject, pred)):
        raise ValueError("The WebID must have a nonempty name")


def validate(graph: Graph, slug: str) -> URIRef:
    subject = verify_identity(graph, slug)
    validate_person(graph, subject)
    return subject


def validate_source(graph: Graph, slug: str, registered: str, resolved: str) -> URIRef:
    person = verify_identity(graph, slug, registered, resolved)
    validate_person(graph, person)
    return person
