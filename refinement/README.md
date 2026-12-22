# Link refinement

[The candidate label rules](rules/candidate-labels.json) describe the existing display labels. In order, a rule matches a hostname and optionally the number of path segments and first segment. Unmatched URLs keep the “Candidate” label. These labels do not establish link ownership or identity and do not change the relation written to RDF.

Update [the input/output examples](examples/candidate-labels.json) alongside a rule, then run `python -m pytest pipeline/tests/test_refinement_examples.py` from the repository root after installing the [development package](../CONTRIBUTING.md). The [transform code](../pipeline/src/dbpedians/transform/export.py) executes the rules and applies the RDF projection.
