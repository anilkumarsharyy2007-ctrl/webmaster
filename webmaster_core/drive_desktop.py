"""Safe Windows Directory Junction management for Desktop\\WEBMASTER DRIVE <-> D:\\WEBMASTER-DATA\\Desktop."""

from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from typing import Any

from webmaster_core.drive_config import load_drive_config, update_drive_config
from webmaster_core.drive_db import get_drive_connection, record_drive_operation
from webmaster_core.drive_engine import _assert_primary_ready, is_drive_connected
from webmaster_core.models import utc_now_iso

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


def is_windows_junction(path: Path) -> bool:
    """Return True if `path` exists and is a Windows reparse point / junction."""
    if not path.exists():
        return False
    if platform.system() != "Windows":
        return path.is_symlink()
    try:
        import ctypes

        attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        if attrs == 0xFFFFFFFF:
            return False
        return bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)
    except Exception:
        return False


def get_junction_target(path: Path) -> Path | None:
    """Resolve the real target path of a Windows directory junction."""
    if not is_windows_junction(path):
        return None
    try:
        raw = os.readlink(path)
        if raw.startswith("\\\\?\\"):
            raw = raw[4:]
        return Path(raw).resolve()
    except OSError:
        pass
    try:
        return Path(os.path.realpath(path)).resolve()
    except OSError:
        return None


def _paths_equal(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.normpath(str(a.resolve()))) == os.path.normcase(os.path.normpath(str(b.resolve())))


def enable_desktop_integration(home_dir: Path | None = None) -> dict[str, Any]:
    """Create Desktop\\WEBMASTER DRIVE as a safe directory junction to <primary_path>\\Desktop."""
    cfg = load_drive_config(home_dir)
    primary = _assert_primary_ready(cfg)
    desktop_target = (primary / "Desktop").resolve()
    desktop_target.mkdir(parents=True, exist_ok=True)

    junction_path = Path(cfg.desktop_sync_path).expanduser()
    junction_path.parent.mkdir(parents=True, exist_ok=True)

    if junction_path.exists():
        if is_windows_junction(junction_path):
            current_target = get_junction_target(junction_path)
            if current_target and _paths_equal(current_target, desktop_target):
                _record_junction_ownership(junction_path, desktop_target, home_dir)
                update_drive_config({"desktop_integration_enabled": True}, home_dir=home_dir)
                return {
                    "ok": True,
                    "enabled": True,
                    "junction_path": str(junction_path),
                    "target_path": str(desktop_target),
                    "already_active": True,
                }
            raise FileExistsError(
                f"'{junction_path}' already exists as a junction pointing to '{current_target}'. "
                "Remove or relocate it manually before enabling WEBMASTER Desktop integration."
            )
        raise FileExistsError(
            f"Existing folder or file found at '{junction_path}'. "
            "WEBMASTER will NEVER overwrite or delete existing Desktop content. Move or rename it first."
        )

    if platform.system() == "Windows":
        import time

        last_err = ""
        for _ in range(3):
            try:
                import _winapi

                if hasattr(_winapi, "CreateJunction"):
                    _winapi.CreateJunction(str(desktop_target), str(junction_path))
                    if is_windows_junction(junction_path):
                        last_err = ""
                        break
            except Exception as exc:
                last_err = str(exc)
            try:
                proc = subprocess.run(
                    ["cmd.exe", "/c", "mklink", "/J", str(junction_path), str(desktop_target)],
                    cwd=str(junction_path.parent),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    shell=False,
                    check=False,
                )
                if proc.returncode == 0 and is_windows_junction(junction_path):
                    last_err = ""
                    break
                last_err = (proc.stderr or proc.stdout).strip()
            except Exception as exc:
                last_err = str(exc)
            # Try PowerShell New-Item -ItemType Junction as fallback
            try:
                ps_proc = subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        f"New-Item -ItemType Junction -Path '{junction_path}' -Target '{desktop_target}' | Out-Null",
                    ],
                    cwd=str(junction_path.parent),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                if ps_proc.returncode == 0 and is_windows_junction(junction_path):
                    last_err = ""
                    break
            except Exception as exc:
                last_err = str(exc)
            time.sleep(0.25)
        if last_err or not is_windows_junction(junction_path):
            raise RuntimeError(
                f"Failed to create Windows directory junction at '{junction_path}': {last_err}"
            )
    else:
        os.symlink(desktop_target, junction_path, target_is_directory=True)

    _record_junction_ownership(junction_path, desktop_target, home_dir)
    update_drive_config({"desktop_integration_enabled": True}, home_dir=home_dir)
    record_drive_operation(
        "desktop.enable",
        source_path=str(desktop_target),
        dest_path=str(junction_path),
        home_dir=home_dir,
    )
    return {
        "ok": True,
        "enabled": True,
        "junction_path": str(junction_path),
        "target_path": str(desktop_target),
    }


