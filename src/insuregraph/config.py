"""Explicit, typed configuration from environment variables and an optional ``.env`` file.

Precedence (highest first):  real environment variables  >  ``.env`` file  >  defaults.

Rules:
- Neo4j connection values have **no defaults**. The learner's local URI, user, password and
  database must be configured explicitly; nothing is assumed. Missing values are reported only
  when a component actually needs them (``Neo4jSettings.require()``), so commands that do not
  touch Neo4j (profile, validate) work without a ``.env``.
- The password is wrapped in ``Secret`` so it cannot leak via ``print``, f-strings, logging or
  tracebacks. Call ``.reveal()`` only at the point of use (the driver call).
- ``.env`` is read with ``interpolate=False``: a password such as ``pa$$word`` is kept literally
  instead of having ``$word`` expanded as a variable.
- ``os.environ`` is never modified.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from dotenv import dotenv_values

NEO4J_SCHEMES = frozenset({"bolt", "bolt+s", "bolt+ssc", "neo4j", "neo4j+s", "neo4j+ssc"})
PLACEHOLDER_PASSWORDS = frozenset({"change_me", "changeme", "password", "neo4j"})
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")

DEFAULT_ENV_FILE = Path(".env")
DEFAULT_DATA_DIR = Path("data")
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_EMBEDDING_MODEL = "bge-m3"  # learner-approved in M9 (local, via Ollama)
DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_LLM_MODEL = "qwen3.5:9b"  # learner-approved in M10 (local, via Ollama)
# RAG retrieval settings (M14c): the M10 values, now configurable and validated.
DEFAULT_RAG_K = 5  # clauses given to the model
DEFAULT_RAG_THRESHOLD = 0.75  # min top cosine score to answer when there are no graph facts
DEFAULT_RAG_FETCH = 20  # chunks fetched per question before re-ordering and cutting to k


class ConfigError(ValueError):
    """Configuration is missing or invalid. The message says which variable to fix."""


class Secret:
    """A string that never shows its value when printed, formatted or logged."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Secret('****')"

    def __str__(self) -> str:
        return "****"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and other._value == self._value

    def __hash__(self) -> int:
        return hash(self._value)


@dataclass(frozen=True)
class Neo4jSettings:
    uri: str | None
    username: str | None
    password: Secret | None
    database: str | None

    def require(self) -> Neo4jSettings:
        """Return self if complete and usable for a connection, else raise ``ConfigError``."""
        missing = [
            name
            for name, value in (
                ("NEO4J_URI", self.uri),
                ("NEO4J_USERNAME", self.username),
                ("NEO4J_PASSWORD", self.password),
                ("NEO4J_DATABASE", self.database),
            )
            if value is None
        ]
        if missing:
            raise ConfigError(
                f"Missing Neo4j settings: {', '.join(missing)}. "
                "Copy .env.example to .env and set them (never commit .env)."
            )
        assert self.password is not None
        if self.password.reveal().lower() in PLACEHOLDER_PASSWORDS:
            raise ConfigError(
                "NEO4J_PASSWORD is still a placeholder value; set your real local password in .env"
            )
        return self


@dataclass(frozen=True)
class Settings:
    neo4j: Neo4jSettings
    data_dir: Path
    log_level: str
    env_file: Path | None
    #: variable name -> where its value came from: "environment", ".env" or "default"
    sources: dict[str, str] = field(default_factory=dict, compare=False)
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    ollama_url: str = DEFAULT_OLLAMA_URL
    llm_model: str = DEFAULT_LLM_MODEL
    rag_k: int = DEFAULT_RAG_K
    rag_threshold: float = DEFAULT_RAG_THRESHOLD
    rag_fetch: int = DEFAULT_RAG_FETCH

    def secrets(self) -> tuple[str, ...]:
        """Raw secret values, for log redaction only."""
        return (self.neo4j.password.reveal(),) if self.neo4j.password else ()


