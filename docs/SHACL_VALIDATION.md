# SHACL Validation

Milestone 4. Closed-world checks on the RDF data graph built in M3.

| | File |
|---|---|
| Shapes graph | `shacl/insuregraph-shapes.ttl` |
| Fixtures | `shacl/fixtures/valid.ttl`, `policy_invalid.ttl`, `entities_invalid.ttl` |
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

## 6. Customer, Product, Claim and Beneficiary shapes (M4b)

The same building blocks as the Policy shape, plus a few new ones:

| Term | Meaning | Used for |
|---|---|---|
| `sh:minLength` | Lexical form has at least n characters | names, city, occupation are not empty |
| `sh:minExclusive` | Strictly greater than | `allocationPct > 0` |
| `sh:lessThanOrEquals` | Compares **two properties of the same focus node** | `paidAmount ≤ requestedAmount` |
| `sh:hasValue` | A specific value must be present | `claimStatus "PAID"` |
| `sh:xone` | The focus node conforms to **exactly one** of a list of shapes | ADR-0001 §2 payment rule |
| `sh:sparql` | A SPARQL `SELECT`; every row returned is a result | cross-entity rules below |

### 6a. Logical constraint: the payment rule without SPARQL

```turtle
igsh:ClaimPaymentRule sh:targetClass ig:Claim ;
    sh:xone ( igsh:PaidClaim igsh:UnpaidClaim ) .
igsh:PaidClaim   = status "PAID"            and paidAmount > 0
igsh:UnpaidClaim = status in (other four)   and paidAmount ≤ 0
```

The result points at the claim (`sh:value` = the focus node) and has no path. The two shapes can
never both match, so `sh:or` would behave the same. `sh:xone` states that they are mutually
exclusive.

### 6b. SHACL-SPARQL: rules that need other nodes or aggregates

Core SHACL looks at one focus node and its own values. These rules need the **policyholder's**
birth date, the **policy's** issue date, or a **sum over designations**, so they are SPARQL
queries with `$this` pre-bound to the focus node. The query returns `?path` and `?value`, and
these become `sh:resultPath` and `sh:value`. `{?var}` in `sh:message` is filled from the row.

| Shape | Rule | Severity |
|---|---|---|
| `igsh:PolicyholderAdultRule` | completed years between `dateOfBirth` and `issueDate` ≥ 18 (ADR-0001 §3; 29 Feb reached on 1 Mar) | Violation |
| `igsh:ClaimAfterIssueRule` | `submittedDate ≥ madeUnder/issueDate` | Violation |
| `igsh:AllocationTotalRule` | `|Σ allocationPct − 100| ≤ 0.01` per policy (sub-select with `GROUP BY $this`) | Violation |
| `igsh:BeneficiaryNameRule` | `beneficiaryName = firstName + " " + lastName` of the designated person | Warning |
| `igsh:BeneficiaryIsInsuredRule` | designated person ≠ the insured of the same policy | Warning |

The age rule is the plain-language rule written as SPARQL:

```sparql
BIND (YEAR(?issued) - YEAR(?dob)
      - IF(MONTH(?issued) < MONTH(?dob)
           || (MONTH(?issued) = MONTH(?dob) && DAY(?issued) < DAY(?dob)), 1, 0) AS ?age)
FILTER (?age < 18)
```

`entities_invalid.ttl` has boundary cases that must **not** fire: an owner who turns 18 on the
issue date, and a 29 February birthday on 1 March of a non-leap year.

### 6c. Things learned the hard way

- **A SPARQL rule that never fires passes every test that uses valid data.** Each rule has a
  fixture that must trigger it and a boundary that must not. Mutation runs (a naive year
  difference, an off-by-one on the birthday, a missing `ABS`, a typo `ig:issueDat`) are all
  caught.
- **Terms inside SPARQL text are invisible to RDF tooling.** A typo silently matches nothing.
  A test scans every `sh:select` for `ig:` terms and checks them against the ontology.
- **rdflib 7.6 quirk:** a bare `FILTER(false)` does not filter, while `FILTER(1 = 2)` does. Our
  rules use real comparisons only. This is another reason to test rules in both directions.
