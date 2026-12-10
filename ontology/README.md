# Ontology assets

| File | What it is |
|---|---|
| `insuregraph.owl.ttl` | Current ontology (1.1.0), canonical Turtle — the form reviewed in diffs |
| `insuregraph.owl` | Same graph as RDF/XML, for Protégé and other tools |
| `archive/v1.0.0/` | The ontology as received from Protégé (Lab 02), frozen |
| `changes/v1.1.0-additions.ttl` | Reviewed additions that turn 1.0.0 into 1.1.0 |
| `mapping/source_to_ontology.csv` | Column-level CSV → ontology mapping (checked by `insuregraph ontology mapping`) |

## Changing the ontology

1. Never edit `insuregraph.owl` or `insuregraph.owl.ttl` by hand — tests will fail.
2. Write a new additions file in `changes/` (or archive the current version first if terms must
   be changed or removed), and get learner approval.
3. Rebuild: `insuregraph ontology release` (check only: `insuregraph ontology release --check`).
4. Run `insuregraph ontology inventory`, `insuregraph ontology mapping` and `pytest`.
5. Open `insuregraph.owl` in Protégé and run HermiT.

If you edit in Protégé instead, save as Turtle and turn the difference into an additions file,
so the change stays reviewable.

Claude must inspect the actual ontology before generating RDF or SHACL terms.
