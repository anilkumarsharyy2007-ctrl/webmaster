"""Isolated SQLite database for WEBMASTER DRIVE metadata, indexing, junctions, and history."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from webmaster_core.config import get_webmaster_home
from webmaster_core.db import new_id
from webmaster_core.models import utc_now_iso
from webmaster_core.security import redact_secrets

DRIVE_SCHEMA_SQL = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS drive_files (
    relative_path TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    is_dir INTEGER NOT NULL DEFAULT 0,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT 'other',
    location_tier TEXT NOT NULL DEFAULT 'primary',
    indexed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drive_junctions (
    junction_path TEXT PRIMARY KEY,
    target_path TEXT NOT NULL,
    created_by TEXT NOT NULL DEFAULT 'webmaster',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drive_sync_state (
    relative_path TEXT PRIMARY KEY,
    is_dir INTEGER NOT NULL DEFAULT 0,
    primary_mtime_ns INTEGER NOT NULL DEFAULT 0,
    primary_size INTEGER NOT NULL DEFAULT 0,
    primary_hash TEXT,
    desktop_mtime_ns INTEGER NOT NULL DEFAULT 0,
    desktop_size INTEGER NOT NULL DEFAULT 0,
    desktop_hash TEXT,
    last_synced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drive_conflicts (
    id TEXT PRIMARY KEY,
    relative_path TEXT NOT NULL,
    conflict_copy_path TEXT NOT NULL,
    reason TEXT NOT NULL,
    resolved INTEGER NOT NULL DEFAULT 0,
    detected_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drive_operations (
    id TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    source_path TEXT,
    dest_path TEXT,
    status TEXT NOT NULL DEFAULT 'success',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drive_backups (
    id TEXT PRIMARY KEY,
    archive_path TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    created_at TEXT NOT NULL
);
"""


def get_drive_db_path(home_dir: Path | None = None) -> Path:
    base = (home_dir or get_webmaster_home()).resolve()
    db_path = base / "data" / "webmaster_drive.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


def init_drive_db(home_dir: Path | None = None) -> Path:
    db_path = get_drive_db_path(home_dir)
    conn = sqlite3.connect(db_path, timeout=10.0)
    try:
        conn.executescript(DRIVE_SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()
    return db_path


@contextmanager
def get_drive_connection(home_dir: Path | None = None) -> Iterator[sqlite3.Connection]:
    db_path = init_drive_db(home_dir)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_drive_operation(
    action: str,
    source_path: str | None = None,
    dest_path: str | None = None,
    status: str = "success",
    details: dict[str, Any] | None = None,
    home_dir: Path | None = None,
) -> str:
    op_id = new_id("dop")
    safe_details = redact_secrets(json.dumps(details or {}))
    with get_drive_connection(home_dir) as conn:
        conn.execute(
            """
            INSERT INTO drive_operations (id, action, source_path, dest_path, status, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (op_id, action, source_path, dest_path, status, safe_details, utc_now_iso()),
        )
    return op_id


def list_drive_operations(limit: int = 100, home_dir: Path | None = None) -> list[dict[str, Any]]:
    with get_drive_connection(home_dir) as conn:
        rows = conn.execute(
            "SELECT * FROM drive_operations ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
