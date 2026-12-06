# Ontology-to-Data Mapping — To be completed after OWL inspection

> Do not fill ontology IRIs by guessing. Claude must inspect the actual Protégé file copied into this folder.

| Source entity / field | Candidate ontology term | Datatype | Notes / mapping decision |
|---|---|---|---|
| Customer | Customer | TBD | Inspect actual class IRI |
| Policy | Policy | TBD | Inspect actual class IRI |
| Product | InsuranceProduct subclasses | TBD | Product type may map to subclass |
| Claim | Claim | TBD | Inspect actual class IRI |
| Beneficiary | Beneficiary | TBD | Decide role/entity modelling |
| policies.policy_id | policyId | xsd:string expected | Verify exact property IRI |
| policies.issue_date | issueDate | xsd:date expected | Verify exact property IRI |
| policies.face_amount | faceAmount | xsd:decimal expected | Verify exact property IRI |
| policies.policy_status | policyStatus | xsd:string expected | Verify exact property IRI |

## Questions to resolve

1. Is Customer equivalent to Person, or is it a business/customer record?
2. Are Policyholder and Insured classes of role, or should they be role values on policy-party participation?
3. Is Beneficiary a person, a role, or a designation record?
4. Does the ontology define inverse properties for all important relationships?
5. Are product categories modelled as subclasses or values?
6. Which constraints belong in OWL, SHACL, application validation and Neo4j constraints respectively?

Record each decision with rationale and impact.
