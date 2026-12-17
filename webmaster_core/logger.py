"""Structured logging for WEBMASTER CLI with secret redaction."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from webmaster_core.config import load_config
from webmaster_core.models import utc_now_iso
from webmaster_core.security import redact_secrets


def get_logger(name: str = "webmaster") -> logging.Logger:
    """Return a configured logger writing structured JSONL to logs/webmaster.log."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    cfg = load_config()
    logs_dir = Path(cfg.logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "webmaster.log"

    handler = RotatingFileHandler(
        log_file,
        maxBytes=5_242_880,
        backupCount=5,
        encoding="utf-8",
    )
    formatter = logging.Formatter("%(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def log_structured(
    level: str,
    category: str,
    action: str,
    message: str,
    project_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Write a redacted structured JSON log entry to disk."""
    logger = get_logger()
    safe_msg = redact_secrets(message)
    safe_details = json.loads(redact_secrets(json.dumps(details or {})))
    entry = {
        "timestamp": utc_now_iso(),
        "level": level.lower(),
        "category": category,
        "action": action,
        "message": safe_msg,
        "project_id": project_id,
        "details": safe_details,
    }
    logger.info(json.dumps(entry))


def read_system_logs(limit: int = 200, level: str | None = None) -> list[dict[str, Any]]:
    """Read recent structured entries from webmaster.log."""
    cfg = load_config()
    log_file = Path(cfg.logs_dir) / "webmaster.log"
    if not log_file.exists():
        return []
    lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    entries: list[dict[str, Any]] = []
    for raw in reversed(lines):
        if not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"timestamp": "", "level": "info", "category": "raw", "action": "log", "message": raw}
        if level and parsed.get("level", "").lower() != level.lower():
            continue
        entries.append(parsed)
        if len(entries) >= limit:
            break
    return entries
