// id: GQ-004
// question: Which claims were submitted under policy POL00001?
// definition: Claims at the end of the policy's HAS_CLAIM edges. POL00001 has none, so the
//             query is also checked on POL00012 (two claims): an empty answer alone proves little.
// params: {"policy_id": "POL00001"}
// case: {"policy_id": "POL00012"}
// concepts: MATCH, empty results are answers too, ORDER BY
MATCH (p:Policy {policy_id: $policy_id})-[:HAS_CLAIM]->(cl:Claim)
RETURN cl.claim_id AS claim_id, cl.claim_type AS claim_type, cl.submitted_date AS submitted_date
ORDER BY claim_id
