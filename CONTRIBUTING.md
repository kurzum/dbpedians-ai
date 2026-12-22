# Contributing to DBpedians

To add your own profile, follow the [reviewed profile process](README.md#join-dbpediansdbpediaorg---basics). To change how the graph is built or published, start with the [maintenance roadmap](https://github.com/kurzum/dbpedians-ai/issues/1) and the [task-to-path map](README.md#where-to-make-changes).

## Work on the right part

- **Vocabulary:** edit [the ontology](vocabulary/dbpedians.ttl), [JSON-LD context](vocabulary/context.json) or [SHACL](vocabulary/shapes.ttl). Check how the context expands [the fictional examples](examples/profiles/) and whether a change also needs updates to [the validator](pipeline/src/dbpedians/transform/validator.py).
- **Processing:** [the CLI](pipeline/src/dbpedians/cli.py) fetches and parses profiles, validates their identities, and sends the selected graph to [the public projection](pipeline/src/dbpedians/transform/export.py). The projection is where normalization and link labeling live. Publishing then serializes per-profile RDF, renders [HTML](pipeline/src/dbpedians/publish/site.py) and separately packages [release assets](pipeline/src/dbpedians/publish/dataset_bundle.py). The stages share one pipeline; they are not separate services. See the [architecture map](docs/architecture.md).
- **Website:** edit the [browser asset sources](website/), the [website templates](website/templates/), and the [person template](linked-data/templates/person.html). For a template change, start in [template.js](website/js/template.js) and test the join form. Edit sources, not generated files in `build/`.

## Test without contacting profile hosts

Run these commands from the **repository root** of a clean checkout, with Python 3.12 or later:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e './pipeline[dev]'
python -m pytest
python -m dbpedians crawl --fixtures --registry examples/profiles/profiles.tsv --out build/demo
python -m http.server 8000 --bind 127.0.0.1 --directory build/demo/site
```

The root test command discovers both the pipeline and Linked Data tests. The package install target is `./pipeline`; the shell command `dbpedians` and `python -m dbpedians` still work.

Open <http://127.0.0.1:8000/> to check the directory, join form and fictional profile pages. For a structural change, build the same fixtures before and after and compare normalized `profiles.nt`; an unchanged graph should produce identical bytes. Intentional RDF changes need tests that show which triples change and which stay the same.

## Open a pull request

Link the implementation issue, describe the visible result, and include commands and checks that reproduce it. Call out any change to identifiers, compatibility, or deployment behavior explicitly. Use fictional examples for failure cases. Keep credentials, raw fetched profiles and private diagnostics out of commits, test artifacts and the public site. Only manifest-listed fictional documents may enter the [raw snapshot/replay experiment](docs/architecture.md#saved-inputs-and-offline-replay-m45).

The daily dataset workflow and live development site are separate. Existing crawl, checkpoint and change-only release behavior should keep working. The [Pages workflow](.github/workflows/pages.yml) runs a separate [site generator](pipeline/src/dbpedians/publish/pages_preview.py) against the public crawl snapshot. To exercise it offline, run `python -m pytest -q pipeline/tests/test_pages_*.py pipeline/tests/test_profile_cases.py` from the installed checkout. The dashboard lists the [published vocabulary](https://dbpedians.dbpedia.org/v/) from the same authoritative source files. Add newly deployed resources to the dashboard. The crawler's generated site is not the Pages allowlist: publish only intended website resources, and link to Releases for full datasets.
