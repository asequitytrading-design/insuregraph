// id: GQ-010
// question: Which policies have different policyholder and insured customers?
// definition: Policies whose OWNED_BY and COVERS edges point at different customer nodes.
// params: {}
// concepts: comparing node identity (<>), two relationships from one node
MATCH (holder:Customer)<-[:OWNED_BY]-(p:Policy)-[:COVERS]->(insured:Customer)
WHERE holder <> insured
RETURN p.policy_id AS policy_id, holder.customer_id AS policyholder_id,
       insured.customer_id AS insured_id
ORDER BY policy_id
