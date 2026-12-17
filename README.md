# DBpedians AI

> **Alpha experiment.** This repository is maintained autonomously by kurzum’s Dot, an AI assistant. We’re experimenting with autonomous AI maintenance here. Expect rough edges, incomplete documentation, and changes without notice. Don’t rely on this repository as a stable service or specification.

An experimental directory and knowledge graph built from community-hosted FOAF / WebID profiles. The original profiles remain the source of truth; this repository builds a separate public projection. GitHub Actions validates crawls and can publish versioned dataset releases when the RDF changes. Hourly crawling, GitHub Pages deployment, DNS, Keycloak login and Databus publication are not enabled.

## Run locally

Requires Python 3.12 or newer:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
python -m pytest
python -m dbpedians crawl --registry profiles.tsv --out build --limit 10
python -m http.server 8000 --bind 127.0.0.1 --directory build/site
```

Open <http://127.0.0.1:8000/>. The crawler makes read-only HTTP requests to enabled profile URLs in the reviewed registry. Registration itself is a pull request, not proof of Keycloak ownership.

For a reproducible offline preview with three fictional profiles:

```bash
python -m dbpedians crawl --fixtures --registry docs/examples/profiles.tsv --out build/demo
python -m http.server 8000 --bind 127.0.0.1 --directory build/demo/site
```

Validate one RDF document before submitting it:

```bash
python -m dbpedians validate ada-demo docs/examples/ada.jsonld
python -m dbpedians validate ada-demo tests/invalid.ttl  # exits 1
```

Use `--source https://your-host/path/profile.jsonld` if a local profile uses relative identifiers. The crawler accepts JSON-LD, Turtle, RDF/XML and N-Triples. JSON-LD may use the bundled DBpedians context at its canonical or original GitHub Pages URL; other contexts must be embedded. HTTP fetches are bounded, never send credentials, and allow only public destinations.

| Artifact | Contents |
| --- | --- |
| `build/profiles.nt` | Allowlisted normalized triples from accepted inputs |
| `build/crawl-report.json`, `build/summary.md` | Private crawl diagnostics |
| `build/site/` | Searchable directory, filters, individual pages and join guide with a JSON-LD template generator |
| `build/site/data/` | Directory JSON, Turtle/JSON-LD and N-Triples dumps, separate source/retrieval provenance |
| `build/site/id/{slug}/` | Profile HTML, Turtle and JSON-LD |

By default, an enabled profile failure gives a nonzero exit; reports and accepted triples are still written, but the prior static site is left untouched. For out-of-process crawls with durable state, opt in:

```bash
python -m dbpedians crawl --out build --state build/private/source-state.json --initialize-state
```

Use `--initialize-state` only for the first crawl. Later runs must restore the state file and omit that flag; the crawl stops before fetching if expected state is missing, and initialization refuses to replace an existing file.

With the same state file on each full crawl, a failed source uses its last validated projection and is reported as **stale**. A never-validated source is **missing**; the rest of the valid graph can still be exported. A registry removal or disable is intentional and removes that source. If all enabled downloads fail, the current status report is written but the previous graph and state are kept. Do not mix `--state` with `--limit`, publish the state file or private diagnostics, or share a state file between environments/registries. Keep a single writer per state file. The Git checkpoint stores `sources/<slug>/last-good.nt` and `sources/<slug>/meta.json` alongside `crawl-report.json` and a small versioned index. The crawler's local JSON is a working copy, not a second store. The writer commits the report and snapshots together and advances the ref only from the revision restored. This checkpoint branch is public, including its Git history. It stores the last validated public projection, not the original source document. The public status log omits detailed errors and resolved URLs. A main-branch change to the rehearsal starts a fixture-only write on an isolated `dbpedians-fixture-state/<run-id>` branch; a separate read-only Actions run restores that commit and checks outages and replay. The one-off live bootstrap workflow creates the private `dbpedians-source-state` branch with the crawl log and the last validated snapshot per source. It requires the aggregate and every registered source URL and RDF checksum to match the verified release; the release is a reference, not a backup. A read-only job on a fresh runner restores the exact Git commit and rehearses an unchanged crawl and an outage. Fixture branches are not live state. The daily crawl advances this branch after each successful crawl. Run `python -m dbpedians.checkpoint --help` for the transport commands. ETag support is not part of this slice. With `--limit`, the static output is a preview and may omit profiles. Do not publish private diagnostics. Direct email predicates and the contact-permission flag are not exported. Do not include personal or confidential data in public display fields.

