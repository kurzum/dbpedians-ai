# Source layout and publication boundaries

The `dbpedians` CLI orchestrates the current pipeline in one operation:
[extract](../pipeline/src/dbpedians/extract/) reads the registry and fetches and parses profiles;
[transform](../pipeline/src/dbpedians/transform/) validates identities and projects approved public data;
[publish](../pipeline/src/dbpedians/publish/) serializes RDF, renders site files and packages data releases.
Checkpoint and source-state utilities remain shared inside the Python package.

The contributor-facing sources are [vocabulary](../vocabulary/), [website](../website/),
[Linked Data](../linked-data/), [refinement](../refinement/) and [examples](../examples/).
The local crawl builds the site, graph and diagnostics as before; the release workflow packages the downloadable bundles. Source paths and generated web paths are independent:
`context.json`, `v/dbpedians.ttl`, `shapes/directory.ttl`, and `id/<slug>/profile.*` remain at their existing local build locations.

Install from the repository root with `python -m pip install -e './pipeline[dev]'`.
A regular `python -m pip install ./pipeline` builds a wheel from this full checkout and bundles the authored runtime resources;
the sources outside the package remain authoritative. The prior flat and `website/` layouts are supported for custom `--assets` bundles.
The older `--assets docs` invocation still uses the canonical checkout resources. Existing CLI and module commands for dataset bundling,
release checks and Pages builds continue to work. Python implementation imports belong to the new subpackages.

The Pages workflow is independent of the dataset workflow. It reads the published public crawl status and writes its own Pages
artifact without doing a live crawl. The crawler’s complete local site contains more files and is not the Pages deployment allowlist.


On Pages, the registered profile `/id/<slug>` resolves to the corresponding flat `/id/<slug>.html` with
Turtle and JSON-LD siblings. The Pages builder renders only enabled registrations whose slug and source
match the verified public checkpoint and current crawl report. The HTML, Turtle and JSON-LD describe the
same canonical `#me` identity; the website representation's provenance subject is the actual flat Turtle URL.
Historical releases and the standalone crawler's legacy output paths are unchanged. Fresh projections use the same flat canonical Turtle document IRI for provenance; restored checkpoints are checksum-verified before migrating the projection and retain their successful retrieval timestamp.
Old nested profile file URLs are not Pages aliases: a same-slug directory can make the extensionless HTML
route redirect to a trailing slash. Source validation and public profile publication remain separate.

The website displays the checkpoint selected at deployment, not a live fetch. Relevant pushes to main,
a successful scheduled or explicitly requested crawl (manual dispatch or a change to `.github/crawl-request`) on the trusted main branch, or a manual Pages
deployment pick up the current checkpoint. This does not start another crawl or publish a release.
The eight fictional inputs run through the normal source validation offline, then the manifest-listed
inputs and safe test outcomes are published under `/tests/` independently of community state.


## Saved inputs and offline replay (M4.5)

There are two distinct kinds of state:

- The existing public Git checkpoint holds approved projected RDF and a safe report.
  Pages can always rebuild from this state without extracting a source again.
- The fictional raw-snapshot experiment holds original bytes plus registered and final URL,
  retrieval time, media type and SHA-256, one directory per eligible source. It is **not**
  the public Git checkpoint. Eligibility defaults to deny. The live daily crawler continues
  to publish approved projections as before; real raw retention is not enabled until #35
  defines and tests the actual opt-in policy and its withdrawal behavior.

The [fixture replay workflow](../.github/workflows/source-replay.yml) fetches only manifest-listed
fictional documents. It uploads separate 30-day artifacts for two allowed sources; a third
source is denied and has no raw artifact. A different runner downloads the two current-run
artifacts and exercises the normal parser and projection with network access disabled.
The test-only nickname rule proves a previously omitted triple can be recovered; it does not
change production nickname publication. The release bundle is built locally for verification,
not published as a release. The graph digest decides changed versus unchanged.

On trusted main only, upload new fictional documents under unique candidate names.
The second job downloads and verifies their original bytes, metadata, eligibility and offline
projection. Only then does it upload a small immutable per-source activation record naming
the exact verified artifact ID, SHA-256 of both the document and its metadata. Selection
consults the latest trusted activation record (workflow run number and attempt); an upload
without activation is never current. The final job verifies the record and deletes obsolete
raw artifacts by exact ID. A failed/interrupted upload or verification leaves the previous
selection and sibling untouched. If cleanup is interrupted, the activation record still
selects only the new verified artifact. The first legacy current artifact can be selected
until the first activation. Activation records contain no raw data and expire in 30 days,
after their corresponding original. Do not manually delete activation records; use the
workflow's withdrawal operation, which writes a tombstone before removing the source's raw artifacts.
PR artifacts are run-scoped, expire after 30 days and cannot activate or delete trusted artifacts.
Run the workflow manually on main with `replay-current` to select the previous unexpired
verified artifacts without fetching their source again, or `delete-test-minimal` /
`delete-test-unicode` to write the targeted withdrawal marker, remove only that source and
verify the other remains. Routine pushes and `replace-both` replace only existing current
sources. A withdrawal or expiry therefore prevents new raw storage even after its marker expires.
The separate explicit `reauthorize-both` operation reauthorizes the two fictional sources only. Ambiguous or corrupt activation records block selection; missing, expired
or withdrawn documents never trigger a source fetch or older-copy fallback.
Artifact expiry is checked both through GitHub and 30 days from the stored original successful retrieval time. Replay does not renew retention. Existing artifacts retain their original expiry until replaced. The separate consent proof artifact expires in one day and is deleted after verification.
See [GitHub artifact access](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts):
signed-in repository readers may download these artifacts. Only fictional source files are
eligible today. Do not copy real source payloads into Git, Pages, release assets or logs.

Explicit local fixture fetch / offline replay (use a fresh output directory for each run):

```sh
python -m dbpedians.replay seed --store build/raw-fixtures --out build/seed --allow test-minimal test-unicode
python -m dbpedians.replay replay --store build/raw-fixtures --out build/replayed --allow test-minimal test-unicode
python -m dbpedians.replay delete --store build/raw-fixtures --allow test-minimal
python -m pytest -q -s pipeline/tests/test_snapshot_replay.py
```

The snapshot processor checks parse and WebID before deciding storage eligibility in memory.
A permitted source with deficient required fields or a P1 output defect retains its new raw document but does not publish a defective projection. If the matching previous approved output is still permitted, it remains served as stale with its original validation time; otherwise nothing is served. The report stores safe check IDs, phase, priority, outcome, and reason/action
codes, plus separate current/stale/unavailable served status and retrieval/transform times.
A denied source stores only its minimal safe permission failure; dependent checks are derived as
skipped. A transient explicit-fetch failure can retain a previous permitted projection while
its matching snapshot remains eligible and unexpired. Replay never falls back to another copy.
The same profile processor serves daily crawl and offline replay; production raw retention remains disabled (storage check skipped) until #35 wires the real policy. Explicit eligibility configuration is required before any raw store mutation. Subset replay leaves unrelated files intact; explicit withdrawal, full-registry deregistration and expiry remove the targeted bytes. The
first eligible real snapshot will be seeded by the next regular crawl after the policy is enabled;
a prior projected RDF document cannot recreate its original omitted triples.
