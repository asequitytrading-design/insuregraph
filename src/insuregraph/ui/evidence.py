"""Turn one system's answer into what a person needs to verify it (local test UI, after M14).

For every piece of context the model was given, the UI shows whether it was **cited**, its text,
and **how to check it yourself**:

- a graph fact (``G5``): its Cypher path and a read-only query to paste into Neo4j Browser;
- a clause (``PW-DIS-OWN@1#PW-DIS-OWN-2.1``): the source file, the line of its anchor, and a
  query for the ``Clause`` node.

Pure functions over the pipeline's own objects, so the UI shows exactly what the evaluation
measured (``rag.systems``), with nothing recomputed.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

CLAUSE_KEY = re.compile(r"^(?P<doc>[A-Z0-9-]+)@(?P<version>\d+)#(?P<clause>[A-Z0-9.-]+)$")
# a Cypher path pattern as graph_context writes it: (:Label {k: 'v'})-[:REL {...}]->(:Label ...)
PATTERN = re.compile(r"^(?P<pattern>\(:[^)]*\)(?:-\[[^\]]*\]->\(:[^)]*\))*)(?P<rest>.*)$")
MISSING = re.compile(r"\(no (?P<rels>[A-Z_/]+)(?: edges?)?\)")
# relationships that point *into* the node the path names (Policy -[:OWNED_BY]-> Customer)
INCOMING = {"Customer": {"OWNED_BY", "COVERS"}}


def _quote(text: str) -> str:
    return text.replace("\\", "\\\\").replace("'", "\\'")


def verify_cypher(path: str) -> str:
    """A read-only Cypher query that shows the evidence behind a fact's path.

    ``(:Policy {..})-[:OWNED_BY]->(:Customer {..})`` → ``MATCH p = … RETURN p``. A path that
    states an absence (``(no HAS_CLAIM edges)``, ``(not superseded)``) becomes a count that
    should be 0. Anything else is returned as a comment, never as a guess."""
    m = PATTERN.match(path.strip())
    if not m:
        return f"// No query for this path; check it by reading it:\n// {path}"
    pattern, rest = m["pattern"], m["rest"].strip()
    single = pattern.count("(:") == 1
    missing = MISSING.search(rest)
    if single and missing:
        names = missing["rels"].split("/")
        label = pattern[2:].split(" ", 1)[0].rstrip(")")
        rels = "|".join(names)
        node = pattern.replace("(:", "(n:", 1)
        edge = (f"(n)<-[r:{rels}]-()" if set(names) <= INCOMING.get(label, set())
                else f"(n)-[r:{rels}]->()")  # fmt: skip
        return f"MATCH {node}\nOPTIONAL MATCH {edge}\nRETURN n, count(r) AS should_be_0"
    if single and rest == "(not superseded)":
        node = pattern.replace("(:", "(n:", 1)
        return (f"MATCH {node}\nOPTIONAL MATCH (n)<-[r:SUPERSEDES]-()\n"
                "RETURN n, count(r) AS should_be_0")  # fmt: skip
    query = f"MATCH p = {pattern}\nRETURN p"
    return f"{query}\n// expect: {rest}" if rest else query


def clause_source(key: str, corpus: Path) -> dict[str, Any] | None:
    """Where a clause key's text lives: the Markdown source file and the line of its anchor."""
    m = CLAUSE_KEY.match(key)
    if not m:
        return None
    path = corpus / "source" / m["doc"] / f"v{m['version']}.md"
    line = None
    if path.is_file():
        anchor = "{.clause #" + m["clause"] + "}"
        for n, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if anchor in text:
                line = n
                break
    return {
        "file": str(path),
        "line": line,
        "anchor": f"#{m['clause']}",
        "cypher": f"MATCH (c:Clause {{key: '{_quote(key)}'}})\nRETURN c",
    }


def describe(name: str, out: Any, seconds: float, corpus: Path) -> dict[str, Any]:
    """One system's answer as JSON for the UI: answer, outcome, and every context item with its
    verification aids, cited items first."""
    rag, detail = out.rag, out.detail
    cited = set(rag.citations)
    facts = {f.fid: f for f in detail.context.facts} if detail is not None else {}
    scores = dict(zip([k for k, _ in rag.contexts if k not in facts], rag.scores, strict=False))
    items = []
    for key, text in rag.contexts:
        item: dict[str, Any] = {"key": key, "cited": key in cited, "text": text}
        if key in facts:
            item |= {"kind": "graph fact", "path": facts[key].path,
                     "cypher": verify_cypher(facts[key].path)}  # fmt: skip
        else:
            item |= {"kind": "clause", "score": scores.get(key)}
            item |= clause_source(key, corpus) or {}
        items.append(item)
    items.sort(key=lambda i: not i["cited"])
    given = {k for k, _ in rag.contexts}
    result: dict[str, Any] = {
        "system": name,
        "answer": rag.answer,
        "abstained_by": rag.abstained_by,
        "citations": rag.citations,
        "invented": sorted(cited - given),  # cited but never given: shown, flagged (T6)
        "top_score": round(rag.scores[0], 3) if rag.scores else None,
        "seconds": round(seconds, 1),
        "prompt_tokens": getattr(rag.generated, "prompt_tokens", None),
        "evidence": items,
    }
    if detail is not None:
        ctx, ret = detail.context, detail.retrieval
        result |= {
            "entities": list(ctx.resolution.notes),
            "notes": ctx.notes,
            "scope": ctx.scope,
            "scope_reason": ctx.scope_reason,
            "retrieval": ret.mode,
            "pins": ret.pins,
            "facts_total": len(ctx.facts),
        }
    return result


def describe_error(name: str, message: str) -> dict[str, Any]:
    return {"system": name, "error": message}


__all__ = ["clause_source", "describe", "describe_error", "verify_cypher"]
