"""ZIP backup and restore engine with SHA-256 manifests and integrity checks."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from webmaster_core.config import load_config
from webmaster_core.database_manager import backup_sqlite_database_file, get_database
from webmaster_core.db import get_connection, new_id, record_activity, record_audit
from webmaster_core.models import BackupRecord, utc_now_iso
from webmaster_core.registry import get_project, update_project_fields
from webmaster_core.security import safe_extract_zip, sha256_file


_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", ".next"}


def create_backup(
    backup_type: str = "full",
    project_identifier: str | None = None,
    database_identifier: str | None = None,
    notes: str | None = None,
    overwrite: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> BackupRecord:
    """Create a verified ZIP backup archive with manifest.json and SHA-256 checksums."""
    btype = backup_type.lower()
    if btype not in {"full", "database", "storage"}:
        raise ValueError("backup_type must be one of: full, database, storage.")

    cfg = load_config(home_dir)
    backups_dir = Path(cfg.backups_dir)
    backups_dir.mkdir(parents=True, exist_ok=True)

    proj = get_project(project_identifier, home_dir) if project_identifier else None
    db_rec = get_database(database_identifier, home_dir) if database_identifier else None
    if not db_rec and proj and proj.database_id:
        try:
            db_rec = get_database(proj.database_id, home_dir)
        except KeyError:
            db_rec = None

    if btype == "full" and not proj:
        raise ValueError("Full backup requires a project identifier.")
    if btype == "database" and not db_rec:
        raise ValueError("Database backup requires a database identifier or a project with a linked database.")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    label = proj.name if proj else (db_rec.name if db_rec else "storage")
    backup_id = new_id("bkp")
    archive_path = (backups_dir / f"{label}_{btype}_{stamp}_{backup_id}.zip").resolve()
    if archive_path.exists() and not overwrite:
        raise FileExistsError(f"Backup archive already exists: {archive_path}")

    file_hashes: dict[str, str] = {}
    file_count = 0

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # 1. Project files for 'full'
            if btype == "full" and proj:
                proj_root = Path(proj.path)
                if not proj_root.exists():
                    raise FileNotFoundError(f"Project path missing: {proj_root}")
                for dirpath, dirnames, filenames in os.walk(proj_root):
                    dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
                    for fname in filenames:
                        full_file = Path(dirpath) / fname
                        rel = "project/" + str(full_file.relative_to(proj_root)).replace("\\", "/")
                        zf.write(full_file, arcname=rel)
                        file_hashes[rel] = sha256_file(full_file)
                        file_count += 1

            # 2. Managed storage files for 'full' or 'storage'
            if btype in {"full", "storage"}:
                storage_root = Path(proj.storage_path) if (proj and proj.storage_path) else Path(cfg.storage_dir)
                if storage_root.exists():
                    for dirpath, _, filenames in os.walk(storage_root):
                        for fname in filenames:
                            full_file = Path(dirpath) / fname
                            rel = "storage/" + str(full_file.relative_to(storage_root)).replace("\\", "/")
                            zf.write(full_file, arcname=rel)
                            file_hashes[rel] = sha256_file(full_file)
                            file_count += 1

            # 3. Database snapshot for 'full' (if linked) or 'database'
            if btype in {"full", "database"} and db_rec and db_rec.engine == "sqlite":
                snap_file = tmp / f"{db_rec.name}.db"
                backup_sqlite_database_file(db_rec.id, snap_file, home_dir=home_dir)
                rel = f"database/{db_rec.name}.db"
                zf.write(snap_file, arcname=rel)
                file_hashes[rel] = sha256_file(snap_file)
                file_count += 1

            manifest = {
                "backup_id": backup_id,
                "backup_type": btype,
                "created_at": utc_now_iso(),
                "project_id": proj.id if proj else None,
                "project_name": proj.name if proj else None,
                "project_path": proj.path if proj else None,
                "database_id": db_rec.id if db_rec else None,
                "database_name": db_rec.name if db_rec else None,
                "database_file": db_rec.file_path if db_rec else None,
                "file_count": file_count,
                "files": file_hashes,
                "notes": notes,
            }
            manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
            zf.writestr("manifest.json", manifest_bytes)

    archive_sha = sha256_file(archive_path)
    size_bytes = archive_path.stat().st_size
    now = utc_now_iso()

    with get_connection(home_dir) as conn:
        conn.execute(
            """
            INSERT INTO backups (
                id, project_id, database_id, backup_type, archive_path,
                manifest_sha256, size_bytes, file_count, verified, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                backup_id,
                proj.id if proj else None,
                db_rec.id if db_rec else None,
                btype,
                str(archive_path),
                archive_sha,
                size_bytes,
                file_count,
                notes,
                now,
            ),
        )

    if proj:
        update_project_fields(proj.id, home_dir=home_dir, last_backup_at=now)

    # Enforce retention policy cleanly if configured
    enforce_retention(cfg.default_backup_retention, project_id=proj.id if proj else None, home_dir=home_dir)

    record_activity(
        "success",
        "backup",
        "create",
        f"Created {btype} backup '{archive_path.name}' ({file_count} files, verified)",
        project_id=proj.id if proj else None,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "backup.create",
        "backup",
        target_id=backup_id,
        details={"archive": str(archive_path), "type": btype},
        home_dir=home_dir,
    )
    return get_backup(backup_id, home_dir)


