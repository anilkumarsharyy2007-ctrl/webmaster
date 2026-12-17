"""Project registry management for WEBMASTER CLI."""

from __future__ import annotations

import json
import os
import shutil
import socket
from pathlib import Path
from typing import Any

from webmaster_core.config import load_config
from webmaster_core.db import get_connection, new_id, record_activity, record_audit
from webmaster_core.detector import detect_project
from webmaster_core.models import ProjectRecord, utc_now_iso
from webmaster_core.security import validate_port, validate_safe_name
from webmaster_core.templates import scaffold_template


def compute_dir_size(path: Path) -> int:
    """Compute total size in bytes of files inside `path`."""
    total = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    """Check if a TCP port is currently bound on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        return sock.connect_ex((host, port)) == 0


def allocate_port(preferred: list[int] | None = None, home_dir: Path | None = None) -> int:
    """Select an unused port avoiding registered projects and live listening ports."""
    with get_connection(home_dir) as conn:
        rows = conn.execute("SELECT assigned_port FROM projects WHERE assigned_port IS NOT NULL").fetchall()
        used_ports = {int(r["assigned_port"]) for r in rows}

    candidates = list(preferred or []) + list(range(3001, 3999)) + list(range(8001, 8999))
    for port in candidates:
        if port in (4310, 5173):  # Reserve default Webmaster dashboard ports
            continue
        if port not in used_ports and not is_port_in_use(port):
            return port
    raise RuntimeError("No free TCP port available in allocation range.")


def _row_to_project(row: Any) -> ProjectRecord:
    return ProjectRecord(**dict(row))


def list_projects(home_dir: Path | None = None) -> list[ProjectRecord]:
    with get_connection(home_dir) as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        return [_row_to_project(r) for r in rows]


def get_project(identifier: str, home_dir: Path | None = None) -> ProjectRecord:
    """Lookup a project by ID, exact name, or normalized path."""
    cleaned = identifier.strip()
    norm_path = str(Path(cleaned).resolve()) if (os.path.sep in cleaned or "/" in cleaned or ":" in cleaned) else None
    with get_connection(home_dir) as conn:
        row = conn.execute(
            "SELECT * FROM projects WHERE id = ? OR lower(name) = lower(?) OR path = ?",
            (cleaned, cleaned, norm_path or cleaned),
        ).fetchone()
    if not row:
        raise KeyError(f"Project not found: '{identifier}'")
    return _row_to_project(row)


def register_project(
    project_path: Path | str,
    name: str | None = None,
    port: int | None = None,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> ProjectRecord:
    """Register an existing website directory without modifying its source files."""
    resolved = Path(project_path).expanduser().resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise FileNotFoundError(f"Project directory does not exist: {resolved}")

    detected = detect_project(resolved)
    proj_name = validate_safe_name(name or detected.project_name, "project name")
    assigned_port = validate_port(port) if port is not None else allocate_port(detected.port_requirements, home_dir)

    cfg = load_config(home_dir)
    proj_id = new_id("prj")
    storage_dir = Path(cfg.storage_dir) / proj_id
    storage_dir.mkdir(parents=True, exist_ok=True)

    now = utc_now_iso()
    size_bytes = compute_dir_size(resolved)
    env_file = detected.env_files[0] if detected.env_files else None
    metadata = {
        "adapter_name": detected.adapter_name,
        "dependency_manifests": detected.dependency_manifests,
        "database_dependencies": detected.database_dependencies,
        "env_files": detected.env_files,
        "warnings": detected.warnings,
        "confidence": detected.confidence,
    }

    with get_connection(home_dir) as conn:
        existing = conn.execute(
            "SELECT id, name, path FROM projects WHERE lower(name) = lower(?) OR path = ?",
            (proj_name, str(resolved)),
        ).fetchone()
        if existing:
            raise ValueError(
                f"Project already registered (id={existing['id']}, name={existing['name']}, path={existing['path']})."
            )

        conn.execute(
            """
            INSERT INTO projects (
                id, name, path, framework, version, package_manager,
                install_status, running_status, assigned_port,
                frontend_entry, backend_entry, build_command, dev_command,
                prod_command, install_command, env_file, storage_path,
                storage_bytes, restart_policy, metadata_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                proj_id,
                proj_name,
                str(resolved),
                detected.framework,
                detected.version,
                detected.package_manager,
                "pending" if detected.install_command else "installed",
                "stopped",
                assigned_port,
                detected.frontend_entry,
                detected.backend_entry,
                detected.build_command,
                detected.dev_command,
                detected.prod_command,
                detected.install_command,
                env_file,
                str(storage_dir),
                size_bytes,
                cfg.default_restart_policy,
                json.dumps(metadata),
                now,
                now,
            ),
        )

    record_activity(
        "success",
        "project",
        "register",
        f"Registered project '{proj_name}' ({detected.framework}) at {resolved}",
        project_id=proj_id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "project.register",
        "project",
        target_id=proj_id,
        details={"name": proj_name, "path": str(resolved), "framework": detected.framework},
        home_dir=home_dir,
    )
    return get_project(proj_id, home_dir)


