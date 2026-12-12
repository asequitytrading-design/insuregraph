"""Expected answers to the query pack, computed from the validated records — never from Neo4j.

Each function mirrors one ``queries/golden/<ID>.cypher`` file: same parameters, same columns,
same row order. It is written independently of the Cypher (plain Python over the ``Dataset``),
so a wrong query cannot agree with it by sharing a mistake.
"""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Callable
from typing import Any

from insuregraph.graph.model import to_bp, to_minor
from insuregraph.ingestion.readers import Dataset

Rows = list[dict[str, Any]]


def _policy(d: Dataset, policy_id: str):
    return next(p for p in d.policies if p.policy_id == policy_id)


def _customer(d: Dataset, customer_id: str):
    return next(c for c in d.customers if c.customer_id == customer_id)


def gq_001(d: Dataset, customer_id: str) -> Rows:
    return [
        {"policy_id": p.policy_id, "product_id": p.product_id,
         "policy_status": p.policy_status.value}
        for p in sorted(d.policies, key=lambda p: p.policy_id)
        if p.policyholder_customer_id == customer_id
    ]  # fmt: skip


def gq_002(d: Dataset, policy_id: str) -> Rows:
    p = _policy(d, policy_id)
    c = _customer(d, p.insured_customer_id)
    return [{
        "policy_id": p.policy_id, "insured_id": c.customer_id, "first_name": c.first_name,
        "last_name": c.last_name,
        "insured_is_policyholder": p.insured_customer_id == p.policyholder_customer_id,
    }]  # fmt: skip


def gq_003(d: Dataset, policy_id: str) -> Rows:
    p = _policy(d, policy_id)
    pr = next(x for x in d.products if x.product_id == p.product_id)
    return [{"policy_id": p.policy_id, "product_id": pr.product_id,
             "product_name": pr.product_name, "product_type": pr.product_type.value}]  # fmt: skip


def _claims(d: Dataset, policy_id: str):
    return sorted((c for c in d.claims if c.policy_id == policy_id), key=lambda c: c.claim_id)


def gq_004(d: Dataset, policy_id: str) -> Rows:
    return [{"claim_id": c.claim_id, "claim_type": c.claim_type.value,
             "submitted_date": c.submitted_date} for c in _claims(d, policy_id)]  # fmt: skip


def gq_005(d: Dataset, policy_id: str) -> Rows:
    return [{"claim_id": c.claim_id, "claim_status": c.claim_status.value,
             "requested_amount_minor": to_minor(c.requested_amount)}
            for c in _claims(d, policy_id)]  # fmt: skip


def gq_006(d: Dataset, policy_id: str) -> Rows:
    bens = sorted((b for b in d.beneficiaries if b.policy_id == policy_id),
                  key=lambda b: b.beneficiary_id)  # fmt: skip
    return [{"beneficiary_id": b.beneficiary_id, "customer_id": b.customer_id,
             "beneficiary_name": b.beneficiary_name,
             "relationship_to_insured": b.relationship_to_insured.value,
             "allocation_bp": to_bp(b.allocation_pct)} for b in bens]  # fmt: skip


def gq_007(d: Dataset, policy_id: str) -> Rows:
    bps = [to_bp(b.allocation_pct) for b in d.beneficiaries if b.policy_id == policy_id]
    total = sum(bps)
    return [{"policy_id": policy_id, "designations": len(bps), "total_bp": total,
             "totals_100": abs(total - 10000) <= 1}]  # fmt: skip


def gq_008(d: Dataset, city: str, status: str) -> Rows:
    in_city = {c.customer_id for c in d.customers if c.city == city}
    matching = [
        p
        for p in sorted(d.policies, key=lambda p: p.policy_id)
        if p.policy_status.value == status and p.policyholder_customer_id in in_city
    ]
    return [{"policy_id": p.policy_id, "customer_id": p.policyholder_customer_id} for p in matching]


def gq_009(d: Dataset) -> Rows:
    owned = Counter(p.policyholder_customer_id for p in d.policies)
    rows = [{"customer_id": c, "policies": n} for c, n in owned.items() if n > 1]
    return sorted(rows, key=lambda r: (-r["policies"], r["customer_id"]))


def gq_010(d: Dataset) -> Rows:
    return [{"policy_id": p.policy_id, "policyholder_id": p.policyholder_customer_id,
             "insured_id": p.insured_customer_id}
            for p in sorted(d.policies, key=lambda p: p.policy_id)
            if p.policyholder_customer_id != p.insured_customer_id]  # fmt: skip


