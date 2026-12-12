// id: GQ-013
// question: Which customer records have no policy relationship?
// definition: Customers with no incoming role edge: not a policyholder (OWNED_BY), not insured
//             (COVERS) and not designated as a beneficiary (IS_PERSON). 16 customers. Counting
//             only policyholder/insured roles would give 74; the definition matters.
// params: {}
// concepts: anti-match over several relationship types (| alternatives)
MATCH (c:Customer)
WHERE NOT EXISTS { (c)<-[:OWNED_BY|COVERS|IS_PERSON]-() }
RETURN c.customer_id AS customer_id
ORDER BY customer_id
