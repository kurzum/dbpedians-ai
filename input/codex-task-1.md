Implement the first minimal Python version of the DBpedians profile crawler according to AGENTS.md.

Start with a small, working CLI:

python -m dbpedians crawl --registry profiles.tsv --out build --limit 10

Please create the src-layout Python package, pyproject.toml, profiles.tsv if needed, basic tests, .gitignore, and README documentation.

Focus on:

1. TSV registry parsing
2. HTTP fetching with timeout and useful User-Agent
3. RDF parsing with rdflib
4. Basic validation that the parsed graph contains exactly one owl:sameAs to https://dbpedians.dbpedia.org/id/{slug}#me
5. Output files:
   - build/profiles.nt
   - build/crawl-report.json
   - build/summary.md

Keep the code simple and testable. Separate registry parsing, fetching, RDF parsing, validation, and reporting into separate modules.

Do not add GitHub Actions yet.
Do not add Databus publishing yet.
Do not add releases yet.
