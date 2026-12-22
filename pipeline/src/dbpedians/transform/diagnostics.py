"""Safe aggregate transformation evidence; never store source values or unknown predicates."""
from collections import Counter

from rdflib import Literal, RDF, URIRef
from rdflib.namespace import DCTERMS, FOAF, OWL, RDFS
from ..extract.registry import web_url

from .checks import check
from .export import D, LINKS, OUTPUT, TEXT, S, SH, text_value
from .validator import DBPEDIAN

APPROVED_LICENSES = {
    URIRef("https://creativecommons.org/licenses/by/4.0/"),
    URIRef("https://creativecommons.org/publicdomain/zero/1.0/"),
}
# The DALICC entry documents the CC BY 4.0 legal code; exact alias support
# remains for owner review, not a new inference about an author's grant.
CANDIDATE_LICENSES = {
    URIRef("https://api.dalicc.net/web/license/CC-BY-4.0"),
    URIRef("https://dalicc.net/licenselibrary/CC-BY-4.0"),
}


def readiness(graph, person, document):
    asserted = (person, RDF.type, DBPEDIAN) in graph
    yield check("person.dbpedian", "pass" if asserted else "skipped", predicate=str(RDF.type),
                reason=None if asserted else "source.dbpedian-not-asserted",
                action=None if asserted else "declare-dbpedia-type")
    licenses = set(graph.objects(URIRef(document), DCTERMS.license))
    if len(licenses) == 1 and licenses <= APPROVED_LICENSES:
        yield check("license.source", "pass", predicate=str(DCTERMS.license), reason="license.recognized")
    else:
        reason = ("license.missing" if not licenses else "license.alias-candidate"
                  if licenses <= (CANDIDATE_LICENSES | APPROVED_LICENSES) else "license.review-required")
        yield check("license.source", "skipped", predicate=str(DCTERMS.license),
                    reason=reason, action="declare-source-license")


def dispositions(graph, person, out, identity, warnings):
    accounted = {RDF.type, OWL.sameAs, DCTERMS.license, D.consentToStoreAndProcess, D.dbpediaCanUseMyEmailToContactMe}
    for predicate in LINKS:
        accounted.add(predicate)
        terms = list(graph.objects(person, predicate))
        if not terms:
            continue
        target = S.sameAs if predicate == SH.sameAs else predicate
        valid = [obj for obj in terms if isinstance(obj, URIRef) and web_url(str(obj))]
        accepted = sum((identity, target, obj) in out for obj in valid)
        rejected = len(terms) - len(valid)
        missing = len(valid) - accepted
        if valid:
            yield check("output.link-mapping", "fail" if missing else "pass", predicate=str(predicate),
                        accepted=accepted, rejected=missing,
                        reason="output.link-mapping.failed" if missing else None,
                        action="maintainer-review" if missing else None)
        yield check("link.iri", "fail" if rejected else "pass", predicate=str(predicate),
                    accepted=accepted, rejected=rejected,
                    reason="link.invalid" if rejected else "link.unclassified" if predicate in {RDFS.seeAlso, D.candidateLinks} else "link.retained",
                    action="use-absolute-http-iri" if rejected else None)
    for field, predicates in TEXT.items():
        for predicate in predicates:
            accounted.add(predicate)
            terms = list(graph.objects(person, predicate))
            if not terms:
                continue
            counts = Counter()
            target = OUTPUT[field]
            for obj in terms:
                if target == predicate and (identity, target, obj) in out:
                    counts["kept"] += 1
                else:
                    normalized = text_value(graph, obj, field)
                    counts["changed" if normalized and (identity, target, Literal(normalized)) in out else "omitted"] += 1
            yield check("transform.field", "pass", predicate=str(predicate), reason="policy.field-mapped",
                        submitted=len(terms), **dict(counts))
    accounted.add(FOAF.nick)
    nickname = len(list(graph.objects(person, FOAF.nick)))
    if nickname:
        yield check("person.nick", "pass", predicate=str(FOAF.nick), reason="policy.nick-excluded",
                    submitted=nickname, omitted=nickname)
    for predicate in (FOAF.img, S.image, DCTERMS.license, FOAF.mbox, D.consentToStoreAndProcess,
                      D.dbpediaCanUseMyEmailToContactMe, RDF.type, OWL.sameAs):
        accounted.add(predicate)
        terms = list(graph.objects(person, predicate))
        if terms:
            kept = sum((identity, predicate, obj) in out for obj in terms)
            # Known identity/type/image special rules; report only term counts.
            changed = 0
            if predicate == OWL.sameAs and (identity, OWL.sameAs, person) in out:
                changed = sum(obj == identity for obj in terms)
            elif predicate == RDF.type and (identity, RDF.type, FOAF.Person) in out:
                changed = sum(obj in {S.Person, SH.Person} for obj in terms)
            elif predicate == S.image:
                changed = sum((identity, FOAF.img, obj) in out for obj in terms)
            yield check("transform.field", "pass", predicate=str(predicate), submitted=len(terms),
                        kept=kept, changed=changed, omitted=max(0, len(terms)-kept-changed),
                        reason="policy.field-mapped")
    other = sum(p not in accounted for p, _ in graph.predicate_objects(person))
    if other:
        yield check("transform.other", "pass", submitted=other, omitted=other, reason="policy.other-excluded")
    supporting = sum(subject != person for subject, _, _ in graph)
    if supporting:
        yield check("transform.other", "pass", submitted=supporting, reason="policy.document-support")
    generated_types = sum((person, RDF.type, obj) not in graph for obj in out.objects(identity, RDF.type))
    if generated_types:
        yield check("transform.added", "pass", predicate=str(RDF.type), added=generated_types, reason="policy.generated")
    # Canonical document provenance and source record relation are generated.
    from rdflib.namespace import PROV
    generated_provenance = len(list(out.triples((None, PROV.wasDerivedFrom, None))))
    if generated_provenance:
        yield check("transform.added", "pass", added=generated_provenance, reason="policy.generated")
    # Exporter's private warnings have vetted fixed messages; do not copy any
    # field text, reason strings or raw values into the public report. Link
    # checks already count bad values, so avoid double-counting those warnings.
    link_fields = {str(p) for p in LINKS} | {"foaf:homepage", "foaf:workplaceHomepage", "foaf:account", "schema:sameAs", "rdfs:seeAlso", "dbpedians:candidateLinks"}
    counts = Counter("context.unmapped" if warning.get("field") == "candidateLinks" else "field.invalid"
                     for warning in warnings if warning.get("field") not in link_fields)
    for reason, count in sorted(counts.items()):
        yield check("input.warning", "fail", reason=reason, rejected=count,
                    action="review-context" if reason == "context.unmapped" else "review-source")
