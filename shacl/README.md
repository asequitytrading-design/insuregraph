# SHACL shapes

- `insuregraph-shapes.ttl`: the shapes graph (namespace `https://example.org/insuregraph/shapes#`,
  prefix `igsh:`). Currently `igsh:PolicyShape`; Customer, Claim and Beneficiary follow in M4b.
- `fixtures/`: hand-written valid and deliberately invalid data graphs. Each invalid record has
  exactly one defect; the expected results are asserted in `tests/test_shacl.py`.

Validate: `insuregraph rdf validate` (built data) or `insuregraph rdf validate --data shacl/fixtures/policy_invalid.ttl`.

See `docs/SHACL_VALIDATION.md`.
