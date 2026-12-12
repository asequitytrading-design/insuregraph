// id: GQ-011
// question: Which claims are under review?
// definition: Claims with claim_status UNDER_REVIEW, with the policy they are made under.
// params: {"status": "UNDER_REVIEW"}
// concepts: property filter, incoming relationship
MATCH (p:Policy)-[:HAS_CLAIM]->(cl:Claim {claim_status: $status})
RETURN cl.claim_id AS claim_id, p.policy_id AS policy_id, cl.submitted_date AS submitted_date
ORDER BY claim_id
