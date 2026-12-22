"""Shared per-profile phase and priority IDs for crawl, replay, tests and M5."""
DEFINITIONS = {
    "source.fetch": (1, "P0"), "snapshot.integrity": (1, "P0"),
    "rdf.parse": (1, "P0"), "identity.webid": (2, "P0"), "storage.opt_in": (2, "P0"),
    "person.type": (3, "P1"), "person.name": (3, "P1"),
    "person.dbpedian": (3, "P1"), "license.source": (3, "P1"),
    "link.iri": (3, "P2"), "person.nick": (3, "P2"),
    "input.warning": (3, "P2"), "transform.field": (3, "P2"),
    "transform.other": (3, "P2"), "transform.added": (4, "P2"),
    "output.person-type": (4, "P1"), "output.link-mapping": (4, "P1"),
    "output.shacl": (4, "P1"), "output.equivalence": (4, "P1"), "output.provenance": (4, "P1"),
}


def check(identifier, outcome, *, reason=None, action=None, **details):
    phase, priority = DEFINITIONS[identifier]
    if outcome not in {"pass", "fail", "skipped"}:
        raise ValueError("Invalid check outcome")
    row = {"phase": phase, "id": identifier, "priority": priority, "outcome": outcome, **details}
    if reason is not None:
        row["reason"] = reason
    if action is not None:
        row["action"] = action
    return row


def skipped_after(results, *, replay):
    """Derive skips, rather than storing redundant checks for a denied profile."""
    done = {row["id"] for row in results}
    return [*results, *(check(name, "skipped") for name in DEFINITIONS if name not in done
                        and name != ("source.fetch" if replay else "snapshot.integrity"))]

# Only these vocabulary IRIs, reason codes, actions and bounded counters may
# survive into public diagnostics. Never echo arbitrary source predicates.
REASONS = {
    "storage.denied", "snapshot.missing", "snapshot.expired", "snapshot.invalid", "snapshot.store-unrecognized",
    "link.invalid", "link.retained", "link.unclassified", "context.unmapped", "field.invalid",
    "source.dbpedian-not-asserted", "license.missing", "license.review-required", "license.alias-candidate",
    "license.recognized", "policy.nick-excluded", "policy.other-excluded", "policy.field-mapped",
    "policy.document-support", "policy.retention-disabled", "policy.generated",
} | {key + ".failed" for key in DEFINITIONS}
ACTIONS = {"review-storage-permission", "maintainer-review", "review-source",
           "use-absolute-http-iri", "review-context", "declare-dbpedia-type", "declare-source-license"}
COUNTERS = {"accepted", "rejected", "kept", "changed", "omitted", "submitted", "added"}


def public_checks(records):
    from rdflib.namespace import DCTERMS, FOAF, OWL, RDF
    from .export import LINKS, TEXT, OUTPUT, D, S, SH
    predicates = {str(p) for props in TEXT.values() for p in props} | {
        str(p) for p in (*LINKS, *OUTPUT.values(), FOAF.nick, FOAF.img, S.image,
                         DCTERMS.license, RDF.type, OWL.sameAs, FOAF.mbox,
                         D.consentToStoreAndProcess, D.dbpediaCanUseMyEmailToContactMe)}
    if not isinstance(records, list):
        return []
    clean = []
    for record in records:
        if not isinstance(record, dict):
            continue
        identifier, outcome = record.get("id"), record.get("outcome")
        if not isinstance(identifier, str) or identifier not in DEFINITIONS or outcome not in ("pass", "fail", "skipped"):
            continue
        if identifier == "storage.opt_in" and outcome == "fail" and record.get("reason") == "storage.denied":
            return [check(identifier, "fail", reason="storage.denied", action="review-storage-permission")]
        row = check(identifier, outcome)
        if isinstance(record.get("predicate"), str) and record["predicate"] in predicates:
            row["predicate"] = record["predicate"]
        for key, allowed in (("reason", REASONS), ("action", ACTIONS)):
            if isinstance(record.get(key), str) and record[key] in allowed:
                row[key] = record[key]
        for key in COUNTERS:
            if type(record.get(key)) is int and 0 <= record[key] <= 1_000_000:
                row[key] = record[key]
        clean.append(row)
    return clean


def warning_count(records):
    return sum(max(1, row.get("rejected", 1)) for row in public_checks(records)
               if row["priority"] == "P2" and row["outcome"] == "fail")
