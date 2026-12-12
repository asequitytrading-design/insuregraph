// id: GQ-008
// question: Find active policies for customers in Bengaluru.
// definition: Policies with policy_status ACTIVE whose POLICYHOLDER lives in Bengaluru.
//             ("Customers" is read as the policyholder; the insured is a different role.)
// params: {"city": "Bengaluru", "status": "ACTIVE"}
// concepts: filtering on two nodes' properties in one pattern
MATCH (c:Customer {city: $city})<-[:OWNED_BY]-(p:Policy {policy_status: $status})
RETURN p.policy_id AS policy_id, c.customer_id AS customer_id
ORDER BY policy_id
