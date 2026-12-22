"""Generate the public Pages index from an existing, public crawl report."""

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from ..assets import template
from ..extract.registry import read_registry, web_url
from .vocabulary import build_vocabulary

REPO = "https://github.com/kurzum/dbpedians-ai"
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


def profile_rows(report_rows, entries):
    by_key = {}
    for row in report_rows:
        key = (row.get("slug"), row.get("source"))
        if all(isinstance(part, str) for part in key):
            by_key[key] = row if key not in by_key else {}
    output = []
    counts = Counter()
    for entry in entries:
        source = "Unavailable"
        if web_url(entry.url):
            url = urlsplit(entry.url)
            if (url.scheme == "https" and url.username is None and url.password is None
                    and "?" not in entry.url and "#" not in entry.url):
                source = f'<a href="{escape(entry.url)}">Profile source</a>'
        row = by_key.get((entry.slug, entry.url), {}) if entry.enabled else {}
        status = row.get("status")
        if not entry.enabled:
            status = "disabled"
        elif not isinstance(status, str) or status not in {"valid", "stale", "missing", "invalid"}:
            status, row = "pending", {}
        counts[status] += 1
        output.append(
            f'<tr><th scope="row">{escape(entry.slug)}</th><td>{STATUS_LABELS[status]}</td>'
            f'<td>{source}</td><td>{utc_time(row.get("checked_at"))}</td>'
            f'<td>{utc_time(row.get("last_validated_at"))}</td></tr>'
        )
    return "\n".join(output), counts


def latest_snapshot(rows, key, statuses=None):
    times = (utc_time(row.get(key)) for row in rows
             if statuses is None or row.get("status") in statuses)
    return max((value for value in times if value != "Unavailable"), default="Unavailable")


def render(report, revision, state_revision, build_time, run_id, entries):
    for ref in (revision, state_revision):
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", ref):
            raise ValueError("Expected a complete Git commit ID")
    rows = report["profiles"]
    if report.get("stateful") is not True or not isinstance(rows, list) or not all(
        isinstance(row, dict) for row in rows
    ):
        raise ValueError("Expected a stateful crawl report")
    profile_table, counts = profile_rows(rows, entries)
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
        status_summary=status_summary,
        run_url=run_url,
    ) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=Path("profiles.tsv"))
    parser.add_argument("--public-report", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--state-revision", required=True)
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--output", type=Path, default=Path("build/site"))
    args = parser.parse_args(argv)
    try:
        if args.run_id is not None and args.run_id <= 0:
            raise ValueError("Expected a positive Actions run ID")
        report = json.loads(args.public_report.read_text(encoding="utf-8"))
        html = render(report, args.revision, args.state_revision, datetime.now(timezone.utc), args.run_id,
                      read_registry(args.registry))
        args.output.mkdir(parents=True, exist_ok=True)
        if any(args.output.iterdir()):
            parser.error("Use an empty output directory; do not deploy existing crawl output")
        build_vocabulary(args.output / "v")
        (args.output / "index.html").write_text(html, encoding="utf-8")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.error("Could not build the preview from the public crawl report, revisions or vocabulary sources")


if __name__ == "__main__":
    main()
