"""``insuregraph`` command-line interface (orchestration only — no business rules here).

Commands:
    insuregraph profile        Write the data-quality report (reports/*.md, *.json).
    insuregraph validate       Run the quality gate; exit 1 if the source data must not be loaded.
    insuregraph config show    Show effective settings and where each came from (secrets masked).

Exit codes:
    0  success / data passed
    1  data failed validation
    2  usage or configuration error (argparse also uses 2)
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from insuregraph import profiling
from insuregraph.config import ConfigError, Settings, load_settings
from insuregraph.ingestion.gate import run_quality_gate
from insuregraph.log import configure_logging

EXIT_OK, EXIT_DATA_INVALID, EXIT_USAGE = 0, 1, 2
MAX_LISTED = 10

logger = logging.getLogger("insuregraph.cli")


def _version() -> str:
    try:
        return version("insuregraph")
    except PackageNotFoundError:  # running from a source tree without installation
        return "unknown"


# --------------------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------------------


def cmd_profile(args: argparse.Namespace, settings: Settings) -> int:
    return profiling.run(args, default_data_dir=settings.data_dir)


def cmd_validate(args: argparse.Namespace, settings: Settings) -> int:
    data_dir = args.data_dir or settings.data_dir
    result = run_quality_gate(data_dir, args.as_of)

    print(f"Quality gate for {data_dir / 'raw'} (as of {result.as_of.isoformat()})")
    if result.dataset is not None:
        counts = ", ".join(f"{k}={v}" for k, v in result.dataset.counts().items())
        print(f"  Contract:      PASS  ({counts})")
    else:
        print(f"  Contract:      FAIL  ({len(result.contract_errors)} violation(s))")
        for err in result.contract_errors[:MAX_LISTED]:
            print(f"    {err}")
        if len(result.contract_errors) > MAX_LISTED:
            print(f"    ... {len(result.contract_errors) - MAX_LISTED} more")

    status = "PASS" if not result.errors else "FAIL"
    print(
        f"  Dataset rules: {status}  "
        f"({len(result.errors)} error(s), {len(result.warnings)} warning(s))"
    )
    for f in result.errors[:MAX_LISTED]:
        print(f"    {f.severity} {f.check} {f.table} {f.record_id} {f.column}: {f.message}")
    if len(result.errors) > MAX_LISTED:
        print(f"    ... {len(result.errors) - MAX_LISTED} more (run `insuregraph profile`)")

    print(f"Result: {'PASS' if result.passed else 'FAIL'}")
    return EXIT_OK if result.passed else EXIT_DATA_INVALID


def cmd_config_show(args: argparse.Namespace, settings: Settings) -> int:
    neo = settings.neo4j
    rows = [
        ("NEO4J_URI", neo.uri),
        ("NEO4J_USERNAME", neo.username),
        ("NEO4J_PASSWORD", "****" if neo.password else None),
        ("NEO4J_DATABASE", neo.database),
        ("INSUREGRAPH_DATA_DIR", str(settings.data_dir)),
        ("INSUREGRAPH_LOG_LEVEL", settings.log_level),
    ]
    print(f"env file: {settings.env_file or 'none found'}")
    for name, value in rows:
        source = settings.sources.get(name, "not set")
        print(f"  {name:<22} {value if value is not None else '<not set>':<28} ({source})")
    try:
        neo.require()
        print("Neo4j settings: complete (connection not tested)")
    except ConfigError as exc:
        print(f"Neo4j settings: incomplete — {exc}")
    return EXIT_OK


# --------------------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="insuregraph",
        description="InsureGraph — insurance knowledge graph learning project.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    parser.add_argument(
        "--env-file", type=Path, default=Path(".env"), help="Default: .env (optional)"
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default=None,
        help="Overrides INSUREGRAPH_LOG_LEVEL (default INFO)",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p_profile = sub.add_parser("profile", help="Write the data-quality report")
    profiling.add_arguments(p_profile)
    p_profile.set_defaults(handler=cmd_profile)

    p_validate = sub.add_parser("validate", help="Run the source-data quality gate")
    p_validate.add_argument("--data-dir", type=Path, default=None, help="Default: data")
    p_validate.add_argument(
        "--as-of", type=date.fromisoformat, default=None, help="Default: profile snapshot_date"
    )
    p_validate.set_defaults(handler=cmd_validate)

    p_config = sub.add_parser("config", help="Inspect configuration")
    config_sub = p_config.add_subparsers(dest="config_command", required=True, metavar="ACTION")
    p_show = config_sub.add_parser("show", help="Show effective settings (secrets masked)")
    p_show.set_defaults(handler=cmd_config_show)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        settings = load_settings(env_file=args.env_file)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    configure_logging(args.log_level or settings.log_level, secrets=settings.secrets())
    logger.debug("Running command %r", args.command)
    try:
        return int(args.handler(args, settings))
    except (ConfigError, FileNotFoundError, ValueError) as exc:
        logger.error("%s", exc)
        return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
