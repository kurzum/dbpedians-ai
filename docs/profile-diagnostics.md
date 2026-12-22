# Reading the development dashboard

The [dashboard](https://dbpedians.dbpedia.org/) renders the pinned public
crawl checkpoint without fetching community sources. Its fictional section
runs the authored test cases offline, separately from community statistics.

- **Readiness:** source retrieval, RDF parsing, required person/name,
  source identity and storage permission are independent checks. Real raw
  storage remains disabled. Source license review expects a document-level
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) or
  [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) IRI. DALICC's
  [CC BY 4.0 entry](https://api.dalicc.net/web/license/CC-BY-4.0) points to
  the canonical license, but accepting its exact alias remains a product
  decision. Missing/other licenses are shown as review pending; the future
  license gate is not enforced in this development slice. A license does
  not establish storage consent or account ownership.
- **Identity verification:** technical WebID identity is checked from RDF.
  A maintainer separately reviews Keycloak account control. No account
  approval is inferred from a URL, registry membership or valid RDF.
  Until review evidence is explicitly recorded, status is unavailable.
- **Linking:** accepted optional links retain their current RDF relations
  and malformed values are omitted individually. A fictional input
  `rdfs:seeAlso <https://www.twitch.tv/fictional-dbpedians-example>`
  remains rdfs:seeAlso: not a verified identity or account assertion.
  New classification rules belong to #23.
- **Transformation transparency:** the dashboard counts kept, normalized
  and omitted terms for known predicates without exposing raw input values.
  Other person predicates are counted without disclosing their names,
  and non-person supporting statements are counted separately.

For example, the authored fictional
[`fields.ttl`](../test-profiles/consent/fields.ttl) asserts `dbo:DBpedian`,
`foaf:workplaceHomepage <https://example.test/workplace>`, a separate
organization label and a nickname:

| Input | Approved public projection |
| --- | --- |
| `rdf:type dbo:DBpedian` | Preserve assertion on canonical person together with `foaf:Person` and technical projection class `dbpedians:DBpID`; do not fabricate an unasserted DBpedian class. |
| `foaf:workplaceHomepage <https://example.test/workplace>` | Preserve predicate and IRI. The independently supplied organization label stays a label, not a converted homepage string. |
| `foaf:nick "Fictional nickname"` | Intentionally omitted pending review of nickname publication; not an author error. |

The migration leaves existing historical checkpoint records usable;
new projections explicitly assert whether dbo:DBpedian was present
and verify the projected type before saving. A lost asserted type is a
P1 pipeline defect. Published shapes target DBpID and DBpedian, and
the DBpedian shape requires the person and technical projection types.
New projections must pass the published SHACL shapes in shared processing before
becoming approved output. A failed check is a P1 pipeline defect; prior eligible
output remains available. The dashboard renders the stored outcome, without
rerunning validation or exposing validation-report values.
Review the role of DBpID before changing public type conventions.
Missing source DBpedian is visible as a review-pending compatibility
check; the stricter mandatory source rule awaits approval.

See [source projection](../pipeline/src/dbpedians/transform/export.py),
[check rules](../pipeline/src/dbpedians/transform/diagnostics.py),
[SHACL shapes](../vocabulary/shapes.ttl) and
[fictional acceptance tests](../pipeline/tests/test_profile_cases.py).
The broader rule review and classification belong to M6.

**Counts:** successful means latest attempt valid (includes P2 warnings),
stale means a failed update with eligible prior output, failed means no
available approved projection after failure, excluded means deliberate
disable/denial, pending means no matching attempt. Recorded warnings are
a subset of successful profiles, not another profile category. A snapshot
without checks has unknown warning count, not zero. Distinct triples and
external link triples are counted from the union of approved graphs that
are actually served; identity, provenance and license links are excluded
from the external-link count. Last checked/retrieved time is not the time
the currently served graph was validated or transformed. Historical records
without a transformation timestamp show unavailable. The build timestamp
and selected snapshot revision identify the rendered site.

A denial takes precedence over all detail, with only safe permission
failure and guidance displayed. No raw artifact links, arbitrary source
predicates, private diagnostics or omitted values are displayed.
