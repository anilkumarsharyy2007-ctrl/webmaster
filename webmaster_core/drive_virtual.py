"""Virtual Drive (W:\\), Windows startup registration, recovery, and diagnostic checks."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psutil

from webmaster_core.config import get_repo_root, get_webmaster_home
from webmaster_core.drive_config import assert_not_system_folder, load_drive_config, update_drive_config
from webmaster_core.drive_db import record_drive_operation
from webmaster_core.drive_desktop import enable_desktop_integration, get_desktop_integration_status
from webmaster_core.drive_engine import (
    _assert_primary_ready,
    get_drive_dashboard_stats,
    index_drive,
    verify_drive_integrity,
)
from webmaster_core.drive_winfsp import check_winfsp_driver


def _normalize_drive_letter(letter: str) -> str:
    cleaned = letter.strip().upper()
    if len(cleaned) == 1 and cleaned.isalpha():
        cleaned += ":"
    if len(cleaned) != 2 or not cleaned[0].isalpha() or cleaned[1] != ":":
        raise ValueError(f"Invalid Windows drive letter: '{letter}'. Expected format like 'W:'.")
    if cleaned in {"A:", "B:", "C:"}:
        raise ValueError(f"Drive letter '{cleaned}' is reserved and cannot be used for virtual mounting.")
    return cleaned


def list_subst_mappings() -> dict[str, str]:
    if platform.system() != "Windows":
        return {}
    import ctypes

    mappings: dict[str, str] = {}
    kernel32 = ctypes.windll.kernel32
    bitmask = kernel32.GetLogicalDrives()
    buf = ctypes.create_unicode_buffer(1024)
    for idx in range(26):
        if not (bitmask & (1 << idx)):
            continue
        letter = f"{chr(ord('A') + idx)}:"
        if kernel32.QueryDosDeviceW(letter, buf, 1024) > 0:
            raw = buf.value
            if raw.startswith("\\??\\"):
                target = raw[4:]
                if target.startswith("UNC\\"):
                    target = "\\\\" + target[4:]
                mappings[letter] = target
    return mappings


def _is_pid_running(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        p = psutil.Process(pid)
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def get_virtual_drive_status(home_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_drive_config(home_dir)
    winfsp_info = check_winfsp_driver()
    letter = cfg.virtual_drive_letter or "W:"
    drive_root = Path(f"{letter}\\")

    if platform.system() != "Windows":
        return {
            "supported": False,
            "winfsp": winfsp_info,
            "mounted": False,
            "mode": "folder",
            "letter": letter,
            "primary_path": cfg.primary_path,
            "reason": "Windows virtual drive mounting is Windows-only; using standard folder storage mode.",
        }

    winfsp_alive = _is_pid_running(cfg.winfsp_pid)
    if winfsp_alive and drive_root.exists():
        return {
            "supported": True,
            "winfsp": winfsp_info,
            "enabled": cfg.virtual_drive_enabled,
            "mounted": True,
            "mode": "winfsp",
            "letter": letter,
            "pid": cfg.winfsp_pid,
            "primary_path": cfg.primary_path,
        }

    mappings = list_subst_mappings()
    mapped_target = mappings.get(letter)
    subst_mounted = bool(
        mapped_target
        and drive_root.exists()
        and os.path.normcase(str(Path(mapped_target).resolve())) == os.path.normcase(str(Path(cfg.primary_path).resolve()))
    )

    if subst_mounted:
        return {
            "supported": True,
            "winfsp": winfsp_info,
            "enabled": cfg.virtual_drive_enabled,
            "mounted": True,
            "mode": "subst_fallback",
            "letter": letter,
            "mapped_target": mapped_target,
            "primary_path": cfg.primary_path,
        }

    return {
        "supported": winfsp_info["available"] or bool(shutil.which("subst")),
        "winfsp": winfsp_info,
        "enabled": cfg.virtual_drive_enabled,
        "mounted": False,
        "mode": "folder",
        "letter": letter,
        "primary_path": cfg.primary_path,
        "reason": None if winfsp_info["available"] else winfsp_info["reason"],
    }


def mount_virtual_drive(
    letter: str | None = None,
    allow_subst_fallback: bool | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Mount WEBMASTER DRIVE at `W:\\` using WinFsp when available, or safe folder-map fallback."""
    cfg = load_drive_config(home_dir)
    target_letter = _normalize_drive_letter(letter or cfg.virtual_drive_letter or "W:")
    primary = _assert_primary_ready(cfg)
    drive_root = Path(f"{target_letter}\\")
    use_fallback = cfg.allow_subst_fallback if allow_subst_fallback is None else allow_subst_fallback

    if platform.system() != "Windows":
        update_drive_config({"virtual_drive_enabled": False}, home_dir=home_dir)
        return {
            "ok": False,
            "mounted": False,
            "mode": "folder",
            "error": "Virtual drive mounting requires Windows; operating in normal folder storage mode.",
        }

    current_status = get_virtual_drive_status(home_dir)
    if current_status["mounted"] and current_status["letter"] == target_letter:
        return {"ok": True, **current_status, "already_mounted": True}

    # Check if letter is already occupied by an unrelated disk or mapping
    mappings = list_subst_mappings()
    if drive_root.exists() and target_letter not in mappings:
        return {
            "ok": False,
            "mounted": False,
            "mode": "folder",
            "error": f"Drive letter {target_letter} is already in use by another Windows volume.",
        }
    if target_letter in mappings and os.path.normcase(str(Path(mappings[target_letter]).resolve())) != os.path.normcase(str(primary.resolve())):
        return {
            "ok": False,
            "mounted": False,
            "mode": "folder",
            "error": f"Drive letter {target_letter} is already mapped to {mappings[target_letter]}.",
        }

    winfsp_info = check_winfsp_driver()
    if winfsp_info["available"]:
        quota_bytes = int(cfg.allocation_target_gb * (1024**3))
        env = os.environ.copy()
        env["WEBMASTER_HOME"] = str(home_dir or get_webmaster_home())
        env["PYTHONPATH"] = f"{get_repo_root()}{os.pathsep}{env.get('PYTHONPATH', '')}"
        proc = subprocess.Popen(
            [sys.executable, "-m", "webmaster_core.drive_winfsp", str(primary), target_letter, str(quota_bytes)],
            cwd=str(get_repo_root()),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
        )
        # Wait until Windows confirms the WinFsp drive letter is mounted
        for _ in range(25):
            if drive_root.exists():
                update_drive_config(
                    {
                        "virtual_drive_enabled": True,
                        "virtual_drive_letter": target_letter,
                        "winfsp_pid": proc.pid,
                    },
                    home_dir=home_dir,
                )
                record_drive_operation("virtual.mount", dest_path=f"{target_letter} (WinFsp)", home_dir=home_dir)
                return {
                    "ok": True,
                    "mounted": True,
                    "mode": "winfsp",
                    "letter": target_letter,
                    "pid": proc.pid,
                    "target_path": str(primary),
                }
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        try:
            proc.terminate()
        except Exception:
            pass
        return {
            "ok": False,
            "mounted": False,
            "mode": "folder",
            "error": "WinFsp mount did not become ready in time; verify WinFsp service is running.",
        }

    # WinFsp unavailable: either stay in folder mode or mount via Windows subst fallback
    if not use_fallback or not shutil.which("subst"):
        update_drive_config({"virtual_drive_enabled": False}, home_dir=home_dir)
        return {
            "ok": False,
            "mounted": False,
            "mode": "folder",
            "winfsp": winfsp_info,
            "error": winfsp_info["reason"] or "WinFsp unavailable; using normal folder storage mode.",
        }

    proc = subprocess.run(
        ["subst", target_letter, str(primary)],
        capture_output=True,
        text=True,
        timeout=10,
        shell=False,
        check=False,
    )
    if proc.returncode != 0 or not drive_root.exists():
        return {
            "ok": False,
            "mounted": False,
            "mode": "folder",
            "error": (proc.stderr or proc.stdout or f"Failed to mount {target_letter}").strip(),
        }

    update_drive_config(
        {"virtual_drive_enabled": True, "virtual_drive_letter": target_letter, "winfsp_pid": None},
        home_dir=home_dir,
    )
    record_drive_operation("virtual.mount", dest_path=f"{target_letter} (subst fallback)", home_dir=home_dir)
    return {
        "ok": True,
        "mounted": True,
        "mode": "subst_fallback",
        "winfsp": winfsp_info,
        "letter": target_letter,
        "target_path": str(primary),
        "notice": "Mounted via Windows folder-mapping fallback because WinFsp driver is not installed yet.",
    }


