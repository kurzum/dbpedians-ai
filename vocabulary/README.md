# Vocabulary

- [dbpedians.ttl](dbpedians.ttl): ontology and DBpedians terms.
- [context.json](context.json): canonical source for the bundled JSON-LD context.
- [shapes.ttl](shapes.ttl): SHACL constraints for the published graph.

The [Pages vocabulary index](https://dbpedians-gh.dbpedia.io/v/) serves those exact files and generates the ontology and shape documentation from the RDF. The preview host does not change the canonical namespace `https://dbpedians.dbpedia.org/v/dbpedians.ttl#`.

Use the reachable [preview JSON-LD context](https://dbpedians-gh.dbpedia.io/v/context.json) for new profiles. The crawler recognizes that address and the canonical `https://dbpedians.dbpedia.org/v/context.json` without fetching either. The two older context URLs (canonical `/context.json` and `kurzum.github.io/dbpedians/context.json`) are still supported in the crawler with their legacy candidate-link and email-opt-in coercions. Those terms are not part of the current published context. The crawler still omits private contact information from the public graph.

Check source JSON-LD expansion with the [fictional profiles](../examples/profiles/) and [source validation code](../pipeline/src/dbpedians/transform/validator.py). The SHACL shapes check the published graph, not whether an input profile can be fetched or accepted. Run the [validation tests](../pipeline/tests/test_pages_vocabulary.py) for a generated valid graph and an invalid typed DBpID.
