"""Render only safe per-profile check codes, counters and approved graph statistics."""
from collections import Counter
from html import escape

from rdflib import URIRef
from rdflib.namespace import FOAF

from ..extract.registry import canonical
from ..transform.checks import public_checks, warning_count
from ..transform.export import D, LINKS, S, SH

PHASES = {1: "Read", 2: "Verify identity and permission", 3: "Validate and transform", 4: "Check output"}
GROUPS = (
    ("Profile readiness — Why was my profile rejected?", {"source.fetch", "snapshot.integrity", "rdf.parse",
        "person.type", "person.name", "person.dbpedian", "license.source", "storage.opt_in"}),
    ("Identity verification — Is my Keycloak account connected to this profile?", {"identity.webid"}),
    ("Linking — What happened to my links?", {"link.iri", "input.warning"}),
    ("Transformation transparency — Why is a field missing or different?", {"person.nick", "transform.field",
        "transform.other", "transform.added", "output.person-type", "output.link-mapping", "output.shacl", "output.equivalence", "output.provenance"}),
)
REASONS = {
    "source.fetch.failed": "The source could not be retrieved. Check the public HTTPS document URL.",
    "rdf.parse.failed": "The source could not be parsed as supported RDF. Check syntax and content type.",
    "identity.webid.failed": "Use your verified source WebID with exactly one owl:sameAs to the canonical DBpID.",
    "person.type.failed": "Assert a supported person type on the verified WebID.",
    "person.name.failed": "Add a nonempty foaf:name on the verified WebID.",
    "output.person-type.failed": "The source type assertion was lost in the projected graph.",
    "output.link-mapping.failed": "An approved source link was lost in the pipeline projection.",
    "output.provenance.failed": "Canonical projection provenance is missing or incorrect.",
    "output.shacl.failed": "The projection does not conform to the published SHACL shapes.",
    "output.equivalence.failed": "The public RDF representations do not agree.",
    "storage.denied": "Storage permission denied; no raw document or projection was retained.",
    "snapshot.missing": "No eligible saved source is available.",
    "snapshot.expired": "Saved source expired; not reused.",
    "snapshot.invalid": "Saved source failed integrity validation.",
    "snapshot.store-unrecognized": "Snapshot storage could not be verified.",
    "source.dbpedian-not-asserted": "Source does not assert dbo:DBpedian. Compatibility review pending; not fabricated.",
    "license.recognized": "Source document declares an expected canonical CC BY 4.0 or CC0 1.0 IRI.",
    "license.missing": "No license asserted on the source document; adoption of the required license gate is pending review.",
    "license.alias-candidate": "DALICC documents this CC BY 4.0 alias; explicit acceptance is pending review.",
    "license.review-required": "Source license requires review; no permission inferred.",
    "policy.retention-disabled": "Real raw retention is disabled; storage opt-in was not evaluated.",
    "link.invalid": "Malformed value omitted, usable siblings retained.",
    "link.retained": "Retained using the existing property mapping; no account-ownership claim inferred.",
    "link.unclassified": "Retained as an unclassified related link; no same-person or account assertion inferred.",
    "context.unmapped": "An unmapped input term was omitted.",
    "field.invalid": "An optional field was unusable and omitted.",
    "policy.nick-excluded": "Nickname intentionally omitted from the public graph pending publication review; not an author error.",
    "policy.other-excluded": "Unmapped person statements omitted. Predicates and values are not disclosed.",
    "policy.document-support": "Other source statements may support interpretation; not copied verbatim into the person projection.",
    "policy.field-mapped": "Existing field selection and normalization rule applied.",
    "policy.generated": "Canonical publication metadata or type added by the pipeline.",
}
ACTIONS = {
    "review-storage-permission": "Review explicit storage permission.",
    "review-source": "Review the source.",
    "maintainer-review": "Maintainer: inspect the failing output check.",
    "use-absolute-http-iri": "Use an absolute HTTP(S) IRI.",
    "review-context": "Use the documented canonical JSON-LD context and terms.",
    "declare-dbpedia-type": "Assert dbo:DBpedian on your source WebID.",
    "declare-source-license": "Declare CC BY 4.0 or CC0 1.0 on the source document.",
}


