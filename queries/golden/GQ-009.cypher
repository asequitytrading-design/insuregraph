// id: GQ-009
// question: Which customers hold more than one policy?
// definition: Customers who are the policyholder (OWNED_BY) of at least two policies.
// params: {}
// concepts: aggregation with count(), WITH … WHERE to filter on an aggregate (like SQL HAVING)
MATCH (c:Customer)<-[:OWNED_BY]-(p:Policy)
WITH c, count(p) AS policies
WHERE policies > 1
RETURN c.customer_id AS customer_id, policies
ORDER BY policies DESC, customer_id
