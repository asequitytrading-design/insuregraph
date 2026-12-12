// id: GQ-006
// question: Who are the beneficiaries and their allocations for policy POL00001?
// definition: Each DESIGNATES designation with the designated customer (IS_PERSON) and its
//             allocation in basis points (10000 = 100%).
// params: {"policy_id": "POL00001"}
// concepts: two-hop traversal through the designation record (D2)
MATCH (p:Policy {policy_id: $policy_id})-[:DESIGNATES]->(b:Beneficiary)-[:IS_PERSON]->(c:Customer)
RETURN b.beneficiary_id AS beneficiary_id, c.customer_id AS customer_id,
       b.beneficiary_name AS beneficiary_name,
       b.relationship_to_insured AS relationship_to_insured, b.allocation_bp AS allocation_bp
ORDER BY beneficiary_id
