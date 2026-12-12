"""Tests for chunking, the local embedding client and the chunk/vector graph code (Milestone 9).

No Ollama or Neo4j needed: a tiny HTTP server on 127.0.0.1 stands in for Ollama, and fake
drivers stand in for Neo4j. The live checkpoint is ``insuregraph neo4j embed`` (twice),
``neo4j verify-embeddings`` and ``neo4j search``.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from insuregraph.config import load_settings
from insuregraph.corpus.render import render_corpus
from insuregraph.corpus.validate import read_catalog
from insuregraph.documents.readers import parse_file
from insuregraph.graph.chunks import (
    EMBEDDED_SHAS,
    emb_property,
    index_name,
    load_chunks_and_embed,
    search_cypher,
    self_match_cypher,
    set_embeddings_cypher,
    vector_index_cypher,
    verification_queries,
)
from insuregraph.graph.loader import LoadError, guard_target
from insuregraph.graph.neo4j_check import DatabaseInventory
from insuregraph.rag.chunks import _split_sentences, build_chunks, chunk_statistics
from insuregraph.rag.embeddings import EmbeddingError, OllamaEmbedder, model_slug, require_local

REPO = Path(__file__).resolve().parents[1]
CORPUS = REPO / "corpus"
PRODUCTS = {"PR_TERM20", "PR_TERM30", "PR_WHOLE", "PR_CI_PLUS", "PR_DIS_OWN", "PR_DIS_ANY"}
SAMPLE = {("PW-DIS-OWN", 1), ("PW-DIS-OWN", 2), ("PW-CI-PLUS", 2)}
needs_tools = pytest.mark.skipif(
    shutil.which("pandoc") is None or shutil.which("soffice") is None,
    reason="pandoc and LibreOffice needed",
)


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    entries = [e for e in read_catalog(CORPUS, PRODUCTS, []) if (e.doc_id, e.version) in SAMPLE]
    out = tmp_path_factory.mktemp("rendered")
    render_corpus(CORPUS, entries, out, ("pdf",), CORPUS / "render" / "strip-ground-truth.lua")
    parses = {(e.doc_id, e.version): {"pdf": parse_file(out / e.doc_id / f"v{e.version}.pdf")}
              for e in entries}  # fmt: skip
    return entries, parses


# ---- chunking -----------------------------------------------------------------------------------


@needs_tools
def test_one_chunk_per_clause_with_context_header(sample) -> None:
    chunks = build_chunks(*sample)
    assert len(chunks) == 17 + 18 + 15 == len({c.clause_key for c in chunks})
    c = next(c for c in chunks if c.key == "PW-DIS-OWN@2#PW-DIS-OWN-4.1#1")
    header, section, body = c.text.split("\n", 2)
    assert header == ("Disability Own Occupation: Policy Wording — PW-DIS-OWN version 2 "
                      "(in force from 2022-01-01)")  # fmt: skip
    assert section == "Section 4: When benefit starts"
    assert body.startswith("4.1 Waiting period length.") and "60 days" in body
    v1 = next(c for c in chunks if c.key == "PW-DIS-OWN@1#PW-DIS-OWN-4.1#1")
    assert "(in force 2017-01-01 to 2021-12-31)" in v1.text and "90 days" in v1.text


@needs_tools
def test_table_rows_are_in_the_chunk_and_pages_kept(sample) -> None:
    c = next(c for c in build_chunks(*sample) if c.key == "PW-CI-PLUS@2#PW-CI-PLUS-3.2#1")
    assert "Major burns | Third-degree burns over 20% of the body" in c.text
    assert (c.page_start, c.page_end, c.parts) == (1, 2, 1)


@needs_tools
def test_chunks_are_deterministic(sample) -> None:
    a, b = build_chunks(*sample), build_chunks(*sample)
    assert [(c.key, c.text_sha256) for c in a] == [(c.key, c.text_sha256) for c in b]


@needs_tools
def test_size_limit_splits_long_clauses(sample) -> None:
    chunks = build_chunks(*sample, max_chars=320)
    parts = [c for c in chunks if c.clause_key == "PW-CI-PLUS@2#PW-CI-PLUS-3.2"]
    assert len(parts) >= 2 and [p.part for p in parts] == list(range(1, len(parts) + 1))
    assert all(p.parts == len(parts) for p in parts)
    assert all(
        p.text.startswith("Critical Illness Plus: Policy Wording — PW-CI-PLUS") for p in parts
    )
    assert any(" | " in p.text for p in parts)  # the table is kept, in its own part
    stats = chunk_statistics(chunks)
    assert stats["split_clauses"] >= 1 and stats["chunks"] > stats["clauses"]


def test_sentence_split_respects_the_limit() -> None:
    text = "One two three. Four five six. Seven eight nine."
    parts = _split_sentences(text, 30)
    assert parts == ["One two three. Four five six.", "Seven eight nine."]
    assert all(len(p) <= 30 for p in parts)


# ---- embedding client ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url", ["http://localhost:11434", "http://127.0.0.1:11434/", "http://[::1]:1"]
)
def test_local_urls_are_accepted(url: str) -> None:
    assert not require_local(url).endswith("/")


@pytest.mark.parametrize("url", ["https://api.example.com", "http://10.0.0.5:11434",
                                 "http://ollama.internal:11434"])  # fmt: skip
def test_remote_urls_are_refused(url: str) -> None:
    with pytest.raises(EmbeddingError, match="must not leave this machine"):
        OllamaEmbedder(model="bge-m3", url=url)


def test_model_slug() -> None:
    assert model_slug("bge-m3") == "bge_m3"
    assert model_slug("qwen3-embedding:0.6b") == "qwen3_embedding_0_6b"
    with pytest.raises(EmbeddingError):
        model_slug("---")


class FakeOllama(BaseHTTPRequestHandler):
    requests: list[dict[str, Any]] = []

    def do_POST(self) -> None:  # noqa: N802 (http.server API)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOllama.requests.append(body)
        if body["model"] == "missing":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"error": "model not found"}')
            return
        vectors = [[float(len(t)), 1.0, 0.0] for t in body["input"]]
        payload = json.dumps({"model": body["model"], "embeddings": vectors}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture(scope="module")
def ollama():
    server = HTTPServer(("127.0.0.1", 0), FakeOllama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_embedder_batches_and_returns_vectors(ollama: str) -> None:
    FakeOllama.requests.clear()
    emb = OllamaEmbedder(model="bge-m3", url=ollama, batch_size=2)
    vectors = emb.embed_documents(["a", "bb", "ccc"])
    assert vectors == [[1.0, 1.0, 0.0], [2.0, 1.0, 0.0], [3.0, 1.0, 0.0]]
    assert [len(r["input"]) for r in FakeOllama.requests] == [2, 1]
    assert FakeOllama.requests[0]["input"] == ["a", "bb"]  # bge-m3: no prefix


def test_model_prefixes_are_applied(ollama: str) -> None:
    FakeOllama.requests.clear()
    emb = OllamaEmbedder(model="nomic-embed-text", url=ollama)
    emb.embed_documents(["clause"])
    emb.embed_query("question")
    assert [r["input"][0] for r in FakeOllama.requests] == [
        "search_document: clause", "search_query: question",
    ]  # fmt: skip


def test_missing_model_and_unreachable_server(ollama: str) -> None:
    with pytest.raises(EmbeddingError, match="not found in Ollama.*ollama pull missing"):
        OllamaEmbedder(model="missing", url=ollama).embed_query("x")
    with pytest.raises(EmbeddingError, match="Cannot reach Ollama"):
        OllamaEmbedder(model="bge-m3", url="http://127.0.0.1:9", timeout=2).embed_query("x")


# ---- graph code --------------------------------------------------------------------------------


def test_names_and_cypher_come_from_the_model_slug() -> None:
    assert emb_property("bge-m3") == "emb_bge_m3"
    assert index_name("bge-m3") == "insuregraph_chunk_bge_m3"
    idx = vector_index_cypher("bge-m3", 1024)
    assert "FOR (c:Chunk) ON c.emb_bge_m3" in idx and "`vector.dimensions`: 1024" in idx
    assert "'cosine'" in idx
    for q in (search_cypher("bge-m3"), self_match_cypher("bge-m3")):
        assert "SEARCH c IN (VECTOR INDEX insuregraph_chunk_bge_m3" in q
        assert "queryNodes" not in q  # deprecated on Neo4j 2026.x
    assert "$sha_prop" in EMBEDDED_SHAS  # dynamic property: no first-run warning


def test_verification_queries_are_read_only() -> None:
    write = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP)\b", re.IGNORECASE)
    queries = [*verification_queries("bge-m3").values(), search_cypher("bge-m3")]
    assert not any(write.search(q) for q in queries)


class FakeEmbedder:
    model = "bge-m3"

    def __init__(self) -> None:
        self.calls: list[int] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(len(texts))
        return [[0.1, 0.2, 0.3] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [0.1, 0.2, 0.3]


class FakeGraph:
    """Remembers which chunks carry which embedding sha, like the real properties."""

    def __init__(self, missing_clauses: bool = False) -> None:
        self.shas: dict[str, str] = {}
        self.missing_clauses = missing_clauses
        self.queries: list[str] = []

    def execute_query(self, query: str, **kwargs: Any):
        self.queries.append(query)
        counters = SimpleNamespace(nodes_created=0, relationships_created=0)
        rows = kwargs.get("rows", [])
        if query == EMBEDDED_SHAS:
            return [{"key": k, "sha": v} for k, v in self.shas.items()], None, None
        if query == set_embeddings_cypher("bge-m3"):
            self.shas.update({r["key"]: r["sha"] for r in rows})
        n = 0 if (self.missing_clauses and "FROM_CLAUSE" in query) else len(rows)
        return [{"n": n}], SimpleNamespace(counters=counters), None


@needs_tools
def test_embedding_is_skipped_for_unchanged_chunks(sample) -> None:
    chunks = build_chunks(*sample)
    graph, embedder = FakeGraph(), FakeEmbedder()
    first = load_chunks_and_embed(graph, "insuregraph", chunks, embedder)
    assert (first.embedded, first.skipped, first.dimensions) == (len(chunks), 0, 3)
    second = load_chunks_and_embed(graph, "insuregraph", chunks, embedder)
    assert (second.embedded, second.skipped) == (0, len(chunks))
    assert embedder.calls == [len(chunks)]  # the model was called once, on the first run
    assert any(q.startswith("CREATE VECTOR INDEX") for q in graph.queries)


@needs_tools
def test_chunks_need_the_document_graph(sample) -> None:
    with pytest.raises(LoadError, match="found no Clause.*load-docs"):
        load_chunks_and_embed(FakeGraph(missing_clauses=True), "insuregraph",
                              build_chunks(*sample), FakeEmbedder())  # fmt: skip


def test_guard_accepts_chunk_nodes() -> None:
    labels = {"Chunk": 1, "Clause": 1, "Customer": 1}
    inv = DatabaseInventory("insuregraph", "x", "Neo4j", "enterprise", "2026", "online", 3,
                            labels, {"FROM_CLAUSE": 1})  # fmt: skip
    guard_target(inv)


# ---- settings ------------------------------------------------------------------------------------


def test_embedding_settings_default_and_override(tmp_path: Path) -> None:
    none = tmp_path / "none.env"
    defaults = load_settings(env_file=none, environ={})
    assert (defaults.embedding_model, defaults.ollama_url) == ("bge-m3", "http://localhost:11434")
    custom = load_settings(env_file=none, environ={"EMBEDDING_MODEL": "nomic-embed-text"})
    assert custom.embedding_model == "nomic-embed-text"
    assert custom.sources["EMBEDDING_MODEL"] == "environment"
