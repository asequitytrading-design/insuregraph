// id: GQ-014
// question: Which products occur in the portfolio?
// definition: Products with at least one ISSUED_AS policy, with the number of policies.
// params: {}
// concepts: aggregation per group (implicit GROUP BY on the non-aggregated columns)
MATCH (p:Policy)-[:ISSUED_AS]->(pr:Product)
RETURN pr.product_id AS product_id, pr.product_name AS product_name,
       pr.product_type AS product_type, count(p) AS policies
ORDER BY product_id
