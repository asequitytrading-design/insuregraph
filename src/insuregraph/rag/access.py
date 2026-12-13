"""Authorisation before retrieval (Milestone 14b, learner decision 1a).

Every graph question is asked *as someone*, a **principal**:

- ``staff``: an insurer employee; sees every record.
- ``customer:CUST0001``: sees only the policies they hold (``OWNED_BY``) or are insured on
  (``COVERS``), with those policies' claims and beneficiaries, and their own customer record.

Policy wordings, brochures, guidelines and definitions are public to both.

**Before retrieval** means the rule is part of the Cypher that fetches graph facts
(``ACCESS_PREDICATE``), not a filter applied to results afterwards: a fact the principal may not
see is never read from the database, so it cannot reach the model, a log or a report.

**Not authorised looks like not found.** A customer asking about someone else's policy gets the
same note as for a policy that does not exist, so the system does not confirm that it exists.

``build_context`` requires a principal (there is no default): a caller cannot forget access
control by omission.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CUSTOMER_ID = re.compile(r"^CUST\d{4}$")

# $principal is NULL for staff, else the customer ID. ``p`` is the Policy being read.
ACCESS_PREDICATE = (
    "($principal IS NULL OR EXISTS { (p)-[:OWNED_BY|COVERS]->(:Customer {customer_id: "
    "$principal}) })"
)


@dataclass(frozen=True)
class Principal:
    kind: str  # "staff" | "customer"
    customer_id: str | None = None

    def __post_init__(self) -> None:
        if self.kind == "staff" and self.customer_id is None:
            return
        if self.kind == "customer" and self.customer_id and CUSTOMER_ID.match(self.customer_id):
            return
        raise ValueError(f"Invalid principal: {self.kind}:{self.customer_id}")

    @classmethod
    def parse(cls, text: str) -> Principal:
        """'staff' or 'customer:CUST0001'."""
        kind, _, cid = text.strip().partition(":")
        return cls(kind, cid or None)

    @property
    def param(self) -> str | None:
        """The ``$principal`` query parameter: None means unrestricted (staff)."""
        return self.customer_id if self.kind == "customer" else None

    def __str__(self) -> str:
        return self.kind if self.customer_id is None else f"{self.kind}:{self.customer_id}"


STAFF = Principal("staff")


def not_found(kind: str, key: str) -> str:
    """The one note for both "does not exist" and "not visible to this principal"."""
    return f"{kind} {key}: not found for this principal"
