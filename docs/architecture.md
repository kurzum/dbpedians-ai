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
release checks and Pages preview continue to work. Python implementation imports belong to the new subpackages.

The preview workflow is independent of the dataset workflow. It reads the published public crawl status and writes its own Pages
artifact without doing a live crawl. The crawler’s complete local site contains more files and is not the Pages deployment allowlist.


On Pages, the registered profile `/id/<slug>` resolves to the corresponding flat `/id/<slug>.html` with
Turtle and JSON-LD siblings. The Pages builder renders only enabled registrations whose slug and source
match the verified public checkpoint and current crawl report. The HTML, Turtle and JSON-LD describe the
same canonical `#me` identity; the website representation's provenance subject is the actual flat Turtle URL.
Checkpoint files, historical releases and the standalone crawler's legacy output paths are unchanged.
Old nested profile file URLs are not Pages aliases: a same-slug directory can make the extensionless HTML
route redirect to a trailing slash. Source validation and public profile publication remain separate.

The website displays the checkpoint selected at deployment, not a live fetch. Relevant pushes to main,
a successful scheduled or manually dispatched crawl on the trusted main branch, or a manual Pages
deployment pick up the current checkpoint. This does not start another crawl or publish a release.
The eight fictional inputs run through the normal source validation offline, then the manifest-listed
inputs and safe test outcomes are published under `/tests/` independently of community state.
