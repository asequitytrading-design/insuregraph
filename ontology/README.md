# Ontology assets

| File | What it is |
|---|---|
| `insuregraph.owl.ttl` | Current ontology (1.2.0), canonical Turtle — the form reviewed in diffs |
| `insuregraph.owl` | Same graph as RDF/XML, for Protégé and other tools |
| `archive/v1.0.0/` | The ontology as received from Protégé (Lab 02), frozen |
| `changes/v1.1.0-additions.ttl` | Reviewed additions that turn 1.0.0 into 1.1.0 |
| `archive/v1.1.0/` | 1.1.0 frozen before the 1.2.0 release (backup) |
| `changes/v1.2.0-additions.ttl` | Reviewed additions that turn 1.1.0 into 1.2.0: the `doc:` module and 34 domain concepts |
| `mapping/source_to_ontology.csv` | Column-level CSV → ontology mapping (checked by `insuregraph ontology mapping`) |

## Changing the ontology

1. Never edit `insuregraph.owl` or `insuregraph.owl.ttl` by hand — tests will fail.
2. Archive the current version in `archive/v<x.y.z>/`, write a new additions file in `changes/`
   and get learner approval. A `owl:versionInfo` in the additions replaces the base's label.
3. Rebuild: `insuregraph ontology release` (check only: `insuregraph ontology release --check`).
4. Run `insuregraph ontology inventory`, `insuregraph ontology mapping` and `pytest`.
5. Open `insuregraph.owl` in Protégé and run HermiT.

If you edit in Protégé instead, save as Turtle and turn the difference into an additions file,
so the change stays reviewable.

Claude must inspect the actual ontology before generating RDF or SHACL terms.
