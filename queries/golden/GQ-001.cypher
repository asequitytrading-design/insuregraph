// id: GQ-001
// question: Which policies are owned by customer CUST0001?
// definition: Policies with an OWNED_BY edge to the customer (the policyholder role).
// params: {"customer_id": "CUST0001"}
// concepts: MATCH with a direction, property lookup on a constrained key, ORDER BY
MATCH (c:Customer {customer_id: $customer_id})<-[:OWNED_BY]-(p:Policy)-[:ISSUED_AS]->(pr:Product)
RETURN p.policy_id AS policy_id, pr.product_id AS product_id, p.policy_status AS policy_status
ORDER BY policy_id
