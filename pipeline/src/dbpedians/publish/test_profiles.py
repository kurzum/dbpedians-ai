"""Run and publish only manifest-listed fictional source documents."""

import csv
import json
import re
import tempfile
from html import escape
from pathlib import Path

from .. import cli
from ..assets import default_assets, template
from ..extract.registry import canonical

TEST_BASE = "https://dbpedians.dbpedia.org/tests/"
MEDIA = {".ttl": "text/turtle", ".jsonld": "application/ld+json"}
OUTCOMES = {"accept": "Accepted", "partial": "Accepted with warnings", "reject": "Rejected"}


def test_inputs(root):
    with (root / "manifest.tsv").open(encoding="utf-8", newline="") as stream:
        manifest = csv.DictReader(stream, delimiter="\t")
        if manifest.fieldnames != ["file", "slug", "outcome", "diagnostic"]:
            raise ValueError("Malformed fictional test manifest")
        rows = list(manifest)
    if not rows or len({row["file"] for row in rows}) != len(rows):
        raise ValueError("Missing or repeated fictional test paths")
    sources = {}
    for row in rows:
        path, slug, outcome = row["file"], row["slug"], row["outcome"]
        canonical(slug)
        if (not slug.startswith("test-") or outcome not in OUTCOMES
                or not re.fullmatch(r"(?:valid|partial|invalid)/[a-z0-9-]+\.(?:ttl|jsonld)", path)):
            raise ValueError("Unapproved fictional test path or outcome")
        source = root / path
        if not source.resolve().is_relative_to(root.resolve()) or any(
            folder.is_symlink() for folder in (source, source.parent)
        ):
            raise ValueError("Unsafe fictional profile path")
        sources[TEST_BASE + path] = (source.read_bytes(), MEDIA[source.suffix])
    return rows, sources


def observed_cases(rows, sources):
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        registry = work / "registry.tsv"
        registry.write_text("slug\tprofile_url\tenabled\tcomment\n" + "".join(
            f"{row['slug']}\t{TEST_BASE}{row['file']}\ttrue\tfictional\n" for row in rows
        ), encoding="utf-8")

        def retrieve(url):
            data, media = sources[url]
            return data, url, media

        out = work / "crawl"
        status = cli.main(["crawl", "--registry", str(registry), "--out", str(out),
                           "--state", str(work / "state.json"), "--initialize-state"], retrieve=retrieve)
        if status != 0:
            raise ValueError("Could not run fictional profile tests")
        return {row["slug"]: row for row in json.loads((out / "crawl-report.json").read_bytes())["profiles"]}


def publish_test_profiles(output, entries):
    rows, sources = test_inputs(default_assets() / "test-profiles")
    test_slugs = {row["slug"].lower() for row in rows}
    if any(entry.slug.lower() in test_slugs or entry.url.startswith(TEST_BASE) for entry in entries):
        raise ValueError("Fictional profiles must not be in the public registry")
    results = observed_cases(rows, sources)
    files = {"tests/index.html"}
    table = []
    for row in rows:
        result = results[row["slug"]]
        outcome = ("partial" if result.get("warnings") else "accept") if result["status"] == "valid" else "reject"
        diagnostic = row["diagnostic"]
        explanation = " ".join(
            [result.get("reason", "")] + [warning["field"] for warning in result.get("warnings", [])]
        )
        passed = outcome == row["outcome"] and (diagnostic == "-" or diagnostic in explanation)
        marker = "As expected" if passed else "Unexpected result"
        path = row["file"]
        target = output / "tests" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(sources[TEST_BASE + path][0])
        files.add(f"tests/{path}")
        table.append(
            f'<tr><th scope="row"><a href="{escape(path)}">{escape(path)}</a></th>'
            f'<td>{OUTCOMES[row["outcome"]]}</td><td>{OUTCOMES[outcome]}</td>'
            f"<td>{marker}</td></tr>"
        )
    if any("Unexpected result" in row for row in table):
        raise ValueError("Fictional profile tests did not match the manifest")
    (output / "tests" / "index.html").write_text(
        template("website/templates/test-profiles.html", rows="\n".join(table)) + "\n", encoding="utf-8"
    )
    return len(rows), files