def _validate_uri(uri: str) -> str:
    parts = urlsplit(uri)
    if parts.scheme not in NEO4J_SCHEMES or not parts.hostname:
        raise ConfigError(
            f"NEO4J_URI {uri!r} is not a valid Neo4j URI; expected <scheme>://<host>[:port] "
            f"with scheme in {sorted(NEO4J_SCHEMES)}"
        )
    try:
        parts.port  # noqa: B018 — raises ValueError for a non-numeric or out-of-range port
    except ValueError as exc:
        raise ConfigError(f"NEO4J_URI {uri!r} has an invalid port") from exc
    return uri


def load_settings(
    env_file: Path | None = DEFAULT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """Build ``Settings`` from ``environ`` (default ``os.environ``) layered over ``env_file``.

    ``env_file=None`` disables .env loading (useful in tests and CI). A missing .env file is not
    an error. Empty values (``KEY=``) count as unset.
    """
    environ = os.environ if environ is None else environ
    file_values: dict[str, str | None] = {}
    used_env_file: Path | None = None
    if env_file is not None and env_file.is_file():
        file_values = dict(dotenv_values(env_file, interpolate=False))
        used_env_file = env_file

    sources: dict[str, str] = {}

    def get(name: str, default: str | None = None) -> str | None:
        env_value = environ.get(name)
        if env_value:
            sources[name] = "environment"
            return env_value
        file_value = file_values.get(name)
        if file_value:
            sources[name] = ".env"
            return file_value
        sources[name] = "default" if default is not None else "not set"
        return default

    uri = get("NEO4J_URI")
    password = get("NEO4J_PASSWORD")
    neo4j = Neo4jSettings(
        uri=_validate_uri(uri) if uri else None,
        username=get("NEO4J_USERNAME"),
        password=Secret(password) if password else None,
        database=get("NEO4J_DATABASE"),
    )

    log_level = (get("INSUREGRAPH_LOG_LEVEL", DEFAULT_LOG_LEVEL) or DEFAULT_LOG_LEVEL).upper()
    if log_level not in LOG_LEVELS:
        raise ConfigError(f"INSUREGRAPH_LOG_LEVEL {log_level!r} must be one of {LOG_LEVELS}")

    data_dir = Path(get("INSUREGRAPH_DATA_DIR", str(DEFAULT_DATA_DIR)) or DEFAULT_DATA_DIR)

    embedding_model = get("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL) or DEFAULT_EMBEDDING_MODEL
    ollama_url = get("OLLAMA_URL", DEFAULT_OLLAMA_URL) or DEFAULT_OLLAMA_URL
    llm_model = get("LLM_MODEL", DEFAULT_LLM_MODEL) or DEFAULT_LLM_MODEL
    provider = get("LLM_PROVIDER", "ollama") or "ollama"
    if provider != "ollama":
        raise ConfigError(
            f"LLM_PROVIDER {provider!r} is not supported; only local 'ollama' is approved "
            "(a remote or paid provider needs learner approval and a code change)"
        )

    def number(name: str, default: float, kind: type, low: float, high: float) -> Any:
        raw = get(name, str(default))
        try:
            value = kind(raw)
        except (TypeError, ValueError):
            raise ConfigError(f"{name} {raw!r} is not a valid {kind.__name__}") from None
        if not low <= value <= high:
            raise ConfigError(f"{name} {value} must be between {low} and {high}")
        return value

    rag_k = number("RAG_K", DEFAULT_RAG_K, int, 1, 20)
    rag_threshold = number("RAG_THRESHOLD", DEFAULT_RAG_THRESHOLD, float, 0.0, 1.0)
    rag_fetch = number("RAG_FETCH", DEFAULT_RAG_FETCH, int, 1, 200)
    if rag_fetch < rag_k:
        raise ConfigError(f"RAG_FETCH {rag_fetch} must be at least RAG_K {rag_k}")

    logging.getLogger(__name__).debug("Loaded settings (env file: %s)", used_env_file or "none")
    return Settings(
        neo4j=neo4j,
        data_dir=data_dir,
        log_level=log_level,
        env_file=used_env_file,
        sources=sources,
        embedding_model=embedding_model,
        ollama_url=ollama_url,
        llm_model=llm_model,
        rag_k=rag_k,
        rag_threshold=rag_threshold,
        rag_fetch=rag_fetch,
    )
