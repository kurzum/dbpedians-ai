"""Command-line entry point for validation and static publication."""
import argparse
import json
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from rdflib.exceptions import ParserError
from rdflib import Graph

from .extract.crawler import MAX_BYTES, fetch
from .transform.export import export_person
from .transform.process import eligibility_scope, process_entry
from .extract.snapshots import Snapshot
from .extract.rdfio import parse
from .assets import input_roots, modern_assets, resolve_assets
from .publish.report import write_report
from .extract.registry import canonical, read_registry, web_url
from .publish.serialization import build_site
from .transform.validator import validate, validate_source
from . import source_state


def context_from(assets):
    assets = resolve_assets(assets)
    location = assets / "vocabulary" if modern_assets(assets) else assets
    return json.loads((location / "context.json").read_text(encoding="utf-8"))["@context"]


def local_payload(path):
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def bounded(data):
    if len(data) > MAX_BYTES:
        raise ValueError("RDF document exceeds the size limit")
    return data


def readable_error(exc: Exception) -> str:
    if isinstance(exc, json.JSONDecodeError):
        return f"{exc.msg} (line {exc.lineno}, column {exc.colno})"
    if isinstance(exc, (SyntaxError, ParserError)):
        line = getattr(exc, "lineno", None)
        if line is None and isinstance(getattr(exc, "lines", None), int):
            line = exc.lines + 1
        return "Profile contains invalid RDF syntax" + (f" (line {line})" if line else "")
    if isinstance(exc, socket.gaierror):
        return "Could not resolve the profile hostname"
    if isinstance(exc, TimeoutError):
        return "Profile download timed out"
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, OSError):
        return f"Profile could not be read ({type(exc).__name__})"
    return f"Profile could not be processed ({type(exc).__name__})"


def crawl(args, *, retrieve=None, policy=None, raw_store=None, approved_slugs=None, projection=export_person):
    retrieve = fetch if retrieve is None else retrieve
    if policy is not None:
        if raw_store is None or not callable(policy):
            raise ValueError("Explicit snapshot eligibility configuration is required")
        approved_slugs = eligibility_scope(approved_slugs)
    elif raw_store is not None or approved_slugs is not None:
        raise ValueError("Explicit snapshot eligibility configuration is required")
    assets = resolve_assets(args.assets)
    source_roots = input_roots(assets)
    registry = args.registry.resolve()
    root = args.out.resolve()
    output = (args.output or root / "site").resolve()
    report = (args.report or root / "crawl-report.json").resolve()
    intermediate = report.parent / "profiles.nt"
    if any(output == source or output in source.parents or source in output.parents for source in source_roots):
        raise ValueError("Keep the build output separate from the source assets")
    if output == registry.parent or output in registry.parents:
        raise ValueError("Build output cannot contain the source registry")
    if output == report or output in report.parents or output == intermediate:
        raise ValueError("Place the private crawl report outside the public site")
    protected = {registry, report, intermediate, report.parent / "summary.md"}
    if len(protected) != 4 or any(
        p == source or p in source.parents or source in p.parents
        for p in (report, intermediate, report.parent / "summary.md") for source in source_roots
    ):
        raise ValueError("Reports and output data must not overwrite source assets or the registry")
    if output.exists():
        if not output.is_dir() or not (output / ".dbpedians-build").is_file() and any(output.iterdir()):
            raise ValueError("Output must be empty or an existing DBpedians build")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be positive")
    state_path = args.state.resolve() if args.state else None
    if args.initialize_state and state_path is None:
        raise ValueError("--initialize-state requires --state")
    if state_path is not None:
        if args.limit is not None:
            raise ValueError("--state cannot be used with a partial --limit crawl")
        if (state_path in protected or state_path == output or output in state_path.parents
                or any(state_path == source or source in state_path.parents for source in source_roots)):
            raise ValueError("Keep the private state path separate from source and published files")
    previous = (source_state.load(state_path, fixtures=args.fixtures, initialize=args.initialize_state)
                if state_path is not None else {})
    new_state = {}
    result = []
    accepted = []
    context = context_from(assets)
    entries = read_registry(registry, local=args.fixtures)
    if policy is not None and args.limit is None:
        if not approved_slugs <= {e.slug for e in entries}:
            raise ValueError("Eligibility includes an unregistered source")
        raw_store.retain({e.slug for e in entries if e.enabled and e.slug in approved_slugs})
    enabled_count = 0
    for entry in entries:
        base = {"slug": entry.slug, "source": entry.url}
        if not entry.enabled:
            result.append({**base, "status": "disabled"})
            continue
        if args.limit is not None and enabled_count >= args.limit:
            result.append({**base, "status": "skipped"})
            continue
        enabled_count += 1
        stamp = datetime.now(timezone.utc).isoformat()
        def read(current):
            if args.fixtures:
                if not current.url.startswith("./"):
                    raise ValueError("Fixture mode never fetches URLs")
                location = (registry.parent / current.url).resolve()
                if not location.is_relative_to(registry.parent):
                    raise ValueError("Local fixture is outside the registry directory")
                payload = local_payload(location)
                resolved = "https://example.test/" + location.relative_to(registry.parent).as_posix()
                media = ""
            else:
                payload, resolved, media = retrieve(current.url)
            return Snapshot(bounded(payload), current.url, resolved, datetime.fromisoformat(stamp), media)
        outcome = process_entry(entry, read, context, now=datetime.fromisoformat(stamp),
                                policy=policy, store=raw_store,
                                permitted=policy is None or entry.slug in approved_slugs,
                                previous=previous.get(entry.slug), projection=projection,
                                local=args.fixtures)
        row = outcome.row
        if outcome.error is not None and not args.public_status:
            detail = readable_error(outcome.error)[:360]
            print(f"{entry.slug}: {detail}", file=sys.stderr)
            row["reason"] = detail
        if not args.public_status and outcome.warnings:
            row["warnings"] = outcome.warnings
        if outcome.item is not None:
            accepted.append((entry.slug, outcome.graph, outcome.record))
            if state_path:
                new_state[entry.slug] = outcome.item
        elif not state_path:
            row["status"] = "invalid"
        result.append(row)
    total = sum(row["status"] == "invalid" for row in result)
    write_report(report, result, len(accepted), total, stateful=state_path is not None,
                 public=args.public_status)
    # A fixture storage-policy withdrawal must remove prior output even if
    # every source now lacks a valid projection. Ordinary production retains
    # its existing all-source-failure safety gate; real raw retention is OFF.
    withdrew = policy is not None and (any(
        any(check["id"] == "storage.opt_in" and check["outcome"] == "fail" and check.get("reason") == "storage.denied"
            for check in row.get("checks", [])) for row in result
    ) or bool(set(previous) - {entry.slug for entry in entries if entry.enabled}))
    if state_path and not withdrew and any(row["status"] in {"stale", "missing"} for row in result) and not any(
            row["status"] == "valid" for row in result):
        print("No enabled source validated; last dataset and source state kept.", file=sys.stderr)
        return 1
    all_rdf = Graph()
    for _, graph, _ in accepted:
        all_rdf += graph
    nt_payload = source_state.normalized_nt(all_rdf).encode("utf-8")
    intermediate.write_bytes(nt_payload)
    if total:
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staging = Path(temp) / "site"
        staging.mkdir()
        build_site(staging, assets, accepted, result, all_rdf, nt_payload, args.fixtures)
        if output.exists():
            shutil.rmtree(output)
        staging.replace(output)
    if state_path:
        source_state.save(state_path, new_state, fixtures=args.fixtures)
    print(f"Built {len(accepted)} profiles in {output}")
    return 0


