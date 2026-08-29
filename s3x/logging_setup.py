"""Structured logging for S3X.

Key=value structured lines with timestamp, level, module; credential-looking
values are redacted defensively. Never logs AWS secrets (nothing in the app
handles them, but redaction guards against accidental echo of env/config).
"""

from __future__ import annotations

import logging
import re
import sys

from .config import get_config

_SECRET_RE = re.compile(
    r"(?i)(aws_secret_access_key|secret[_-]?key|session[_-]?token|authorization|password)"
    r"([=:\s\"']+)([A-Za-z0-9/+=._-]{8,})")


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = super().format(record)
        return _SECRET_RE.sub(r"\1\2***REDACTED***", out)


def setup_logging() -> None:
    cfg = get_config()
    root = logging.getLogger()
    if getattr(root, "_s3x_configured", False):
        return
    level = getattr(logging, cfg.log_level.upper(), logging.INFO)
    fmt = RedactingFormatter(
        "%(asctime)s level=%(levelname)s module=%(name)s msg=%(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S")
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(fmt)
    root.addHandler(handler)
    if cfg.log_file:
        fh = logging.FileHandler(cfg.log_file)
        fh.setFormatter(fmt)
        root.addHandler(fh)
    root.setLevel(level)
    logging.getLogger("botocore").setLevel(max(level, logging.WARNING))
    logging.getLogger("boto3").setLevel(max(level, logging.WARNING))
    logging.getLogger("urllib3").setLevel(max(level, logging.WARNING))
    root._s3x_configured = True  # type: ignore[attr-defined]
