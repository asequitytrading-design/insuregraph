"""Graph context for hybrid GraphRAG: facts with their paths (Milestone 13a).

Given the entities resolved from a question (``rag.entities``), read-only Cypher collects the
graph neighbourhood and turns each row into a **fact**: a numbered, citable sentence plus the
graph path it came from, e.g.

    G3  Policy POL00333 is governed by PW-DIS-OWN@1 (…; effective 2017-01-01 to 2021-12-31)
        path: (:Policy {policy_id: 'POL00333'})-[:GOVERNED_BY]->(:DocumentVersion {key: …})

The model will cite ``G3`` like a clause key, and the evaluation report will show the path, so
every graph statement in an answer can be traced to the edges that support it.

The context also fixes the **versions in scope** for retrieval (13b): the wording a resolved
policy is GOVERNED_BY (version-aware: never a later or earlier version), or the versions of a
resolved document. Nothing here calls a language model.

**Data minimisation:** customers appear only with their ID and name. Date of birth, income,
occupation and contact details are in the graph but never sent to the model.

**Authorisation before retrieval (M14b):** every policy-scoped query carries
``rag.access.ACCESS_PREDICATE``, and a customer can look up only their own customer record.
What the principal may not see is never read.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from insuregraph.rag.access import ACCESS_PREDICATE, Principal, not_found
from insuregraph.rag.entities import Resolution


@dataclass(frozen=True)
class Fact:
    fid: str  # "G1", "G2", …, cited like a clause key
    text: str
    path: str
    clauses: tuple[str, ...] = ()  # clause keys a version-diff fact is about (M14 v2 filter)


@dataclass
class GraphContext:
    resolution: Resolution
    facts: list[Fact] = field(default_factory=list)
    scope: list[str] = field(default_factory=list)  # DocumentVersion keys for retrieval
    scope_reason: str = ""
    diff: list[dict[str, Any]] = field(default_factory=list)  # version-diff clause pairs
    notes: list[str] = field(default_factory=list)
    as_of: date | None = None  # the data snapshot date status facts are true on (M14c)

    def add(self, text: str, path: str, clauses: tuple[str, ...] = ()) -> None:
        self.facts.append(Fact(f"G{len(self.facts) + 1}", text, path, clauses))

    def status(self, value: str) -> str:
        """A policy or claim status is a fact *at a date*: the snapshot, not the issue date.

        Without the date, "status LAPSED" on a policy issued in 2018 reads as if it lapsed at
        issue; with it, the model can tell "now" (snapshot) from "at issue" (issue_date)."""
        if self.as_of is None:
            return f"status {value} (date of this status not known)"
        return f"status {value} as of {self.as_of.isoformat()} (the data snapshot date)"


# ---- formatting ----------------------------------------------------------------------------


def money(minor: int | None, currency: str | None) -> str:
    """Minor units (paise) → 'INR 1,234.56', exactly (integer arithmetic)."""
    if minor is None:
        return "unknown"
    sign = "-" if minor < 0 else ""
    units, cents = divmod(abs(int(minor)), 100)
    return f"{currency or ''} {sign}{units:,}.{cents:02d}".strip()


def percent(bp: int | None) -> str:
    """Basis points → '50.00%'."""
    if bp is None:
        return "unknown"
    units, rest = divmod(int(bp), 100)
    return f"{units}.{rest:02d}%"


def _date(value: Any) -> str:
    return "open-ended" if value is None else str(value)


def _node(label: str, key: str, value: str) -> str:
    return f"(:{label} {{{key}: '{value}'}})"


def _name(row: dict[str, Any], prefix: str) -> str:
    return f"{row[prefix + '_first']} {row[prefix + '_last']} ({row[prefix + '_id']})"


# ---- read-only queries ---------------------------------------------------------------------

POLICY = """
MATCH (p:Policy {policy_id: $id})-[:ISSUED_AS]->(pr:Product)
WHERE {ACCESS}
OPTIONAL MATCH (p)-[:OWNED_BY]->(h:Customer)
OPTIONAL MATCH (p)-[:COVERS]->(i:Customer)
OPTIONAL MATCH (p)-[g:GOVERNED_BY]->(v:DocumentVersion)
RETURN p.policy_id AS policy_id, p.policy_status AS status, p.issue_date AS issue_date,
       p.face_amount_minor AS face_minor, p.annual_premium_minor AS premium_minor,
       p.currency AS currency, pr.product_id AS product_id, pr.product_name AS product_name,
       pr.product_type AS product_type,
       h.customer_id AS holder_id, h.first_name AS holder_first, h.last_name AS holder_last,
       i.customer_id AS insured_id, i.first_name AS insured_first, i.last_name AS insured_last,
       v.key AS version_key, v.title AS version_title, v.effective_from AS effective_from,
       v.effective_to AS effective_to
