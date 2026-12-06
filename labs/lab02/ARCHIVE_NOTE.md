# Lab 02 archive

Copied verbatim from the learner's `~/Downloads/insuregraph_lab02` bundle (2026-12-06).

- The ontology files are canonical at `ontology/` (identical SHA-256), not duplicated here.
- `shacl/insuregraph-shapes.ttl` is a **draft** from Lab 02. It has not been run against an RDF data
  graph yet; Milestone 4 will test it and promote it to `shacl/`.
- `mapping/ontology-to-neo4j.csv` describes the Lab 01 interactive graph (20 nodes), not the
  350-customer dataset. Milestone 2 reconciles it into `docs/ONTOLOGY_MAPPING.md`.
- `neo4j/*.cypher` read `taxonomy_terms.csv` with columns `term,parent`; the repo's
  `data/reference/taxonomy.csv` uses `class_name,parent_class`. Reconcile before reuse.
