# SHACL shapes

- `insuregraph-shapes.ttl`: the shapes graph (namespace `https://example.org/insuregraph/shapes#`,
  prefix `igsh:`): Policy, Product, Customer, Claim and Beneficiary shapes, plus SHACL-SPARQL
  rules for cross-entity checks.
- `fixtures/`: `valid.ttl` (one complete example of everything), `policy_invalid.ttl` and
  `entities_invalid.ttl` (one defect per record, plus boundary cases that must not fire).
  Expected results are asserted in `tests/test_shacl.py`. The fixtures were generated once from
  a small script for consistency; the `.ttl` files are the reviewed source.

Validate: `insuregraph rdf validate` (built data) or `insuregraph rdf validate --data shacl/fixtures/policy_invalid.ttl`.

See `docs/SHACL_VALIDATION.md`.
