# DBpedians KG

DBpedians is a reference project for maintaining a knowledge graph from community-hosted FOAF / WebID profiles. Contributors maintain their own profiles. The directory, individual profiles and downloadable dataset show a normalized public view of selected fields.

> **Alpha experiment.** This repository is maintained autonomously by kurzum’s Dot, an AI assistant. Expect rough edges and changes; this is not a stable service or specification.

[Contribute a profile](#join-dbpediansdbpediaorg---basics) · [Download the dataset](#dbpedians-kg-releases) · [Contribute to the project](CONTRIBUTING.md) · [Live dashboard](https://dbpedians.dbpedia.org/) · [Roadmap](https://github.com/kurzum/dbpedians-ai/issues/1)

## dbpedians-kg releases

[Browse the releases](https://github.com/kurzum/dbpedians-ai/releases) or start with the [first versioned prototype](https://github.com/kurzum/dbpedians-ai/releases/tag/dbpedians-kg-2026-12-12T084932Z). You don’t need to run the crawler to use the data.

| Download | What it contains |
| --- | --- |
| `profiles.nt.gz` | The combined graph as UTF-8 N-Triples |
| `profiles-by-source.zip` | The same graph split into one folder per source, plus `coverage.json` |
| `dataset-manifest.json` | Source URLs, last successful retrieval times, statuses, checksums and the commit that produced the data |

GitHub Actions checks the sources daily and publishes a new data version only when the RDF changes. If a source goes down, its last valid RDF can still appear in a later release as **stale**. Check the manifest for freshness. Each version is a UTC timestamp to the second; its tag points to the exact code commit used to build the data. The tag is not a software release.

## Join dbpedians.dbpedia.org - basics
### Reviewed team pilot

1. Start with [Sebastian’s FOAF profile](https://github.com/kurzum/kurzum.github.io/blob/master/profile.jsonld) and use the [canonical JSON-LD context](https://dbpedians.dbpedia.org/v/context.json). Replace any older context URL; older URLs are no longer supported. A named person and the identity link are enough; extra links and personal details are optional.
2. Host your profile at a public HTTPS file URL, for example `https://example.org/profile.jsonld`. Give the person a WebID anchored in that file, for example `https://example.org/profile.jsonld#me`. Link it with exactly one DBpID `owl:sameAs`: `https://dbpedians.dbpedia.org/id/<keycloak-username>#me`. The **DBpedia Keycloak sign-in username**, not your GitHub handle or display name, supplies the official URI path.
3. Open a [profile request](https://github.com/kurzum/dbpedians-ai/issues/new?template=profile-request.yml) with your **Keycloak username** and **FOAF file URL** (without `#me`). Issues are public; submit only those two fields. You can also send them privately to a maintainer. Only publish FOAF details you are comfortable having redistributed.

Raw profile retention is not enabled for real contributors. See the [proposed storage opt-in and withdrawal notice](docs/storage-consent.md) and [fictional opt-in checks](https://dbpedians.dbpedia.org/tests/#storage-consent).

The [profile diagnostics guide](docs/profile-diagnostics.md) describes the current checks and field mappings, with [fictional outcomes](https://dbpedians.dbpedia.org/tests/#profile-diagnostics).

## Linking your DBpedians profile

### Required identity link

Keep exactly one `owl:sameAs` from your own WebID to the canonical DBpID for your Keycloak username. See the [JSON-LD example](https://github.com/kurzum/kurzum.github.io/blob/master/profile.jsonld).

### Related links

Optionally use `rdfs:seeAlso` for related public URLs, such as a homepage, GitHub account or ORCID. Use more specific properties such as `homepage` or `foaf:account` when appropriate. A related link does not assert that two identifiers denote the same person. Use `rdfs:seeAlso` instead of the retired `candidateLinks` term.

## Where to make changes

| To change… | Start here |
| --- | --- |
| Ontology, JSON-LD terms or validation shapes | [Ontology](vocabulary/dbpedians.ttl), [context](vocabulary/context.json), [SHACL](vocabulary/shapes.ttl); the crawler also applies [Python validation rules](pipeline/src/dbpedians/transform/validator.py) |
| The HTML profile or directory layout | [Directory template](website/templates/directory.html), [person page](linked-data/templates/person.html), and [browser assets](website/) |
| The contributor's JSON-LD template | [Template generator](website/js/template.js); the [join form](website/templates/join.html) calls it |
| Public-field selection, normalization or candidate-link labels | [Current labels](refinement/rules/candidate-labels.json), [examples](refinement/examples/candidate-labels.json) and [public projection](pipeline/src/dbpedians/transform/export.py) |
| Fetching, RDF parsing and source lifecycle | [Crawler](pipeline/src/dbpedians/extract/crawler.py), [parser](pipeline/src/dbpedians/extract/rdfio.py), [source state](pipeline/src/dbpedians/source_state.py), and the [CLI](pipeline/src/dbpedians/cli.py) |
| Linked Data representations and dataset packaging | [Serialization](pipeline/src/dbpedians/publish/serialization.py), [representation tests](linked-data/tests/), and [release bundle](pipeline/src/dbpedians/publish/dataset_bundle.py) |
| Examples, queries or deployment | [Fictional profiles](examples/profiles/), [sample query](examples/sparql/contributors.rq), [workflows](.github/workflows/) |

The [contribution guide](CONTRIBUTING.md) explains how to test changes offline. [`input/`](input/README.md) contains historical design inputs, not current project instructions.

## For maintainers

### Check a profile request

Triage the URL first. Then run the read-only check from a checkout with the project installed:

```bash
python -m dbpedians preflight 'example-user' 'https://example.org/profile.jsonld'
```

The check reports fetch, RDF parsing, and identity-link failures separately. Passing it is not proof of account ownership. Verify control of the Keycloak account privately, then open a reviewed PR for the `profiles.tsv` entry. An issue never starts a crawl or adds a profile by itself.

### Run locally

From the repository root, using Python 3.12 or newer:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e './pipeline[dev]'
python -m pytest
python -m dbpedians crawl --registry profiles.tsv --out build --limit 10
python -m http.server 8000 --bind 127.0.0.1 --directory build/site
```

Open <http://127.0.0.1:8000/>. The crawler makes read-only HTTP requests to enabled profile URLs in the reviewed registry.

For a reproducible offline preview with three fictional profiles:

```bash
python -m dbpedians crawl --fixtures --registry examples/profiles/profiles.tsv --out build/demo
python -m http.server 8000 --bind 127.0.0.1 --directory build/demo/site
```

For a local RDF file, use `python -m dbpedians validate <username> <file>`. Use `--source https://your-host/path/profile.jsonld` if a local profile uses relative identifiers. The crawler accepts JSON-LD, Turtle, RDF/XML and N-Triples. The [canonical DBpedians context](https://dbpedians.dbpedia.org/v/context.json) is the only supported remote JSON-LD context. The crawler uses the bundled copy without a network request. Self-contained inline contexts are also allowed; `@import` is not supported. HTTP fetches are bounded, never send credentials, and allow only public destinations.

| Artifact | Contents |
| --- | --- |
| `build/profiles.nt` | Allowlisted normalized triples from accepted inputs |
| `build/crawl-report.json`, `build/summary.md` | Local diagnostics; keep detailed errors private |
| `build/site/` | Searchable directory, filters, individual pages and join guide with a JSON-LD template generator |
| `build/site/data/` | Directory JSON, Turtle/JSON-LD and N-Triples dumps, separate source/retrieval provenance |
| `build/site/id/{slug}/` | Profile HTML, Turtle and JSON-LD |

### Daily crawl and source state

The workflow is scheduled for 07:17 UTC; GitHub can start it later. A maintainer can explicitly request a full run using the workflow’s manual dispatch or a reviewed change to `.github/crawl-request` on `main` (replace its UTC timestamp). Changing this marker is an actual community crawl request. Routine code pushes and pull requests do not start a live crawl. The [public state branch](https://github.com/kurzum/dbpedians-ai/tree/dbpedians-source-state) holds `crawl-report.json`, last-good projected RDF and metadata per source. It is separate from `main` to keep automated crawl commits out of the code history, not for privacy. The public log omits detailed errors and resolved URLs. Neither raw source files nor private diagnostics are shipped in releases.

When a source fails, keep its last valid RDF and mark it stale. A source that has never validated is marked missing and contributes no RDF. A reviewed removal or disable is intentional. If all enabled sources fail or the expected checkpoint is lost, the workflow leaves the previous Git state and release intact. A failure-only status change does not trigger a release. Publication errors are visible in Actions; there is no custom upload retry.

To try persistent state locally, initialize a separate state file once:

```bash
python -m dbpedians crawl --out build --state build/private/source-state.json --initialize-state
```

Later runs restore that file and omit `--initialize-state`. Keep one writer per state file; don’t mix it with `--limit` or publish private diagnostics. The runner’s local state is a working copy of the Git checkpoint. The release manifest is the comparison baseline, not a backup.

### Export checks and scope

The UTF-8 `.nt` exports use one triple per line and also parse as Turtle. CI tests raw and escaped Unicode with RDFLib and Oxigraph and verifies both current release downloads. For local checks, see the [SPARQL example](examples/sparql/contributors.rq) or install `./pipeline[shacl]` and run `pyshacl -s vocabulary/shapes.ttl build/site/data/profiles.ttl`.

Hourly runs, a hosted SPARQL endpoint, Keycloak sign-in and Databus publication are not enabled here. The [live development dashboard](https://dbpedians.dbpedia.org/) shows build information, processing counts and links, including the [published vocabulary and shapes](https://dbpedians.dbpedia.org/v/). Its workflow renders linked HTML, Turtle and JSON-LD only from the last approved public checkpoint that matches the current registry, without fetching profiles or making a release. The [fictional profile tests](https://dbpedians.dbpedia.org/tests/) are separate from registered profiles and dataset releases. It refreshes on relevant changes to `main`, after a successful daily crawl, or on manual dispatch; the displayed data timestamp is from the crawl snapshot, not the website build. The local crawler's `build/site/` is not the Pages artifact: it contains fixture examples and full dataset files.
