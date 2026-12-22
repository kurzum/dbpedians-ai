"""One profile processing path; callers own transport, persistence and publication."""
from dataclasses import dataclass
from urllib.parse import urldefrag

from rdflib import Graph, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import PROV

from .. import source_state
from ..extract.crawler import MAX_BYTES
from ..extract.rdfio import parse
from ..extract.registry import canonical, canonical_turtle, web_url
from ..extract.snapshots import SnapshotError
from .checks import check, skipped_after, DEFINITIONS
from .export import LINKS, export_person, normalize_projection
from .validator import verify_identity, validate_person


def eligibility_scope(config):
    if config is None or isinstance(config, (str, bytes)):
        raise ValueError("Explicit snapshot eligibility configuration is required")
    values = list(config)
    if not all(isinstance(s, str) for s in values) or len(values) != len(set(values)):
        raise ValueError("Ambiguous snapshot eligibility configuration")
    for slug in values:
        canonical(slug)
    return set(values)


@dataclass
class Attempt:
    row: dict
    graph: Graph | None = None
    record: dict | None = None
    item: dict | None = None
    warnings: list | None = None
    error: Exception | None = None


def restore_prior(entry, item, *, expected_person=None, local=False):
    if not item or item.get("registry_source") != entry.url:
        return None
    graph, record = source_state.restore(entry.slug, item)
    if expected_person is not None and record["webid"] != str(expected_person):
        return None
    document = record["source"] if local else entry.url
    if normalize_projection(graph, URIRef(record["id"]), URIRef(record["webid"]), document):
        item = source_state.snapshot(entry.slug, entry.url, item["last_validated_at"], graph, record)
    return graph, record, item


def process_entry(entry, read, context, *, now, replay=False, policy=None, permitted=True,
                  store=None, previous=None, projection=export_person, local=False):
    """Read, check and project one profile. No policy means real retention is disabled,
    not that publication is denied. An explicit policy requires a store and decision.
    """
    base = {"slug": entry.slug, "source": entry.url, "checked_at": now.isoformat()}
    checks, warnings = [], []
    current = "snapshot.integrity" if replay else "source.fetch"
    person = None
    eligible = False
    snap = None
    try:
        # A known withdrawal supersedes transient fetch failures and stale output.
        if policy is not None and not permitted:
            store.remove(entry.slug)
            if replay:
                raise SnapshotError("storage.denied")
        snap = read(entry)
        if len(snap.payload) > MAX_BYTES:
            raise ValueError("RDF document exceeds the size limit")
        checks.append(check(current, "pass"))
        current = "rdf.parse"
        graph = parse(snap.payload, snap.final_url, snap.media_type, context, warnings=warnings,
                      preserve_literal_spelling=policy is not None)
        checks.append(check(current, "pass"))
        current = "identity.webid"
        person = verify_identity(graph, entry.slug, None if local else entry.url, snap.final_url)
        checks.append(check(current, "pass"))
        current = "storage.opt_in"
        if policy is None:
            checks.append(check(current, "skipped"))
        else:
            if not permitted or not policy(entry, graph, person):
                raise SnapshotError("storage.denied")
            if not replay:
                store.save(entry, snap, allowed=True)
            checks.append(check(current, "pass"))
            eligible = True
        current = "person.type"
        try:
            validate_person(graph, person)
        except ValueError as exc:
            if "nonempty name" in str(exc):
                checks.append(check(current, "pass"))
                current = "person.name"
            raise
        checks.extend((check("person.type", "pass"), check("person.name", "pass")))
        current = "output.provenance"
        document = snap.final_url if local else entry.url
        out, record = projection(graph, person, entry.slug, snap.final_url,
                                 registered_source=document, warnings=warnings)
        for predicate in LINKS:
            values = list(graph.objects(person, predicate))
            if values:
                accepted = sum(isinstance(v, URIRef) and web_url(str(v)) for v in values)
                rejected = len(values) - accepted
                checks.append(check("link.iri", "fail" if rejected else "pass",
                                    predicate=str(predicate), accepted=accepted, rejected=rejected,
                                    reason="link.invalid" if rejected else None,
                                    action="use-absolute-http-iri" if rejected else None))
        expected = (URIRef(canonical_turtle(entry.slug)), PROV.wasDerivedFrom,
                    URIRef(urldefrag(document)[0]))
        if set(out.triples((None, PROV.wasDerivedFrom, None))) != {expected}:
            raise ValueError("Wrong provenance")
        checks.append(check(current, "pass"))
        current = "output.equivalence"
        for fmt in ("nt", "turtle", "json-ld"):
            if not isomorphic(out, Graph().parse(data=out.serialize(format=fmt), format=fmt)):
                raise ValueError("Different graphs")
        checks.append(check(current, "pass"))
        retrieved = snap.retrieved_at.isoformat()
        item = source_state.snapshot(entry.slug, entry.url, retrieved, out, record)
        row = {**base, "status": "valid", "served": "current",
               "retrieved_at": retrieved, "last_validated_at": retrieved,
               "resolved_source": record["source"], "transformed_at": now.isoformat(),
               "rdf_sha256": item["rdf_sha256"], "checks": skipped_after(checks, replay=replay)}
        return Attempt(row, out, record, item, warnings)
    except Exception as exc:
        code = (str(exc) if isinstance(exc, SnapshotError) and str(exc) in {
            "storage.denied", "snapshot.missing", "snapshot.expired", "snapshot.invalid",
            "snapshot.store-unrecognized"} else current + ".failed")
        denied = code == "storage.denied" or (policy is not None and not permitted)
        if denied:
            store.remove(entry.slug)
            checks = [check("storage.opt_in", "fail", reason="storage.denied", action="review-storage-permission")]
        else:
            action = "maintainer-review" if current.startswith("output.") else "review-source"
            checks.append(check(current, "fail", reason=code, action=action))
            checks = skipped_after(checks, replay=replay)
        row = {**base, "status": "missing", "served": "unavailable", "checks": checks}
        if snap is not None and eligible:
            row["retrieved_at"] = snap.retrieved_at.isoformat()
        if current == "identity.webid" and store is not None:
            store.remove(entry.slug)
        p1 = DEFINITIONS[current][1] == "P1"
        transient = not replay and current in {"source.fetch", "rdf.parse"}
        if not denied and previous is not None and (p1 or transient):
            # Real publication remains independent of raw retention. When storage
            # policy is enabled the prior must match an eligible, unexpired source.
            safe = policy is None or eligible
            if policy is not None and transient:
                try:
                    old_snap = store.load(entry, allowed=permitted, now=now)
                    old_graph = parse(old_snap.payload, old_snap.final_url, old_snap.media_type, context,
                                      preserve_literal_spelling=True)
                    person = verify_identity(old_graph, entry.slug, entry.url, old_snap.final_url)
                    safe = policy(entry, old_graph, person)
                    if not safe:
                        store.remove(entry.slug)
                except (ValueError, KeyError, OSError):
                    safe = False
            if safe:
                restored = restore_prior(entry, previous, expected_person=person, local=local)
                if restored is not None:
                    graph, record, item = restored
                    row.update(status="stale", served="stale", last_validated_at=item["last_validated_at"],
                               resolved_source=record["source"], rdf_sha256=item["rdf_sha256"])
                    return Attempt(row, graph, record, item, warnings, exc)
        return Attempt(row, warnings=None if denied else warnings,
                       error=SnapshotError("storage.denied") if denied else exc)
