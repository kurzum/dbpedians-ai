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


def profile_rows(report_rows, entries, published):
    by_key = {}
    for row in report_rows:
        key = (row.get("slug"), row.get("source"))
        if all(isinstance(part, str) for part in key):
            by_key[key] = row if key not in by_key else {}
    output = []
    counts = Counter()
    for entry in entries:
        source = f'<a href="{escape(entry.url)}">Profile source</a>' if safe_source(entry.url) else "Unavailable"
        relations = "Unavailable"
        if entry.slug in published:
            _, turtle, jsonld = profile_paths(entry.slug)
            relations = (f'<a href="id/{escape(entry.slug)}">HTML</a> · '
                         f'<a href="{escape(turtle)}">Turtle</a> · <a href="{escape(jsonld)}">JSON-LD</a>')
        row = by_key.get((entry.slug, entry.url), {}) if entry.enabled else {}
        status = row.get("status")
        if not entry.enabled:
            status = "disabled"
        elif not isinstance(status, str) or status not in {"valid", "stale", "missing", "invalid"}:
            status, row = "pending", {}
        counts[status] += 1
        output.append(
            f'<tr><th scope="row">{escape(entry.slug)}</th><td>{STATUS_LABELS[status]}</td>'
            f'<td>{source}</td><td>{relations}</td><td>{utc_time(row.get("checked_at"))}</td>'
            f'<td>{utc_time(row.get("last_validated_at"))}</td></tr>'
        )
    return "\n".join(output), counts


def latest_snapshot(rows, key, statuses=None):
    times = (utc_time(row.get(key)) for row in rows
             if statuses is None or row.get("status") in statuses)
    return max((value for value in times if value != "Unavailable"), default="Unavailable")


def render(report, revision, state_revision, build_time, run_id, entries, published, test_count):
    for ref in (revision, state_revision):
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", ref):
            raise ValueError("Expected a complete Git commit ID")
    rows = report["profiles"]
    if report.get("stateful") is not True or not isinstance(rows, list) or not all(
        isinstance(row, dict) for row in rows
    ):
        raise ValueError("Expected a stateful crawl report")
    profile_table, counts = profile_rows(rows, entries, published)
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
    parser.add_argument("--output", type=Path, default=Path("build/site"))
    args = parser.parse_args(argv)
    try:
        if args.run_id is not None and args.run_id <= 0:
            raise ValueError("Expected a positive Actions run ID")
        if args.checkpoint and args.public_report.resolve() != (args.checkpoint / "crawl-report.json").resolve():
            raise ValueError("The report must come from the same checkpoint")
        report = json.loads(args.public_report.read_text(encoding="utf-8"))
        entries = read_registry(args.registry)
        if args.output.exists() and any(args.output.iterdir()):
            parser.error("Use an empty output directory; do not deploy existing crawl output")
        snapshots = checkpoint_data(args.checkpoint) if args.checkpoint else {}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
            staging = Path(tmp) / "site"
            staging.mkdir()
            published, profile_files = publish_profiles(staging, entries, report, snapshots)
            test_count, test_files = publish_test_profiles(staging, entries)
            html = render(report, args.revision, args.state_revision, datetime.now(timezone.utc), args.run_id,
                          entries, published, test_count)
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
