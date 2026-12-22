"""Publish public profile files from verified last-good projections, not from a crawl."""

import re
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlsplit

from rdflib import RDF, URIRef
from rdflib.namespace import DCTERMS, FOAF, OWL

from .. import checkpoint_folder, source_state
from ..assets import template
from ..extract.registry import canonical, web_url
from ..transform.export import D, LINKS, OUTPUT, account_label, normalize_projection
from ..transform.validator import DBPEDIAN
from ..transform.checks import public_checks
from .site import PLURALS

SUFFIXES = ("html", "ttl", "jsonld")

_JSON_STRING = r'"(?:[^"\\]|\\.)*"'
_JSON_TOKEN = re.compile(
    rf'(?P<key>{_JSON_STRING}(?=\s*:))|(?P<string>{_JSON_STRING})'
    r'|(?P<number>-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)'
    r'|(?P<literal>true|false|null)'
)


def highlighted_json(jsonld):
    """Preserve the serialized JSON as selectable text; escape before adding markup."""
    parts, position = [], 0
    for token in _JSON_TOKEN.finditer(jsonld):
        parts.append(escape(jsonld[position:token.start()]))
        parts.append(f'<span class="json-{token.lastgroup}">{escape(token[0])}</span>')
        position = token.end()
    parts.append(escape(jsonld[position:]))
    return "".join(parts)


def safe_source(url):
    return web_url(url) and urlsplit(url).scheme == "https" and "?" not in url and "#" not in url


def profile_paths(slug):
    canonical(slug)
    return tuple(f"id/{slug}.{suffix}" for suffix in SUFFIXES)


def checkpoint_data(path):
    files = {}
    for item in path.rglob("*"):
        name = item.relative_to(path).as_posix()
        if name == ".git" or name.startswith(".git/"):
            continue
        if item.is_symlink():
            raise ValueError("Unexpected checkpoint symlink")
        if item.is_file():
            files[name] = item.read_bytes()
    entries, fixtures = checkpoint_folder.unpack(files, fixture_ref=False)
    if fixtures:
        raise ValueError("Cannot publish a fixture checkpoint as production data")
    return entries


def selected_profiles(entries, report, snapshots):
    rows = {}
    for row in report["profiles"]:
        key = (row["slug"], row["source"])
        rows[key] = row if key not in rows else None
    for entry in entries:
        item = snapshots.get(entry.slug)
        row = rows.get((entry.slug, entry.url))
        if (not entry.enabled or not item or item["registry_source"] != entry.url
                or not row or row.get("status") not in {"valid", "stale"}):
            continue
        if any(c["id"] == "storage.opt_in" and c["outcome"] == "fail" and c.get("reason") == "storage.denied" for c in public_checks(row.get("checks"))):
            continue
        graph, record = source_state.restore(entry.slug, item)
        # Match the exact previously approved artifact, not just its slug.
        if (row.get("rdf_sha256") != item["rdf_sha256"]
                or row.get("last_validated_at") != item["last_validated_at"]):
            raise ValueError("Profile report does not match the published snapshot")
        identity = URIRef(canonical(entry.slug))
        if ((identity, RDF.type, D.DBpID) not in graph or not any(graph.objects(identity, FOAF.name))
                or set(graph.objects(identity, OWL.sameAs)) != {URIRef(record["webid"])}
                or any(graph.triples((None, FOAF.mbox, None)))
                or any(graph.triples((None, D.dbpediaCanUseMyEmailToContactMe, None)))
                or any(graph.triples((None, D.consentToStoreAndProcess, None)))
                or (record.get("asserted_dbpedian") is True and (identity, RDF.type, DBPEDIAN) not in graph)):
            raise ValueError("Checkpoint does not contain a safe public profile projection")
        # Verify the original checkpoint bytes first; migrate only the copy.
        normalize_projection(graph, identity, URIRef(record["webid"]), entry.url)
        yield entry, graph, row["status"], item["last_validated_at"]


def profile_html(entry, graph, jsonld, status, last_validated):
    identity = URIRef(canonical(entry.slug))

    def text(predicate):
        return sorted({str(value) for value in graph.objects(identity, predicate)}, key=lambda v: (v.casefold(), v))

    name = escape(text(FOAF.name)[0])
    fields = "".join(
        f"<section><h2>{PLURALS[key]}</h2><ul>"
        + "".join(f"<li>{escape(value)}</li>" for value in items)
        + "</ul></section>"
        for key in PLURALS if (items := text(OUTPUT[key]))
    )
    labels = defaultdict(set)
    for predicate, label in LINKS.items():
        for value in graph.objects(identity, predicate):
            url = str(value)
            if isinstance(value, URIRef) and web_url(url):
                labels[url].add(account_label(url) if label == "Candidate" else label)
    candidates = [
        f'<li><a href="{escape(url)}">{escape(url)}</a> <small>{escape(", ".join(sorted(kinds)))}</small></li>'
        for url, kinds in sorted(labels.items())
    ]
    links = f"<h2>External links</h2><ul>{''.join(candidates)}</ul>" if candidates else ""
    sources = " · ".join(f'<a href="{escape(url)}">Original profile</a>' for url in text(DCTERMS.source)
                         if safe_source(url)) or "Unavailable"
    images = " · ".join(f'<a href="{escape(url)}">Profile image</a>' for url in text(FOAF.img)
                        if safe_source(url))
    # JSON stays JSON in the script. Escaping < prevents any closing-script tag,
    # including a literal in the already-normalized public graph.
    embedded = jsonld.replace("<", "\\u003c")
    validated = datetime.fromisoformat(last_validated).astimezone(timezone.utc)
    instant = validated.isoformat(timespec="seconds").replace("+00:00", "Z")
    return template(
        "linked-data/templates/published-profile.html",
        name=name, identifier=escape(str(identity)), document=escape(str(identity).removesuffix("#me")),
        slug=escape(entry.slug), source=sources, summary=escape(" ".join(text(DCTERMS.description))),
        stale='<p role="status">Last-good data from the published crawl snapshot.</p>' if status == "stale" else "",
        last_validated=instant, images=f"<p>{images}</p>" if images else "",
        fields=fields, links=links, jsonld=embedded, jsonld_source=highlighted_json(jsonld),
    ) + "\n"


def publish_profiles(output, entries, report, snapshots, *, approved_graphs=None):
    files = set()
    published = set()
    for entry, graph, status, last_validated in selected_profiles(entries, report, snapshots):
        html, turtle, jsonld = profile_paths(entry.slug)
        (output / "id").mkdir(exist_ok=True)
        rdf = graph.serialize(format="json-ld")
        (output / html).write_text(profile_html(entry, graph, rdf, status, last_validated), encoding="utf-8")
        (output / turtle).write_text(graph.serialize(format="turtle"), encoding="utf-8")
        (output / jsonld).write_text(rdf, encoding="utf-8")
        files.update((html, turtle, jsonld))
        published.add(entry.slug)
        if approved_graphs is not None:
            approved_graphs[entry.slug] = graph
    return published, files
