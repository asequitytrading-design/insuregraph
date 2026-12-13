# Ontology-to-Data Mapping

Milestone 2. Built from the **actual** ontology file — no class or property names are assumed.

| Source of truth | File | Check |
|---|---|---|
| Ontology | `ontology/insuregraph.owl` (RDF/XML); `insuregraph.owl.ttl` is the same graph | `test_owl_and_turtle_files_are_the_same_graph` |
| Ontology inventory | `reports/ontology_inventory.md` (generated) | `insuregraph ontology inventory` |
| Column-level mapping (machine-readable) | `ontology/mapping/source_to_ontology.csv` | `insuregraph ontology mapping` |
| Data contract | `insuregraph.profiling.SPECS`, `insuregraph.domain.models` | mapping must cover every column exactly once |

## 1. What the ontology contains

- **IRI / namespace:** `https://example.org/insuregraph/ontology#` (no `owl:versionIRI`, no
  imports). `example.org` is a reserved example domain — fine for learning.
- **Version 1.0.0 (as received):** 180 triples · 16 classes · 13 object · 9 datatype properties.
  Archived unchanged in `ontology/archive/v1.0.0/`.
- **Version 1.1.0 (M3a, decision D4):** 280 triples · 16 classes · 14 object · 28 datatype
  properties; `owl:versionInfo "1.1.0"`. Additions only — see §5a. Archived in
  `ontology/archive/v1.1.0/`.
- **Version 1.2.0 (current, M12a, learner decision 2026-12-13):** 530 triples · 65 classes ·
  24 object · 32 datatype · 3 annotation properties. Adds the document module (`doc:`
  namespace) and the 34 concepts of the M11 vocabulary — see §8.
- **Axiom style:** `rdfs:subClassOf`, `rdfs:domain`, `rdfs:range`, `owl:inverseOf`,
  `owl:FunctionalProperty`, labels and comments on every term. **No** restrictions, disjointness,
  equivalences or individuals.

```mermaid
classDiagram
  class Customer
  class PolicyParty
  PolicyParty <|-- Policyholder
  PolicyParty <|-- Insured
  class Beneficiary
  InsuranceProduct <|-- LifeInsuranceProduct
  InsuranceProduct <|-- CriticalIllnessProduct
  InsuranceProduct <|-- DisabilityInsuranceProduct
  PolicyProvision <|-- Rider
  DisabilityDefinition <|-- OwnOccupation
  DisabilityDefinition <|-- AnyOccupation
  Policy --> Policyholder : ownedBy / owns
  Policy --> Insured : covers / insuredUnder
  Policy --> InsuranceProduct : issuedAs / hasPolicy
  Policy --> Claim : hasClaim / madeUnder
  Policy --> Beneficiary : designates / beneficiaryOf
  Claim --> PolicyProvision : assessedAgainst
  Rider --> Policy : extendsCoverageOf
  DisabilityInsuranceProduct --> DisabilityDefinition : hasDisabilityDefinition
```

In 1.0.0 (diagram above) **`Customer` has no edges**: nothing connects a customer to the
policyholder, insured or beneficiary roles. 1.1.0 adds `Beneficiary --> Customer :
designatedPerson` (D2); Policyholder/Insured roles stay inferred from `ownedBy`/`covers` (D1).

## 2. OWL is not a database schema

| | Database schema / SHACL | OWL ontology |
|---|---|---|
| World assumption | Closed: what is not stated is false/missing | **Open**: what is not stated is *unknown* |
| `rdfs:domain` / `rdfs:range` | Constraint: wrong type → reject | **Inference**: subject/object are *concluded* to have that type |
| Missing required value | Violation | Not an error (could exist elsewhere) |
| `owl:FunctionalProperty` | — | At most one value; two different values make the data **inconsistent** (or, for object properties, the two objects are inferred to be the same individual) |
| Uniqueness of IDs across records | Unique constraint | Not expressible by Functional; needs SHACL / DB constraint |

Demonstrated with the OWL-RL reasoner in `tests/test_ontology.py`:

1. Asserting only `POL00001 ownedBy CUST0074` makes the reasoner conclude that `CUST0074` is a
   `Policyholder` (and a `PolicyParty`), that `POL00001` is a `Policy`, and that
   `CUST0074 owns POL00001`.
