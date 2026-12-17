"""Phase 1 verification tests: config, security, metadata DB, and Windows checks."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from scripts.windows_installer import check_disk_space, check_windows_version, check_write_permission
from webmaster_core.config import load_config, save_config, update_config_value
from webmaster_core.db import get_connection, init_metadata_db, record_activity, record_audit
from webmaster_core.security import SecurityError, redact_secrets, resolve_within_root, validate_safe_name


def test_config_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "wm_home"
    monkeypatch.setenv("WEBMASTER_HOME", str(home))
    cfg = load_config()
    cfg_path = save_config(cfg)
    assert cfg_path.exists()
    assert Path(cfg.data_dir).exists()
    assert Path(cfg.managed_dbs_dir).exists()
    assert Path(cfg.storage_dir).exists()
    assert Path(cfg.backups_dir).exists()
    assert len(cfg.session_secret) >= 32

    updated = update_config_value("default_backup_retention", 25)
    assert updated.default_backup_retention == 25


def test_sqlite_metadata_initialization(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "wm_home"
    monkeypatch.setenv("WEBMASTER_HOME", str(home))
    db_path = init_metadata_db()
    assert db_path.exists()

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    expected = {
        "projects",
        "managed_databases",
        "processes",
        "backups",
        "deployments",
        "activity_logs",
        "audit_logs",
        "users",
        "sessions",
        "settings",
    }
    assert expected.issubset(tables)

    act_id = record_activity("info", "test", "init", "Token=supersecret123")
    aud_id = record_audit("pytest", "init", "system", target_id="db")
    assert act_id.startswith("act_")
    assert aud_id.startswith("aud_")

    with get_connection() as conn:
        row = conn.execute("SELECT message FROM activity_logs WHERE id = ?", (act_id,)).fetchone()
        assert row is not None
        assert "supersecret123" not in row["message"]
        assert "REDACTED" in row["message"]


def test_security_guards(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    safe = resolve_within_root(root, "sub/file.txt")
    assert str(safe).startswith(str(root.resolve()))

    with pytest.raises(SecurityError):
        resolve_within_root(root, "../outside.txt")

    with pytest.raises(SecurityError):
        validate_safe_name("../evil", "project")

    assert "***REDACTED***" in redact_secrets("password=my_pass_123")


def test_windows_environment_checks(tmp_path: Path) -> None:
    win = check_windows_version()
    assert win["os"] == "Windows"
    assert win["ok"] is True
    disk = check_disk_space(tmp_path, min_mb=1)
    assert disk["ok"] is True
    assert check_write_permission(tmp_path) is True
