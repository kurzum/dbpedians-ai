# Profile acceptance tests

[Issue #21](https://github.com/kurzum/dbpedians-ai/issues/21) tracks publication and diagnostics.
These are fictional inputs, including deliberately invalid documents. Keep them out of
the community registry, public profile counts, checkpoints and releases.

## Run from the repository root

After the [development install](../CONTRIBUTING.md), run

```sh
python -m pytest -q -rx pipeline/tests/test_profile_cases.py
```

The [manifest](manifest.tsv) gives the file, expected username, outcome and diagnostic.
Each test run creates a temporary registry and empty state. Only the HTTP fetch is
substituted offline. The normal crawler resolves relative WebIDs, checks the source
and identity, and builds the projected graph and private report. A bad fixture must
fail for the intended reason while the rest of the batch succeeds.

| Outcome | Expected behavior |
| --- | --- |
| accept | Preserve the name, WebID and correct DBpID. Include Unicode unchanged. |
| partial | Accept the person. Keep valid values, even on the same predicate. Omit the bad value and identify the affected field to the author. |
| reject | Report the parser or required identity error. Do not assign unverified data to a person. With no prior snapshot, the stateful crawler reports missing. |

Use the standard parser. If it cannot return a usable graph, report the error and
continue with other sources. Never repair input with string heuristics or publish
an incomplete parser buffer. Existing lifecycle tests cover last-good snapshots.

The current context does not define candidateLinks. A JSON-LD processor may discard
it before producing triples. The removed-term case checks that rdfs:seeAlso survives.
The mixed-links case checks two values of foaf:homepage. Both data checks are required.
Private diagnostics and preflight identify rejected optional values by field, reason and corrective action. Keep them out of public diagnostics.

## Live checks

All JSON-LD fixtures reference [the canonical context](https://dbpedians.dbpedia.org/v/context.json).
Check the deployed context and compare standard RDFLib expansion over HTTPS with the crawler’s offline expansion:

```sh
DBPEDIANS_LIVE_TESTS=1 python -m pytest -q pipeline/tests/test_profile_cases.py \
  -k 'test_published_context or test_standard_jsonld_context_matches_crawler'
```

The [fictional test page](https://dbpedians.dbpedia.org/tests/) links the manifest-listed inputs and shows expected versus observed outcomes. To verify the deployed files, run:

```sh
DBPEDIANS_LIVE_TESTS=1 python -m pytest -q -rx pipeline/tests/test_profile_cases.py
```

Live mode uses the crawler to fetch every listed profile. It checks the response
type and bytes against the checkout before processing. Run against the deployed
revision. No local server, production crawl or release is needed.

To add a case, add a fictional file with a relative #me WebID and a unique test slug,
then one tab-separated row. For partial cases add an explicit assertion about both
the retained and discarded values in the [test module](../pipeline/tests/test_profile_cases.py).


## Fictional storage opt-in (M5)

The separate [consent manifest](consent.tsv) reuses the relevant original
fixtures and adds explicit opt-in, denial, P1 and P2 cases. The
[proposed notice](../docs/storage-consent.md) explains the retention scope.
The [fictional test page](https://dbpedians.dbpedia.org/tests/#storage-consent)
shows safe observed outcomes; links point to authored fixture files in Git,
not downloaded raw artifact copies. Real raw retention remains disabled.

To exercise the actual policy in the fixture replay CLI without making any
network requests or publishing a release:

```sh
python -m dbpedians.replay seed --consent-fixtures --store build/consent-raw --out build/consent-seed --allow test-opt-true-jsonld test-opt-true-turtle test-opt-false
python -m dbpedians.replay replay --consent-fixtures --store build/consent-raw --out build/consent-replay --allow test-opt-true-jsonld test-opt-true-turtle test-opt-false
python -m pytest -q pipeline/tests/test_profile_cases.py -k storage_opt_in
```

The previous M4.5 two-source transport demonstration remains a separate
fictional fixture policy stub; it is not evidence of actual author consent.
