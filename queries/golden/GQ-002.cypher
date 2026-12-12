// id: GQ-002
// question: Who is insured under policy POL00001?
// definition: The customer at the end of the policy's COVERS edge (may also be the policyholder).
// params: {"policy_id": "POL00001"}
// concepts: MATCH, comparing two roles on one policy
MATCH (p:Policy {policy_id: $policy_id})-[:COVERS]->(insured:Customer)
MATCH (p)-[:OWNED_BY]->(holder:Customer)
RETURN p.policy_id AS policy_id, insured.customer_id AS insured_id,
       insured.first_name AS first_name, insured.last_name AS last_name,
       insured = holder AS insured_is_policyholder