2. Using `:policyId` on a claim makes the reasoner conclude **the claim is a Policy** — so
   `claims.policy_id` must map to the object property `:madeUnder`.
3. A `Policy` without `issueDate` raises no error in OWL. Required-ness is SHACL's job (M4).

## 3. Entity mapping

| CSV | Neo4j (current plan) | OWL | Status |
|---|---|---|---|
| `customers` | `(:Customer)` | `:Customer` | mapped; roles **inferred** from `ownedBy`/`covers` (D1) |
| `products` | `(:Product)` | `:InsuranceProduct` + subclass by `product_type` | mapped; label name differs |
| `policies` | `(:Policy)` | `:Policy` | mapped |
| `claims` | `(:Claim)` | `:Claim` | mapped |
| `beneficiaries` | `(:Beneficiary)` | `:Beneficiary` | mapped as **designation record** — decision D2 |

`product_type` → class: `LIFE` → `:LifeInsuranceProduct`, `CRITICAL_ILLNESS` →
`:CriticalIllnessProduct`, `DISABILITY` → `:DisabilityInsuranceProduct`.

## 4. Relationship mapping (direction matters)

| CSV column | Neo4j edge | OWL property (as asserted) | Inverse in OWL | Note |
|---|---|---|---|---|
| `policies.product_id` | `(Policy)-[:ISSUED_AS]->(Product)` | `:issuedAs` | `:hasPolicy` | same direction |
| `policies.policyholder_customer_id` | `(Policy)-[:OWNED_BY]->(Customer)` | `:ownedBy` | `:owns` | range ⇒ `Policyholder` |
| `policies.insured_customer_id` | `(Policy)-[:COVERS]->(Customer)` | `:covers` | `:insuredUnder` | range ⇒ `Insured` |
| `claims.policy_id` | `(Policy)-[:HAS_CLAIM]->(Claim)` | `:madeUnder` (Claim → Policy) | `:hasClaim` | Neo4j stores the inverse direction |
| `beneficiaries.policy_id` | `(Policy)-[:DESIGNATES]->(Beneficiary)` | `:beneficiaryOf` | `:designates` | Neo4j stores the inverse direction |
| `beneficiaries.customer_id` | *(proposed)* `(Beneficiary)-[:IS_PERSON]->(Customer)` | **gap** (`designatedPerson` proposed) | — | D2 |

A Neo4j edge in the inverse direction is fine: the OWL inverse axioms make both directions
equivalent, so the RDF export can assert either one.

## 5. Column coverage

From `insuregraph ontology mapping`:

| Table | 1.0.0 mapped / gap / excl. | 1.1.0 mapped / gap / excl. |
|---|---:|---:|
| customers | 0 / 11 / 2 | 11 / 0 / 2 |
| products | 4 / 0 / 0 | 4 / 0 / 0 |
| policies | 7 / 2 / 0 | 9 / 0 / 0 |
| claims | 4 / 4 / 0 | 8 / 0 / 0 |
| beneficiaries | 2 / 4 / 0 | 6 / 0 / 0 |
| **total** | **17 / 21 / 2** | **38 / 0 / 2** |

Gap columns in 1.0.0 (all filled by 1.1.0):

- **customers:** `customerId`, `firstName`, `lastName`, `dateOfBirth`, `city`, `state`,
  `country`, `occupation`, `annualIncome`, `customerStatus`, `consentMarketing`
- **policies:** `annualPremium`, `currency`
- **claims:** `claimType`, `claimStatus`, `submittedDate`, `currency`
- **beneficiaries:** `beneficiaryId`, `relationshipToInsured`, `allocationPct`, `designatedPerson`

Several gaps block planned SHACL rules: `dateOfBirth` (policyholder ≥ 18), `submittedDate`
(claim date window), `claimStatus` (payment semantics), `allocationPct` (sum to 100).

### 5a. Ontology 1.1.0 additions (M3a)

The change is a reviewable file, `ontology/changes/v1.1.0-additions.ttl`. The current files are
regenerated from it: `insuregraph ontology release` (or `--check`). Tests prove
`insuregraph.owl.ttl == archive/v1.0.0 + additions` byte for byte, and that `.owl` and `.ttl`
are the same graph.

- **20 new properties** for the 21 gap rows (19 datatype + `designatedPerson`).
- **`:currency` has no `rdfs:domain`.** It is shared by Policy and Claim. Any single domain
  would make the reasoner re-type the other; no domain makes no class claim at all. (A
  `owl:unionOf` domain is the alternative — more precise, but adds a blank-node class
  expression for no validation benefit; SHACL checks where currency is required.)
