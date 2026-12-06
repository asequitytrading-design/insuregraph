# InsureGraph Lab 02 – corrected ontology baseline

Open `ontology/insuregraph.owl` in Protégé. The Turtle file is the same ontology in a readable serialization.

## What should be visible in Protégé
- Named classes with `rdfs:label` and explanatory `rdfs:comment` annotations.
- Object properties with explicit domain and range.
- Inverse pairs: `ownedBy`/`owns`, `covers`/`insuredUnder`, `issuedAs`/`hasPolicy`, `designates`/`beneficiaryOf`, and `hasClaim`/`madeUnder`.
- Functional datatype properties: `policyId`, `policyStatus`, `issueDate`, `productId`, `claimId`, and `beneficiaryName`.

## Important modelling notes
- Identifiers such as policyId, productId and claimId are strings because they are identifiers, not quantities; alphanumeric values and leading zeros must be preserved.
- OWL Functional means at most one value per subject. It does not enforce global uniqueness across all individuals. Use SHACL or database constraints for uniqueness.
- `policyStatus` is functional only for a current-state snapshot. For history, model policy status changes as events rather than multiple values on the same Policy individual.
- `owns` and `ownedBy` are inverse relationships, not two independent facts. HermiT can infer the reverse assertion after one direction is asserted.
- Domains and ranges are OWL inference axioms, not SQL-style validation constraints.
- No sample individuals are included; keep instance data separate from the schema for this lab.

## Validation
1. Open the OWL file in Protégé.
2. Select a class and inspect Annotations for its comment.
3. Select `policyId` under Data properties: its Characteristics should show Functional; domain Policy; range xsd:string.
4. Select `ownedBy` under Object properties: its Inverse Of should show `owns`; domain Policy; range Policyholder.
5. Start HermiT. With no individuals/assertions, the ontology should be consistent.