def _record_junction_ownership(junction_path: Path, target_path: Path, home_dir: Path | None) -> None:
    with get_drive_connection(home_dir) as conn:
        conn.execute(
            """
            INSERT INTO drive_junctions (junction_path, target_path, created_by, created_at)
            VALUES (?, ?, 'webmaster', ?)
            ON CONFLICT(junction_path) DO UPDATE SET
                target_path = excluded.target_path,
                created_by = 'webmaster'
            """,
            (str(junction_path), str(target_path), utc_now_iso()),
        )


def _verify_junction_ownership(junction_path: Path, expected_target: Path, home_dir: Path | None) -> bool:
    if not is_windows_junction(junction_path):
        return False
    actual_target = get_junction_target(junction_path)
    if not actual_target or not _paths_equal(actual_target, expected_target):
        return False
    with get_drive_connection(home_dir) as conn:
        row = conn.execute(
            "SELECT * FROM drive_junctions WHERE lower(junction_path) = lower(?)",
            (str(junction_path),),
        ).fetchone()
    return row is not None and row["created_by"] == "webmaster"


def disable_desktop_integration(home_dir: Path | None = None) -> dict[str, Any]:
    """Safely remove ONLY the Desktop junction created by WEBMASTER (preserving all files)."""
    cfg = load_drive_config(home_dir)
    junction_path = Path(cfg.desktop_sync_path).expanduser()
    expected_target = (Path(cfg.primary_path) / "Desktop").resolve()

    if not junction_path.exists():
        update_drive_config({"desktop_integration_enabled": False}, home_dir=home_dir)
        return {"ok": True, "enabled": False, "removed": False, "junction_path": str(junction_path)}

    if not _verify_junction_ownership(junction_path, expected_target, home_dir):
        raise PermissionError(
            f"Refusing to remove '{junction_path}': it is not a verified WEBMASTER-owned junction to '{expected_target}'."
        )

    if platform.system() == "Windows":
        # `os.rmdir` / RemoveDirectoryW on a Windows directory junction removes ONLY the junction reparse point, never target files
        try:
            os.rmdir(junction_path)
        except OSError:
            proc = subprocess.run(
                ["cmd.exe", "/c", "rmdir", str(junction_path)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
                check=False,
            )
            if proc.returncode != 0 or junction_path.exists():
                raise RuntimeError(
                    f"Failed to remove junction '{junction_path}': {(proc.stderr or proc.stdout).strip()}"
                )
        if junction_path.exists():
            raise RuntimeError(f"Failed to remove junction '{junction_path}': path still exists.")
    else:
        junction_path.unlink()

    with get_drive_connection(home_dir) as conn:
        conn.execute("DELETE FROM drive_junctions WHERE lower(junction_path) = lower(?)", (str(junction_path),))

    update_drive_config({"desktop_integration_enabled": False}, home_dir=home_dir)
    record_drive_operation("desktop.disable", source_path=str(junction_path), home_dir=home_dir)
    return {"ok": True, "enabled": False, "removed": True, "junction_path": str(junction_path)}


def get_desktop_integration_status(home_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_drive_config(home_dir)
    junction_path = Path(cfg.desktop_sync_path).expanduser()
    expected_target = (Path(cfg.primary_path) / "Desktop").resolve()
    primary_ok = is_drive_connected(cfg.primary_path) and expected_target.exists()
    is_junc = is_windows_junction(junction_path)
    actual_target = get_junction_target(junction_path) if is_junc else None
    owned = _verify_junction_ownership(junction_path, expected_target, home_dir) if is_junc else False

    desktop_items = 0
    if primary_ok:
        try:
            desktop_items = sum(1 for _ in expected_target.iterdir())
        except OSError:
            pass

    state = "disabled"
    if cfg.desktop_integration_enabled:
        if not primary_ok:
            state = "disconnected"
        elif owned:
            state = "active_junction"
        else:
            state = "needs_repair"
    elif owned:
        state = "active_junction"

    return {
        "state": state,
        "enabled": cfg.desktop_integration_enabled,
        "mode": "windows_junction",
        "junction_path": str(junction_path),
        "target_path": str(expected_target),
        "junction_exists": junction_path.exists(),
        "is_junction": is_junc,
        "ownership_verified": owned,
        "actual_target": str(actual_target) if actual_target else None,
        "shared_items_count": desktop_items,
    }