def unmount_virtual_drive(letter: str | None = None, home_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_drive_config(home_dir)
    target_letter = _normalize_drive_letter(letter or cfg.virtual_drive_letter or "W:")

    if cfg.winfsp_pid and _is_pid_running(cfg.winfsp_pid):
        try:
            proc = psutil.Process(cfg.winfsp_pid)
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass

    mappings = list_subst_mappings()
    if target_letter in mappings:
        proc = subprocess.run(
            ["subst", target_letter, "/D"],
            capture_output=True,
            text=True,
            timeout=10,
            shell=False,
            check=False,
        )
        if proc.returncode != 0:
            return {"ok": False, "error": (proc.stderr or proc.stdout or "Failed to unmount").strip()}

    # Wait briefly to confirm Windows unmounted it
    drive_root = Path(f"{target_letter}\\")
    for _ in range(10):
        if not drive_root.exists():
            break
        time.sleep(0.15)

    still_mounted = drive_root.exists() and target_letter in list_subst_mappings()
    update_drive_config({"virtual_drive_enabled": False, "winfsp_pid": None}, home_dir=home_dir)
    record_drive_operation("virtual.unmount", source_path=target_letter, home_dir=home_dir)
    return {
        "ok": not still_mounted,
        "mounted": still_mounted,
        "mode": "folder",
        "letter": target_letter,
    }


def set_windows_startup(enable: bool, confirmed: bool = False, home_dir: Path | None = None) -> dict[str, Any]:
    """Configure optional Windows startup recovery entry in HKCU Run (requires explicit consent)."""
    if not confirmed:
        raise PermissionError("Explicit user consent is required to modify Windows startup settings.")
    if platform.system() != "Windows":
        return {"ok": False, "error": "Windows startup option is only supported on Windows."}

    import winreg

    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    value_name = "WebmasterDrive"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        if enable:
            cmd = f'"{sys.executable}" -m webmaster_core drive recover'
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, value_name)
            except FileNotFoundError:
                pass

    update_drive_config({"startup_enabled": enable}, home_dir=home_dir)
    record_drive_operation("startup.configure", details={"enabled": enable}, home_dir=home_dir)
    return {"ok": True, "startup_enabled": enable}


