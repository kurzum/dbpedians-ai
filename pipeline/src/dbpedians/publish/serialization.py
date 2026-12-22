"""Serialize the existing public site and RDF representations into staging."""

import gzip
import shutil
from datetime import datetime

from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, PROV

from ..assets import modern_assets
from .report import write_json
from .site import path_slug, write_site


def build_site(staging, assets, accepted, result, all_rdf, nt_payload, demo):
    (staging / "data").mkdir()
    (staging / ".dbpedians-build").touch()
    (staging / ".nojekyll").touch()
    if modern_assets(assets):
        vocabulary = assets / "vocabulary"
        shutil.copyfile(vocabulary / "context.json", staging / "context.json")
        (staging / "v").mkdir()
        shutil.copyfile(vocabulary / "dbpedians.ttl", staging / "v" / "dbpedians.ttl")
        (staging / "shapes").mkdir()
        shutil.copyfile(vocabulary / "shapes.ttl", staging / "shapes" / "directory.ttl")
        shutil.copytree(assets / "examples" / "profiles", staging / "examples")
        shutil.copytree(assets / "examples" / "sparql", staging / "query")
    else:
        shutil.copyfile(assets / "context.json", staging / "context.json")
        for folder in ("v", "examples", "query", "shapes"):
            shutil.copytree(assets / folder, staging / folder)
    for slug, artifact, _ in accepted:
        destination = staging / "id" / path_slug(slug)
        destination.mkdir(parents=True)
        artifact.serialize(destination=destination / "profile.ttl", format="turtle")
        artifact.serialize(destination=destination / "profile.jsonld", format="json-ld")
    people = [record for _, _, record in accepted]
    provenance = Graph()
    successful = {r["slug"]: r for r in result if r["status"] in {"valid", "stale"}}
    for record in people:
        row = successful[record["slug"]]
        subject = URIRef(record["id"].partition("#")[0] + "/profile.ttl")
        provenance.add((subject, RDF.type, PROV.Entity))
        provenance.add((subject, DCTERMS.subject, URIRef(record["id"])))
        provenance.add((subject, PROV.wasDerivedFrom, URIRef(row["resolved_source"])))
        provenance.add((subject, PROV.generatedAtTime, Literal(datetime.fromisoformat(row.get("last_validated_at") or row["retrieved_at"]))))
    provenance.serialize(destination=staging / "data" / "provenance.ttl", format="turtle")
    write_site(staging, people, demo, assets)
    write_json(staging / "data" / "people.json", people)
    all_rdf.serialize(destination=staging / "data" / "profiles.ttl", format="turtle")
    all_rdf.serialize(destination=staging / "data" / "profiles.jsonld", format="json-ld")
    (staging / "data" / "profiles.nt.gz").write_bytes(gzip.compress(nt_payload, mtime=0))
