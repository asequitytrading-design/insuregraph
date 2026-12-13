// id: LX-001
// question: Which concepts do the clauses of the wording that governs policy POL00333 define,
//           exclude or mention, and under which top-level class does each fall?
// definition: The M12 acceptance traversal Customer → Policy → Product → DocumentVersion →
//             Clause → Concept. Version-aware: only the wording version the policy is
//             GOVERNED_BY (in force at its issue date), not every version of the product. The
//             customer is the insured person (COVERS). Links are the accepted M11 links
//             (both extractors agree); the root is the concept's top class via SUBCLASS_OF*0..
// params: {"policy_id": "POL00333"}
// case: {"policy_id": "POL00199"}
// case: {"policy_id": "POL00242"}
// concepts: long fixed-length path, version filter by a pattern predicate, SUBCLASS_OF*0.. to the root
MATCH (c:Customer)<-[:COVERS]-(p:Policy {policy_id: $policy_id})-[:ISSUED_AS]->(:Product)
      <-[:APPLIES_TO]-(v:DocumentVersion)-[:HAS_SECTION]->(:Section)
      -[:CONTAINS_CLAUSE]->(cl:Clause)-[r:DEFINES|EXCLUDES|MENTIONS]->(k:Concept)
      -[:SUBCLASS_OF*0..]->(top:Concept)
WHERE (p)-[:GOVERNED_BY]->(v) AND NOT (top)-[:SUBCLASS_OF]->(:Concept)
RETURN c.customer_id AS customer_id, v.key AS version, cl.clause_id AS clause_id,
       type(r) AS relation, k.name AS concept, top.name AS root
ORDER BY clause_id, relation, concept, root
