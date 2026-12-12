"""Local embeddings through Ollama's HTTP API (Milestone 9).

Decision (learner): ``bge-m3`` via Ollama on this machine. Data-transfer rule: **document text
must not leave the machine**, so the client refuses any ``OLLAMA_URL`` whose host is not the
local loopback. Using a remote or paid embedding service would be a code change plus explicit
learner approval, never a configuration slip.

Uses only the standard library (``urllib``): ``POST {url}/api/embed`` with
``{"model": ..., "input": [texts]}`` returns ``{"embeddings": [[float, ...], ...]}``.
Some models expect task prefixes on documents and queries; ``PREFIXES`` holds the known ones
(bge-m3 needs none).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
#: model -> (document prefix, query prefix)
PREFIXES: dict[str, tuple[str, str]] = {
    "nomic-embed-text": ("search_document: ", "search_query: "),
}


class EmbeddingError(RuntimeError):
    """The embedding service is unreachable, refused, or returned something unexpected."""


def model_slug(model: str) -> str:
    """Safe identifier for property and index names: ``bge-m3`` -> ``bge_m3``."""
    slug = re.sub(r"[^a-z0-9]+", "_", model.lower()).strip("_")
    if not slug:
        raise EmbeddingError(f"Cannot derive a name from model {model!r}")
    return slug


def require_local(url: str) -> str:
    host = urlsplit(url).hostname
    if host not in LOCAL_HOSTS:
        raise EmbeddingError(
            f"OLLAMA_URL host {host!r} is not local. Document text must not leave this machine; "
            "a remote embedding service needs explicit approval and a code change."
        )
    return url.rstrip("/")


@dataclass
class OllamaEmbedder:
    model: str
    url: str
    batch_size: int = 16
    timeout: float = 120.0

    def __post_init__(self) -> None:
        self.url = require_local(self.url)

    def _post(self, texts: list[str]) -> list[list[float]]:
        body = json.dumps({"model": self.model, "input": texts}).encode("utf-8")
        req = urllib.request.Request(f"{self.url}/api/embed", data=body,
                                     headers={"Content-Type": "application/json"})  # fmt: skip
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 (local only)
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            if exc.code == 404:
                hint = f"`ollama pull {self.model}`"
                raise EmbeddingError(
                    f"Model {self.model!r} not found in Ollama ({hint}): {detail}"
                ) from exc
            raise EmbeddingError(f"Ollama returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise EmbeddingError(
                f"Cannot reach Ollama at {self.url} ({exc}); is it running (`ollama serve`)?"
            ) from exc
        vectors = data.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise EmbeddingError(f"Unexpected response from Ollama: keys {sorted(data)}")
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        prefix = PREFIXES.get(self.model, ("", ""))[0]
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            out += self._post([prefix + t for t in texts[i : i + self.batch_size]])
        dims = {len(v) for v in out}
        if len(dims) > 1:
            raise EmbeddingError(f"Inconsistent embedding sizes {sorted(dims)}")
        return out

    def embed_query(self, text: str) -> list[float]:
        prefix = PREFIXES.get(self.model, ("", ""))[1]
        return self._post([prefix + text])[0]
