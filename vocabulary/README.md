# Vocabulary

- [dbpedians.ttl](dbpedians.ttl): ontology and DBpedians terms.
- [context.json](context.json): canonical source for the bundled JSON-LD context.
- [shapes.ttl](shapes.ttl): SHACL constraints for the published graph and explicit-focus source permission.

The [Pages vocabulary index](https://dbpedians.dbpedia.org/v/) serves those exact files and generates the ontology and shape documentation from the RDF. The canonical namespace is `https://dbpedians.dbpedia.org/v/dbpedians.ttl#`.

The [canonical JSON-LD context](https://dbpedians.dbpedia.org/v/context.json) is the only supported remote context. The crawler uses the same bundled file without a network request. Replace older context URLs with this one, or use a self-contained inline context; `@import` is not supported. The context does not map `candidateLinks` or coerce the retired email opt-in term. Use `rdfs:seeAlso` for related public links. The crawler still excludes private contact information from the public graph.

Check source JSON-LD expansion with the [fictional profiles](../examples/profiles/) and [source validation code](../pipeline/src/dbpedians/transform/validator.py). The published graph shape checks projected RDF. The proposed source consent shape is intentionally untargeted: select the verified source WebID as its explicit focus node. See the [fictional storage opt-in tests](../test-profiles/consent.tsv) and [proposed notice](../docs/storage-consent.md). Real raw retention remains disabled. Run the [validation tests](../pipeline/tests/test_pages_vocabulary.py) for a generated valid graph and an invalid typed DBpID.
