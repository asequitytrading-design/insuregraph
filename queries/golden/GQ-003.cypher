// id: GQ-003
// question: Which product is associated with policy POL00001?
// definition: The product at the end of the policy's ISSUED_AS edge.
// params: {"policy_id": "POL00001"}
// concepts: MATCH, one-hop traversal
MATCH (p:Policy {policy_id: $policy_id})-[:ISSUED_AS]->(pr:Product)
RETURN p.policy_id AS policy_id, pr.product_id AS product_id, pr.product_name AS product_name,
       pr.product_type AS product_type