""".replace("{ACCESS}", ACCESS_PREDICATE)
CLAIMS = """
MATCH (p:Policy {policy_id: $id})-[:HAS_CLAIM]->(c:Claim)
WHERE {ACCESS}
RETURN c.claim_id AS claim_id, c.claim_type AS claim_type, c.claim_status AS status,
       c.submitted_date AS submitted, c.requested_amount_minor AS requested_minor,
       c.paid_amount_minor AS paid_minor, c.currency AS currency
ORDER BY claim_id
""".replace("{ACCESS}", ACCESS_PREDICATE)
BENEFICIARIES = """
MATCH (p:Policy {policy_id: $id})-[:DESIGNATES]->(b:Beneficiary)
WHERE {ACCESS}
OPTIONAL MATCH (b)-[:IS_PERSON]->(c:Customer)
RETURN b.beneficiary_id AS beneficiary_id, b.beneficiary_name AS name,
       b.relationship_to_insured AS relationship, b.allocation_bp AS allocation_bp,
       c.customer_id AS customer_id
ORDER BY beneficiary_id
""".replace("{ACCESS}", ACCESS_PREDICATE)
CUSTOMER = """
MATCH (c:Customer {customer_id: $id})
WHERE $principal IS NULL OR c.customer_id = $principal
OPTIONAL MATCH (p:Policy)-[r:OWNED_BY|COVERS]->(c)
OPTIONAL MATCH (p)-[:ISSUED_AS]->(pr:Product)
RETURN c.customer_id AS customer_id, c.first_name AS first, c.last_name AS last,
       p.policy_id AS policy_id, type(r) AS role, p.policy_status AS status,
       pr.product_id AS product_id
ORDER BY policy_id, role
"""
CLAIM = """
MATCH (p:Policy)-[:HAS_CLAIM]->(c:Claim {claim_id: $id})
WHERE {ACCESS}
RETURN c.claim_id AS claim_id, p.policy_id AS policy_id
""".replace("{ACCESS}", ACCESS_PREDICATE)
PRODUCT = """
MATCH (pr:Product {product_id: $id})
OPTIONAL MATCH (v:DocumentVersion)-[:APPLIES_TO]->(pr)
RETURN pr.product_id AS product_id, pr.product_name AS product_name,
       pr.product_type AS product_type, v.key AS version_key, v.title AS version_title,
       v.effective_from AS effective_from, v.effective_to AS effective_to
ORDER BY version_key
"""
DOCUMENT = """
MATCH (d:Document {doc_id: $id})-[:HAS_VERSION]->(v:DocumentVersion)
RETURN v.key AS version_key, v.version AS version, v.title AS title,
       v.effective_from AS effective_from, v.effective_to AS effective_to
