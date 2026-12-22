"""Fixture-stage extraction and network-free replay (real retention awaits #35)."""
import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph

from . import source_state
from .cli import bounded, context_from
from .extract.registry import Entry
from .extract.snapshots import Snapshot, SnapshotStore
from .publish.profile_pages import publish_profiles
from .publish.report import write_report
from .publish.test_profiles import TEST_BASE, test_inputs, consent_manifest, consent_inputs
from .transform.export import export_person


def deny(_entry, _graph, _person):
    """Never infer retention consent from registration or a public source."""
    return False


def fixture_registry(assets, *, consent=False):
    # Replay consults the registry only, not the original fixture documents.
    if consent:
        rows = consent_manifest(assets / "test-profiles")
    else:
        with (assets / "test-profiles" / "manifest.tsv").open(encoding="utf-8") as file:
            rows = list(csv.DictReader(file, delimiter="\t"))
    return [Entry(row["slug"], TEST_BASE + row["file"], True) for row in rows]


def fixture_transport(assets, *, consent=False):
    _, sources = (consent_inputs if consent else test_inputs)(assets / "test-profiles")
    def fetch_fixture(url):
        body, media = sources[url]
        return body, url, media
    return fetch_fixture


def project(entries, store, build, context, *, retrieve=None, eligible=deny,
            approved_slugs=None, projection=export_person, now=None, previous_state=None, complete_registry=False):
    """Explicit fetch iff retrieve was supplied, otherwise replay without transport.

    Approved slugs represent a current external eligibility decision (fixture stub
    until #35). The per-document eligibility decision runs on verified subject and
    parsed graph before bytes are persisted. A replay is never a new retrieval.
    """
    now = now or datetime.now(timezone.utc)
    root, output = store.root.resolve(), build.resolve()
    if root == output or root in output.parents or output in root.parents or build.exists():
        raise ValueError("Use a fresh output directory separate from the raw store")
    from .transform.process import process_entry, eligibility_scope
    permitted = eligibility_scope(approved_slugs)
    entries = list(entries)
    if not callable(eligible) or len({e.slug for e in entries}) != len(entries):
        raise ValueError("Ambiguous snapshot eligibility configuration")
    previous = source_state.load(previous_state, fixtures=True) if previous_state else {}
    replay = retrieve is None
    # Only a caller supplying the complete registry can authorize deregistration.
    if complete_registry:
        if not permitted <= {e.slug for e in entries}:
            raise ValueError("Eligibility includes an unregistered source")
        store.retain({e.slug for e in entries if e.enabled and e.slug in permitted})
    results, approved, aggregate = [], {}, Graph()
    for entry in entries:
        if not entry.enabled:
            store.remove(entry.slug)
            results.append({"slug": entry.slug, "source": entry.url, "checked_at": now.isoformat(),
                            "status": "disabled", "served": "unavailable"})
            continue
        def read(current):
            if replay:
                return store.load(current, allowed=current.slug in permitted, now=now)
            payload, resolved, media = retrieve(current.url)
            return Snapshot(bounded(payload), current.url, resolved, now, media)
        result = process_entry(entry, read, context, now=now, replay=replay, policy=eligible,
                               permitted=entry.slug in permitted, store=store,
                               previous=previous.get(entry.slug), projection=projection)
        results.append(result.row)
        if result.item is not None:
            approved[entry.slug] = result.item
            aggregate += result.graph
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
    parser.add_argument("--consent-fixtures", action="store_true", help="Use the actual opt-in policy on fictional consent scenarios")
    parser.add_argument("--downloaded", action="store_true", help="Adopt a directory of known fictional artifact downloads")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--previous-state", type=Path, help="Permitted last-good fixture state for an explicit fetch")
    parser.add_argument("--allow", nargs="*", required=True)
    parser.add_argument("--withdraw", nargs="*", default=[])
    args = parser.parse_args()
    from .assets import default_assets
    assets = default_assets()
    entries = fixture_registry(assets, consent=args.consent_fixtures)
    allow = set(args.allow)
    withdraw = set(args.withdraw)
    if (len(allow) != len(args.allow) or len(withdraw) != len(args.withdraw) or allow & withdraw
            or not (allow | withdraw) <= {e.slug for e in entries}):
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
    entries = [e for e in entries if e.slug in allow or e.slug in withdraw
               or (not args.consent_fixtures and e.slug == "test-links")]
    if args.consent_fixtures:
        from .transform.consent import consent_to_store
        policy = consent_to_store
    else:
        policy = lambda e, *_: e.slug in allow
    project(entries, store, args.out, context_from(assets),
            retrieve=fixture_transport(assets, consent=args.consent_fixtures) if args.action == "seed" else None,
            approved_slugs=allow, eligible=policy, previous_state=args.previous_state)


if __name__ == "__main__":
    main()
