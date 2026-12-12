// id: EX-003
// question: Which customers are connected to CUST0023 through shared policies, up to two policy
//           hops away (policyholder/insured roles only)?
// definition: Customers reachable by an undirected path of 2 to 4 OWNED_BY/COVERS edges.
//             Customer–Policy–Customer is 2 edges; a co-party of a co-party is 4. Returns the
//             minimum number of edges. CUST0001 is policyholder AND insured on both of their
//             policies, so their answer is correctly empty (checked as an extra case).
// params: {"customer_id": "CUST0023"}
// case: {"customer_id": "CUST0001"}
// concepts: variable-length patterns [:A|B*2..4], undirected traversal, min() of path length
MATCH path = (c:Customer {customer_id: $customer_id})-[:OWNED_BY|COVERS*2..4]-(o:Customer)
WHERE o <> c
RETURN o.customer_id AS customer_id, min(length(path)) AS hops
ORDER BY hops, customer_id