ORDER BY version
"""
# Clauses of the newer version: SUPERSEDES {text_changed} to the older one, or none (added).
# Clauses of the older version that nothing supersedes were removed.
VERSION_DIFF = """
MATCH (:DocumentVersion {key: $new})-[:HAS_SECTION]->(s:Section)-[:CONTAINS_CLAUSE]->(c:Clause)
OPTIONAL MATCH (c)-[r:SUPERSEDES]->(o:Clause {doc_id: c.doc_id, version: $old_version})
WITH s, c, r, o WHERE o IS NULL OR r.text_changed
RETURN c.clause_id AS clause_id, c.title AS title, s.number AS section,
       s.title AS section_title, c.key AS new_key, o.key AS old_key,
       CASE WHEN o IS NULL THEN 'added' ELSE 'changed' END AS change
UNION
MATCH (:DocumentVersion {key: $old})-[:HAS_SECTION]->(s:Section)-[:CONTAINS_CLAUSE]->(o:Clause)
WHERE NOT EXISTS { (:Clause {doc_id: o.doc_id, version: $new_version})-[:SUPERSEDES]->(o) }
RETURN o.clause_id AS clause_id, o.title AS title, s.number AS section,
       s.title AS section_title, null AS new_key, o.key AS old_key, 'removed' AS change
