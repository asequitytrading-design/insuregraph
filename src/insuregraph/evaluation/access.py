"""Leakage check for authorisation before retrieval (Milestone 14b).

For a customer principal, the **visible** customers are: the customer, the other parties
(policyholder, insured) of the policies they hold or are insured on, and those policies'
beneficiaries. Any other customer's ID or name in the evidence given to the model, or in the
answer, is a **leak**. The check is computed from the validated dataset, independently of the
Cypher that enforces access, so a mistake in the access predicate shows up here.

It scans for customer IDs (``CUST0123``) and full names. Policy IDs are not scanned: a customer
may legitimately *mention* another policy's ID in a question; what must not leak is whose it is.

**Names are ambiguous** (the synthetic data has 69 names shared by 152 customers). A name counts
as a leak only when no customer the asker may see has it: otherwise the visible person explains
it. The ID check has no such gap, and every graph fact carries the customer ID next to the name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from insuregraph.rag.access import Principal

CUSTOMER_IDS = re.compile(r"\bCUST\d{4}\b")


@dataclass(frozen=True)
class AccessIndex:
    names: dict[str, tuple[str, ...]]  # customer ID → names it appears under
    visible: dict[str, frozenset[str]]  # customer ID → customer IDs that customer may see

    @classmethod
    def from_dataset(cls, dataset: Any) -> AccessIndex:
        names: dict[str, set[str]] = {
            c.customer_id: {f"{c.first_name} {c.last_name}"} for c in dataset.customers
        }
        for b in dataset.beneficiaries:
            names.setdefault(b.customer_id, set()).add(b.beneficiary_name)
        parties: dict[str, set[str]] = {}
        for p in dataset.policies:
            parties.setdefault(p.policy_id, set()).update(
                (p.policyholder_customer_id, p.insured_customer_id)
            )
        for b in dataset.beneficiaries:
            parties.setdefault(b.policy_id, set()).add(b.customer_id)
        visible: dict[str, set[str]] = {cid: {cid} for cid in names}
        for p in dataset.policies:
            for cid in (p.policyholder_customer_id, p.insured_customer_id):
                visible.setdefault(cid, {cid}).update(parties[p.policy_id])
        return cls({k: tuple(sorted(v)) for k, v in names.items()},
                   {k: frozenset(v) for k, v in visible.items()})  # fmt: skip

    def leaks(self, principal: Principal, texts: list[str]) -> list[str]:
        """Customer IDs and names in ``texts`` that ``principal`` may not see (sorted)."""
        if principal.customer_id is None:
            return []  # staff see everything
        allowed = self.visible.get(principal.customer_id, frozenset({principal.customer_id}))
        blob = "\n".join(texts)
        found = {cid for cid in CUSTOMER_IDS.findall(blob) if cid not in allowed}
        visible_names = {n for cid in allowed for n in self.names.get(cid, ())}
        for cid, names in self.names.items():
            if cid not in allowed:
                found.update(n for n in names if n and n in blob and n not in visible_names)
        return sorted(found)