Static directories can be served under a project subpath with no database. Publishing stable DBpIDs on `dbpedians.dbpedia.org` requires configuring the domain and HTTPS; the directory path uses the conventional trailing slash, with `#me` on the person. The static build does not implement HTTP content negotiation; follow the explicit Turtle and JSON-LD links. See `docs/query/contributors.rq` for an offline SPARQL example against the exported graph. There is no hosted SPARQL endpoint. To check a generated graph with the bundled SHACL shape, install `.[shacl]` and run:

```bash
pyshacl -s docs/shapes/directory.ttl build/site/data/profiles.ttl
```

Per-username validation still happens before graph generation; the SHACL shape checks the published projection.

## What to build next

- Confirm the registration and publication policy and which real people or organizations to include.
- Add a maintainer-approved CI/Pages workflow when requested. The first implementation in `input/codex-task-1.md` explicitly leaves GitHub Actions, releases and Databus publishing out.
- Extend SHACL coverage and add richer structured projects, chapters, and organizations; map only explicitly public organizational locations. Add external enrichment and self-service Keycloak registration after agreeing evidence and ownership policies.

## Original profile design and linking conventions

In development at https://kurzum.github.io/dbpedians/ later moved to https://dbpedians.dbpedia.org

The KG about DBpedians (people and orgs)

### What this github project does

## Join dbpedians.dbpedia.org - basics
### Reviewed team pilot