def create_project_from_template(
    name: str,
    template: str,
    destination: Path | str,
    port: int | None = None,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> ProjectRecord:
    """Create a new project from a starter template and register it."""
    dest = Path(destination).expanduser().resolve()
    scaffold_template(template, dest, name)
    return register_project(dest, name=name, port=port, actor=actor, home_dir=home_dir)


def update_project_fields(
    project_id: str,
    home_dir: Path | None = None,
    **fields: Any,
) -> ProjectRecord:
    """Update allowed columns on a project record."""
    allowed = {
        "name",
        "framework",
        "version",
        "package_manager",
        "install_status",
        "running_status",
        "assigned_port",
        "frontend_entry",
        "backend_entry",
        "build_command",
        "dev_command",
        "prod_command",
        "install_command",
        "env_file",
        "database_id",
        "storage_bytes",
        "last_backup_at",
        "last_deployment_at",
        "restart_policy",
        "metadata_json",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_project(project_id, home_dir)
    updates["updated_at"] = utc_now_iso()

    cols = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [project_id]
    with get_connection(home_dir) as conn:
        conn.execute(f"UPDATE projects SET {cols} WHERE id = ?", vals)
    return get_project(project_id, home_dir)


def redetect_project(
    identifier: str,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> ProjectRecord:
    """Re-run universal project detection on an already-registered website."""
    proj = get_project(identifier, home_dir)
    resolved = Path(proj.path)
    if not resolved.exists():
        raise FileNotFoundError(f"Project directory does not exist: {resolved}")

    detected = detect_project(resolved)
    env_file = detected.env_files[0] if detected.env_files else None
    metadata = {
        "adapter_name": detected.adapter_name,
        "dependency_manifests": detected.dependency_manifests,
        "database_dependencies": detected.database_dependencies,
        "env_files": detected.env_files,
        "warnings": detected.warnings,
        "confidence": detected.confidence,
        "subprojects": detected.metadata.get("subprojects", []),
    }
    install_status = proj.install_status
    if detected.install_command and proj.install_status == "installed" and not proj.install_command:
        install_status = "pending"

    updated = update_project_fields(
        proj.id,
        home_dir=home_dir,
        framework=detected.framework,
        version=detected.version,
        package_manager=detected.package_manager,
        install_status=install_status,
        frontend_entry=detected.frontend_entry,
        backend_entry=detected.backend_entry,
        build_command=detected.build_command,
        dev_command=detected.dev_command,
        prod_command=detected.prod_command,
        install_command=detected.install_command,
        env_file=env_file,
        storage_bytes=compute_dir_size(resolved),
        metadata_json=json.dumps(metadata),
    )
    record_activity(
        "info",
        "project",
        "redetect",
        f"Re-detected project '{proj.name}' ({detected.framework})",
        project_id=proj.id,
        home_dir=home_dir,
    )
    record_audit(actor, "project.redetect", "project", target_id=proj.id, home_dir=home_dir)
    return updated


def read_project_env(identifier: str, home_dir: Path | None = None) -> dict[str, Any]:
    """Read `.env` (or `.env.example` template if `.env` does not exist yet)."""
    proj = get_project(identifier, home_dir)
    proj_dir = Path(proj.path)
    env_path = proj_dir / ".env"
    example_path = proj_dir / ".env.example"
    if env_path.exists():
        return {
            "project_id": proj.id,
            "exists": True,
            "source": ".env",
            "has_example": example_path.exists(),
            "content": env_path.read_text(encoding="utf-8", errors="replace"),
        }
    if example_path.exists():
        return {
            "project_id": proj.id,
            "exists": False,
            "source": ".env.example",
            "has_example": True,
            "content": example_path.read_text(encoding="utf-8", errors="replace"),
        }
    return {
        "project_id": proj.id,
        "exists": False,
        "source": None,
        "has_example": False,
        "content": "",
    }


def save_project_env(
    identifier: str,
    content: str,
    actor: str = "dashboard",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Explicitly write `.env` inside a registered project directory."""
    proj = get_project(identifier, home_dir)
    proj_dir = Path(proj.path)
    if not proj_dir.exists():
        raise FileNotFoundError(f"Project directory does not exist: {proj_dir}")
    env_path = proj_dir / ".env"
    env_path.write_text(content, encoding="utf-8")
    update_project_fields(proj.id, home_dir=home_dir, env_file=".env")
    record_activity("success", "project", "env.save", f"Saved .env for '{proj.name}'", project_id=proj.id, home_dir=home_dir)
    record_audit(actor, "project.env_save", "project", target_id=proj.id, home_dir=home_dir)
    return {"project_id": proj.id, "saved": True, "path": str(env_path)}
    updates["updated_at"] = utc_now_iso()

    cols = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [project_id]
    with get_connection(home_dir) as conn:
        conn.execute(f"UPDATE projects SET {cols} WHERE id = ?", vals)
    return get_project(project_id, home_dir)


def redetect_project(
    identifier: str,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> ProjectRecord:
    """Re-run universal project detection on an already-registered website."""
    proj = get_project(identifier, home_dir)
    resolved = Path(proj.path)
    if not resolved.exists():
        raise FileNotFoundError(f"Project directory does not exist: {resolved}")

    detected = detect_project(resolved)
    env_file = detected.env_files[0] if detected.env_files else None
    metadata = {
        "adapter_name": detected.adapter_name,
        "dependency_manifests": detected.dependency_manifests,
        "database_dependencies": detected.database_dependencies,
        "env_files": detected.env_files,
        "warnings": detected.warnings,
        "confidence": detected.confidence,
        "subprojects": detected.metadata.get("subprojects", []),
    }
    install_status = proj.install_status
    if detected.install_command and proj.install_status == "installed" and not proj.install_command:
        install_status = "pending"

    updated = update_project_fields(
        proj.id,
        home_dir=home_dir,
        framework=detected.framework,
        version=detected.version,
        package_manager=detected.package_manager,
        install_status=install_status,
        frontend_entry=detected.frontend_entry,
        backend_entry=detected.backend_entry,
        build_command=detected.build_command,
        dev_command=detected.dev_command,
        prod_command=detected.prod_command,
        install_command=detected.install_command,
        env_file=env_file,
        storage_bytes=compute_dir_size(resolved),
        metadata_json=json.dumps(metadata),
    )
    record_activity(
        "info",
        "project",
        "redetect",
        f"Re-detected project '{proj.name}' ({detected.framework})",
        project_id=proj.id,
        home_dir=home_dir,
    )
    record_audit(actor, "project.redetect", "project", target_id=proj.id, home_dir=home_dir)
    return updated


def read_project_env(identifier: str, home_dir: Path | None = None) -> dict[str, Any]:
    """Read `.env` (or `.env.example` template if `.env` does not exist yet)."""
    proj = get_project(identifier, home_dir)
    proj_dir = Path(proj.path)
    env_path = proj_dir / ".env"
    example_path = proj_dir / ".env.example"
    if env_path.exists():
        return {
            "project_id": proj.id,
            "exists": True,
            "source": ".env",
            "has_example": example_path.exists(),
            "content": env_path.read_text(encoding="utf-8", errors="replace"),
        }
    if example_path.exists():
        return {
            "project_id": proj.id,
            "exists": False,
            "source": ".env.example",
            "has_example": True,
            "content": example_path.read_text(encoding="utf-8", errors="replace"),
        }
    return {
        "project_id": proj.id,
        "exists": False,
        "source": None,
        "has_example": False,
        "content": "",
    }


def save_project_env(
    identifier: str,
    content: str,
    actor: str = "dashboard",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Explicitly write `.env` inside a registered project directory."""
    proj = get_project(identifier, home_dir)
    proj_dir = Path(proj.path)
    if not proj_dir.exists():
        raise FileNotFoundError(f"Project directory does not exist: {proj_dir}")
    env_path = proj_dir / ".env"
    env_path.write_text(content, encoding="utf-8")
    update_project_fields(proj.id, home_dir=home_dir, env_file=".env")
    record_activity("success", "project", "env.save", f"Saved .env for '{proj.name}'", project_id=proj.id, home_dir=home_dir)
    record_audit(actor, "project.env_save", "project", target_id=proj.id, home_dir=home_dir)
    return {"project_id": proj.id, "saved": True, "path": str(env_path)}


def remove_project(
    identifier: str,
    delete_files: bool = False,
    confirmed: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Unregister a project. Only deletes files on disk if `delete_files` AND `confirmed` are True."""
    proj = get_project(identifier, home_dir)
    if proj.running_status == "running":
        raise RuntimeError(
            f"Project '{proj.name}' is currently running. Stop it first before removing."
        )

    if delete_files and not confirmed:
        raise PermissionError("Explicit confirmation is required before deleting project files on disk.")

    with get_connection(home_dir) as conn:
        conn.execute("DELETE FROM processes WHERE project_id = ?", (proj.id,))
        conn.execute("DELETE FROM projects WHERE id = ?", (proj.id,))

    deleted_disk = False
    if delete_files and confirmed:
        proj_path = Path(proj.path)
        if proj_path.exists():
            shutil.rmtree(proj_path)
            deleted_disk = True

    record_activity(
        "warning" if deleted_disk else "info",
        "project",
        "remove",
        f"Removed project '{proj.name}' (deleted_files={deleted_disk})",
        project_id=proj.id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "project.remove",
        "project",
        target_id=proj.id,
        details={"name": proj.name, "deleted_files": deleted_disk},
        home_dir=home_dir,
    )
    return {"removed": True, "id": proj.id, "name": proj.name, "deleted_files": deleted_disk}
