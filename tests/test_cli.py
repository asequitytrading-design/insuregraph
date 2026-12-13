"""Tests for the ``insuregraph`` CLI and the quality gate it orchestrates."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from insuregraph.cli import EXIT_DATA_INVALID, EXIT_OK, EXIT_USAGE, main
from insuregraph.ingestion.gate import run_quality_gate

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
NEGATIVE = REPO / "tests" / "fixtures" / "negative" / "v1.0.0_rule_violations"
NEO4J_VARS = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD", "NEO4J_DATABASE")


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """No real .env or NEO4J_* variables leak into CLI tests."""
    for name in (*NEO4J_VARS, "INSUREGRAPH_DATA_DIR", "INSUREGRAPH_LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path / "no.env"


def run(capsys: pytest.CaptureFixture[str], env_file: Path, *args: str) -> tuple[int, str, str]:
    code = main(["--env-file", str(env_file), *args])
    out, err = capsys.readouterr()
    return code, out, err


# ---- help and version -------------------------------------------------------------------


@pytest.mark.parametrize("args", [["--help"], ["validate", "--help"], ["config", "show", "--help"]])
def test_help_exits_zero(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 0
    assert "usage: insuregraph" in capsys.readouterr().out


def test_extract_help_lists_its_options(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["extract", "--help"])
    out = capsys.readouterr().out
    assert exc.value.code == 0
    for option in ("--method", "--report", "--corpus", "--llm-model", "--limit", "--out", "llm"):
        assert option in out, option


def test_resolve_help_lists_its_options(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["resolve", "--help"])
    out = capsys.readouterr().out
    assert exc.value.code == 0
    for option in ("--extraction", "--out", "--report"):
        assert option in out, option


def test_link_concepts_help_lists_its_options(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["neo4j", "link-concepts", "--help"])
    out = capsys.readouterr().out
    assert exc.value.code == 0
    for option in ("--dry-run", "--extraction", "--corpus"):
        assert option in out, option


def test_rdf_links_help_lists_its_options(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["rdf", "links", "--help"])
    out = capsys.readouterr().out
    assert exc.value.code == 0
    for option in ("--shapes", "--out", "--report-dir", "--extraction"):
        assert option in out, option


def test_link_policies_help_lists_its_options(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["neo4j", "link-policies", "--help"])
    out = capsys.readouterr().out
    assert exc.value.code == 0
    for option in ("--dry-run", "--corpus", "--data-dir"):
        assert option in out, option


def test_eval_answers_help_lists_its_options(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["eval", "answers", "--help"])
    out = capsys.readouterr().out
    assert exc.value.code == 0
    for option in ("--k", "--threshold", "--llm-model", "--limit", "--report"):
        assert option in out, option


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.startswith("insuregraph ")


@pytest.mark.parametrize("args", [[], ["nonsense"], ["config"]])
def test_usage_errors_exit_two(args: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == EXIT_USAGE


# ---- validate ----------------------------------------------------------------------------


def test_validate_passes_on_source_dataset(capsys, isolated_env: Path) -> None:
    code, out, _ = run(capsys, isolated_env, "validate", "--data-dir", str(DATA))
    assert code == EXIT_OK
    assert "Contract:      PASS" in out and "customers=350" in out and "Result: PASS" in out


def test_validate_fails_on_negative_fixture(capsys, isolated_env: Path) -> None:
    code, out, _ = run(capsys, isolated_env, "validate", "--data-dir", str(NEGATIVE))
    assert code == EXIT_DATA_INVALID
    assert "Contract:      FAIL" in out and "CLM00013" in out  # record-level payment rule
    assert "claim_before_issue" in out and "minor_policyholder" in out  # dataset rules
    assert "Result: FAIL" in out


def test_validate_without_reference_date_is_usage_error(capsys, isolated_env, tmp_path) -> None:
    data = tmp_path / "data"
    shutil.copytree(DATA / "raw", data / "raw")
    (data / "DATASET_PROFILE.json").write_text(json.dumps({"counts": {}}))
    code, _, err = run(capsys, isolated_env, "validate", "--data-dir", str(data))
    assert code == EXIT_USAGE and "snapshot_date" in err


def test_gate_result_separates_layers() -> None:
    result = run_quality_gate(NEGATIVE)
    assert result.dataset is None and len(result.contract_errors) == 1
    assert {f.check for f in result.errors} == {
        "claim_before_issue",
        "claim_payment_status",
        "minor_policyholder",
    }
    assert not result.passed


# ---- profile -----------------------------------------------------------------------------


def test_profile_writes_reports(capsys, isolated_env: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "reports"
    code, out, _ = run(
        capsys, isolated_env, "profile", "--data-dir", str(DATA), "--out-dir", str(out_dir)
    )
    assert code == EXIT_OK and "Errors: 0" in out
    assert (out_dir / "dataset_quality_report.md").is_file()
    # Same bytes as the committed report: CLI and `python -m insuregraph.profiling` agree.
    committed = REPO / "reports" / "dataset_quality_summary.json"
    produced = out_dir / "dataset_quality_summary.json"
    assert produced.read_bytes() == committed.read_bytes()


def test_profile_respects_data_dir_from_settings(
    capsys, isolated_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INSUREGRAPH_DATA_DIR", str(NEGATIVE))
    code, out, _ = run(
        capsys, isolated_env, "profile", "--out-dir", str(tmp_path / "r"), "--fail-on-error"
    )
    assert code == EXIT_DATA_INVALID and "Errors: 3" in out


# ---- config show -------------------------------------------------------------------------


def test_config_show_without_env_lists_missing(capsys, isolated_env: Path) -> None:
    code, out, _ = run(capsys, isolated_env, "config", "show")
    assert code == EXIT_OK
    assert "env file: none found" in out and "incomplete" in out and "<not set>" in out


def test_config_show_never_prints_password(capsys, tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "NEO4J_URI=bolt://localhost:7687\nNEO4J_USERNAME=neo4j\n"
        "NEO4J_PASSWORD=very-secret-pw\nNEO4J_DATABASE=insuregraph\n"
    )
    code, out, err = run(capsys, env, "--log-level", "DEBUG", "config", "show")
    assert code == EXIT_OK
    assert "very-secret-pw" not in out + err
    assert "NEO4J_PASSWORD         ****" in out and "(.env)" in out
    assert "complete (connection not tested)" in out


def test_invalid_config_is_usage_error(capsys, isolated_env: Path, monkeypatch) -> None:
    monkeypatch.setenv("NEO4J_URI", "http://localhost:7474")
    code, _, err = run(capsys, isolated_env, "config", "show")
    assert code == EXIT_USAGE and "NEO4J_URI" in err


def test_logs_go_to_stderr_not_stdout(capsys, isolated_env: Path) -> None:
    code, out, err = run(capsys, isolated_env, "validate", "--data-dir", str(DATA))
    assert code == EXIT_OK
    assert "INFO" in err and "insuregraph.ingestion.gate" in err
    assert "INFO" not in out
