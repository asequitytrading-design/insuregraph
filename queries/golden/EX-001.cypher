// id: EX-001
// question: Customer 360 — every role customer CUST0199 plays, with the policy and its claims.
// definition: One row per (role, policy): POLICYHOLDER via OWNED_BY, INSURED via COVERS,
//             BENEFICIARY via IS_PERSON/DESIGNATES; claim IDs of that policy, sorted.
// params: {"customer_id": "CUST0199"}
// concepts: UNION of role patterns, OPTIONAL MATCH, collect() after ORDER BY
MATCH (c:Customer {customer_id: $customer_id})<-[:OWNED_BY]-(p:Policy)
RETURN 'POLICYHOLDER' AS role, p.policy_id AS policy_id,
       COLLECT { MATCH (p)-[:HAS_CLAIM]->(cl:Claim) RETURN cl.claim_id ORDER BY cl.claim_id } AS claim_ids
UNION ALL
MATCH (c:Customer {customer_id: $customer_id})<-[:COVERS]-(p:Policy)
RETURN 'INSURED' AS role, p.policy_id AS policy_id,
       COLLECT { MATCH (p)-[:HAS_CLAIM]->(cl:Claim) RETURN cl.claim_id ORDER BY cl.claim_id } AS claim_ids
UNION ALL
MATCH (c:Customer {customer_id: $customer_id})<-[:IS_PERSON]-(:Beneficiary)<-[:DESIGNATES]-(p:Policy)
RETURN 'BENEFICIARY' AS role, p.policy_id AS policy_id,
       COLLECT { MATCH (p)-[:HAS_CLAIM]->(cl:Claim) RETURN cl.claim_id ORDER BY cl.claim_id } AS claim_ids
