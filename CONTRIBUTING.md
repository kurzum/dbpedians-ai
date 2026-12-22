# Contributing to DBpedians

To add your own profile, follow the [reviewed profile process](README.md#join-dbpediansdbpediaorg---basics). To change how the graph is built or published, start with the [maintenance roadmap](https://github.com/kurzum/dbpedians-ai/issues/1) and the [task-to-path map](README.md#where-to-make-changes).

## Work on the right part

- **Vocabulary:** edit [the ontology](docs/v/dbpedians.ttl), [JSON-LD context](docs/context.json) or [SHACL](docs/shapes/directory.ttl). Check how the context expands [the fictional examples](docs/examples/) and whether a change also needs updates to [the validator](src/dbpedians/validator.py).
- **Processing:** [the CLI](src/dbpedians/cli.py) fetches and parses profiles, validates their identities, and sends the selected graph to [the public projection](src/dbpedians/export.py). The projection is where normalization and link labeling live. Publishing then serializes per-profile RDF, renders [HTML](src/dbpedians/site.py) and separately packages [release assets](src/dbpedians/dataset_bundle.py). The stages share one pipeline; they are not separate services.
- **Website:** edit the [browser asset sources](docs/website/) and the [HTML renderer](src/dbpedians/site.py). For a template change, start in [template.js](docs/website/template.js) and test the join form. Edit sources, not generated files in `build/`.

## Test without contacting profile hosts

From a clean checkout, with Python 3.12 or later:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest
python -m dbpedians crawl --fixtures --registry docs/examples/profiles.tsv --out build/demo
python -m http.server 8000 --bind 127.0.0.1 --directory build/demo/site
```

Open <http://127.0.0.1:8000/> to check the directory, join form and fictional profile pages. For a structural change, build the same fixtures before and after and compare normalized `profiles.nt`; an unchanged graph should produce identical bytes. Intentional RDF changes need tests that show which triples change and which stay the same.

## Open a pull request

Link the implementation issue, describe the visible result, and include commands and checks that reproduce it. Call out any change to identifiers, compatibility, or deployment behavior explicitly. Use fictional examples for failure cases. Keep credentials, raw fetched profiles and private diagnostics out of commits, test artifacts and the public site.

The daily dataset workflow and preview site are separate. Existing crawl, checkpoint and change-only release behavior should keep working. The [Pages workflow](.github/workflows/pages.yml) runs a separate [preview generator](src/dbpedians/pages_preview.py) against the public crawl snapshot. To exercise it offline, run `python -m unittest discover -s tests -p test_pages_preview.py` from the installed checkout. The crawler's generated site is not the Pages allowlist: publish only intended website resources, and link to Releases for full datasets.