def preflight(args):
    canonical(args.slug)
    if not web_url(args.url) or urlsplit(args.url).scheme != "https" or "#" in args.url:
        raise ValueError("Use a public HTTPS profile file URL without a fragment")
    from .extract.registry import Entry
    from .transform.checks import public_checks
    now = datetime.now(timezone.utc)
    def read(entry):
        payload, resolved, media = fetch(entry.url)
        return Snapshot(bounded(payload), entry.url, resolved, now, media)
    outcome = process_entry(Entry(args.slug, args.url, True), read, context_from(args.assets), now=now)
    if outcome.error is not None:
        failed = next((c["id"] for c in outcome.row["checks"]
                       if c["outcome"] == "fail" and c["priority"] != "P2"), "")
        prefix = ("Fetch failed" if failed == "source.fetch" else "RDF could not be parsed"
                  if failed == "rdf.parse" else "Profile validation failed")
        print(prefix + ": " + readable_error(outcome.error), file=sys.stderr)
        return 1
    print(f"Valid WebID: {outcome.record['webid']}. Keycloak account control still needs private review.")
    for warning in outcome.warnings or []:
        print(f"Warning: {warning['field']}: {warning['reason']}. {warning['action']}.")
    # Same stable summaries as the public report. Private preflight warnings
    # above remain useful for the maintainer; these records contain no values.
    print("Checks: " + json.dumps(public_checks(outcome.row["checks"]), ensure_ascii=False))
    return 0


def main(argv=None, *, retrieve=None, policy=None, raw_store=None, approved_slugs=None, projection=export_person):
    cli = argparse.ArgumentParser(prog="dbpedians")
    actions = cli.add_subparsers(dest="action", required=True)
    run = actions.add_parser("crawl", help="build the directory and an RDF export")
    run.add_argument("--registry", type=Path, default=Path("profiles.tsv"))
    run.add_argument("--assets", type=Path)
    run.add_argument("--out", type=Path, default=Path("build"), help="directory for graph, report and static site")
    run.add_argument("--output", type=Path, help="override the static site directory")
    run.add_argument("--report", type=Path, help="override the crawl report path")
    run.add_argument("--state", type=Path, help="private path to persistent last-good source snapshots")
    run.add_argument("--initialize-state", action="store_true",
                     help="explicitly start a new state file; never replaces an existing one")
    run.add_argument("--public-status", action="store_true",
                     help="write only public crawl status; omit detailed errors")
    run.add_argument("--limit", type=int, help="maximum number of enabled profiles to process")
    run.add_argument("--fixtures", action="store_true", help="offline testing; files relative to registry")
    verify = actions.add_parser("validate", help="validate a local RDF profile")
    verify.add_argument("slug")
    verify.add_argument("file", type=Path)
    verify.add_argument("--source", default="https://example.test/profile.jsonld")
    verify.add_argument("--assets", type=Path)
    pilot = actions.add_parser("preflight", help="check one maintainer-reviewed public profile URL")
    pilot.add_argument("slug")
    pilot.add_argument("url")
    pilot.add_argument("--assets", type=Path)
    args = cli.parse_args(argv)
    try:
        if args.action == "crawl":
            return crawl(args, retrieve=retrieve, policy=policy, raw_store=raw_store,
                         approved_slugs=approved_slugs, projection=projection)
        if args.action == "preflight":
            return preflight(args)
        graph = parse(bounded(local_payload(args.file)), args.source, "", context_from(args.assets))
        print(f"Valid WebID: {validate(graph, args.slug)}")
        return 0
    except Exception as exc:
        detail = ("Crawl could not complete" if getattr(args, "public_status", False)
                  else exc if type(exc) is ValueError else type(exc).__name__)
        print(f"Error: {detail}", file=sys.stderr)
        return 1