- **Performance.** pySHACL runs a SPARQL constraint once per focus node and passes rdflib the
  query *text*, which rdflib parses again every time. That cost 14.8 s on the full graph.
  `PreparedQueryGraph` parses each distinct query once: 0.97 s, identical results (tested).
  At larger scale, a store-backed engine (Jena, RDF4J, a triplestore's SHACL) would be the
  next step.

## 7. Parity with the quality gate

Every profiling check is either re-checked on the RDF graph or deliberately left to the source
contract. `PARITY` in `tests/test_shacl.py` is the executable version of this table.

| Profiling check | SHACL |
|---|---|
| required_value, id_format, date_format, decimal_format, integer_format, boolean_format, vocabulary, negative_amount | property shapes (`minCount`, `pattern`, `datatype`, `in`, `minInclusive`) |
| foreign_key | `sh:class` on every link |
| paid_exceeds_requested | `sh:lessThanOrEquals` |
| claim_payment_status | `igsh:ClaimPaymentRule` (`sh:xone`) |
| allocation_range / allocation_total | `igsh:Beneficiary-allocationPct` / `igsh:AllocationTotalRule` |
| policy_without_beneficiary | `igsh:Policy-beneficiary` (Warning) |
| future_date | `sh:maxInclusive "2026-12-31"` on the three dates |
| claim_before_issue, minor_policyholder | SPARQL rules |
| beneficiary_name_mismatch, beneficiary_is_insured | SPARQL rules (Warning) |
| header, whitespace, decimal_precision | **source contract only** (CSV lexical rules) |
| duplicate_key | **by construction**: one IRI per business key |

On the real data both layers report the same thing: no errors, and the two
`beneficiary_is_insured` warnings (BEN00490, BEN00510).

## 8. Reports (M4c)

`insuregraph rdf validate --report-dir reports` writes:

- `reports/shacl_validation_report.json`: the machine contract (`schema_version` 1). It holds
  conformance, input paths with SHA-256, counts by severity, results grouped by shape and by
  entity, and every result.
- `reports/shacl_validation_report.md`: the same data for people. The results table is capped
  at 200 rows; the JSON always has all of them.

There are no timestamps; inputs are identified by SHA-256. The data hash equals the one in
`reports/rdf_build_summary.md`. Without `--report-dir` nothing is written, so validating a
fixture never overwrites the committed real-data report.

## 9. M12 link shapes (`shacl/insuregraph-link-shapes.ttl`)

The M12 links are derived, so they are validated as their own layer:
`insuregraph rdf links --report-dir reports` writes them as RDF
(`build/rdf/insuregraph-links.ttl`, from the same offline rows the Neo4j loaders use) and runs
the link shapes on **data graph ∪ links graph ∪ ontology**. The M4 shapes and their report are
unchanged: the data graph alone has no links, so a "one wording per policy" rule could not live
in `PolicyShape`.

| Shape | Rule | Source |
|---|---|---|
| `Policy-governedBy` | exactly one `doc:governedBy`, to a `doc:DocumentVersion` | ADR-0002 coverage rule |
| `Policy-governedInForce` (SPARQL) | the issue date lies within the version's effective dates | ADR-0002 |
| `DocumentVersion-*` | one `effectiveFrom` date, at most one `effectiveTo`, applies to ≥ 1 product | Catalog |
| `Clause-clauseKey` | one key of the form `DOC@version#CLAUSE` | M8b |
| `Clause-linksPointAtDomainClasses` (SPARQL) | `defines`/`excludes`/`mentions` values are domain classes | Ontology 1.2.0 (annotation properties) |

**Result (2026-12-13):** 1,052 link triples (430 `governedBy`, 120 clause → concept, 180 clause
→ product): **conforms, 0 violations, 0 warnings** (`reports/link_validation_report.md`).
Tests show that each shape catches its defect: two wordings, none, a wording not yet in force
(`POL00333` → v2), and a link to a product instead of a class.

Two details learned on the way: the SHACL spec forbids `VALUES` inside a SPARQL constraint
(pySHACL refuses it; `FILTER (?p IN (…))` does the same job), and the clause IRI percent-encodes
the `#` of the clause key, which would otherwise end the IRI's path.
