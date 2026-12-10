"""Tests for configuration loading and secret handling."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from insuregraph.config import ConfigError, Secret, load_settings
from insuregraph.log import RedactingFilter, configure_logging

COMPLETE = {
    "NEO4J_URI": "bolt://localhost:7687",
    "NEO4J_USERNAME": "neo4j",
    "NEO4J_PASSWORD": "s3cret-pw",
    "NEO4J_DATABASE": "insuregraph",
}


def env_file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


# ---- precedence and defaults -----------------------------------------------------------


def test_nothing_configured_gives_no_neo4j_defaults(tmp_path: Path) -> None:
    s = load_settings(env_file=tmp_path / "missing.env", environ={})
    assert (s.neo4j.uri, s.neo4j.username, s.neo4j.password, s.neo4j.database) == (None,) * 4
    assert s.data_dir == Path("data") and s.log_level == "INFO"
    assert s.env_file is None
    assert s.sources["NEO4J_URI"] == "not set" and s.sources["INSUREGRAPH_LOG_LEVEL"] == "default"


def test_env_file_values_are_used(tmp_path: Path) -> None:
    path = env_file(tmp_path, "\n".join(f"{k}={v}" for k, v in COMPLETE.items()))
    s = load_settings(env_file=path, environ={})
    assert s.neo4j.uri == "bolt://localhost:7687" and s.neo4j.database == "insuregraph"
    assert s.neo4j.password == Secret("s3cret-pw")
    assert s.sources["NEO4J_URI"] == ".env" and s.env_file == path


def test_environment_overrides_env_file(tmp_path: Path) -> None:
    path = env_file(tmp_path, "NEO4J_DATABASE=from_file\n")
    s = load_settings(env_file=path, environ={"NEO4J_DATABASE": "from_env"})
    assert s.neo4j.database == "from_env" and s.sources["NEO4J_DATABASE"] == "environment"


def test_empty_values_count_as_unset(tmp_path: Path) -> None:
    path = env_file(tmp_path, "NEO4J_USERNAME=\nNEO4J_DATABASE\n")
    s = load_settings(env_file=path, environ={"NEO4J_URI": ""})
    assert s.neo4j.uri is None and s.neo4j.username is None and s.neo4j.database is None


def test_dollar_in_password_is_not_interpolated(tmp_path: Path) -> None:
    path = env_file(tmp_path, "HOME_DIR=/x\nNEO4J_PASSWORD=pa$$word${HOME_DIR}\n")
    s = load_settings(env_file=path, environ={})
    assert s.neo4j.password is not None
    assert s.neo4j.password.reveal() == "pa$$word${HOME_DIR}"


def test_environ_is_not_modified(tmp_path: Path) -> None:
    environ: dict[str, str] = {}
    load_settings(env_file=env_file(tmp_path, "NEO4J_URI=bolt://h:7687\n"), environ=environ)
    assert environ == {}


# ---- validation --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "uri", ["bolt://localhost:7687", "neo4j+s://db.example.test", "bolt+ssc://127.0.0.1:7687"]
)
def test_valid_uris(uri: str) -> None:
    assert load_settings(env_file=None, environ={"NEO4J_URI": uri}).neo4j.uri == uri


@pytest.mark.parametrize(
    "uri", ["localhost:7687", "http://localhost:7474", "bolt://", "bolt://h:99999", "bolt//h"]
)
def test_invalid_uris_are_rejected(uri: str) -> None:
    with pytest.raises(ConfigError, match="NEO4J_URI"):
        load_settings(env_file=None, environ={"NEO4J_URI": uri})


def test_invalid_log_level_is_rejected() -> None:
    with pytest.raises(ConfigError, match="INSUREGRAPH_LOG_LEVEL"):
        load_settings(env_file=None, environ={"INSUREGRAPH_LOG_LEVEL": "LOUD"})


def test_log_level_is_case_insensitive() -> None:
    assert load_settings(env_file=None, environ={"INSUREGRAPH_LOG_LEVEL": "debug"}).log_level == (
        "DEBUG"
    )


def test_require_reports_every_missing_variable() -> None:
    s = load_settings(env_file=None, environ={"NEO4J_URI": "bolt://h:7687"})
    with pytest.raises(ConfigError) as exc:
        s.neo4j.require()
    msg = str(exc.value)
    assert "NEO4J_USERNAME" in msg and "NEO4J_PASSWORD" in msg and "NEO4J_DATABASE" in msg
    assert "NEO4J_URI" not in msg


@pytest.mark.parametrize("placeholder", ["change_me", "PASSWORD", "neo4j"])
def test_require_rejects_placeholder_password(placeholder: str) -> None:
    s = load_settings(env_file=None, environ={**COMPLETE, "NEO4J_PASSWORD": placeholder})
    with pytest.raises(ConfigError, match="placeholder"):
        s.neo4j.require()


def test_require_accepts_complete_settings() -> None:
    s = load_settings(env_file=None, environ=COMPLETE)
    assert s.neo4j.require() is s.neo4j


# ---- secrets never leak ------------------------------------------------------------------


def test_secret_is_masked_in_every_text_form() -> None:
    s = load_settings(env_file=None, environ=COMPLETE)
    for text in (repr(s), str(s), f"{s.neo4j}", repr(s.neo4j.password), f"{s.neo4j.password}"):
        assert "s3cret-pw" not in text


def test_redacting_filter_masks_secret_in_message_and_args() -> None:
    record = logging.LogRecord(
        "t", logging.INFO, __file__, 1, "auth %s failed", ("s3cret-pw",), None
    )
    RedactingFilter(["s3cret-pw"]).filter(record)
    assert record.getMessage() == "auth **** failed"


def test_configure_logging_is_idempotent_and_redacts(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", secrets=["s3cret-pw"])
    configure_logging("INFO", secrets=["s3cret-pw"])
    logging.getLogger("insuregraph.test").info("driver said: bad password s3cret-pw")
    err = capsys.readouterr().err
    assert err.count("driver said") == 1  # one handler, not two
    assert "s3cret-pw" not in err and "****" in err
