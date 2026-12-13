// id: LX-002
// question: Which disability definition applies to policy POL00333?
// definition: Concepts that a clause of the policy's governing wording DEFINES and that are
//             subclasses of DisabilityDefinition (one or more SUBCLASS_OF hops, so the parent
//             class itself is not an answer). This is the question the M10 vector baseline had
//             to refuse: the documents alone do not say which version applies to a policy.
// params: {"policy_id": "POL00333"}
// case: {"policy_id": "POL00199"}
// case: {"policy_id": "POL00036"}
// concepts: GOVERNED_BY as the version filter, SUBCLASS_OF*1.. up to a named class
MATCH (p:Policy {policy_id: $policy_id})-[:GOVERNED_BY]->(v:DocumentVersion)
      -[:HAS_SECTION]->(:Section)-[:CONTAINS_CLAUSE]->(cl:Clause)-[:DEFINES]->(k:Concept)
      -[:SUBCLASS_OF*1..]->(:Concept {name: 'DisabilityDefinition'})
RETURN DISTINCT v.key AS version, cl.clause_id AS clause_id, k.name AS definition
ORDER BY clause_id, definition