- **No new `owl:FunctionalProperty` axioms.** Single-valuedness of IDs, birth date, status and
  allocation is checked in SHACL with `sh:maxCount 1` (M4). The six functional properties of
  1.0.0 are unchanged.
- **`:designatedPerson`** (Beneficiary → Customer): the reasoner infers the target is a
  `Customer`; the designation itself stays a `Beneficiary`, never a `Customer` (tested).
- No existing term is changed (tested: every subject in the additions file is new).

Learner check: open `ontology/insuregraph.owl` in Protégé and run HermiT — expect consistent,
no unsatisfiable classes.

Excluded: `customers.email`, `customers.phone` — not needed for graph semantics or validation
(data minimisation). They remain available in the Neo4j load if wanted.

## 6. Decisions

| # | Question | Evidence | Recommendation | Status |
|---|---|---|---|---|
| D1 | Customer vs Policyholder/Insured roles | Ontology has role classes but no Customer link; `ownedBy`/`covers` ranges infer roles | Keep `Customer` individuals; link with `:ownedBy`/`:covers`; let the reasoner infer `Policyholder`/`Insured`. Per-policy role facts live on the edge. Revisit participation nodes when roles need attributes (dates, guardian) | **Adopted** (2026-12-10) |
| D2 | Is `Beneficiary` a person or a designation? | 160 of 278 beneficiary persons appear on several policies with different allocations/relationships | Model `:Beneficiary` individuals as **designation records** (one per `beneficiary_id`), linked to the person via a new `designatedPerson` property. Ontology comment says "person or entity designated" — consider renaming to `BeneficiaryDesignation` in a later ontology version | **Adopted** (2026-12-10) |
| D3 | Product categories: subclasses or values? | Subclasses already exist | Subclass typing from `product_type` | **Adopted** (matches ontology) |
| D4 | How to fill the 21 gaps | SHACL needs ≥ 4 of them | Extend the ontology with the missing datatype/object properties at the start of M3 — backup first, learner approval, versioned (`owl:versionInfo`) | **Done** — ontology 1.1.0 (M3a), §5a |
| D5 | IRI pattern for data individuals | Ontology namespace is for terms only | `https://example.org/insuregraph/data/<type>/<id>`, e.g. `…/data/policy/POL00001` | **Adopted** (2026-12-10) |
| D6 | Contact data in RDF | Not used by any rule or question | Exclude `email`, `phone` from RDF | **Adopted** (2026-12-10) |
| D7 | Where constraints live | — | OWL: meaning + inference; SHACL: required fields, datatypes, cardinality, cross-entity rules; Pydantic/profiling: source contract; Neo4j: uniqueness constraints | **Adopted** |

## 7. Other mismatches found

- `data/reference/taxonomy.csv` uses `PolicyPartyRole`; the ontology uses `PolicyParty`.
  The taxonomy places `Beneficiary` at top level; so does the ontology, but the taxonomy calls
  it a "person or entity", supporting the tension in D2. Treat the ontology as authoritative.
- `labs/lab02/mapping/ontology-to-neo4j.csv` described the Lab 01 graph; superseded by §3–4.
- `:hasDisabilityDefinition` has range `:DisabilityDefinition` (a class), but linking
  `PR_DIS_OWN` → own-occupation needs an **individual** of `:OwnOccupation`. Defer to M7/M12,
  where the definition comes from the policy wording.
- `:PolicyProvision`, `:Rider`, `:assessedAgainst`, `:extendsCoverageOf` have no structured
  data — they are anchors for the document side.

## 8. Document, link and provenance concepts (ontology 1.2.0, M12a)

§8 was a gap analysis until M12a. The learner approved the extension as written on 2026-12-13
(`ontology/changes/v1.2.0-additions.ttl`, applied to the archived 1.1.0, additions only).

### 8a. Document module: a separate namespace

Document terms live in `https://example.org/insuregraph/ontology/doc#` (`doc:`), apart from the
domain terms, as this section recommended. They ship in the same release file, so the release
tooling and its byte-for-byte tests are unchanged; the namespace can become its own file later.

