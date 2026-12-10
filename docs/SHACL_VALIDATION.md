# SHACL Validation

Milestone 4. Closed-world checks on the RDF data graph built in M3.

| | File |
|---|---|
| Shapes graph | `shacl/insuregraph-shapes.ttl` |
| Fixtures | `shacl/fixtures/policy_valid.ttl`, `shacl/fixtures/policy_invalid.ttl` |
| Validator | `src/insuregraph/validation/shacl.py` |
| CLI | `insuregraph rdf validate [--data build/rdf/insuregraph-data.ttl] [--shapes …]` |

```mermaid
flowchart LR
  DATA["data graph<br/>(ABox, M3)"] --> V["pySHACL<br/>inference = none"]
  SHAPES["shapes graph<br/>(separate file)"] --> V
  V --> REP["validation report graph<br/>sh:ValidationResult × n"]
  REP --> PARSED["ShaclResult(severity, focus, path,<br/>component, shape, value, message)"]
```

## 1. Three graphs, three jobs

| Graph | Question it answers | World assumption |
|---|---|---|
| Ontology (OWL) | What do the terms mean, and what follows from the facts? | **Open**: missing means unknown |
| Data (RDF) | What does the source say? | — |
| Shapes (SHACL) | Is the data graph complete and well-formed **as it stands**? | **Closed**: missing means missing |

Two tests show the difference on the same invalid fixture:

- **POL90101 has no `ig:policyId`.** The OWL-RL reasoner finds no contradiction, because the ID
  could exist somewhere else. SHACL reports `sh:MinCountConstraintComponent`.
- **POL90109 is `ig:ownedBy` a product.** OWL uses the range axiom to *conclude* that the
  product is a `ig:Policyholder`, with no error. SHACL's `sh:class ig:Customer` rejects it.

## 2. Building blocks used by `igsh:PolicyShape`

| Term | Meaning | Example in the Policy shape |
|---|---|---|
| `sh:NodeShape` + `sh:targetClass` | Which nodes are checked (*focus nodes*) | every `ig:Policy` |
| `sh:property` / `sh:PropertyShape` | A rule about values reached by a path | `igsh:Policy-issueDate` |
| `sh:path` | Which values: a predicate, or `[ sh:inversePath p ]` to follow an edge backwards | `ig:issueDate`; `^ig:beneficiaryOf` |
| `sh:minCount` / `sh:maxCount` | How many values (cardinality) | exactly one `ig:policyId` |
| `sh:datatype` | Literal datatype | `xsd:date`, `xsd:decimal` |
| `sh:pattern` | Regex on the lexical form | `^POL[0-9]{5}$` |
| `sh:in` | Allowed values (closed list) | `ACTIVE LAPSED MATURED CANCELLED` |
| `sh:minInclusive` / `sh:maxInclusive` | Value range (needs comparable values) | `faceAmount ≥ 0`, `issueDate ≤ 2026-12-31` |
| `sh:class` | The linked node must have this `rdf:type` | owner is an `ig:Customer` |
| `sh:severity` | `sh:Violation` (default), `sh:Warning`, `sh:Info` | no beneficiary → Warning |
| `sh:message` | Human explanation copied into each result | — |

## 3. Reading a validation result

Each `sh:ValidationResult` in the report graph has:

- `sh:focusNode`: the node being checked (`policy:POL90107`)
- `sh:resultPath`: the path that failed (`ig:faceAmount`)
- `sh:value`: the offending value (`-1.00`). It is absent when the value is *missing*.
- `sh:sourceConstraintComponent`: which rule failed (`sh:MinInclusiveConstraintComponent`)
- `sh:sourceShape`: which shape (`igsh:Policy-faceAmount`). This is stable because property
  shapes are named.
- `sh:resultSeverity`, `sh:resultMessage`

`sh:conforms` is false if any result is a Violation. We pass `allow_warnings=True`, so Warnings
are reported but do not fail the graph. pySHACL's default would fail on them; a test shows this.

## 4. Design choices

- **Inference `none`.** We validate what the data graph asserts. With `rdfs`/`owlrl`, a misused
  property could *create* the type a shape then accepts. The builder already asserts what
  shapes need, such as both `ig:InsuranceProduct` and the subclass.
- **Shapes reuse the contract and ADR-0001.** No new business rules are introduced. Money is
  `≥ 0` because the contract says non-negative.
- **The snapshot date is a literal in the shape** (`2026-12-31`). This is simple, but it ties
  the shapes to dataset 1.1.0. A SPARQL-based constraint could read it from the data instead.
  Revisit when the dataset version changes.
- **Every shape term exists in the ontology (tested).** A typo such as `ig:policyID` would
  otherwise make `sh:minCount` fail for every policy. Worse, without `sh:minCount` it would
  silently check nothing.
- **meta-SHACL (tested).** The shapes graph is validated against the SHACL-for-SHACL shapes, so
  a malformed constraint such as `sh:minCount "one"` is caught.

## 5. Invalid fixture: one defect per policy

| Policy | Defect | Constraint component |
|---|---|---|
| POL90101 | no `policyId` | MinCount |
| POL90102 | `policyId "POL1"` | Pattern |
| POL90103 | two statuses | MaxCount |
| POL90104 | status `PENDING` | In |
| POL90105 | `issueDate "2021-05-01"` (plain string) | Datatype **and** MaxInclusive (a string cannot be compared with a date) |
| POL90106 | issued 2027-03-01 | MaxInclusive |
| POL90107 | `faceAmount -1.00` | MinInclusive |
| POL90108 | `faceAmount 1.0e6` (Turtle double) | Datatype |
| POL90109 | owner is a product | Class |
| POL90110 | no beneficiary | MinCount, **Warning** |

## 6. Coming next (M4b)

Customer, Claim and Beneficiary shapes, plus cross-entity rules as SPARQL-based constraints:

- a policyholder is at least 18 on the issue date;
- a claim is not submitted before the policy was issued;
- the claim status and payment amount agree;
- the beneficiary allocations of each policy sum to 100.

Then human-readable and machine-readable reports.
