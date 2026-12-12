// id: GQ-005
// question: What is the status and requested amount of each claim under policy POL00001?
// definition: For each HAS_CLAIM claim: status and requested amount (integer paise; divide by
//             100 for rupees). Also checked on POL00012, because POL00001 has no claims.
// params: {"policy_id": "POL00001"}
// case: {"policy_id": "POL00012"}
// concepts: MATCH, exact integer money
MATCH (p:Policy {policy_id: $policy_id})-[:HAS_CLAIM]->(cl:Claim)
RETURN cl.claim_id AS claim_id, cl.claim_status AS claim_status,
       cl.requested_amount_minor AS requested_amount_minor
ORDER BY claim_id
