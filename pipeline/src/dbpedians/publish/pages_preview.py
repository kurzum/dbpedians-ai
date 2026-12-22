"""Generate the public Pages site from an existing crawl report and snapshot."""

import argparse
import json
import re
import tempfile
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from ..assets import template
from ..extract.registry import read_registry
from .profile_pages import checkpoint_data, profile_paths, publish_profiles, safe_source
from .diagnostics import check_details, denied, graph_statistics
from ..transform.checks import public_checks, warning_count
from .test_profiles import publish_test_profiles
from .vocabulary import build_vocabulary

REPO = "https://github.com/kurzum/dbpedians-ai"
VOCABULARY_FILES = {"v/index.html", "v/context.json", "v/dbpedians.html", "v/dbpedians.ttl",
                    "v/shapes.html", "v/shapes.ttl"}
STATUS_LABELS = {
    "valid": "Valid",
    "stale": "Stale (last-good data)",
    "missing": "Missing",
    "invalid": "Invalid",
    "disabled": "Disabled",
    "pending": "Pending",
    "denied": "Denied",
}


def stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def utc_time(value):
    if not isinstance(value, str):
        return "Unavailable"
    try:
        instant = datetime.fromisoformat(value)
        return stamp(instant) if instant.tzinfo is not None else "Unavailable"
    except (ValueError, OverflowError):
        return "Unavailable"


def profile_rows(report_rows, entries, published, approved_graphs=None, *, fictional=False):
    approved_graphs = approved_graphs or {}
    by_key = {}
    for row in report_rows:
        key = (row.get("slug"), row.get("source"))
        if all(isinstance(part, str) for part in key):
            by_key[key] = row if key not in by_key else {}
    output, counts = [], Counter()
    for entry in entries:
        source = f'<a href="{escape(entry.url)}">Profile source</a>' if safe_source(entry.url) and not fictional else "Fictional source" if fictional else "Unavailable"
        relations = "Unavailable"
        if entry.slug in published:
            _, turtle, jsonld = profile_paths(entry.slug)
            relations = ("Fictional approved graph" if fictional else
                         f'<a href="id/{escape(entry.slug)}">HTML</a> · '
                         f'<a href="{escape(turtle)}">Turtle</a> · <a href="{escape(jsonld)}">JSON-LD</a>')
        row = by_key.get((entry.slug, entry.url), {}) if entry.enabled else {}
        checks = public_checks(row.get("checks"))
        status = row.get("status")
        if not entry.enabled:
            status = "disabled"
        elif denied(checks):
            status = "denied"
            relations = "Unavailable"
            source = "Unavailable"
            row = {"checks": checks, "checked_at": row.get("checked_at")}
        elif not isinstance(status, str) or status not in {"valid", "stale", "missing", "invalid"}:
            status, row, checks = "pending", {}, []
        counts[status] += 1
        warnings = warning_count(checks) if checks else None
        if status == "valid" and warnings:
            counts["with_warnings"] += 1
        latest = (f"Usable with {warnings} warning" + ("" if warnings == 1 else "s")
                  if status == "valid" and warnings else STATUS_LABELS[status])
        if checks and status == "stale":
            latest = "Failed (last-good retained)"
        elif checks and status == "missing":
            latest = "Failed (no approved output)"
        served = ("Current" if status == "valid" else "Stale (last approved)" if status == "stale" else "Unavailable")
        if entry.slug not in published or status == "denied":
            served = "Unavailable"
        count = len(approved_graphs[entry.slug]) if entry.slug in approved_graphs and status != "denied" else None
        warning_text = str(warnings) if warnings is not None and status != "denied" else "Unavailable"
        detail = check_details(row, fictional=fictional) if status not in {"disabled", "pending"} else check_details({}, fictional=fictional)
        output.append(
            f'<tr><th scope="row">{escape(entry.slug)}</th><td>{latest}</td>'
            f'<td>{served}</td><td>{warning_text}</td><td>{count if count is not None else "Unavailable"}</td>'
            f'<td>{source}</td><td>{relations}</td>'
            f'<td><small>Checked: {utc_time(row.get("checked_at"))}<br>'
            f'Retrieved: {utc_time(row.get("retrieved_at"))}<br>Validated: {utc_time(row.get("last_validated_at"))}<br>'
            f'Served transform: {utc_time(row.get("served_transformed_at") or (row.get("transformed_at") if status == "valid" else None))}</small></td>'
            f'<td>{detail}</td></tr>'
        )
    return "\n".join(output), counts


def summary_counts(counts):
    return (f"Successful: {counts['valid']} (of which with recorded warnings: {counts['with_warnings']}); "
            f"Stale: {counts['stale']}; Failed (unavailable): {counts['missing'] + counts['invalid']}; "
            f"Excluded: {counts['disabled'] + counts['denied']}; Pending: {counts['pending']}.")


