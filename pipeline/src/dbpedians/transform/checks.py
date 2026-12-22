"""Shared per-profile phase and priority IDs for crawl, replay, tests and M5."""
DEFINITIONS = {
    "source.fetch": (1, "P0"), "snapshot.integrity": (1, "P0"),
    "rdf.parse": (1, "P0"), "identity.webid": (2, "P0"), "storage.opt_in": (2, "P0"),
    "person.type": (3, "P1"), "person.name": (3, "P1"),
    "link.iri": (3, "P2"), "person.nick": (3, "P2"),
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
