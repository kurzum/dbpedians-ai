# Working on DBpedians

DBpedians is a reference project for maintaining a knowledge graph. Work in this repository only, not the original `kurzum/dbpedians` repository.

- Read [roadmap #1](https://github.com/kurzum/dbpedians-ai/issues/1), the earliest incomplete milestone issue and its latest comments. Inspect current main, recent changes, open pull requests and applicable instructions before editing.
- Use [README's task-to-path map](README.md#where-to-make-changes) and [CONTRIBUTING.md](CONTRIBUTING.md). [`input/`](input/README.md) is historical, not operative guidance.
- Keep changes small and reviewable. Run the tests and offline fixture build documented in CONTRIBUTING.md from the repository root. Packaging and pipeline tests are under `pipeline/`; root pytest also discovers `linked-data/tests/`. The directory map points to the canonical asset and template sources. Check graph equivalence for structural work, and verify actual rendered pages and HTTP responses when changing deployment.
- Preserve canonical person and vocabulary IRIs, compatibility of existing profiles and contexts, and current checkpoint and release behavior. Preserve the canonical public domain regardless of the hosting provider. Discuss significant changes to identifiers, architecture, infrastructure or public scope before implementing them.
- Preview deployment is scoped to the current roadmap and `dbpedians.dbpedia.org`. Do not deploy from untrusted pull requests or change DNS or production infrastructure. Never commit credentials, raw fetched profiles, private crawl reports or generated build artifacts. Publish only reviewed outputs; full graph dumps belong in Releases.
- Add each newly deployed resource or capability to the diagnostic homepage. Verify its live links and response types; do not present unpublished resources as live.
- Report verification and remaining limitations in the relevant implementation issue. Close only verified work; keep issue #1 as the roadmap.
