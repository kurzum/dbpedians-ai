"""Fixture-stage extraction and network-free replay (real retention awaits #35)."""
import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urldefrag

from rdflib import Graph, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import PROV

from . import source_state
from .cli import bounded, context_from
from .extract.rdfio import parse
from .extract.registry import Entry, canonical_turtle, web_url
from .extract.snapshots import Snapshot, SnapshotError, SnapshotStore
from .publish.profile_pages import publish_profiles
from .publish.report import write_report
from .publish.test_profiles import TEST_BASE, test_inputs
from .transform.checks import check, skipped_after
from .transform.export import LINKS, export_person
from .transform.validator import verify_identity, validate_person


def deny(_entry, _graph, _person):
    """Never infer retention consent from registration or a public source."""
    return False


def fixture_registry(assets):
    # Replay consults the registry only, not the original fixture documents.
    with (assets / "test-profiles" / "manifest.tsv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file, delimiter="\t"))
    return [Entry(row["slug"], TEST_BASE + row["file"], True) for row in rows]


def fixture_transport(assets):
    _, sources = test_inputs(assets / "test-profiles")
    def fetch_fixture(url):
        body, media = sources[url]
        return body, url, media
    return fetch_fixture


def project(entries, store, build, context, *, retrieve=None, eligible=deny,
            approved_slugs=None, projection=export_person, now=None, previous_state=None):
    """Explicit fetch iff retrieve was supplied, otherwise replay without transport.

    Approved slugs represent a current external eligibility decision (fixture stub
    until #35). The per-document eligibility decision runs on verified subject and
    parsed graph before bytes are persisted. A replay is never a new retrieval.
    """
    now = now or datetime.now(timezone.utc)
    root, output = store.root.resolve(), build.resolve()
    if root == output or root in output.parents or output in root.parents or build.exists():
        raise ValueError("Use a fresh output directory separate from the raw store")
    replay = retrieve is None
    stamp = now.isoformat()
    permitted = set(approved_slugs or ())
    store.retain({e.slug for e in entries if e.enabled and e.slug in permitted})
    results, approved, aggregate = [], {}, Graph()
    previous = source_state.load(previous_state, fixtures=True) if previous_state else {}
    for entry in entries:
        base = {"slug": entry.slug, "source": entry.url, "checked_at": stamp}
        if not entry.enabled:
            results.append({**base, "status": "disabled", "served": "unavailable"})
            continue
        checks = []
        current_check = "snapshot.integrity" if replay else "source.fetch"
        try:
            if replay:
                snap = store.load(entry, allowed=entry.slug in permitted, now=now)
            else:
                payload, resolved, media = retrieve(entry.url)
                snap = Snapshot(bounded(payload), entry.url, resolved, now, media)
            checks.append(check(current_check, "pass"))
            current_check = "rdf.parse"
            warnings = []
            graph = parse(snap.payload, snap.final_url, snap.media_type, context, warnings=warnings)
            checks.append(check(current_check, "pass"))
            current_check = "identity.webid"
            person = verify_identity(graph, entry.slug, entry.url, snap.final_url)
            checks.append(check(current_check, "pass"))
            current_check = "storage.opt_in"
            if entry.slug not in permitted or not eligible(entry, graph, person):
                raise SnapshotError("storage.denied")
            if not replay:
                store.save(entry, snap, allowed=True)
            checks.append(check(current_check, "pass"))
            current_check = "person.type"
            # Retain permitted source even when required data prevents publication.
            try:
                validate_person(graph, person)
            except ValueError as exc:
                if "nonempty name" in str(exc):
                    checks.append(check(current_check, "pass"))
                    current_check = "person.name"
                raise
            checks.extend((check("person.type", "pass"), check("person.name", "pass")))
            current_check = "output.provenance"
            out, record = projection(graph, person, entry.slug, snap.final_url,
                                     registered_source=entry.url, warnings=warnings)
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
                        URIRef(urldefrag(entry.url)[0]))
            if set(out.triples((None, PROV.wasDerivedFrom, None))) != {expected}:
                raise ValueError("Wrong provenance")
            checks.append(check(current_check, "pass"))
            current_check = "output.equivalence"
            for fmt in ("nt", "turtle", "json-ld"):
                if not isomorphic(out, Graph().parse(data=out.serialize(format=fmt), format=fmt)):
                    raise ValueError("Different graphs")
            checks.append(check(current_check, "pass"))
            retrieved = snap.retrieved_at.isoformat()
            item = source_state.snapshot(entry.slug, entry.url, retrieved, out, record)
            approved[entry.slug] = item
            aggregate += out
            results.append({**base, "status": "valid", "served": "current",
                            "retrieved_at": retrieved, "last_validated_at": retrieved,
                            "transformed_at": stamp, "rdf_sha256": item["rdf_sha256"],
                            "checks": skipped_after(checks, replay=replay)})
        except Exception as exc:
            code = str(exc) if isinstance(exc, SnapshotError) else current_check + ".failed"
            if code == "storage.denied":
                store.remove(entry.slug)
                checks = [check("storage.opt_in", "fail", reason=code, action="review-storage-permission")]
            else:
                # A bad new source must never replace a good permitted snapshot.
                # A failed replay may not fall back to another copy.
                action = "maintainer-review" if current_check.startswith("output.") else "review-source"
                checks.append(check(current_check, "fail", reason=code, action=action))
                checks = skipped_after(checks, replay=replay)
            row = {**base, "status": "missing", "served": "unavailable", "checks": checks}
            if not replay and current_check in {"source.fetch", "rdf.parse"} and entry.slug in previous:
                try:
                    old_snap = store.load(entry, allowed=entry.slug in permitted, now=now)
                    old_graph = parse(old_snap.payload, old_snap.final_url, old_snap.media_type, context)
                    old_person = verify_identity(old_graph, entry.slug, entry.url, old_snap.final_url)
                    if not eligible(entry, old_graph, old_person):
                        store.remove(entry.slug)
                        raise SnapshotError("storage.denied")
                    old = previous[entry.slug]
                    prior, record = source_state.restore(entry.slug, old)
                    if (old["registry_source"] != entry.url
                            or old["last_validated_at"] != old_snap.retrieved_at.isoformat()
                            or record["webid"] != str(old_person)):
                        raise ValueError("Mismatched last-good data")
                    from .transform.export import normalize_projection
                    if normalize_projection(prior, URIRef(record["id"]), URIRef(record["webid"]), entry.url):
                        old = source_state.snapshot(entry.slug, entry.url, old["last_validated_at"], prior, record)
                    approved[entry.slug] = old
                    aggregate += prior
                    row.update(status="stale", served="stale", last_validated_at=old["last_validated_at"],
                               rdf_sha256=old["rdf_sha256"])
                except (ValueError, KeyError, OSError):
                    pass
            elif current_check == "identity.webid":
                store.remove(entry.slug)
            results.append(row)
    build.mkdir(parents=True, exist_ok=False)
    state = build / "state.json"
    source_state.save(state, approved, fixtures=True)
    (build / "profiles.nt").write_text(source_state.normalized_nt(aggregate), encoding="utf-8")
    report = build / "crawl-report.json"
    write_report(report, results, len(approved), 0, stateful=True, public=True)
    site = build / "site"
    site.mkdir()
    publish_profiles(site, entries, json.loads(report.read_bytes()), approved)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed", "replay", "delete"))
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--downloaded", action="store_true", help="Adopt a directory of known fictional artifact downloads")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--previous-state", type=Path, help="Permitted last-good fixture state for an explicit fetch")
    parser.add_argument("--allow", nargs="*", default=[])
    args = parser.parse_args()
    from .assets import default_assets
    assets = default_assets()
    entries = fixture_registry(assets)
    allow = set(args.allow)
    if not allow <= {e.slug for e in entries}:
        parser.error("Use only manifest-listed fictional source slugs")
    root = args.store.resolve()
    if args.out and (root == args.out.resolve() or root in args.out.resolve().parents
                     or args.out.resolve() in root.parents):
        parser.error("Keep the raw store and published outputs separate")
    store = SnapshotStore(root, downloaded=args.downloaded)
    if args.action == "delete":
        for slug in allow:
            store.remove(slug)
        return
    if not args.out:
        parser.error("Use --out")
    # The fixture allowlist is intentionally not a production consent vocabulary.
    entries = [e for e in entries if e.slug in allow or e.slug == "test-links"]
    project(entries, store, args.out, context_from(assets),
            retrieve=fixture_transport(assets) if args.action == "seed" else None,
            approved_slugs=allow, eligible=lambda e, *_: e.slug in allow, previous_state=args.previous_state)


if __name__ == "__main__":
    main()
