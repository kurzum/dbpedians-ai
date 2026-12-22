"""Project a reviewed, allowlisted public graph and directory record."""
import json
from collections import defaultdict
from functools import cache
from urllib.parse import urldefrag, urlsplit

from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, FOAF, OWL, PROV, RDFS, SKOS

from ..assets import default_assets
from ..extract.registry import canonical, canonical_turtle, web_url
from .validator import D, DBPEDIAN, NAMES, S, SH

TEXT = {
    "name": NAMES, "summary": (S.description, SH.description, DCTERMS.description),
    "organization": (S.affiliation, SH.affiliation, D.organization),
    "expertise": (S.knowsAbout, SH.knowsAbout, D.expertise), "country": (D.country,),
    "chapter": (D.chapter,), "project": (D.project, FOAF.currentProject, FOAF.pastProject),
    "contribution": (D.contribution,), "role": (D.role, S.jobTitle, SH.jobTitle),
}
OUTPUT = {
    "name": FOAF.name, "summary": DCTERMS.description, "organization": D.organization,
    "expertise": D.expertise, "country": D.country, "chapter": D.chapter,
    "project": D.project, "contribution": D.contribution, "role": D.role,
}
LINKS = {
    FOAF.homepage: "Homepage", FOAF.workplaceHomepage: "Workplace homepage", FOAF.account: "Account", S.sameAs: "Profile",
    SH.sameAs: "Profile", RDFS.seeAlso: "Related", D.candidateLinks: "Candidate",
}


def rejected(warnings, predicate, reason, action):
    if warnings is None:
        return
    field = str(predicate)
    for prefix, namespace in (("foaf", FOAF), ("rdfs", RDFS), ("dct", DCTERMS),
                              ("dbpedians", D), ("schema", S), ("schema", SH)):
        if field.startswith(str(namespace)):
            field = f"{prefix}:{field.removeprefix(str(namespace))}"
            break
    warnings.append({"field": field, "reason": reason, "action": action})


def public_url(value, predicate, warnings, *, https=False):
    if isinstance(value, URIRef) and web_url(str(value)) and (not https or str(value).startswith("https://")):
        return True
    scheme = "HTTPS" if https else "HTTP(S)"
    rejected(warnings, predicate, f"Value is not a usable {scheme} IRI",
             f"Use an absolute {scheme} IRI without credentials")
    return False


def text_value(graph, obj, field):
    """Apply the same text rule for projection and safe disposition counts."""
    if isinstance(obj, Literal):
        term = str(obj).strip()
    else:
        label = next((str(x).strip() for p in (SKOS.prefLabel, RDFS.label, FOAF.name, S.name)
                      for x in graph.objects(obj, p) if isinstance(x, Literal)), "")
        term = label or (str(obj) if isinstance(obj, URIRef) and web_url(str(obj)) else "")
    return term[:1200 if field == "summary" else 300]


def values(graph, person, predicates, field, warnings):
    out = set()
    for pred in predicates:
        for obj in graph.objects(person, pred):
            term = text_value(graph, obj, field)
            if term:
                out.add(term)
            elif field != "name":
                rejected(warnings, pred, "Value has no usable text or label",
                         "Supply nonempty text, a labeled resource, or an HTTP(S) IRI")
    return sorted(out, key=lambda x: (x.casefold(), x))[:30]


@cache
def _candidate_rules():
    path = default_assets() / "refinement" / "rules" / "candidate-labels.json"
    return json.loads(path.read_text(encoding="utf-8"))


def account_label(url: str) -> str:
    parsed = urlsplit(url)
    parts = parsed.path.strip("/").split("/")
    for rule in _candidate_rules():
        if parsed.hostname not in rule["hosts"]:
            continue
        if "path_segments" in rule and (len(parts) != rule["path_segments"] or not parts[0]):
            continue
        if "first_segment" in rule and parts[0] != rule["first_segment"]:
            continue
        return rule["label"]
    return "Candidate"


def normalize_projection(graph: Graph, identity: URIRef, person: URIRef, document: str) -> bool:
    """Set the public links, including when restoring an older projection."""
    inbound = (person, OWL.sameAs, identity)
    outbound = (identity, OWL.sameAs, person)
    base = str(identity).removesuffix("#me")
    projection = URIRef(canonical_turtle(base.rsplit("/", 1)[-1]))
    legacy = URIRef(base + "/profile.ttl")
    provenance = (projection, PROV.wasDerivedFrom, URIRef(urldefrag(document)[0]))
    old_provenance = set(graph.triples((legacy, PROV.wasDerivedFrom, None)))
    if inbound not in graph and outbound in graph and provenance in graph and not old_provenance:
        return False
    graph.remove(inbound)
    graph.remove((legacy, PROV.wasDerivedFrom, None))
    graph.add(outbound)
    graph.add(provenance)
    return True


def export_person(graph: Graph, person: URIRef, slug: str, source: str, *, registered_source: str | None = None,
                  warnings: list | None = None):
    identity = URIRef(canonical(slug))
    out = Graph()
    out.bind("dbpedians", D)
    out.bind("foaf", FOAF)
    out.bind("dct", DCTERMS)
    out.add((identity, RDF.type, FOAF.Person))
    out.add((identity, RDF.type, D.DBpID))
    asserted_dbpedian = (person, RDF.type, DBPEDIAN) in graph
    if asserted_dbpedian:
        out.add((identity, RDF.type, DBPEDIAN))
    normalize_projection(out, identity, person, registered_source or source)
    out.add((identity, DCTERMS.source, URIRef(source)))
    for license in set(graph.objects(person, DCTERMS.license)) | set(graph.objects(URIRef(source), DCTERMS.license)):
        if public_url(license, DCTERMS.license, warnings):
            out.add((identity, DCTERMS.license, license))
    fields = {name: values(graph, person, predicates, name, warnings) for name, predicates in TEXT.items()}
    for key, items in fields.items():
        for item in items:
            out.add((identity, OUTPUT[key], Literal(item)))
    links = defaultdict(set)
    for prop, label in LINKS.items():
        for value in graph.objects(person, prop):
            if not public_url(value, prop, warnings):
                continue
            url = str(value)
            links[url].add(account_label(url) if label == "Candidate" else label)
            out.add((identity, S.sameAs if prop == SH.sameAs else prop, value))
    usable_images = set()
    for predicate in (FOAF.img, S.image):
        for value in graph.objects(person, predicate):
            if public_url(value, predicate, warnings, https=True):
                usable_images.add(value)
    usable_images = sorted(usable_images, key=str)
    image = str(usable_images[0]) if usable_images else ""
    if image:
        out.add((identity, FOAF.img, URIRef(image)))
    return out, {"slug": slug, "id": str(identity), "name": fields.pop("name")[0],
                 "image": image, "source": source, "webid": str(person),
                 "asserted_dbpedian": asserted_dbpedian,
                 "links": [{"url": url, "labels": sorted(labels)} for url, labels in sorted(links.items())],
                 **fields}
