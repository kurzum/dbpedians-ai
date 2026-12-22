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



def consent_manifest(root):
    """Separate authored fixture scenarios from the earlier acceptance manifest."""
    with (root / "consent.tsv").open(encoding="utf-8", newline="") as stream:
        table = csv.DictReader(stream, delimiter="\t")
        if table.fieldnames != ["file", "slug", "storage", "check", "outcome", "status"]:
            raise ValueError("Malformed fictional storage consent manifest")
        rows = list(table)
    if not rows or len({r["slug"] for r in rows}) != len(rows):
        raise ValueError("Missing or repeated fictional consent profiles")
    for row in rows:
        canonical(row["slug"])
        if (not row["slug"].startswith("test-")
                or not re.fullmatch(r"(?:consent|valid|partial|invalid)/[a-z0-9-]+\.(?:ttl|jsonld)", row["file"])
                or row["storage"] not in {"allow", "deny"}
                or row["check"] not in {"storage.opt_in", "rdf.parse", "identity.webid", "person.name", "link.iri"}
                or row["outcome"] not in {"pass", "fail"}
                or row["status"] not in {"valid", "missing"}):
            raise ValueError("Invalid fictional storage consent case")
    return rows


def consent_inputs(root):
    rows = consent_manifest(root)
    sources = {}
    for row in rows:
        source = root / row["file"]
        if not source.resolve().is_relative_to(root.resolve()) or any(
            folder.is_symlink() for folder in (source, source.parent)
        ):
            raise ValueError("Unsafe fictional consent path")
        sources[TEST_BASE + row["file"]] = (source.read_bytes(), MEDIA[source.suffix])
    return rows, sources


def observed_consent_cases(rows, sources, *, graphs=False):
    """Model the actual pre-storage decision and check on removable local fixture bytes."""
    from ..extract.registry import Entry
    from ..extract.snapshots import SnapshotStore
    from ..replay import project
    from ..transform.consent import consent_to_store
    entries = [Entry(row["slug"], TEST_BASE + row["file"], True) for row in rows]
    def retrieve(url):
        data, media = sources[url]
        return data, url, media

    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        store = SnapshotStore(work / "raw")
        results = project(entries, store, work / "projection", cli.context_from(None),
                          retrieve=retrieve, approved_slugs={e.slug for e in entries},
                          eligible=consent_to_store)
        observed = {result["slug"]: (result, "allow" if store.path(result["slug"]).is_dir() else "deny")
                    for result in results}
        if graphs:
            from .. import source_state
            state = source_state.load(work / "projection" / "state.json", fixtures=True)
            return observed, {slug: source_state.restore(slug, item)[0] for slug, item in state.items()}
        return observed


def render_consent_cases(rows, sources, *, results=None):
    results = observed_consent_cases(rows, sources) if results is None else results
    table = []
    for row in rows:
        result, retained = results[row["slug"]]
        matching = [c for c in result["checks"] if c["id"] == row["check"]]
        if (retained != row["storage"] or result["status"] != row["status"]
                or len(matching) != 1 or matching[0]["outcome"] != row["outcome"]):
            raise ValueError("Fictional consent check did not match the manifest")
        check = matching[0]
        action = {"review-storage-permission": "Review explicit storage permission",
                  "review-source": "Review the source",
                  "use-absolute-http-iri": "Use an absolute HTTP(S) IRI."}.get(check.get("action"), "")
        # Link to authored public code fixtures, not to raw snapshot artifacts.
        href = "https://github.com/kurzum/dbpedians-ai/blob/main/test-profiles/" + row["file"]
        table.append(
            f'<tr><th scope="row"><a href="{escape(href)}">{escape(row["slug"])}</a></th>'
            f'<td>{escape(row["storage"])}</td><td>{escape(retained)}</td>'
            f'<td>{escape(result["status"])}</td><td>{escape(check["priority"])} · '
            f'{escape(check["id"])} · {escape(check["outcome"])} {escape(action)}</td>'
            '<td>Verified</td></tr>'
        )
    return "\n".join(table)


def render_diagnostic_cases(rows, sources, results, graphs):
    """Reuse the actual consent test outcomes; separate fictional counts."""
    from ..extract.registry import Entry
    from .pages_preview import profile_rows, summary_counts
    entries = [Entry(row["slug"], TEST_BASE + row["file"], True) for row in rows]
    table, counts = profile_rows([result for result, _ in results.values()], entries, set(graphs),
                                 graphs, fictional=True)
    from .diagnostics import graph_statistics
    triples, links = graph_statistics(graphs)
    return table, summary_counts(counts), triples, links


def render_stale_diagnostic_case(rows, sources):
    """A deliberately broken fictional update keeps its prior approved graph."""
    from datetime import datetime, timedelta, timezone
    from ..extract.registry import Entry
    from ..extract.snapshots import SnapshotStore
    from ..replay import project
    from ..transform.consent import consent_to_store
    from .. import source_state
    from .pages_preview import profile_rows
    row = next(r for r in rows if r["slug"] == "test-opt-fields")
    entry = Entry(row["slug"], TEST_BASE + row["file"], True)
    payload, media = sources[entry.url]
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        store = SnapshotStore(work / "raw")
        # Simulate an older assertion in the source, not a new mapping rule.
        legacy = payload.replace(b"rdfs:seeAlso", b"dbpedians:candidateLinks")
        project([entry], store, work / "prior", cli.context_from(None), eligible=consent_to_store,
                approved_slugs={entry.slug}, now=now, retrieve=lambda url: (legacy, url, media))
        broken = payload.replace(b'    foaf:name "Fictional Fields" ;\n', b"")
        result = project([entry], store, work / "next", cli.context_from(None), eligible=consent_to_store,
                         approved_slugs={entry.slug}, now=now+timedelta(days=1), retrieve=lambda url: (broken, url, media),
                         previous_state=work / "prior" / "state.json")
        item = source_state.load(work / "next" / "state.json", fixtures=True)[entry.slug]
        graph, _ = source_state.restore(entry.slug, item)
        if result[0]["status"] != "stale" or result[0]["last_validated_at"] != now.isoformat():
            raise ValueError("Fictional stale scenario did not retain approved state")
        table, _ = profile_rows(result, [entry], {entry.slug}, {entry.slug: graph}, fictional=True)
        return table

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
    consent_rows, consent_sources = consent_inputs(default_assets() / "test-profiles")
    if any(entry.slug.lower() in {r["slug"].lower() for r in consent_rows} for entry in entries):
        raise ValueError("Fictional consent profiles must not be in the public registry")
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
    observed, graphs = observed_consent_cases(consent_rows, consent_sources, graphs=True)
    diagnostic_rows, diagnostic_counts, diagnostic_triples, diagnostic_links = render_diagnostic_cases(consent_rows, consent_sources, observed, graphs)
    (output / "tests" / "index.html").write_text(
        template("website/templates/test-profiles.html", rows="\n".join(table),
                 consent_rows=render_consent_cases(consent_rows, consent_sources, results=observed),
                 diagnostic_rows=diagnostic_rows, diagnostic_counts=diagnostic_counts,
                 diagnostic_triples=diagnostic_triples, diagnostic_links=diagnostic_links,
                 stale_rows=render_stale_diagnostic_case(consent_rows, consent_sources)) + "\n", encoding="utf-8"
    )
    return len(rows), files
