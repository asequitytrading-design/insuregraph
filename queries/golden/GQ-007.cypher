// id: GQ-007
// question: Do beneficiary allocations for policy POL00001 total 100%?
// definition: Sum of allocation_bp over the policy's designations equals 10000 (exact integers;
//             the profiling tolerance of 0.01% is 1 bp). A policy with no designation sums to 0.
// params: {"policy_id": "POL00001"}
// case: {"policy_id": "POL00012"}
// concepts: OPTIONAL MATCH (keeps the policy even with no designations), aggregation, WITH
MATCH (p:Policy {policy_id: $policy_id})
OPTIONAL MATCH (p)-[:DESIGNATES]->(b:Beneficiary)
WITH p, count(b) AS designations, coalesce(sum(b.allocation_bp), 0) AS total_bp
RETURN p.policy_id AS policy_id, designations, total_bp, abs(total_bp - 10000) <= 1 AS totals_100
