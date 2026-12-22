"""Private, versioned storage for the last validated projection of each profile."""
import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from rdflib import Graph

from .extract.registry import canonical, web_url

# Bump this when old projected RDF is no longer safe to reuse.
STATE_VERSION = 1


def normalized_nt(graph: Graph) -> str:
    # Unicode NEL and line/paragraph separators inside literals are data, not record breaks.
    lines = sorted(graph.serialize(format="nt").rstrip("\n").split("\n")) if graph else []
    return "\n".join(lines) + "\n" if lines else ""


def snapshot(slug: str, url: str, stamp: str, graph: Graph, record: dict, *, transformed_at=None) -> dict:
    data = normalized_nt(graph)
    return {
        "slug": slug, "registry_source": url, "last_validated_at": stamp,
        **({"transformed_at": transformed_at} if transformed_at else {}),
        "rdf_sha256": hashlib.sha256(data.encode("utf-8")).hexdigest(),
        "rdf_nt": data, "record": record,
    }


def restore(slug: str, item: dict) -> tuple[Graph, dict]:
    try:
        record = item["record"]
        data = item["rdf_nt"]
        if item["slug"] != slug or record["slug"] != slug or record["id"] != canonical(slug):
            raise ValueError("identity mismatch")
        if not web_url(record["source"]) or not web_url(record["webid"]):
            raise ValueError("invalid cached URL")
        if datetime.fromisoformat(item["last_validated_at"]).tzinfo is None:
            raise ValueError("timestamp needs timezone")
        if hashlib.sha256(data.encode("utf-8")).hexdigest() != item["rdf_sha256"]:
            raise ValueError("checksum mismatch")
        if item.get("transformed_at") and datetime.fromisoformat(item["transformed_at"]).tzinfo is None:
            raise ValueError("transform timestamp needs timezone")
        graph = Graph().parse(data=data, format="nt")
        from rdflib import RDF, URIRef
        from rdflib.namespace import FOAF
        from .transform.validator import DBPEDIAN
        if "asserted_dbpedian" in record and type(record["asserted_dbpedian"]) is not bool:
            raise ValueError("invalid source type assertion")
        if "asserted_dbpedian" in record and (URIRef(record["id"]), RDF.type, FOAF.Person) not in graph:
            raise ValueError("required projected person type lost")
        if record.get("asserted_dbpedian") is True and (URIRef(record["id"]), RDF.type, DBPEDIAN) not in graph:
            raise ValueError("asserted DBpedian lost")
        return graph, record
    except Exception as exc:
        raise ValueError(f"Unusable saved snapshot for {slug}; preserve the last dataset") from exc


def load(path: Path, *, fixtures: bool, initialize: bool = False) -> dict:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        if initialize:
            return {}
        raise ValueError("Expected source state is missing; restore it before crawling") from exc
    if initialize:
        raise ValueError("Source state already exists; omit --initialize-state")
    try:
        state = json.loads(raw)
        if (state["version"] != STATE_VERSION or state["fixtures"] is not fixtures
                or not isinstance(state["profiles"], dict)):
            raise ValueError("unsupported state version")
        return state["profiles"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Cannot load source state; preserve the last dataset") from exc


def save(path: Path, profiles: dict, *, fixtures: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, pending = tempfile.mkstemp(dir=path.parent, prefix=".dbpedians-state-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump({"version": STATE_VERSION, "fixtures": fixtures, "profiles": profiles}, file, ensure_ascii=False)
            file.write("\n")
        os.replace(pending, path)
    finally:
        Path(pending).unlink(missing_ok=True)