"""


# ---- rows → facts (pure, unit-tested) --------------------------------------------------------


def add_policy(ctx: GraphContext, row: dict[str, Any]) -> None:
    pid, pol = row["policy_id"], _node("Policy", "policy_id", row["policy_id"])
    ctx.add(
        f"Policy {pid}: {ctx.status(row['status'])}, issued {row['issue_date']}, face amount "
        f"{money(row['face_minor'], row['currency'])}, annual premium "
        f"{money(row['premium_minor'], row['currency'])}",
        pol,
    )
    ctx.add(
        f"Policy {pid} is issued as product {row['product_id']} ({row['product_name']}, "
        f"{row['product_type']})",
        f"{pol}-[:ISSUED_AS]->{_node('Product', 'product_id', row['product_id'])}",
    )
    if row["holder_id"]:
        holder = _node("Customer", "customer_id", row["holder_id"])
        ctx.add(f"The policyholder of {pid} is {_name(row, 'holder')}",
                f"{pol}-[:OWNED_BY]->{holder}")  # fmt: skip
    if row["insured_id"]:
        same = " (the policyholder)" if row["insured_id"] == row["holder_id"] else ""
        insured = _node("Customer", "customer_id", row["insured_id"])
        ctx.add(f"The insured person under {pid} is {_name(row, 'insured')}{same}",
                f"{pol}-[:COVERS]->{insured}")  # fmt: skip
    if row["version_key"]:
        ctx.add(
            f"Policy {pid} is governed by {row['version_key']} ({row['version_title']}, "
            f"version in force from {row['effective_from']} to {_date(row['effective_to'])}; "
            f"the issue date {row['issue_date']} falls within it)",
            f"{pol}-[:GOVERNED_BY]->{_node('DocumentVersion', 'key', row['version_key'])}",
        )
        if row["version_key"] not in ctx.scope:
            ctx.scope.append(row["version_key"])
    else:
        ctx.notes.append(f"{pid} has no GOVERNED_BY edge (run `neo4j link-policies`)")


def add_claims(ctx: GraphContext, policy_id: str, rows: list[dict[str, Any]]) -> None:
    pol = _node("Policy", "policy_id", policy_id)
    if not rows:
        ctx.add(f"Policy {policy_id} has no claims", f"{pol} (no HAS_CLAIM edges)")
    for r in rows:
        paid = "" if r["paid_minor"] is None else f", paid {money(r['paid_minor'], r['currency'])}"
        ctx.add(
            f"Claim {r['claim_id']} under {policy_id}: {r['claim_type']}, submitted "
            f"{r['submitted']}, {ctx.status(r['status'])}, requested "
            f"{money(r['requested_minor'], r['currency'])}{paid}",
            f"{pol}-[:HAS_CLAIM]->{_node('Claim', 'claim_id', r['claim_id'])}",
        )


def add_beneficiaries(ctx: GraphContext, policy_id: str, rows: list[dict[str, Any]]) -> None:
    pol = _node("Policy", "policy_id", policy_id)
    if not rows:
        ctx.add(f"Policy {policy_id} designates no beneficiaries", f"{pol} (no DESIGNATES edges)")
        return
    for r in rows:
        person = f", customer {r['customer_id']}" if r["customer_id"] else ""
        ctx.add(
            f"Beneficiary {r['beneficiary_id']} of {policy_id}: {r['name']} "
            f"({r['relationship']}{person}), allocation {percent(r['allocation_bp'])}",
            f"{pol}-[:DESIGNATES]->{_node('Beneficiary', 'beneficiary_id', r['beneficiary_id'])}",
        )
    total = sum(r["allocation_bp"] or 0 for r in rows)
    ctx.add(
        f"The {len(rows)} beneficiary allocations of {policy_id} total {percent(total)}",
        f"{pol}-[:DESIGNATES]->(:Beneficiary) ×{len(rows)}, sum(allocation_bp) = {total}",
    )


def add_customer(ctx: GraphContext, rows: list[dict[str, Any]]) -> None:
    first = rows[0]
    cid = first["customer_id"]
    cust = _node("Customer", "customer_id", cid)
    ctx.add(f"Customer {cid} is {first['first']} {first['last']}", cust)
    roles = {"OWNED_BY": "policyholder", "COVERS": "insured person"}
    held = [r for r in rows if r["policy_id"]]
    if not held:
        ctx.add(f"Customer {cid} has no policy relationship", f"{cust} (no OWNED_BY/COVERS)")
    for r in held:
        ctx.add(
            f"Customer {cid} is the {roles[r['role']]} of policy {r['policy_id']} "
            f"({r['product_id']}, {ctx.status(r['status'])})",
            f"{_node('Policy', 'policy_id', r['policy_id'])}-[:{r['role']}]->{cust}",
        )


def add_product(ctx: GraphContext, rows: list[dict[str, Any]], scope: bool) -> None:
    first = rows[0]
    prod = _node("Product", "product_id", first["product_id"])
    ctx.add(f"Product {first['product_id']} is {first['product_name']} "
            f"({first['product_type']})", prod)  # fmt: skip
    for r in rows:
        if not r["version_key"]:
            continue
        ctx.add(
            f"{r['version_key']} ({r['version_title']}) applies to {first['product_id']}, "
            f"in force from {r['effective_from']} to {_date(r['effective_to'])}",
            f"{_node('DocumentVersion', 'key', r['version_key'])}-[:APPLIES_TO]->{prod}",
        )
        if scope and r["version_key"] not in ctx.scope:
            ctx.scope.append(r["version_key"])


def add_document(ctx: GraphContext, doc_id: str, rows: list[dict[str, Any]],
                 scope: bool) -> None:  # fmt: skip
    for r in rows:
        ctx.add(
            f"{r['version_key']} is version {r['version']} of {r['title']}, in force from "
            f"{r['effective_from']} to {_date(r['effective_to'])}",
            f"{_node('Document', 'doc_id', doc_id)}-[:HAS_VERSION]->"
            f"{_node('DocumentVersion', 'key', r['version_key'])}",
        )
        if scope and r["version_key"] not in ctx.scope:
            ctx.scope.append(r["version_key"])


def add_diff(ctx: GraphContext, old: str, new: str, rows: list[dict[str, Any]]) -> None:
    rows = sorted(rows, key=lambda r: (r["section"], r["clause_id"]))
    if not rows:
        ctx.add(f"No clause differs between {old} and {new}", f"SUPERSEDES {new} → {old}")
    for r in rows:
        where = f"{r['clause_id']} '{r['title']}' (section {r['section']} '{r['section_title']}')"
        if r["change"] == "changed":
            text = f"{where} changed from {old} to {new}"
            path = (f"{_node('Clause', 'key', r['new_key'])}-[:SUPERSEDES {{text_changed: true}}]->"
                    f"{_node('Clause', 'key', r['old_key'])}")  # fmt: skip
        elif r["change"] == "added":
            text = f"{where} was added in {new} (it supersedes no clause of {old})"
            path = f"{_node('Clause', 'key', r['new_key'])} (no SUPERSEDES edge)"
        else:
            text = f"{where} was removed: nothing in {new} supersedes it"
            path = f"{_node('Clause', 'key', r['old_key'])} (not superseded)"
        ctx.add(text, path, tuple(k for k in (r["new_key"], r["old_key"]) if k))
    ctx.diff = rows


# ---- orchestration ------------------------------------------------------------------------


def build_context(driver: Any, database: str, resolution: Resolution, *,
                  principal: Principal, as_of: date | None = None) -> GraphContext:  # fmt: skip
    """Run the read-only queries for every resolved entity and assemble the facts.

    Scope priority: a resolved policy fixes its governing version; otherwise a resolved
    document (the versions named in the question, or all of them); otherwise the versions
    that apply to a resolved product. With no scope, 13b falls back to the vector index.
    Product facts are added only when no policy or document was resolved (no repetition).
    """
    from neo4j import RoutingControl

    def rows(query: str, **params: Any) -> list[dict[str, Any]]:
        params["principal"] = principal.param  # every query, so none can run unrestricted
        records, _, _ = driver.execute_query(
            query, parameters_=params, database_=database, routing_=RoutingControl.READ
        )
        return [dict(r) for r in records]

    ctx = GraphContext(resolution, as_of=as_of)
    policies = list(resolution.policies)
    for claim_id in resolution.claims:
        found = rows(CLAIM, id=claim_id)
        if not found:
            ctx.notes.append(not_found("claim", claim_id))
            continue
        pid = found[0]["policy_id"]
        ctx.notes.append(f"claim {claim_id} belongs to policy {pid}")
        if pid not in policies:
            policies.append(pid)
    for pid in policies:
        found = rows(POLICY, id=pid)
        if not found:
            ctx.notes.append(not_found("policy", pid))
            continue
        add_policy(ctx, found[0])
        add_claims(ctx, pid, rows(CLAIMS, id=pid))
        add_beneficiaries(ctx, pid, rows(BENEFICIARIES, id=pid))
    if ctx.scope:
        ctx.scope_reason = "the governing wording of the resolved policy (GOVERNED_BY)"
    for cid in resolution.customers:
        found = rows(CUSTOMER, id=cid)
        if found:
            add_customer(ctx, found)
        else:
            ctx.notes.append(not_found("customer", cid))
    by_policy = bool(ctx.scope)
    for doc_id in resolution.documents:
        versions = rows(DOCUMENT, id=doc_id)
        if by_policy and any(r["version_key"] in ctx.scope for r in versions):
            ctx.notes.append(f"document {doc_id}: the policy already fixes its version")
            continue
        wanted = [r for r in versions if r["version"] in resolution.versions] or versions
        add_document(ctx, doc_id, wanted, scope=not by_policy)
        if len(resolution.versions) >= 2 and len(wanted) >= 2:  # a diff only when asked
            old, new = wanted[0], wanted[-1]
            add_diff(ctx, old["version_key"], new["version_key"], rows(
                VERSION_DIFF, old=old["version_key"], new=new["version_key"],
                old_version=old["version"], new_version=new["version"]))  # fmt: skip
    if ctx.scope and not ctx.scope_reason:
        ctx.scope_reason = "the versions of the resolved document"
    if not policies and not resolution.documents:  # a document or policy is more specific
        for prod in resolution.products:
            found = rows(PRODUCT, id=prod)
            if found:
                add_product(ctx, found, scope=not ctx.scope)
            else:
                ctx.notes.append(f"product {prod} is not in the graph")
        if ctx.scope and not ctx.scope_reason:
            ctx.scope_reason = "the document versions that apply to the resolved product"
    if not ctx.scope:
        ctx.scope_reason = "none: retrieval falls back to the whole vector index"
    return ctx
