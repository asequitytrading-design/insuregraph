# RDF Data Graph

Milestone 3b. How the validated CSV records become an RDF data graph.

```mermaid
flowchart LR
  CSV["data/raw/*.csv<br/>(v1.1.0)"] --> GATE["Quality gate<br/>contract + dataset rules"]
  GATE -- "Dataset<br/>(typed records)" --> B["rdf.builder.build_graph"]
  MAP["source_to_ontology.csv"] --> B
  ONT["ontology 1.1.0<br/>(inventory)"] -- "re-validate mapping" --> B
  B --> TTL["build/rdf/insuregraph-data.ttl<br/>(git-ignored)"]
  B --> REP["reports/rdf_build_summary.md<br/>(committed, holds SHA-256)"]
  TTL -. "M4" .-> SHACL["SHACL shapes"]
  ONT -. "optional" .-> REASON["OWL-RL reasoner"]
  TTL -. "optional" .-> REASON
```

Run it: `insuregraph rdf build`. If the data fails the quality gate, nothing is written (exit 1).

## 1. TBox and ABox are kept apart

| | TBox (terms) | ABox (facts) |
|---|---|---|
| File | `ontology/insuregraph.owl` | `build/rdf/insuregraph-data.ttl` |
| Namespace | `https://example.org/insuregraph/ontology#` (`ig:`) | `https://example.org/insuregraph/data/` |
| Example | `ig:ownedBy rdfs:range ig:Policyholder` | `policy:POL00001 ig:ownedBy customer:CUST0074` |

The data graph does not copy the ontology in. A reasoner or SHACL engine loads both together
when it needs them.

## 2. IRIs (decision D5)

`https://example.org/insuregraph/data/<type>/<id>`, where `<type>` is `customer`, `product`,
`policy`, `claim` or `beneficiary`. Turtle prefixes make the output readable:
`policy:POL00001`. IDs must match `^[A-Za-z0-9_-]+$`, otherwise the build stops. The business
ID is also stored as a string literal (`ig:policyId "POL00001"`), so it is not lost if IRIs
ever change.

## 3. Literals

| Python value (from the contract) | RDF literal | Turtle |
|---|---|---|
| `str`, enum | plain string (RDF 1.1: same as `xsd:string`) | `"Child"` |
| `datetime.date` | `xsd:date` | `"2017-01-05"^^xsd:date` |
| `Decimal` | `xsd:decimal`, lexical form kept | `53.69`, `100.00` |
| `int` | `xsd:integer` | `1200000` |
| `bool` | `xsd:boolean` | `true` |

`to_literal` checks every value against the mapping's `xsd_datatype` and raises on a mismatch.
For example, a float is never accepted as money, and `True` is never accepted as an integer.
In Turtle, a bare `53.69` *is* an `xsd:decimal`, while `53.69e0` would be a double.

## 4. What is stored and what is not

- **Stored:** one individual per record, its asserted class, the mapped properties, and edges
  in the direction of the mapped OWL property (`claim ig:madeUnder policy`).
- **Not stored, inferred instead:** `ig:Policyholder` / `ig:Insured` roles (D1) and inverse
  edges (`ig:hasClaim`, `ig:owns`, …). `test_reasoner_infers_roles_and_finds_no_contradiction`
  shows OWL-RL deriving exactly the policyholders and insureds in `policies.csv`.
- **Excluded:** email and phone (D6).
- **Products** get both `ig:InsuranceProduct` and their subclass, so tools that do not reason,
  like plain SPARQL or SHACL without inference, still find them as products.

## 5. Provenance (PROV-O)

```turtle
customer:CUST0001 prov:wasDerivedFrom src:customers.csv .
src:customers.csv a prov:Entity ; rdfs:label "customers.csv" ; dcterms:isPartOf <…/data/dataset/1.1.0> .
<…/data/dataset/1.1.0> a prov:Entity ; dcterms:hasVersion "1.1.0" .
```

The provenance stops at file level. The document side (M7+) will add finer provenance: page,
section and clause.

## 6. Triple count arithmetic (15,688)

| Table | Rows | Triples per row | Total |
|---|---:|---|---:|
| customers | 350 | 11 mapped + type + provenance = 13 | 4,550 |
| products | 6 | 4 mapped (incl. subclass type) + type + provenance = 6 | 36 |
| policies | 430 | 9 + 2 = 11 | 4,730 |
| claims | 189 | 8 + 2 = 10 | 1,890 |
| beneficiaries | 558 | 6 + 2 = 8 | 4,464 |
| provenance nodes | 1 dataset × 3, 5 files × 3 | | 18 |
| **total** | | | **15,688** |

## 7. Determinism

rdflib's Turtle serializer sorts subjects and predicates, the graph has no blank nodes, and no
timestamps are written. So the same input always gives the same bytes. The committed report
stores the SHA-256 of the Turtle output, and a test rebuilds it in a fresh process and compares.

## 8. Querying it

The report contains a runnable SPARQL traversal (customer → policy → product → claim). To try
your own:

```python
from rdflib import Graph

g = Graph().parse("build/rdf/insuregraph-data.ttl")
for row in g.query("""
    PREFIX ig: <https://example.org/insuregraph/ontology#>
    SELECT ?b ?pct WHERE { ?b ig:beneficiaryOf <https://example.org/insuregraph/data/policy/POL00001> ;
                            ig:allocationPct ?pct }"""):
    print(row)
```