| Term | Kind | Neo4j (M8b/M9/M12) | Purpose |
|---|---|---|---|
| `doc:Document`, `doc:DocumentVersion`, `doc:Section`, `doc:Clause`, `doc:Table`, `doc:Chunk` | class | `:Document`, `:DocumentVersion`, `:Section`, `:Clause`, `:Table`, `:Chunk` | Structure and citation units |
| `doc:ExtractionRun` | class (`prov:Activity`) | relationship properties `run_id`, `methods` | The M11 run that produced a link |
| `doc:hasVersion`, `doc:hasSection`, `doc:containsClause`, `doc:hasTable`, `doc:supersedes` | object property | `HAS_VERSION`, `HAS_SECTION`, `CONTAINS_CLAUSE`, `HAS_TABLE`, `SUPERSEDES` | Document structure |
| `doc:fromClause` | object property (`prov:wasDerivedFrom`) | `FROM_CLAUSE` | Chunk provenance |
| `doc:effectiveFrom`, `doc:effectiveTo`, `doc:clauseKey` | datatype property | node properties | Version validity, clause identity |
| `doc:appliesTo` | object property → `:InsuranceProduct` | `APPLIES_TO` | Document version or clause → product |
| `doc:governedBy` | object property `:Policy` → `doc:DocumentVersion` | `GOVERNED_BY` (M12b) | Wording in force at the issue date; from the catalog, never a model (ADR-0002) |
| `doc:defines`, `doc:excludes`, `doc:mentions` | **annotation** property | `DEFINES`, `EXCLUDES`, `MENTIONS` (M12c) | Clause → concept class |

**Why annotation properties for clause → concept.** Concepts are classes. An object property
would make each one also an individual (OWL 2 punning): legal, but a statement about the
individual says nothing about the class, which misleads (the same problem as
`:hasDisabilityDefinition` in §7). Annotation properties are plainly metadata and are ignored by
a reasoner. A test checks that no object property points at a domain concept class.

**PROV-O is reused, not imported.** `prov:Activity`, `prov:Entity`, `prov:wasDerivedFrom`,
`prov:wasGeneratedBy` and `prov:generatedAtTime` are declared by IRI, with no `owl:imports`, so
reasoning needs no network. Per-link provenance (methods, confidence, run, time) lives on Neo4j
relationships; its RDF form would need RDF-star and is not built.

### 8b. Domain concepts from the documents

The 34 `proposed:` concepts of the M7 gold and M11 vocabulary became domain classes. The gold now
uses plain class names (the corpus validator requires it: a proposed name must not exist).

```
PolicyProvision ─ Benefit (new) ─ DeathBenefit, LumpSumBenefit, MonthlyBenefit, RehabilitationBenefit,
                │                  TerminalIllnessBenefit, Bonus, SurrenderValue
                ├ BenefitSchedule
                ├ ContractPeriod (new) ─ WaitingPeriod, SurvivalPeriod, GracePeriod, PolicyTerm
                └ PolicyCondition (new) ─ EntryAge, Revival
DisabilityDefinition ─ + TotalDisability, PartialDisability, RecurringDisability
DisabilityAssessmentCriterion (new) ─ MaterialAndSubstantialDuties, ReasonablySuitedOccupation, MonthlyIncome
MedicalCondition (new) ─ Sickness, Injury, CriticalIllness, EarlyStageCancer, CongenitalCondition,
                          MentalHealthCondition, PreExistingCondition, CoveredCondition
Hazard (new) ─ Suicide, SelfInjury, SubstanceMisuse, WarRisk, HazardousActivity
ClaimStatus (new)
```

Judgment calls, approved as written: `SelfInjury` is a hazard (a deliberate act named in
exclusions), not an injury; `EarlyStageCancer` is a medical condition, not a critical illness
(often paid partially or excluded); medical conditions and hazards are not provisions (a clause
*excludes* a hazard). No disjointness axioms, as in 1.1.0.

### 8c. What changed with the release

- The release builder replaces `owl:versionInfo` when an additions file declares one: the
  version is metadata, so a release has exactly one label.
- `insuregraph ontology release` now builds `archive/v1.1.0` + `changes/v1.2.0-additions.ttl`.
  Tests still prove that the archived 1.1.0 is 1.0.0 + its additions.
- M11's saved extractions say `proposed:X`; resolution reads them as `X` once the ontology has
  it. The committed M11 reports keep the old names as recorded.