def denied(checks):
    return any(c["id"] == "storage.opt_in" and c["outcome"] == "fail" and c.get("reason") == "storage.denied" for c in checks)


def compact(predicate):
    for prefix, namespace in (("foaf", str(FOAF)), ("rdfs", "http://www.w3.org/2000/01/rdf-schema#"),
                              ("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#"),
                              ("dct", "http://purl.org/dc/terms/"), ("owl", "http://www.w3.org/2002/07/owl#"),
                              ("dbpedians", str(D)), ("schema", str(S)), ("schema", str(SH))):
        if predicate.startswith(namespace):
            return prefix + ":" + predicate[len(namespace):]
    return predicate


def check_item(check):
    outcome = {"pass": "Passed", "fail": "Failed" if check["priority"] != "P2" else "Warning",
               "skipped": "Not run / review pending"}[check["outcome"]]
    detail = [PHASES[check["phase"]], check["id"]]
    for names in (("accepted", "rejected"), ("submitted", "kept", "changed", "omitted", "added")):
        values = [f"{check[key]} {key}" for key in names if key in check]
        if values:
            detail.append(", ".join(values))
    action = ACTIONS.get(check.get("action"), "")
    if action:
        detail.append(action)
    reason = REASONS.get(check.get("reason"), "")
    if check["id"] == "output.shacl" and check["outcome"] == "skipped":
        reason = "No recorded output SHACL result for this processing attempt."
    context = " · ".join([outcome, compact(check["predicate"])] if "predicate" in check else [outcome])
    return '<li><code>' + escape(" · ".join(detail)) + '</code> <strong>' + escape(context) + "</strong>" + (
        f" <span>{escape(reason)}</span>" if reason else "") + "</li>"


def check_details(row, *, fictional=False):
    checks = public_checks(row.get("checks"))
    if denied(checks):
        return ("<details><summary>Storage decision</summary><p>" + REASONS["storage.denied"]
                + " " + ACTIONS["review-storage-permission"] + "</p></details>")
    order = {"fail": 0, "skipped": 1, "pass": 2}
    sections = []
    for index, (title, identifiers) in enumerate(GROUPS):
        group = sorted((c for c in checks if c["id"] in identifiers), key=lambda c: (order[c["outcome"]], c["phase"], c["id"]))
        extra = ""
        if index == 1:
            extra = ("<p>Fictional example: awaiting manual Keycloak review.</p>" if fictional else
                     "<p>Manual Keycloak account–profile review: not publicly recorded. A maintainer checks account control separately from RDF identity validation.</p>")
        if index == 2:
            extra = "<p>No new link classification is performed here. Recognizing a URL does not verify control or identity.</p>"
        if index == 3:
            extra = ("<p>Latest attempt diagnostics use the selected source. When stale, the representations still serve the prior "
                     "approved graph, not the failed attempt. See <a href='https://github.com/kurzum/dbpedians-ai/blob/main/docs/profile-diagnostics.md'>mapping rules and examples</a>.</p>")
        sections.append(f"<h4>{escape(title)}</h4>{extra}" + (
            "<ul>" + "".join(check_item(c) for c in group) + "</ul>" if group else
            "<p>No recorded checks for this group in the selected snapshot.</p>"))
    return "<details><summary>Contributor checks</summary>" + "".join(sections) + "</details>"


def graph_statistics(graphs):
    union = set()
    links = set()
    for slug, graph in graphs.items():
        union.update(graph)
        identity = URIRef(canonical(slug))
        links.update(triple for triple in graph.triples((identity, None, None))
                     if triple[1] in {*LINKS, FOAF.img} and isinstance(triple[2], URIRef))
    return len(union), len(links)
