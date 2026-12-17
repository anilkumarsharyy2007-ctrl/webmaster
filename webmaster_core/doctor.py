"""Dedicated diagnostic engine (`wm doctor`) detecting issues, causes, and fixes."""

from __future__ import annotations

import platform
import shutil
import sys
from pathlib import Path
from typing import Any

from webmaster_core.backup_engine import list_backups, verify_backup
from webmaster_core.config import load_config
from webmaster_core.database_manager import check_database_integrity, list_databases, test_database_connection
from webmaster_core.models import DiagnosticIssue
from webmaster_core.process_manager import sync_process_state
from webmaster_core.registry import is_port_in_use, list_projects


def run_diagnostics(home_dir: Path | None = None) -> dict[str, Any]:
    """Run comprehensive health checks across dependencies, projects, ports, DBs, storage, and backups."""
    issues: list[DiagnosticIssue] = []
    checks_passed = 0

    # 1. Runtime & CLI dependencies
    if sys.version_info < (3, 12):
        issues.append(
            DiagnosticIssue(
                severity="critical",
                category="dependencies",
                title="Unsupported Python version",
                description=f"Python {platform.python_version()} detected; 3.12+ is required.",
                cause="Older Python interpreter on PATH.",
                recommended_fix="Install Python 3.12+ and re-run install.bat.",
            )
        )
    else:
        checks_passed += 1

    for tool, label in [("node", "Node.js"), ("npm", "npm"), ("git", "Git")]:
        exe = shutil.which(f"{tool}.cmd" if platform.system() == "Windows" and tool == "npm" else tool)
        if not exe:
            issues.append(
                DiagnosticIssue(
                    severity="warning",
                    category="dependencies",
                    title=f"Missing {label}",
                    description=f"'{tool}' executable was not found on Windows PATH.",
                    cause=f"{label} is not installed or PATH was not refreshed.",
                    recommended_fix=f"Install {label} and open a new terminal.",
                    retry_command="wm doctor",
                )
            )
        else:
            checks_passed += 1

    # 2. Storage paths & permissions
    cfg = load_config(home_dir)
    for key, p_str in [
        ("home_dir", cfg.home_dir),
        ("storage_dir", cfg.storage_dir),
        ("backups_dir", cfg.backups_dir),
        ("managed_dbs_dir", cfg.managed_dbs_dir),
    ]:
        p = Path(p_str)
        try:
            p.mkdir(parents=True, exist_ok=True)
            probe = p / ".wm_diag_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            checks_passed += 1
        except OSError as exc:
            issues.append(
                DiagnosticIssue(
                    severity="critical",
                    category="storage",
                    title=f"Storage permission error ({key})",
                    description=f"Cannot write to '{p}': {exc}",
                    cause="Directory permissions or read-only volume.",
                    recommended_fix="Check Windows NTFS folder permissions or change path via `wm config set`.",
                    retry_command="wm doctor",
                )
            )

    # 3. Projects, ports, env files, crashed processes
    port_owners: dict[int, list[str]] = {}
    for proj in list_projects(home_dir):
        p = Path(proj.path)
        if not p.exists():
            issues.append(
                DiagnosticIssue(
                    severity="critical",
                    category="project",
                    title=f"Invalid project directory: {proj.name}",
                    description=f"Registered path '{proj.path}' does not exist.",
                    cause="Folder was moved, renamed, or deleted outside WEBMASTER.",
                    recommended_fix=f"Restore from backup or remove stale registration with `wm remove {proj.name}`.",
                    retry_command=f"wm inspect {proj.name}",
                    project_id=proj.id,
                )
            )
            continue
        checks_passed += 1

        if proj.install_status == "failed":
            issues.append(
                DiagnosticIssue(
                    severity="warning",
                    category="install",
                    title=f"Failed dependency install: {proj.name}",
                    description=f"Last installation attempt for '{proj.name}' failed.",
                    cause="Dependency network error, missing build tool, or invalid manifest.",
                    recommended_fix=f"Inspect logs and re-run installation with `wm install {proj.name}`.",
                    retry_command=f"wm install {proj.name}",
                    project_id=proj.id,
                )
            )

        if (p / ".env.example").exists() and not (p / ".env").exists():
            issues.append(
                DiagnosticIssue(
                    severity="warning",
                    category="env",
                    title=f"Missing .env file: {proj.name}",
                    description=f"Project '{proj.name}' has .env.example but no .env file.",
                    cause="Environment configuration has not been created yet.",
                    recommended_fix=f"Copy '{p / '.env.example'}' to '{p / '.env'}' and populate required secrets.",
                    project_id=proj.id,
                )
            )

        proc_state = sync_process_state(proj.id, home_dir)
        if proc_state["status"] == "crashed":
            issues.append(
                DiagnosticIssue(
                    severity="critical",
                    category="process",
                    title=f"Unexpected termination: {proj.name}",
                    description=f"Managed process for '{proj.name}' crashed or exited unexpectedly.",
                    cause="Unhandled application exception or missing runtime configuration.",
                    recommended_fix=f"Check logs via `wm logs {proj.name}` then restart.",
                    retry_command=f"wm restart {proj.name}",
                    project_id=proj.id,
                )
            )

        if proj.assigned_port:
            port_owners.setdefault(proj.assigned_port, []).append(proj.name)
            if proc_state["status"] != "running" and is_port_in_use(proj.assigned_port):
                issues.append(
                    DiagnosticIssue(
                        severity="warning",
                        category="port",
                        title=f"Port conflict on {proj.assigned_port} ({proj.name})",
                        description=f"Port {proj.assigned_port} assigned to '{proj.name}' is already in use by another process.",
                        cause="External process or orphan server listening on that port.",
                        recommended_fix=f"Stop the conflicting process or assign a free port before starting '{proj.name}'.",
                        retry_command=f"wm start {proj.name}",
                        project_id=proj.id,
                    )
                )

    for port, names in port_owners.items():
        if len(names) > 1:
            issues.append(
                DiagnosticIssue(
                    severity="warning",
                    category="port",
                    title=f"Duplicate port assignment: {port}",
                    description=f"Multiple projects share port {port}: {', '.join(names)}.",
                    cause="Manual or conflicting port assignment.",
                    recommended_fix="Assign unique ports to each project.",
                )
            )

    # 4. Managed databases
    for db in list_databases(home_dir):
        conn_res = test_database_connection(db.id, home_dir)
        if not conn_res.get("ok"):
            issues.append(
                DiagnosticIssue(
                    severity="critical",
                    category="database",
                    title=f"Database connection failure: {db.name}",
                    description=str(conn_res.get("error", "Connection failed")),
                    cause="Missing SQLite file or invalid connection configuration.",
                    recommended_fix=f"Verify database path '{db.file_path}' or restore from backup.",
                    retry_command=f"wm database test {db.name}",
                )
            )
            continue
        if db.engine == "sqlite":
            integ = check_database_integrity(db.id, home_dir)
            if not integ.get("ok"):
                issues.append(
                    DiagnosticIssue(
                        severity="critical",
                        category="database",
                        title=f"Database integrity failure: {db.name}",
                        description="; ".join(integ.get("messages", [])),
                        cause="Corrupted SQLite database file.",
                        recommended_fix="Restore database from latest verified backup.",
                    )
                )
                continue
        checks_passed += 1

    # 5. Backups verification (recent backups)
    for bkp in list_backups(home_dir=home_dir)[:10]:
        ver = verify_backup(bkp.id, home_dir)
        if not ver.get("ok"):
            issues.append(
                DiagnosticIssue(
                    severity="critical",
                    category="backup",
                    title=f"Corrupted or missing backup: {bkp.id}",
                    description=str(ver.get("error")),
                    cause="Archive file deleted, truncated, or modified outside WEBMASTER.",
                    recommended_fix="Create a fresh verified backup immediately.",
                    retry_command="wm backup",
                    project_id=bkp.project_id,
                )
            )
        else:
            checks_passed += 1

    status = "healthy"
    if any(i.severity == "critical" for i in issues):
        status = "critical"
    elif issues:
        status = "degraded"

    return {
        "status": status,
        "checks_passed": checks_passed,
        "issue_count": len(issues),
        "issues": [i.model_dump() for i in issues],
    }
