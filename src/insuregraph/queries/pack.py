"""The structured-graph query pack: golden questions as runnable, checked Cypher files.

Each ``queries/golden/<ID>.cypher`` file is plain Cypher that can be pasted into Neo4j Browser,
with a comment header:

    // id: GQ-004
    // question: Which claims were submitted under policy POL00001?
    // definition: precise meaning (ambiguity resolved here, not in the query)
    // params: {"policy_id": "POL00001"}          <- the case named in the question
    // case: {"policy_id": "POL00012"}            <- optional extra cases (e.g. non-empty)
    // concepts: MATCH, ORDER BY

The expected answer for every case comes from ``queries.oracle`` (computed from the validated
CSV records, independent of Cypher), and ``run_pack`` compares it with the live graph.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_PACK_DIR = Path("queries/golden")
WRITE_CLAUSES = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD\s+CSV|FOREACH|CALL\s+\{)\b", re.I
)
# Quoted strings shaped like real IDs; 'POLICYHOLDER' (a role label) must not match.
BUSINESS_ID_LITERAL = re.compile(r"'(CUST\d{4}|POL\d{5}|CLM\d{5}|BEN\d{5}|PR_[A-Z0-9_]+)'")
REQUIRED = ("id", "question", "definition", "params", "concepts")


class PackError(ValueError):
    """A query file is malformed or not read-only."""


@dataclass(frozen=True)
class GoldenQuery:
    id: str
    question: str
    definition: str
    concepts: str
    cypher: str
    cases: tuple[dict[str, Any], ...]  # first = the case named in the question
    path: Path = field(compare=False)


def parse_query_file(path: Path) -> GoldenQuery:
    header: dict[str, str] = {}
    extra_cases: list[dict[str, Any]] = []
    body: list[str] = []
    key = None
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^//\s?(\w+):\s?(.*)$", line)
        if m and not body:
            key, value = m.group(1), m.group(2).strip()
            if key == "case":
                extra_cases.append(json.loads(value))
            else:
                header[key] = value
        elif line.startswith("//") and not body and key:
            header[key] += " " + line.lstrip("/ ").strip()  # continuation line
        elif line.strip():
            body.append(line)
    missing = [k for k in REQUIRED if k not in header]
    if missing:
        raise PackError(f"{path.name}: header lacks {missing}")
    if header["id"] != path.stem:
        raise PackError(f"{path.name}: id {header['id']!r} does not match the file name")
    cypher = "\n".join(body)
    if WRITE_CLAUSES.search(cypher):
        raise PackError(f"{path.name}: query is not read-only")
    if BUSINESS_ID_LITERAL.search(cypher):
        raise PackError(f"{path.name}: business IDs must be parameters, not literals")
    return GoldenQuery(
        id=header["id"],
        question=header["question"],
        definition=header["definition"],
        concepts=header["concepts"],
        cypher=cypher,
        cases=(json.loads(header["params"]), *extra_cases),
        path=path,
    )


def load_pack(pack_dir: Path = DEFAULT_PACK_DIR) -> tuple[GoldenQuery, ...]:
    files = sorted(pack_dir.glob("*.cypher"))
    if not files:
        raise PackError(f"No .cypher files in {pack_dir}")
    return tuple(parse_query_file(f) for f in files)


# ---- comparing graph rows with oracle rows ----------------------------------------------------


def normalise(value: Any) -> Any:
    """Driver values -> plain Python (neo4j Date -> datetime.date)."""
    if hasattr(value, "to_native"):
        return value.to_native()
    if isinstance(value, list):
        return [normalise(v) for v in value]
    return value


@dataclass(frozen=True)
class CaseResult:
    query_id: str
    params: dict[str, Any]
    expected: list[dict[str, Any]]
    actual: list[dict[str, Any]]

    @property
    def ok(self) -> bool:
        return self.expected == self.actual


def run_pack(
    driver: Any,
    database: str,
    pack: tuple[GoldenQuery, ...],
    dataset: Any,
    oracles: dict[str, Any] | None = None,
) -> list[CaseResult]:
    """Run each query and compare with its oracle. ``dataset`` is whatever the oracles take:
    the validated Dataset for the structured pack, a LinkContext for the link pack (M12d)."""
    from neo4j import RoutingControl

    from insuregraph.queries.oracle import ORACLES

    oracles = ORACLES if oracles is None else oracles
    results = []
    for q in pack:
        oracle = oracles[q.id]
        for params in q.cases:
            records, _, _ = driver.execute_query(
                q.cypher, parameters_=params, database_=database, routing_=RoutingControl.READ
            )
            actual = [{k: normalise(v) for k, v in dict(r).items()} for r in records]
            results.append(CaseResult(q.id, params, oracle(dataset, **params), actual))
    return results