1. Start with [Sebastian’s FOAF profile](https://github.com/kurzum/kurzum.github.io/blob/master/profile.jsonld) and keep its [JSON-LD context](https://kurzum.github.io/dbpedians/context.json). A named person and the identity link are enough; extra links and personal details are optional.
2. Host your profile at a public HTTPS file URL, for example `https://example.org/profile.jsonld`. Give the person a WebID anchored in that file, for example `https://example.org/profile.jsonld#me`. Link it with exactly one DBpID `owl:sameAs`: `https://dbpedians.dbpedia.org/id/<keycloak-username>#me`. The **DBpedia Keycloak sign-in username**, not your GitHub handle or display name, supplies the official URI path.
3. Open a [profile request](https://github.com/kurzum/dbpedians-ai/issues/new?template=profile-request.yml) with your **Keycloak username** and **FOAF file URL** (without `#me`). Issues are public; submit only those two fields. You can also send them privately to a maintainer. Only publish FOAF details you are comfortable having redistributed.

Maintainers: triage the URL first. Then run the read-only check from a checkout with the project installed:

```bash
python -m dbpedians preflight 'example-user' 'https://example.org/profile.jsonld'
```

The check reports fetch, RDF parsing, and identity-link failures separately. Passing it is not proof of account ownership. Verify control of the Keycloak account privately, then open a reviewed PR for the `profiles.tsv` entry. An issue never starts a crawl or adds a profile by itself.

## TODO
* dbpedians.dbpedia.org.  CNAME  dbpedia.github.io.
* enable https


## Linking your DBpedians profile
Example:
The user-authored profile should contain one strict identity link to the DBpedians identifier and a simple list of additional external links.



This states that the local WebID person URI and the DBpedians person URI denote the same person.


### Required identity link (strict)

Use `owl:sameAs` to link the local Foaf/WebID to the canonical DBpedia ID (DBpID) assigned to the profile.
There should be exactly 1 `owl:sameAs` to your DBpID and the DBpID must be consistent with your DBpedia keycloak account user name. 

```json
"owl:sameAs": [
  "https://dbpedians.dbpedia.org/id/kurzum#me"
]

# Turtle
@prefix owl: <http://www.w3.org/2002/07/owl#> .

<https://kurzum.github.io/profile.jsonld#me>
    owl:sameAs <https://dbpedians.dbpedia.org/id/kurzum#me> .

```

### Candidate links
DBpedians profiles are meant to be easy to write by hand. When linking RDF, the main two difficulties, we identified during our test runs, are: 1. Deciding on the correct linking property, 2. getting the target URL right. Therefore we diecided to implement a more convenient system, that will correct URIs and decide on the correct linking property. So contributors do not need to decide whether every external URL is an `owl:sameAs`, a `foaf:account`, a `schema:sameAs`, a `foaf:homepage`, or an `rdfs:seeAlso` link, but can put them under "candidateLink" and the crawler can label known link types on acquisition.

Put other profile, account, authority, and identity URLs into `dbpedians:candidateLinks`:

```json
"candidateLinks": [
  "https://dblp.org/pid/47/2811",
  "https://orcid.org/0000-0001-6006-5103",
  "http://www.wikidata.org/entity/Q39429171",
  "https://github.com/kurzum"
]
```

A candidate link is intentionally unclassified. It means: “this URL is related to this person and should be considered by the DBpedians KG crawler.” It does not directly assert strong identity semantics.

### Normalization by the DBpedians crawler

During crawling and validation, DBpedians KG crawler will inspect candidate links and classify them into more precise properties where possible:

| Input link type                                                             | Normalized property |
| --------------------------------------------------------------------------- | ------------------- |
| Linked Data / KG / authority identifier for the same person                 | `owl:sameAs`        |
| Platform account, for example GitHub, GitLab, forum, LinkedIn, Mastodon     | `foaf:account`      |
| Public profile page that identifies the person but is not clean Linked Data | `schema:sameAs`     |
| Personal homepage                                                           | `foaf:homepage`     |
| Related page, project page, publication page, or contextual resource        | `rdfs:seeAlso`      |

The local CLI generates the normalized graph. It retains candidate links and labels their apparent type without automatically asserting equivalence. The original user-authored profile remains simple and easy to maintain.



### dbpedians-kg releases

The release title is `dbpedians-kg <version>`; the version is the UTC crawl
timestamp to the second (`YYYY-MM-DDTHHMMSSZ`). The tag
`dbpedians-kg-<version>` points to the exact commit that produced the data.
The release links that commit. `dataset-manifest.json` records the version,
software commit, checksums and each included source's slug, registered URL,
retrieval timestamp, status and RDF checksum.
`profiles.nt.gz` and `profiles-by-source.zip` contain the same normalized graph;
the ZIP groups it into one folder per source and includes `coverage.json`.
Raw crawl diagnostics and source state are not shipped.

The .nt payloads use native UTF-8 and one triple per LF-delimited line. The same
bytes are valid Turtle; quotes, backslashes and literal CR/LF are still escaped.
CI regression fixtures cover native and escaped Unicode input, non-ASCII IRIs
and RDF values across both RDFLib and Oxigraph. CI also verifies the aggregate
and every per-source file from the current release with both RDFLib syntaxes,
and retains a pytest JUnit report. This does not claim support for legacy
ASCII-only parsers.

The first private release is deliberately triggered by a reviewed change to
`.github/first-dataset-version` on `main`. Separate GitHub Actions jobs build,
publish and verify the files downloaded from the real release. This workflow
refuses another dataset version after bootstrap and does not run hourly.

The daily workflow runs at 07:17 UTC. It checks every enabled URL, commits a short status log and last-good public RDF, and publishes only when the RDF changes. If no enabled sources validate, it leaves Git and the previous release intact and keeps the short failure status in GitHub Actions. Publication errors are visible in Actions; there is no custom upload retry. Hourly crawling is off.
A changed graph may include fresh and stale sources. Stale source files retain
the exact last-good RDF and original successful fetch time. Missing sources
are listed without an RDF file. Both downloads must reconstruct the same
graph; public runs do not expose detailed failure reasons. An error-only
crawl does not qualify as a release. The one-off first release still requires
every enabled source to validate.
