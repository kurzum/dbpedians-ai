cat > AGENTS.md <<'EOF'
# DBpedians crawler instructions

This repository builds a small Python CLI tool for crawling DBpedians WebID / FOAF / JSON-LD / Turtle profiles.

## Goal

Create a normal Python CLI first. GitHub Actions should later only call the CLI.

The first implementation should:

- read a TSV registry of DBpedian profile sources
- fetch profile documents from the web
- parse RDF from JSON-LD, Turtle, RDF/XML, N-Triples where possible
- validate basic DBpedians identity rules
- write generated RDF and validation reports into `build/`

## Data model

The profile registry is a TSV file, not hardcoded in Python.

Initial TSV shape:

slug	profile_url	enabled	comment
kurzum	https://kurzum.github.io/profile.jsonld	true	Sebastian Hellmann

The canonical DBpedians ID is generated from the slug:

https://dbpedians.dbpedia.org/id/{slug}#me

For slug `kurzum`, the canonical DBpedians ID is:

https://dbpedians.dbpedia.org/id/kurzum#me

## Required identity rule

For now, validate this rule:

Each parsed profile must contain exactly one `owl:sameAs` link from the local person/WebID entity to the canonical DBpedians ID.

The predicate is:

http://www.w3.org/2002/07/owl#sameAs

The object for slug `kurzum` is:

https://dbpedians.dbpedia.org/id/kurzum#me

## Python preferences

Use Python 3.12+.

Use a standard `src/` layout:

src/dbpedians/
  __init__.py
  __main__.py
  cli.py
  registry.py
  crawler.py
  rdfio.py
  validator.py
  report.py

Preferred libraries:

- `rdflib` for RDF parsing/serialization
- `httpx` for HTTP fetching
- `typer` for CLI commands
- `rich` for readable CLI output
- `pytest` for tests

Use type hints.

Keep network fetching separated from parsing and validation so tests can use local fixtures without requiring internet.

## CLI shape

Implement this first:

python -m dbpedians crawl --registry profiles.tsv --out build --limit 10

Also support defaults:

python -m dbpedians crawl

Default registry:

profiles.tsv

Default output directory:

build/

Expected generated files for the first implementation:

build/profiles.nt
build/crawl-report.json
build/summary.md

Later we can add `.gz`, SHACL, Databus metadata, GitHub releases, and scheduled GitHub Actions.

## Development commands

The project should support:

python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m dbpedians crawl --limit 10
pytest

## First task

Implement a minimal but working version.

Do not over-engineer.

Do not add GitHub Actions yet unless explicitly asked.

Create or update:

- `pyproject.toml`
- `profiles.tsv`
- `src/dbpedians/...`
- `tests/...`
- `.gitignore`
- `README.md`

The first working result should be able to crawl `https://kurzum.github.io/profile.jsonld`, parse it as RDF, check whether the required DBpedians `owl:sameAs` exists, and write:

- `build/profiles.nt`
- `build/crawl-report.json`
- `build/summary.md`
EOF