def gq_011(d: Dataset, status: str) -> Rows:
    return [{"claim_id": c.claim_id, "policy_id": c.policy_id, "submitted_date": c.submitted_date}
            for c in sorted(d.claims, key=lambda c: c.claim_id)
            if c.claim_status.value == status]  # fmt: skip


def gq_012(d: Dataset) -> Rows:
    with_claims = {c.policy_id for c in d.claims}
    return [{"policy_id": p.policy_id} for p in sorted(d.policies, key=lambda p: p.policy_id)
            if p.policy_id not in with_claims]  # fmt: skip


def gq_013(d: Dataset) -> Rows:
    in_role = {p.policyholder_customer_id for p in d.policies}
    in_role |= {p.insured_customer_id for p in d.policies}
    in_role |= {b.customer_id for b in d.beneficiaries}
    return [{"customer_id": c.customer_id}
            for c in sorted(d.customers, key=lambda c: c.customer_id)
            if c.customer_id not in in_role]  # fmt: skip


def gq_014(d: Dataset) -> Rows:
    used = Counter(p.product_id for p in d.policies)
    in_use = [pr for pr in sorted(d.products, key=lambda x: x.product_id) if used[pr.product_id]]
    return [{"product_id": pr.product_id, "product_name": pr.product_name,
             "product_type": pr.product_type.value, "policies": used[pr.product_id]}
            for pr in in_use]  # fmt: skip


def ex_001(d: Dataset, customer_id: str) -> Rows:
    def claim_ids(policy_id: str) -> list[str]:
        return [c.claim_id for c in _claims(d, policy_id)]

    rows: Rows = []
    for role, policies in (
        ("POLICYHOLDER", [p for p in d.policies if p.policyholder_customer_id == customer_id]),
        ("INSURED", [p for p in d.policies if p.insured_customer_id == customer_id]),
        ("BENEFICIARY", [_policy(d, b.policy_id) for b in d.beneficiaries
                         if b.customer_id == customer_id]),
    ):  # fmt: skip
        rows += [{"role": role, "policy_id": p.policy_id, "claim_ids": claim_ids(p.policy_id)}
                 for p in policies]  # fmt: skip
    return rows


def ex_002(d: Dataset, claim_id: str) -> Rows:
    c = next(x for x in d.claims if x.claim_id == claim_id)
    p = _policy(d, c.policy_id)
    return [{
        "claim_id": c.claim_id, "claim_status": c.claim_status.value,
        "paid_amount_minor": to_minor(c.paid_amount), "policy_id": p.policy_id,
        "product_id": p.product_id, "policyholder_id": p.policyholder_customer_id,
        "insured_id": p.insured_customer_id,
        "beneficiary_ids": sorted(b.customer_id for b in d.beneficiaries
                                  if b.policy_id == p.policy_id),
    }]  # fmt: skip


def ex_003(d: Dataset, customer_id: str) -> Rows:
    """Breadth-first search on the customer–policy graph (holder/insured edges), depth <= 4."""
    adj: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for p in d.policies:
        for cust in {p.policyholder_customer_id, p.insured_customer_id}:
            adj.setdefault(("C", cust), set()).add(("P", p.policy_id))
            adj.setdefault(("P", p.policy_id), set()).add(("C", cust))
    start = ("C", customer_id)
    dist = {start: 0}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if dist[node] == 4:
            continue
        for nxt in adj.get(node, ()):
            if nxt not in dist:
                dist[nxt] = dist[node] + 1
                queue.append(nxt)
    rows = [{"customer_id": n[1], "hops": h} for n, h in dist.items()
            if n[0] == "C" and n != start]  # fmt: skip
    return sorted(rows, key=lambda r: (r["hops"], r["customer_id"]))


ORACLES: dict[str, Callable[..., Rows]] = {
    "GQ-001": gq_001, "GQ-002": gq_002, "GQ-003": gq_003, "GQ-004": gq_004, "GQ-005": gq_005,
    "GQ-006": gq_006, "GQ-007": gq_007, "GQ-008": gq_008, "GQ-009": gq_009, "GQ-010": gq_010,
    "GQ-011": gq_011, "GQ-012": gq_012, "GQ-013": gq_013, "GQ-014": gq_014,
    "EX-001": ex_001, "EX-002": ex_002, "EX-003": ex_003,
}  # fmt: skip