def latest_snapshot(rows, key, statuses=None):
    times = (utc_time(row.get(key)) for row in rows
             if statuses is None or row.get("status") in statuses)
    return max((value for value in times if value != "Unavailable"), default="Unavailable")



def release_links(metadata):
    fallback = f'<a href="{REPO}/releases/latest">Latest dataset release</a>'
    if not isinstance(metadata, dict):
        return fallback
    tag = metadata.get("tag_name")
    if not isinstance(tag, str) or not re.fullmatch(r"dbpedians-kg-\d{4}-\d{2}-\d{2}T\d{6}Z", tag):
        return fallback
    assets = metadata.get("assets", [])
    expected = {"profiles.nt.gz", "profiles-by-source.zip", "dataset-manifest.json"}
    available = {asset["name"] for asset in assets if isinstance(asset, dict)
                 and isinstance(asset.get("name"), str) and asset["name"] in expected
                 and asset.get("state") == "uploaded"} if isinstance(assets, list) else set()
    links = f'<a href="{REPO}/releases/tag/{tag}">{escape(tag)}</a>'
    if available:
        links += " · " + " · ".join(f'<a href="{REPO}/releases/download/{tag}/{name}">{name}</a>' for name in sorted(available))
    return links

def render(report, revision, state_revision, build_time, run_id, entries, published, test_count, approved_graphs=None, release_metadata=None):
    for ref in (revision, state_revision):
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", ref):
            raise ValueError("Expected a complete Git commit ID")
    rows = report["profiles"]
    if report.get("stateful") is not True or not isinstance(rows, list) or not all(
        isinstance(row, dict) for row in rows
    ):
        raise ValueError("Expected a stateful crawl report")
    approved_graphs = approved_graphs or {}
    profile_table, counts = profile_rows(rows, entries, published, approved_graphs)
    triples, links = graph_statistics(approved_graphs)
    status_summary = ", ".join(f"{label}: {counts[key]}" for key, label in STATUS_LABELS.items())
    last_check = latest_snapshot(rows, "checked_at")
    last_data = latest_snapshot(rows, "last_validated_at", ("valid", "stale"))
    run_url = f"{REPO}/actions/runs/{run_id}" if run_id else f"{REPO}/actions/workflows/pages.yml"
    return template(
        "website/templates/diagnostics.html",
        build_time=stamp(build_time),
        repo=REPO,
        revision=revision,
        state_revision=state_revision,
        last_check=last_check,
        last_data=last_data,
        row_count=len(entries),
        profile_table=profile_table,
        test_count=test_count,
        status_summary=status_summary,
        summary_counts=summary_counts(counts),
        triples=triples, links=links,
        release_links=release_links(release_metadata),
        run_url=run_url,
    ) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=Path("profiles.tsv"))
    parser.add_argument("--public-report", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, help="directory with the pinned public checkpoint tree")
    parser.add_argument("--revision", required=True)
    parser.add_argument("--state-revision", required=True)
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--release-metadata", type=Path, help="Optional pinned public GitHub release metadata")
    parser.add_argument("--output", type=Path, default=Path("build/site"))
    args = parser.parse_args(argv)
    try:
        if args.run_id is not None and args.run_id <= 0:
            raise ValueError("Expected a positive Actions run ID")
        if args.checkpoint and args.public_report.resolve() != (args.checkpoint / "crawl-report.json").resolve():
            raise ValueError("The report must come from the same checkpoint")
        report = json.loads(args.public_report.read_text(encoding="utf-8"))
        metadata = json.loads(args.release_metadata.read_text(encoding="utf-8")) if args.release_metadata else None
        entries = read_registry(args.registry)
        if args.output.exists() and any(args.output.iterdir()):
            parser.error("Use an empty output directory; do not deploy existing crawl output")
        snapshots = checkpoint_data(args.checkpoint) if args.checkpoint else {}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
            staging = Path(tmp) / "site"
            staging.mkdir()
            approved_graphs = {}
            published, profile_files = publish_profiles(staging, entries, report, snapshots, approved_graphs=approved_graphs)
            test_count, test_files = publish_test_profiles(staging, entries)
            html = render(report, args.revision, args.state_revision, datetime.now(timezone.utc), args.run_id,
                          entries, published, test_count, approved_graphs, metadata)
            build_vocabulary(staging / "v")
            (staging / "index.html").write_text(html, encoding="utf-8")
            files = list(staging.rglob("*"))
            expected = {"index.html", *VOCABULARY_FILES, *profile_files, *test_files}
            if (any(p.is_symlink() for p in files)
                    or {p.relative_to(staging).as_posix() for p in files if p.is_file()} != expected):
                raise ValueError("Unexpected Pages artifact files")
            staging.replace(args.output)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.error("Could not build the Pages site from the checkpoint, vocabulary or fictional tests")


if __name__ == "__main__":
    main()
