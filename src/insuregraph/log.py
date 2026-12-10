"""Logging setup: human-readable lines on stderr, with secret values redacted.

Named ``log`` (not ``logging``) to avoid shadowing the standard-library module.

Conventions for the codebase:
- Modules use ``logger = logging.getLogger(__name__)`` and never configure logging themselves;
  only the CLI entry point calls ``configure_logging``.
- Log counts, IDs and paths — never full records or credentials.
- Logs go to stderr so stdout carries only command output (pipe-friendly).
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterable

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
REDACTED = "****"
_HANDLER_NAME = "insuregraph"


class RedactingFilter(logging.Filter):
    """Replace known secret values in the final message text with ``****``.

    Defence in depth: ``config.Secret`` already prevents most leaks; this catches a secret that
    reaches a log call as a plain string (e.g. inside an exception message from a library).
    """

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        # Longest first so a secret that contains another is fully masked.
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def filter(self, record: logging.LogRecord) -> bool:
        if self._secrets:
            message = record.getMessage()
            for secret in self._secrets:
                message = message.replace(secret, REDACTED)
            record.msg, record.args = message, None
        return True


def configure_logging(level: str = "INFO", secrets: Iterable[str] = ()) -> logging.Handler:
    """Install (or replace) the InsureGraph stderr handler on the root logger. Idempotent."""
    root = logging.getLogger()
    for existing in [h for h in root.handlers if h.get_name() == _HANDLER_NAME]:
        root.removeHandler(existing)
    handler = logging.StreamHandler(sys.stderr)
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(logging.Formatter(FORMAT))
    handler.addFilter(RedactingFilter(secrets))
    root.addHandler(handler)
    root.setLevel(level)
    return handler
