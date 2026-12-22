"""Project a reviewed, allowlisted public graph and directory record."""
import json
from collections import defaultdict
from functools import cache
from urllib.parse import urldefrag, urlsplit

from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, FOAF, OWL, PROV, RDFS, SKOS

from ..assets import default_assets
from ..extract.registry import canonical, web_url
from .validator import D, NAMES, S, SH

TEXT = {
    "name": NAMES, "summary": (S.description, SH.description, DCTERMS.description),
    "organization": (S.affiliation, SH.affiliation, D.organization, FOAF.workplaceHomepage),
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
    FOAF.homepage: "Homepage", FOAF.account: "Account", S.sameAs: "Profile",
    SH.sameAs: "Profile", RDFS.seeAlso: "Related", D.candidateLinks: "Candidate",
}


def values(graph, person, predicates, field):
    out = set()
    for pred in predicates:
        for obj in graph.objects(person, pred):
            if isinstance(obj, Literal):
                term = str(obj).strip()
            else:
                label = next((str(x).strip() for p in (SKOS.prefLabel, RDFS.label, FOAF.name, S.name)
                              for x in graph.objects(obj, p) if isinstance(x, Literal)), "")
                term = label or (str(obj) if isinstance(obj, URIRef) and web_url(str(obj)) else "")
            if term:
                out.add(term[:1200 if field == "summary" else 300])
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
    projection = URIRef(urldefrag(str(identity))[0] + "/profile.ttl")
    provenance = (projection, PROV.wasDerivedFrom, URIRef(urldefrag(document)[0]))
    if inbound not in graph and outbound in graph and provenance in graph:
        return False
    graph.remove(inbound)
    graph.add(outbound)
    graph.add(provenance)
    return True


def export_person(graph: Graph, person: URIRef, slug: str, source: str, *, registered_source: str | None = None):
    identity = URIRef(canonical(slug))
    out = Graph()
    out.bind("dbpedians", D)
    out.bind("foaf", FOAF)
    out.bind("dct", DCTERMS)
    out.add((identity, RDF.type, FOAF.Person))
    out.add((identity, RDF.type, D.DBpID))
    normalize_projection(out, identity, person, registered_source or source)
    out.add((identity, DCTERMS.source, URIRef(source)))
    for license in set(graph.objects(person, DCTERMS.license)) | set(graph.objects(URIRef(source), DCTERMS.license)):
        if isinstance(license, URIRef) and web_url(str(license)):
            out.add((identity, DCTERMS.license, license))
    fields = {name: values(graph, person, predicates, name) for name, predicates in TEXT.items()}
    for key, items in fields.items():
        for item in items:
            out.add((identity, OUTPUT[key], Literal(item)))
    links = defaultdict(set)
    for prop, label in LINKS.items():
        for value in graph.objects(person, prop):
            if not isinstance(value, URIRef) or not web_url(str(value)):
                continue
            url = str(value)
            links[url].add(account_label(url) if label == "Candidate" else label)
            out.add((identity, S.sameAs if prop == SH.sameAs else prop, value))
    image = next((str(v) for v in sorted(set(graph.objects(person, FOAF.img)) |
                 set(graph.objects(person, S.image)), key=str)
                 if isinstance(v, URIRef) and web_url(str(v)) and str(v).startswith("https://")), "")
    if image:
        out.add((identity, FOAF.img, URIRef(image)))
    return out, {"slug": slug, "id": str(identity), "name": fields.pop("name")[0],
                 "image": image, "source": source, "webid": str(person),
                 "links": [{"url": url, "labels": sorted(labels)} for url, labels in sorted(links.items())],
                 **fields}
