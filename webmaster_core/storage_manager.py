"""Local file storage manager with path traversal protection and duplicate detection."""

from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from webmaster_core.config import load_config, update_config_value
from webmaster_core.db import record_activity, record_audit
from webmaster_core.registry import compute_dir_size, get_project, list_projects
from webmaster_core.security import SecurityError, resolve_within_root, sha256_file, validate_safe_name


def get_storage_root(project_identifier: str | None = None, home_dir: Path | None = None) -> Path:
    """Return the root directory for either a registered project or Webmaster's managed storage."""
    if project_identifier:
        proj = get_project(project_identifier, home_dir)
        return Path(proj.path).resolve()
    cfg = load_config(home_dir)
    root = Path(cfg.storage_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def browse_directory(
    rel_path: str = "",
    project_identifier: str | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """List directory contents safely within the storage or project root."""
    root = get_storage_root(project_identifier, home_dir)
    target = resolve_within_root(root, rel_path or ".")
    if not target.exists():
        raise FileNotFoundError(f"Directory does not exist: {target}")
    if not target.is_dir():
        raise NotADirectoryError(f"Path is not a directory: {target}")

    entries: list[dict[str, Any]] = []
    with os.scandir(target) as it:
        for entry in sorted(it, key=lambda e: (not e.is_dir(), e.name.lower())):
            if entry.is_symlink():
                continue
            stat = entry.stat(follow_symlinks=False)
            is_dir = entry.is_dir(follow_symlinks=False)
            rel = str(Path(entry.path).resolve().relative_to(root)).replace("\\", "/")
            entries.append(
                {
                    "name": entry.name,
                    "relative_path": rel,
                    "is_dir": is_dir,
                    "size_bytes": compute_dir_size(Path(entry.path)) if is_dir else stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                }
            )
    rel_current = str(target.relative_to(root)).replace("\\", "/")
    return {
        "root": str(root),
        "current_path": "" if rel_current == "." else rel_current,
        "entries": entries,
    }


def get_file_properties(
    rel_path: str,
    project_identifier: str | None = None,
    include_hash: bool = True,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    root = get_storage_root(project_identifier, home_dir)
    target = resolve_within_root(root, rel_path)
    if not target.exists():
        raise FileNotFoundError(f"Path does not exist: {rel_path}")
    stat = target.stat()
    is_dir = target.is_dir()
    return {
        "name": target.name,
        "relative_path": str(target.relative_to(root)).replace("\\", "/"),
        "absolute_path": str(target),
        "is_dir": is_dir,
        "size_bytes": compute_dir_size(target) if is_dir else stat.st_size,
        "sha256": None if (is_dir or not include_hash) else sha256_file(target),
        "created_at": datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc).isoformat(),
        "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
    }


def upload_file(
    rel_dest_path: str,
    content: bytes,
    project_identifier: str | None = None,
    overwrite: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    cfg = load_config(home_dir)
    if len(content) > cfg.max_upload_bytes:
        raise ValueError(f"Upload exceeds maximum allowed size ({cfg.max_upload_bytes} bytes).")
    root = get_storage_root(project_identifier, home_dir)
    target = resolve_within_root(root, rel_dest_path)
    if target.exists() and not overwrite:
        raise FileExistsError(f"Target file already exists: {rel_dest_path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    record_activity(
        "info",
        "storage",
        "upload",
        f"Uploaded file '{target.name}' ({len(content)} bytes)",
        home_dir=home_dir,
    )
    record_audit(actor, "storage.upload", "file", target_id=str(target), home_dir=home_dir)
    return get_file_properties(str(target.relative_to(root)), project_identifier, home_dir=home_dir)


def read_file_bytes(
    rel_path: str,
    project_identifier: str | None = None,
    home_dir: Path | None = None,
) -> tuple[str, bytes]:
    root = get_storage_root(project_identifier, home_dir)
    target = resolve_within_root(root, rel_path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File not found: {rel_path}")
    return target.name, target.read_bytes()


def rename_entry(
    rel_path: str,
    new_name: str,
    project_identifier: str | None = None,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    safe_new = validate_safe_name(new_name, "filename")
    root = get_storage_root(project_identifier, home_dir)
    src = resolve_within_root(root, rel_path)
    if not src.exists():
        raise FileNotFoundError(f"Source does not exist: {rel_path}")
    dst = resolve_within_root(root, src.parent / safe_new)
    if dst.exists():
        raise FileExistsError(f"Destination already exists: {dst.name}")
    src.rename(dst)
    record_audit(actor, "storage.rename", "file", target_id=str(dst), home_dir=home_dir)
    return get_file_properties(str(dst.relative_to(root)), project_identifier, include_hash=False, home_dir=home_dir)


def move_entry(
    src_rel_path: str,
    dst_rel_path: str,
    project_identifier: str | None = None,
    overwrite: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    root = get_storage_root(project_identifier, home_dir)
    src = resolve_within_root(root, src_rel_path)
    dst = resolve_within_root(root, dst_rel_path)
    if not src.exists():
        raise FileNotFoundError(f"Source does not exist: {src_rel_path}")
    if dst.exists() and not overwrite:
        raise FileExistsError(f"Destination already exists: {dst_rel_path}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    record_audit(actor, "storage.move", "file", target_id=str(dst), home_dir=home_dir)
    return get_file_properties(str(dst.relative_to(root)), project_identifier, include_hash=False, home_dir=home_dir)


def copy_entry(
    src_rel_path: str,
    dst_rel_path: str,
    project_identifier: str | None = None,
    overwrite: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    root = get_storage_root(project_identifier, home_dir)
    src = resolve_within_root(root, src_rel_path)
    dst = resolve_within_root(root, dst_rel_path)
    if not src.exists():
        raise FileNotFoundError(f"Source does not exist: {src_rel_path}")
    if dst.exists() and not overwrite:
        raise FileExistsError(f"Destination already exists: {dst_rel_path}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=overwrite)
    else:
        shutil.copy2(src, dst)
    record_audit(actor, "storage.copy", "file", target_id=str(dst), home_dir=home_dir)
    return get_file_properties(str(dst.relative_to(root)), project_identifier, include_hash=False, home_dir=home_dir)


def delete_entry(
    rel_path: str,
    project_identifier: str | None = None,
    confirmed: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    if not confirmed:
        raise PermissionError("Explicit confirmation is required before deleting files.")
    root = get_storage_root(project_identifier, home_dir)
    target = resolve_within_root(root, rel_path)
    if target == root:
        raise SecurityError("Cannot delete storage root directory.")
    if not target.exists():
        raise FileNotFoundError(f"Target does not exist: {rel_path}")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    record_activity("warning", "storage", "delete", f"Deleted '{rel_path}'", home_dir=home_dir)
    record_audit(actor, "storage.delete", "file", target_id=str(target), home_dir=home_dir)
    return {"deleted": True, "path": rel_path}


def search_files(
    query: str,
    project_identifier: str | None = None,
    limit: int = 100,
    home_dir: Path | None = None,
) -> list[dict[str, Any]]:
    root = get_storage_root(project_identifier, home_dir)
    q = query.strip().lower()
    matches: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {"node_modules", ".git", "__pycache__", ".venv"}]
        for name in filenames:
            if q in name.lower():
                full = Path(dirpath) / name
                rel = str(full.relative_to(root)).replace("\\", "/")
                matches.append(
                    {
                        "name": name,
                        "relative_path": rel,
                        "size_bytes": full.stat().st_size,
                    }
                )
                if len(matches) >= limit:
                    return matches
    return matches


def find_duplicate_files(
    project_identifier: str | None = None,
    home_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Detect duplicate files using SHA-256 content hashes."""
    root = get_storage_root(project_identifier, home_dir)
    size_buckets: dict[int, list[Path]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {"node_modules", ".git", "__pycache__", ".venv"}]
        for name in filenames:
            full = Path(dirpath) / name
            try:
                sz = full.stat().st_size
            except OSError:
                continue
            size_buckets.setdefault(sz, []).append(full)

    hash_buckets: dict[str, list[str]] = {}
    for sz, paths in size_buckets.items():
        if len(paths) < 2:
            continue
        for p in paths:
            digest = sha256_file(p)
            rel = str(p.relative_to(root)).replace("\\", "/")
            hash_buckets.setdefault(digest, []).append(rel)

    return [
        {"sha256": digest, "count": len(files), "files": files}
        for digest, files in hash_buckets.items()
        if len(files) > 1
    ]


def detect_missing_project_paths(home_dir: Path | None = None) -> list[dict[str, Any]]:
    """Check all registered projects for missing root directories or entry points."""
    issues: list[dict[str, Any]] = []
    for proj in list_projects(home_dir):
        p = Path(proj.path)
        if not p.exists():
            issues.append(
                {"project_id": proj.id, "project_name": proj.name, "missing_path": proj.path, "kind": "project_root"}
            )
            continue
        for field_name, rel in [("frontend_entry", proj.frontend_entry), ("backend_entry", proj.backend_entry)]:
            if rel and not (p / rel).exists():
                issues.append(
                    {
                        "project_id": proj.id,
                        "project_name": proj.name,
                        "missing_path": str(p / rel),
                        "kind": field_name,
                    }
                )
    return issues


def get_storage_summary(home_dir: Path | None = None) -> dict[str, Any]:
    """Compute real storage usage across Webmaster directories and registered projects."""
    cfg = load_config(home_dir)
    managed_bytes = compute_dir_size(Path(cfg.storage_dir))
    backups_bytes = compute_dir_size(Path(cfg.backups_dir))
    databases_bytes = compute_dir_size(Path(cfg.managed_dbs_dir))
    logs_bytes = compute_dir_size(Path(cfg.logs_dir))
    projects = list_projects(home_dir)
    projects_breakdown = []
    total_projects_bytes = 0
    for proj in projects:
        p = Path(proj.path)
        sz = compute_dir_size(p) if p.exists() else 0
        total_projects_bytes += sz
        projects_breakdown.append(
            {
                "id": proj.id,
                "name": proj.name,
                "path": proj.path,
                "exists": p.exists(),
                "size_bytes": sz,
            }
        )
    return {
        "storage_dir": cfg.storage_dir,
        "managed_storage_bytes": managed_bytes,
        "backups_bytes": backups_bytes,
        "databases_bytes": databases_bytes,
        "logs_bytes": logs_bytes,
        "projects_total_bytes": total_projects_bytes,
        "total_bytes": managed_bytes + backups_bytes + databases_bytes + logs_bytes + total_projects_bytes,
        "projects": projects_breakdown,
    }


def configure_storage_path(new_path: Path | str, home_dir: Path | None = None) -> str:
    resolved = Path(new_path).expanduser().resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    cfg = update_config_value("storage_dir", str(resolved), home_dir=home_dir)
    return cfg.storage_dir
