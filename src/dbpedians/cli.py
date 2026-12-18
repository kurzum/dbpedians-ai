"""Command-line entry point for validation and static publication."""
import argparse
import gzip
import json
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from rdflib.exceptions import ParserError
from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, PROV

from .crawler import MAX_BYTES, fetch
from .export import export_person, normalize_projection
from .rdfio import parse
from .report import write_json, write_report
from .registry import canonical, read_registry, web_url
from .site import path_slug, write_site
from .validator import validate, validate_source
from . import source_state


def context_from(assets):
    return json.loads((assets / "context.json").read_text(encoding="utf-8"))["@context"]


def local_payload(path):
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def bounded(data):
    if len(data) > MAX_BYTES:
        raise ValueError("RDF document exceeds the size limit")
    return data


def readable_error(exc: Exception) -> str:
    if isinstance(exc, (SyntaxError, ParserError)):
        return "Profile contains invalid RDF syntax"
    if isinstance(exc, socket.gaierror):
        return "Could not resolve the profile hostname"
    if isinstance(exc, TimeoutError):
        return "Profile download timed out"
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, OSError):
        return f"Profile could not be read ({type(exc).__name__})"
    return f"Profile could not be processed ({type(exc).__name__})"


def crawl(args):
    assets = args.assets.resolve()
    registry = args.registry.resolve()
    root = args.out.resolve()
    output = (args.output or root / "site").resolve()
    report = (args.report or root / "crawl-report.json").resolve()
    intermediate = report.parent / "profiles.nt"
    if output == assets or output in assets.parents or assets in output.parents:
        raise ValueError("Keep the build output separate from the source assets")
    if output == registry.parent or output in registry.parents:
        raise ValueError("Build output cannot contain the source registry")
    if output == report or output in report.parents or output == intermediate:
        raise ValueError("Place the private crawl report outside the public site")
    protected = {registry, report, intermediate, report.parent / "summary.md"}
    if len(protected) != 4 or any(p in assets.parents or p == assets or assets in p.parents for p in (report, intermediate, report.parent / "summary.md")):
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
                or state_path == assets or assets in state_path.parents):
            raise ValueError("Keep the private state path separate from source and published files")
    previous = (source_state.load(state_path, fixtures=args.fixtures, initialize=args.initialize_state)
                if state_path is not None else {})
    new_state = {}
    result = []
    accepted = []
    context = context_from(assets)
    entries = read_registry(registry, local=args.fixtures)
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
        try:
            if args.fixtures:
                if not entry.url.startswith("./"):
                    raise ValueError("Fixture mode never fetches URLs")
                location = (registry.parent / entry.url).resolve()
                if not location.is_relative_to(registry.parent):
                    raise ValueError("Local fixture is outside the registry directory")
                payload = local_payload(location)
                resolved = "https://example.test/" + location.relative_to(registry.parent).as_posix()
                media = ""
            else:
                payload, resolved, media = fetch(entry.url)
            graph = parse(bounded(payload), resolved, media, context)
            person = (validate(graph, entry.slug) if args.fixtures
                      else validate_source(graph, entry.slug, entry.url, resolved))
            artifact, record = export_person(
                graph, person, entry.slug, resolved, registered_source=None if args.fixtures else entry.url)
        except Exception as exc:
            row = {**base, "checked_at": stamp, "status": "invalid"}
            if not args.public_status:
                detail = readable_error(exc)[:360]
                print(f"{entry.slug}: {detail}", file=sys.stderr)
                row["reason"] = detail
            if state_path:
                old = previous.get(entry.slug)
                row["status"] = "missing"
                if old is not None:
                    artifact, record = source_state.restore(entry.slug, old)
                    # Restore and verify saved bytes first, then upgrade the public links
                    # without treating an outage as a new successful fetch.
                    document = record["source"] if args.fixtures else old["registry_source"]
                    if normalize_projection(artifact, URIRef(record["id"]), URIRef(record["webid"]), document):
                        old = source_state.snapshot(entry.slug, old["registry_source"],
                                                    old["last_validated_at"], artifact, record)
                    accepted.append((entry.slug, artifact, record))
                    new_state[entry.slug] = old
                    row.update(status="stale", last_validated_at=old["last_validated_at"],
                               resolved_source=record["source"], rdf_sha256=old["rdf_sha256"])
            result.append(row)
        else:
            accepted.append((entry.slug, artifact, record))
            row = {**base, "checked_at": stamp, "retrieved_at": stamp, "resolved_source": resolved, "status": "valid"}
            if state_path:
                item = source_state.snapshot(entry.slug, entry.url, stamp, artifact, record)
                new_state[entry.slug] = item
                row.update(last_validated_at=stamp, rdf_sha256=item["rdf_sha256"])
            result.append(row)
    total = sum(row["status"] == "invalid" for row in result)
    write_report(report, result, len(accepted), total, stateful=state_path is not None,
                 public=args.public_status)
    if state_path and any(row["status"] in {"stale", "missing"} for row in result) and not any(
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
        (staging / "data").mkdir()
        (staging / ".dbpedians-build").touch()
        (staging / ".nojekyll").touch()
        shutil.copyfile(assets / "context.json", staging / "context.json")
        shutil.copytree(assets / "v", staging / "v")
        shutil.copytree(assets / "examples", staging / "examples")
        shutil.copytree(assets / "query", staging / "query")
        shutil.copytree(assets / "shapes", staging / "shapes")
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
        write_site(staging, people, args.fixtures, assets)
        write_json(staging / "data" / "people.json", people)
        all_rdf.serialize(destination=staging / "data" / "profiles.ttl", format="turtle")
        all_rdf.serialize(destination=staging / "data" / "profiles.jsonld", format="json-ld")
        (staging / "data" / "profiles.nt.gz").write_bytes(gzip.compress(nt_payload, mtime=0))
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
    context = context_from(args.assets)
    try:
        payload, resolved, media = fetch(args.url)
    except Exception as exc:
        print(f"Fetch failed: {readable_error(exc)}", file=sys.stderr)
        return 1
    try:
        graph = parse(bounded(payload), resolved, media, context)
    except Exception as exc:
        print(f"RDF could not be parsed: {readable_error(exc)}", file=sys.stderr)
        return 1
    try:
        person = validate_source(graph, args.slug, args.url, resolved)
    except ValueError as exc:
        print(f"Profile validation failed: {exc}", file=sys.stderr)
        return 1
    print(f"Valid WebID: {person}. Keycloak account control still needs private review.")
    return 0


def main(argv=None):
    cli = argparse.ArgumentParser(prog="dbpedians")
    actions = cli.add_subparsers(dest="action", required=True)
    run = actions.add_parser("crawl", help="build the directory and an RDF export")
    run.add_argument("--registry", type=Path, default=Path("profiles.tsv"))
    run.add_argument("--assets", type=Path, default=Path("docs"))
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
    verify.add_argument("--assets", type=Path, default=Path("docs"))
    pilot = actions.add_parser("preflight", help="check one maintainer-reviewed public profile URL")
    pilot.add_argument("slug")
    pilot.add_argument("url")
    pilot.add_argument("--assets", type=Path, default=Path("docs"))
    args = cli.parse_args(argv)
    try:
        if args.action == "crawl":
            return crawl(args)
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