def recover_drive_on_startup(home_dir: Path | None = None) -> dict[str, Any]:
    """Recover WEBMASTER DRIVE virtual mount and Desktop junction state after Windows restart."""
    cfg = load_drive_config(home_dir)
    actions: list[str] = []
    if not Path(cfg.primary_path).anchor or not Path(Path(cfg.primary_path).anchor).exists():
        return {"ok": False, "error": f"Physical drive unavailable: {cfg.primary_path}", "actions": actions}

    _assert_primary_ready(cfg)
    if cfg.virtual_drive_enabled:
        m_res = mount_virtual_drive(cfg.virtual_drive_letter, home_dir=home_dir)
        actions.append(f"mount:{m_res.get('mode')}:{m_res.get('mounted')}")
    if cfg.desktop_integration_enabled:
        d_status = get_desktop_integration_status(home_dir)
        if not d_status["ownership_verified"] and not d_status["junction_exists"]:
            enable_desktop_integration(home_dir)
            actions.append("desktop_junction:recreated")
        else:
            actions.append(f"desktop_junction:{d_status['state']}")
    return {"ok": True, "actions": actions}


def run_drive_diagnostics(home_dir: Path | None = None) -> dict[str, Any]:
    """Run full diagnostic checks (`wm drive check`) for driver, storage, quota, junction, and integrity."""
    stats = get_drive_dashboard_stats(home_dir)
    vdrive = get_virtual_drive_status(home_dir)
    desktop = get_desktop_integration_status(home_dir)
    winfsp = check_winfsp_driver()

    issues: list[dict[str, Any]] = []
    passed = 0

    if not winfsp["available"]:
        issues.append(
            {
                "severity": "warning",
                "check": "winfsp_driver",
                "message": winfsp["reason"],
                "fix": "Run scripts\\install_winfsp.bat (with Administrator approval) and `pip install winfspy`, or use folder/subst fallback.",
            }
        )
    else:
        passed += 1

    if not stats["primary_connected"]:
        issues.append(
            {
                "severity": "critical",
                "check": "physical_storage",
                "message": f"Physical storage drive unreachable: {stats['config']['primary_path']}",
                "fix": "Reconnect the drive or select another drive with `wm drive storage --path <dir>`.",
            }
        )
    else:
        passed += 1

    for w in stats["warnings"]:
        issues.append({"severity": stats["warning_level"], "check": "quota", "message": w, "fix": "Expand quota or free space."})
    if not stats["warnings"]:
        passed += 1

    if desktop["enabled"] and not desktop["ownership_verified"]:
        issues.append(
            {
                "severity": "warning",
                "check": "desktop_junction",
                "message": f"Desktop junction state is '{desktop['state']}' at {desktop['junction_path']}",
                "fix": "Run `wm drive desktop enable` to repair junction.",
            }
        )
    else:
        passed += 1

    if stats["primary_connected"]:
        index_drive(home_dir)
        integ = verify_drive_integrity(home_dir)
        if integ.get("ok"):
            passed += 1
        else:
            issues.append(
                {
                    "severity": "critical",
                    "check": "integrity",
                    "message": f"Hash mismatches: {integ.get('mismatches')}, missing: {integ.get('missing')}",
                    "fix": "Restore affected files from latest Drive backup.",
                }
            )

    overall = "healthy"
    if any(i["severity"] == "critical" for i in issues):
        overall = "critical"
    elif issues:
        overall = "degraded"

    return {
        "status": overall,
        "checks_passed": passed,
        "issue_count": len(issues),
        "issues": issues,
        "winfsp": winfsp,
        "virtual_drive": vdrive,
        "desktop": desktop,
        "storage": {
            "primary_path": stats["config"]["primary_path"],
            "used_bytes": stats["used_bytes"],
            "quota_bytes": stats["total_capacity_bytes"],
            "physical_free_bytes": stats["physical_disk_free_bytes"],
            "usage_percent": stats["usage_percent"],
        },
    }
