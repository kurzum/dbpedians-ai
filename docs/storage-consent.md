# Proposed source storage opt-in (fictional prototype)

**Real raw profile retention is not enabled.** The current community directory
and dataset continue to use the established normalized public projection.
This is a proposal for review, not a request for existing contributors to
change their profiles. The fictional tests exercise the proposed policy.

## What the proposed opt-in would mean

- The entire original document retrieved from your registered source URL,
  including fields omitted from the public knowledge graph, would be retained
  alongside its retrieval time, source and final URL, media type and SHA-256
  checksum. The purpose is to allow validation, refinement and regeneration
  without repeatedly fetching your source.
- One current eligible raw copy would be retained for up to 30 days after the last successful retrieval in a
  removable GitHub Actions artifact. Replacing a copy verifies the new one
  before retiring the previous copy. **Signed-in readers of this public GitHub
  repository can download its artifacts.** These are not private storage.
  See [GitHub's artifact access documentation](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts).
  Reprocessing does not reset the retention period. A withdrawal or expiry would block reuse and cause targeted removal.
- Your profile must be under your control; do not include other people's
  private data or material that you do not have the right to make available
  for processing and redistribution. Do not include secrets, credentials or
  details you intend to keep private, even if they would not enter the KG.
  A public URL, license or statement on another subject is not sufficient
  storage permission. A boolean flag alone does not establish
  [informed consent](https://commission.europa.eu/law/law-topic/data-protection/information-business-and-organisations/legal-grounds-processing-data_en).
- The raw retention decision is separate from rights or permission to publish
  selected normalized RDF in DBpedians HTML, linked data and downloadable
  releases. The source permission statement itself is not published as a
  person attribute. The source's license and attribution requirements are
  separate and still apply. The storage flag is not a license grant or a
  blanket statement of legal compliance.

## Expressing permission in the proposed model

On the verified person WebID, for example `<#me>` in a profile document:

```turtle
@prefix dbpedians: <https://dbpedians.dbpedia.org/v/dbpedians.ttl#> .
<#me> dbpedians:consentToStoreAndProcess true .
```

With the [canonical JSON-LD context](https://dbpedians.dbpedia.org/v/context.json):

```json
{
  "@context": "https://dbpedians.dbpedia.org/v/context.json",
  "@id": "#me",
  "consentToStoreAndProcess": true
}
```

This is one RDF boolean true, not the strings `"true"` or `"yes"`.
Missing, false, conflicting or improperly typed values do not allow storage.
A correct identity link and valid RDF are checked first; missing required
profile fields or invalid optional links are separate validation decisions.
The [source SHACL shape](https://dbpedians.dbpedia.org/v/shapes.html) must be
evaluated with the verified source WebID as its explicit focus node.

## Withdrawing or requesting deletion

Under the proposed policy, remove the opt-in statement or change it to
boolean false. That withdrawal takes precedence even if other fields in
the same document are invalid. You may instead request deregistration or
contact the project maintainer privately through the same contact route
used for profile registration; please do not post private information in
public GitHub issues. The maintainer would remove retained raw copies,
block stale replay and remove the affected projection from subsequent
current builds. A temporary fetch failure is not itself withdrawal; an
eligible unexpired last-good version can remain stale.

Older public releases, Git history and copies already downloaded by others
cannot necessarily be withdrawn retrospectively. The prototype does not
promise deletion of all independent copies. The actual notice, controller
contact and operational deletion procedure require review before enabling
real retention.

Inspect the [fictional scenario outcomes](https://dbpedians.dbpedia.org/tests/#storage-consent)
and [authored fixture manifest](../test-profiles/consent.tsv). These cases are
not community profiles, and no denied raw snapshot artifacts are uploaded.
The run-scoped hosted proof uploads only one affirmative fictional snapshot
with a one-day expiry; a second job downloads and replays it, withdraws it
locally, and the trusted main job deletes that exact proof artifact by ID.
Untrusted PRs cannot delete artifacts. This proof is separate from the
earlier two-source fictional transport experiment.