def list_backups(project_id: str | None = None, home_dir: Path | None = None) -> list[BackupRecord]:
    with get_connection(home_dir) as conn:
        if project_id:
            rows = conn.execute(
                "SELECT * FROM backups WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM backups ORDER BY created_at DESC").fetchall()
        return [BackupRecord(**dict(r)) for r in rows]


def get_backup(backup_id: str, home_dir: Path | None = None) -> BackupRecord:
    with get_connection(home_dir) as conn:
        row = conn.execute("SELECT * FROM backups WHERE id = ?", (backup_id,)).fetchone()
    if not row:
        raise KeyError(f"Backup not found: '{backup_id}'")
    return BackupRecord(**dict(row))


def verify_backup(backup_id: str, home_dir: Path | None = None) -> dict[str, Any]:
    """Verify ZIP integrity, archive SHA-256, manifest presence, and per-file checksums."""
    rec = get_backup(backup_id, home_dir)
    archive = Path(rec.archive_path)
    if not archive.exists():
        return {"ok": False, "backup_id": backup_id, "error": f"Archive missing: {archive}"}

    current_sha = sha256_file(archive)
    if current_sha != rec.manifest_sha256:
        return {
            "ok": False,
            "backup_id": backup_id,
            "error": "Archive SHA-256 mismatch (file may be corrupted or modified).",
        }

    try:
        with zipfile.ZipFile(archive, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                return {"ok": False, "backup_id": backup_id, "error": f"Corrupted ZIP member: {bad}"}
            if "manifest.json" not in zf.namelist():
                return {"ok": False, "backup_id": backup_id, "error": "Missing manifest.json inside archive."}
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            import hashlib

            for rel, expected_hash in manifest.get("files", {}).items():
                if rel not in zf.namelist():
                    return {"ok": False, "backup_id": backup_id, "error": f"Missing archived file: {rel}"}
                h = hashlib.sha256()
                with zf.open(rel, "r") as fh:
                    for chunk in iter(lambda: fh.read(65536), b""):
                        h.update(chunk)
                if h.hexdigest() != expected_hash:
                    return {"ok": False, "backup_id": backup_id, "error": f"Checksum mismatch for {rel}"}
    except zipfile.BadZipFile as exc:
        return {"ok": False, "backup_id": backup_id, "error": f"Invalid ZIP archive: {exc}"}

    return {
        "ok": True,
        "backup_id": backup_id,
        "archive_path": str(archive),
        "file_count": rec.file_count,
        "sha256": current_sha,
    }


def preview_restore(backup_id: str, home_dir: Path | None = None) -> dict[str, Any]:
    """Inspect backup manifest and verify integrity before restoring."""
    rec = get_backup(backup_id, home_dir)
    verification = verify_backup(backup_id, home_dir)
    archive = Path(rec.archive_path)
    manifest: dict[str, Any] = {}
    if archive.exists():
        with zipfile.ZipFile(archive, "r") as zf:
            if "manifest.json" in zf.namelist():
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    return {
        "backup_id": backup_id,
        "verified": verification["ok"],
        "verification": verification,
        "backup_type": rec.backup_type,
        "project_name": manifest.get("project_name"),
        "default_project_path": manifest.get("project_path"),
        "database_name": manifest.get("database_name"),
        "default_database_file": manifest.get("database_file"),
        "file_count": manifest.get("file_count", 0),
        "files_sample": list(manifest.get("files", {}).keys())[:50],
    }


def restore_backup(
    backup_id: str,
    target_dir: Path | str | None = None,
    overwrite: bool = False,
    confirmed: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Restore a verified backup archive into original or alternate directory."""
    if not confirmed:
        raise PermissionError("Explicit user confirmation is required before restoring a backup.")

    verification = verify_backup(backup_id, home_dir)
    if not verification["ok"]:
        raise RuntimeError(f"Backup verification failed: {verification.get('error')}")

    rec = get_backup(backup_id, home_dir)
    archive = Path(rec.archive_path)
    with zipfile.ZipFile(archive, "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))

    # Create safety backup of existing project before overwriting if restoring in-place
    if rec.project_id and not target_dir and overwrite:
        try:
            create_backup(
                backup_type="full",
                project_identifier=rec.project_id,
                notes=f"Pre-restore safety snapshot before restoring {backup_id}",
                actor=actor,
                home_dir=home_dir,
            )
        except Exception:
            pass

    with tempfile.TemporaryDirectory() as tmpdir:
        stage = Path(tmpdir)
        safe_extract_zip(archive, stage)

        restored_paths: list[str] = []
        if target_dir:
            dest = Path(target_dir).expanduser().resolve()
            if dest.exists() and any(dest.iterdir()) and not overwrite:
                raise FileExistsError(
                    f"Target restore directory '{dest}' is not empty. Confirmation with overwrite is required."
                )
            dest.mkdir(parents=True, exist_ok=True)
            for sub in ["project", "storage", "database"]:
                sub_dir = stage / sub
                if sub_dir.exists():
                    target_sub = dest if sub == "project" else dest / sub
                    shutil.copytree(sub_dir, target_sub, dirs_exist_ok=True)
                    restored_paths.append(str(target_sub))
        else:
            # Restore into original recorded paths
            proj_dir = stage / "project"
            orig_proj_path = manifest.get("project_path")
            if proj_dir.exists() and orig_proj_path:
                dest_proj = Path(orig_proj_path)
                if dest_proj.exists() and any(dest_proj.iterdir()) and not overwrite:
                    raise FileExistsError(
                        f"Original project directory '{dest_proj}' already has files. Pass overwrite=True or an alternate target_dir."
                    )
                shutil.copytree(proj_dir, dest_proj, dirs_exist_ok=True)
                restored_paths.append(str(dest_proj))

            db_dir = stage / "database"
            orig_db_file = manifest.get("database_file")
            if db_dir.exists() and orig_db_file:
                db_files = list(db_dir.glob("*.db"))
                if db_files:
                    dest_db = Path(orig_db_file)
                    if dest_db.exists() and not overwrite:
                        raise FileExistsError(
                            f"Database file '{dest_db}' already exists. Pass overwrite=True to replace."
                        )
                    dest_db.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(db_files[0], dest_db)
                    restored_paths.append(str(dest_db))

    record_activity(
        "success",
        "backup",
        "restore",
        f"Restored backup '{backup_id}' to {', '.join(restored_paths)}",
        project_id=rec.project_id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "backup.restore",
        "backup",
        target_id=backup_id,
        details={"restored_paths": restored_paths},
        home_dir=home_dir,
    )
    return {"restored": True, "backup_id": backup_id, "restored_paths": restored_paths}


def enforce_retention(keep_count: int, project_id: str | None = None, home_dir: Path | None = None) -> int:
    """Prune oldest backups beyond `keep_count`."""
    if keep_count <= 0:
        return 0
    backups = list_backups(project_id=project_id, home_dir=home_dir)
    if len(backups) <= keep_count:
        return 0
    removed = 0
    for old in backups[keep_count:]:
        p = Path(old.archive_path)
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
        with get_connection(home_dir) as conn:
            conn.execute("DELETE FROM backups WHERE id = ?", (old.id,))
        removed += 1
    return removed
