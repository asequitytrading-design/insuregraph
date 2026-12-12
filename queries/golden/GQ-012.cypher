// id: GQ-012
// question: Which policies have no claims?
// definition: Policies with no outgoing HAS_CLAIM edge.
// params: {}
// concepts: anti-match with NOT EXISTS { pattern }
MATCH (p:Policy)
WHERE NOT EXISTS { (p)-[:HAS_CLAIM]->(:Claim) }
RETURN p.policy_id AS policy_id
ORDER BY policy_id
