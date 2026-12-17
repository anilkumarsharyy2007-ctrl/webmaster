"""SQLite metadata repository for WEBMASTER CLI (schema-compatible with Prisma)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from webmaster_core.config import load_config
from webmaster_core.logger import log_structured
from webmaster_core.models import utc_now_iso
from webmaster_core.security import redact_secrets

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    path TEXT NOT NULL UNIQUE,
    framework TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '1.0.0',
    package_manager TEXT,
    install_status TEXT NOT NULL DEFAULT 'pending',
    running_status TEXT NOT NULL DEFAULT 'stopped',
    assigned_port INTEGER,
    frontend_entry TEXT,
    backend_entry TEXT,
    build_command TEXT,
    dev_command TEXT,
    prod_command TEXT,
    install_command TEXT,
    env_file TEXT,
    database_id TEXT,
    storage_path TEXT,
    storage_bytes INTEGER NOT NULL DEFAULT 0,
    last_backup_at TEXT,
    last_deployment_at TEXT,
    restart_policy TEXT NOT NULL DEFAULT 'on-failure',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS managed_databases (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    engine TEXT NOT NULL DEFAULT 'sqlite',
    file_path TEXT,
    connection_uri TEXT,
    project_id TEXT,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    table_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'healthy',
    last_checked_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL UNIQUE,
    pid INTEGER,
    port INTEGER,
    command TEXT NOT NULL,
    cwd TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'stopped',
    restart_policy TEXT NOT NULL DEFAULT 'on-failure',
    restart_count INTEGER NOT NULL DEFAULT 0,
    stdout_log TEXT,
    stderr_log TEXT,
    started_at TEXT,
    stopped_at TEXT,
    exit_code INTEGER
);

CREATE TABLE IF NOT EXISTS backups (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    database_id TEXT,
    backup_type TEXT NOT NULL,
    archive_path TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    verified INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deployments (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    adapter TEXT NOT NULL,
    environment TEXT NOT NULL DEFAULT 'production',
    status TEXT NOT NULL,
    build_output_path TEXT,
    target_url TEXT,
    artifact_path TEXT,
    log_path TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id TEXT PRIMARY KEY,
    level TEXT NOT NULL DEFAULT 'info',
    category TEXT NOT NULL,
    action TEXT NOT NULL,
    message TEXT NOT NULL,
    project_id TEXT,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    actor TEXT NOT NULL DEFAULT 'cli',
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    status TEXT NOT NULL DEFAULT 'success',
    ip_address TEXT,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    created_at TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    csrf_token TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def get_db_path(home_dir: Path | None = None) -> Path:
    cfg = load_config(home_dir)
    db_path = Path(cfg.metadata_db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


def init_metadata_db(home_dir: Path | None = None) -> Path:
    """Create and initialize the Webmaster internal SQLite metadata database."""
    db_path = get_db_path(home_dir)
    conn = sqlite3.connect(db_path, timeout=10.0)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()
    return db_path


@contextmanager
def get_connection(home_dir: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection configured with Row factory and WAL mode."""
    db_path = init_metadata_db(home_dir)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def new_id(prefix: str = "") -> str:
    uid = uuid.uuid4().hex[:12]
    return f"{prefix}_{uid}" if prefix else uid


def record_activity(
    level: str,
    category: str,
    action: str,
    message: str,
    project_id: str | None = None,
    details: dict[str, Any] | None = None,
    home_dir: Path | None = None,
) -> str:
    """Record an activity event in SQLite and structured log file."""
    safe_message = redact_secrets(message)
    safe_details = redact_secrets(json.dumps(details or {}))
    entry_id = new_id("act")
    now = utc_now_iso()
    with get_connection(home_dir) as conn:
        conn.execute(
            """
            INSERT INTO activity_logs (id, level, category, action, message, project_id, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (entry_id, level.lower(), category, action, safe_message, project_id, safe_details, now),
        )
    log_structured(level, category, action, safe_message, project_id=project_id, details=details)
    return entry_id


def record_audit(
    actor: str,
    action: str,
    target_type: str,
    target_id: str | None = None,
    status: str = "success",
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
    home_dir: Path | None = None,
) -> str:
    """Record an immutable security audit log entry."""
    entry_id = new_id("aud")
    now = utc_now_iso()
    safe_details = redact_secrets(json.dumps(details or {}))
    with get_connection(home_dir) as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (id, actor, action, target_type, target_id, status, ip_address, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (entry_id, actor, action, target_type, target_id, status, ip_address, safe_details, now),
        )
    return entry_id


def list_activities(limit: int = 50, level: str | None = None, home_dir: Path | None = None) -> list[dict[str, Any]]:
    with get_connection(home_dir) as conn:
        if level:
            rows = conn.execute(
                "SELECT * FROM activity_logs WHERE level = ? ORDER BY created_at DESC LIMIT ?",
                (level.lower(), limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM activity_logs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]


def list_audit_logs(limit: int = 100, home_dir: Path | None = None) -> list[dict[str, Any]]:
    with get_connection(home_dir) as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
