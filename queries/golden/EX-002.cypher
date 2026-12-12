// id: EX-002
// question: Claim traceability — for claim CLM00005, the policy, product, policyholder, insured
//           and the designated beneficiaries.
// definition: One row; beneficiary customer IDs sorted.
// params: {"claim_id": "CLM00005"}
// concepts: fan-out from one node, COLLECT subquery
MATCH (cl:Claim {claim_id: $claim_id})<-[:HAS_CLAIM]-(p:Policy)-[:ISSUED_AS]->(pr:Product)
MATCH (p)-[:OWNED_BY]->(holder:Customer)
MATCH (p)-[:COVERS]->(insured:Customer)
RETURN cl.claim_id AS claim_id, cl.claim_status AS claim_status,
       cl.paid_amount_minor AS paid_amount_minor, p.policy_id AS policy_id,
       pr.product_id AS product_id, holder.customer_id AS policyholder_id,
       insured.customer_id AS insured_id,
       COLLECT { MATCH (p)-[:DESIGNATES]->(:Beneficiary)-[:IS_PERSON]->(bc:Customer)
                 RETURN bc.customer_id ORDER BY bc.customer_id } AS beneficiary_ids
