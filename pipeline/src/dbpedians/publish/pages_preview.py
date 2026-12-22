"""Generate the public Pages index from an existing, public crawl report."""

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ..assets import template

REPO = "https://github.com/kurzum/dbpedians-ai"
STATUS_LABELS = {
    "valid": "Valid",
    "stale": "Stale (last-good data)",
    "missing": "Missing",
    "invalid": "Invalid",
    "disabled": "Disabled",
    "skipped": "Skipped",
}


def stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def latest(rows, key, statuses=None):
    observed = []
    for row in rows:
        value = row.get(key)
        if value is not None and (statuses is None or row.get("status") in statuses):
            instant = datetime.fromisoformat(value)
            if instant.tzinfo is None:
                raise ValueError("A timestamp has no timezone")
            observed.append(instant)
    return stamp(max(observed)) if observed else "Unavailable"


def render(report, revision, state_revision, build_time, run_id):
    for ref in (revision, state_revision):
        if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", ref):
            raise ValueError("Expected a complete Git commit ID")
    rows = report["profiles"]
    if report.get("stateful") is not True or not isinstance(rows, list) or not all(
        isinstance(row, dict) for row in rows
    ):
        raise ValueError("Expected a stateful crawl report")
    # Only counts and normalized timestamps are used from the report. Never
    # interpolate profile fields, source URLs, diagnostics, or other free text.
    counts = Counter(row["status"] for row in rows)
    last_check = latest(rows, "checked_at")
    last_data = latest(rows, "last_validated_at", {"valid", "stale"})
    status = "".join(
        f"<li>{label}: {counts[key]}</li>"
        for key, label in STATUS_LABELS.items() if key in {"valid", "stale", "missing"} or counts[key]
    )
    other = sum(counts.values()) - sum(counts[key] for key in STATUS_LABELS)
    if other:
        status += f"<li>Other status: {other}</li>"
    run_url = f"{REPO}/actions/runs/{run_id}" if run_id else f"{REPO}/actions/workflows/pages.yml"
    return template("website/templates/diagnostics.html",
        build_time=stamp(build_time),
        repo=REPO,
        revision=revision,
        state_revision=state_revision,
        last_check=last_check,
        last_data=last_data,
        row_count=len(rows),
        status=status,
        run_url=run_url,
    ) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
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
        html = render(report, args.revision, args.state_revision, datetime.now(timezone.utc), args.run_id)
        args.output.mkdir(parents=True, exist_ok=True)
        if any(args.output.iterdir()):
            parser.error("Use an empty output directory; do not deploy existing crawl output")
        (args.output / "index.html").write_text(html, encoding="utf-8")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.error("Could not build the preview from the public crawl report and revisions")


if __name__ == "__main__":
    main()
