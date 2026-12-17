"""Genuine Windows installer for WEBMASTER CLI."""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

# Ensure repo root is importable
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from webmaster_core.config import load_config, save_config
from webmaster_core.db import init_metadata_db, record_activity, record_audit
from webmaster_core.drive_winfsp import check_winfsp_driver


def check_windows_version() -> dict[str, Any]:
    is_win = platform.system() == "Windows"
    release = platform.release()
    version = platform.version()
    build = 0
    if is_win and hasattr(sys, "getwindowsversion"):
        build = sys.getwindowsversion().build
    return {
        "ok": is_win and sys.version_info >= (3, 12),
        "os": platform.system(),
        "release": release,
        "version": version,
        "build": build,
    }


def check_tool(cmd: list[str]) -> dict[str, Any]:
    exe = shutil.which(cmd[0])
    if not exe:
        return {"found": False, "path": None, "version": None}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        ver = out[0] if out else "unknown"
        return {"found": proc.returncode == 0, "path": exe, "version": ver}
    except Exception as exc:
        return {"found": False, "path": exe, "version": str(exc)}


def check_disk_space(target_dir: Path, min_mb: int = 200) -> dict[str, Any]:
    probe = target_dir
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    free_mb = usage.free // (1024 * 1024)
    return {"ok": free_mb >= min_mb, "free_mb": free_mb, "required_mb": min_mb}


def check_write_permission(target_dir: Path) -> bool:
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        probe = target_dir / ".wm_perm_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def register_user_path(bin_dir: Path) -> tuple[bool, str]:
    """Add bin_dir to Windows HKCU\\Environment\\Path cleanly without duplicates."""
    if platform.system() != "Windows":
        return False, "Not running on Windows."
    try:
        import ctypes
        import winreg

        bin_str = str(bin_dir.resolve())
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Environment",
            0,
            winreg.KEY_READ | winreg.KEY_WRITE,
        ) as key:
            try:
                current_path, reg_type = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                current_path, reg_type = "", winreg.REG_EXPAND_SZ

            parts = [p.strip() for p in current_path.split(";") if p.strip()]
            normalized = {os.path.normcase(os.path.normpath(p)) for p in parts}
            if os.path.normcase(os.path.normpath(bin_str)) not in normalized:
                parts.append(bin_str)
                new_path = ";".join(parts)
                winreg.SetValueEx(key, "Path", 0, reg_type, new_path)
                # Notify Windows Explorer / new shells of environment change
                HWND_BROADCAST = 0xFFFF
                WM_SETTINGCHANGE = 0x001A
                ctypes.windll.user32.SendMessageTimeoutW(
                    HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", 0x0002, 5000, None
                )
                return True, f"Added {bin_str} to User PATH."
            return True, f"{bin_str} is already in User PATH."
    except Exception as exc:
        return False, f"Failed to update Windows PATH: {exc}"


def create_wm_launcher(bin_dir: Path, python_exe: str) -> Path:
    """Create wm.bat and wm.ps1 launchers in bin_dir."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    bat_path = bin_dir / "wm.bat"
    bat_content = (
        "@echo off\r\n"
        f'set "WEBMASTER_REPO={REPO_ROOT}"\r\n'
        f'set "PYTHONPATH={REPO_ROOT};%PYTHONPATH%"\r\n'
        f'"{python_exe}" -m webmaster_core %*\r\n'
        "exit /b %ERRORLEVEL%\r\n"
    )
    bat_path.write_text(bat_content, encoding="utf-8")

    # Also drop a PowerShell shim with PYTHONPATH configured
    ps1_path = bin_dir / "wm.ps1"
    ps1_content = (
        f'$env:WEBMASTER_REPO = "{REPO_ROOT}"\n'
        f'$env:PYTHONPATH = "{REPO_ROOT};$env:PYTHONPATH"\n'
        f'& "{python_exe}" -m webmaster_core @args\n'
        "exit $LASTEXITCODE\n"
    )
    ps1_path.write_text(ps1_content, encoding="utf-8")
    return bat_path


def get_windows_desktop_dir() -> Path:
    """Resolve the active Windows Desktop folder (supports OneDrive Desktop redirection)."""
    if platform.system() == "Windows":
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "[Environment]::GetFolderPath('Desktop')",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        resolved = proc.stdout.strip()
        if resolved:
            return Path(resolved)
    return Path.home() / "Desktop"


def create_desktop_shortcut(repo_root: Path) -> tuple[bool, str]:
    """Create a Windows Desktop shortcut named 'WEBMASTER CLI'."""
    if platform.system() != "Windows":
        return False, "Desktop shortcuts only supported on Windows."
    desktop = get_windows_desktop_dir()
    if not desktop.exists():
        return False, f"Desktop folder not found at {desktop}"

    legacy_lnk = desktop / "WEBMASTER Dashboard.lnk"
    if legacy_lnk.exists():
        legacy_lnk.unlink()

    lnk_path = desktop / "WEBMASTER CLI.lnk"
    target = repo_root / "start.bat"
    ps_script = (
        f'$ws = New-Object -ComObject WScript.Shell; '
        f'$s = $ws.CreateShortcut("{lnk_path}"); '
        f'$s.TargetPath = "{target}"; '
        f'$s.WorkingDirectory = "{repo_root}"; '
        f'$s.Description = "Launch WEBMASTER CLI and Web Dashboard"; '
        f'$s.Save()'
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode == 0 and lnk_path.exists():
        return True, f"Created shortcut at {lnk_path}"
    return False, (proc.stderr or "Failed to create desktop shortcut").strip()


def _stop_running_webmaster_services(repo_root: Path) -> None:
    """Stop only running WEBMASTER backend/bridge processes so SQLite & Prisma DLLs are unlocked during install."""
    if platform.system() != "Windows":
        return
    try:
        import psutil

        ppid = os.getppid() if hasattr(os, "getppid") else -1
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            pid = proc.info.get("pid")
            if pid in {os.getpid(), ppid}:
                continue
            name = (proc.info.get("name") or "").lower()
            cmdline = " ".join(proc.info.get("cmdline") or []).lower()
            is_wm_backend = "node" in name and ("backend\\dist\\index.js" in cmdline or "backend/dist/index.js" in cmdline or "backend\\src\\index.ts" in cmdline)
            is_wm_bridge = "python" in name and "webmaster_core.bridge" in cmdline
            is_wm_exe = name == "wm.exe" or ("wm" in name and "webmaster" in cmdline)
            if is_wm_backend or is_wm_bridge or is_wm_exe:
                try:
                    proc.terminate()
                    proc.wait(timeout=4)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
    except Exception:
        pass
    # Fallback PowerShell cleanup for node/bridge locks if psutil is not yet installed
    ps_cmd = (
        "Get-CimInstance Win32_Process | Where-Object { "
        "($_.Name -eq 'node.exe' -and ($_.CommandLine -like '*backend*dist*index.js*' -or $_.CommandLine -like '*backend*src*index.ts*')) -or "
        "($_.Name -like 'python*.exe' -and $_.CommandLine -like '*webmaster_core.bridge*') "
        "} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=False)


def prompt_yes_no(question: str, auto_yes: bool) -> bool:
    if auto_yes:
        return True
    try:
        answer = input(f"{question} [y/N]: ").strip().lower()
        return answer in {"y", "yes"}
    except EOFError:
        return False


def run_install(auto_yes: bool = False, create_shortcut: bool | None = None) -> int:
    print("=== WEBMASTER CLI Windows Installer ===")
    win = check_windows_version()
    print(f"[Check] OS: {win['os']} {win['release']} (Build {win['build']})")
    if win["os"] != "Windows":
        print("[FAIL] WEBMASTER CLI Windows installer requires Windows 10/11.")
        return 1

    py_info = {
        "found": sys.version_info >= (3, 12),
        "path": sys.executable,
        "version": platform.python_version(),
    }
    print(f"[Check] Python: {py_info['version']} ({py_info['path']})")
    if not py_info["found"]:
        print("[FAIL] Python 3.12+ is required.")
        return 1

    node_info = check_tool(["node", "--version"])
    npm_info = check_tool(["npm.cmd" if platform.system() == "Windows" else "npm", "--version"])
    git_info = check_tool(["git", "--version"])
    print(f"[Check] Node.js: {node_info['version'] or 'NOT FOUND'}")
    print(f"[Check] npm:     {npm_info['version'] or 'NOT FOUND'}")
    print(f"[Check] Git:     {git_info['version'] or 'NOT FOUND'}")

    missing_tools = []
    if not node_info["found"] or not npm_info["found"]:
        missing_tools.append("Node.js LTS (includes npm)")
    if not git_info["found"]:
        missing_tools.append("Git for Windows")

    if missing_tools:
        print(f"[WARN] Missing tools: {', '.join(missing_tools)}")
        winget = shutil.which("winget")
        if winget and prompt_yes_no("Attempt to install missing tools via winget?", auto_yes):
            if not node_info["found"]:
                subprocess.run([winget, "install", "-e", "--id", "OpenJS.NodeJS.LTS"], check=False)
            if not git_info["found"]:
                subprocess.run([winget, "install", "-e", "--id", "Git.Git"], check=False)
        else:
            print("[FAIL] Required tools missing and not installed. Aborting installation.")
            return 1

    cfg = load_config()
    home_path = Path(cfg.home_dir)
    disk = check_disk_space(home_path)
    print(f"[Check] Free disk space: {disk['free_mb']} MB (required: {disk['required_mb']} MB)")
    if not disk["ok"]:
        print("[FAIL] Insufficient disk space.")
        return 1

    if not check_write_permission(home_path):
        print(f"[FAIL] No write permission to {home_path}")
        return 1

    # Install Python dependencies + editable package
    if prompt_yes_no("Install/verify Python dependencies and register `wm` package?", auto_yes):
        pip_req = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(REPO_ROOT / "requirements.txt")],
            cwd=str(REPO_ROOT),
            check=False,
        )
        if pip_req.returncode != 0:
            print("[FAIL] Python requirements installation failed.")
            return 1
        _stop_running_webmaster_services(REPO_ROOT)
        pip_editable = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-build-isolation", "-e", str(REPO_ROOT)],
            cwd=str(REPO_ROOT),
            check=False,
        )
        if pip_editable.returncode != 0:
            print("[WARN] Editable package install returned non-zero; falling back to wm.bat launcher.")

    # Create application directories & config
    cfg.ensure_directories()
    cfg_path = save_config(cfg)
    print(f"[OK] Directories & config initialized at {cfg_path}")

    db_path = Path(cfg.metadata_db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    # Install backend npm dependencies & run Prisma migrations if backend exists
    backend_dir = REPO_ROOT / "backend"
    npm_exe = shutil.which("npm.cmd") or shutil.which("npm")
    npx_exe = shutil.which("npx.cmd") or shutil.which("npx")
    if (backend_dir / "package.json").exists() and npm_exe:
        if prompt_yes_no("Install Node.js backend dependencies and run Prisma migrations?", auto_yes):
            import time as _time

            _stop_running_webmaster_services(REPO_ROOT)
            _time.sleep(0.5)
            res_be = subprocess.run([npm_exe, "install"], cwd=str(backend_dir), check=False)
            if res_be.returncode != 0:
                print("[FAIL] Backend npm install failed.")
                return 1
            if (backend_dir / "prisma" / "schema.prisma").exists():
                env = os.environ.copy()
                env["DATABASE_URL"] = f"file:{db_path}"
                # If DB was pre-initialized without _prisma_migrations, baseline 0001_init cleanly
                if db_path.exists() and npx_exe:
                    import sqlite3 as _sq
                    conn = _sq.connect(db_path)
                    try:
                        has_mig_table = conn.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='_prisma_migrations'"
                        ).fetchone()
                        has_proj_table = conn.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='projects'"
                        ).fetchone()
                    finally:
                        conn.close()
                    if has_proj_table and not has_mig_table:
                        subprocess.run(
                            [npx_exe, "prisma", "migrate", "resolve", "--applied", "0001_init"],
                            cwd=str(backend_dir),
                            env=env,
                            check=False,
                        )

                res_mig = None
                for attempt in range(3):
                    res_mig = subprocess.run(
                        [npm_exe, "run", "prisma:deploy"],
                        cwd=str(backend_dir),
                        env=env,
                        check=False,
                    )
                    if res_mig.returncode == 0:
                        break
                    if attempt < 2:
                        print(f"[WARN] SQLite busy during migration (attempt {attempt + 1}/3); releasing locks and retrying...")
                        _stop_running_webmaster_services(REPO_ROOT)
                        _time.sleep(1.5)
                if not res_mig or res_mig.returncode != 0:
                    print("[FAIL] Prisma database migration failed.")
                    return 1
                print("[OK] Prisma migrations applied.")

            res_be_build = subprocess.run([npm_exe, "run", "build"], cwd=str(backend_dir), check=False)
            if res_be_build.returncode != 0:
                print("[FAIL] Backend build failed.")
                return 1
            print("[OK] Backend compiled & Prisma client generated.")

    # Ensure SQLite metadata DB tables exist even if backend migrations were skipped
    db_path = init_metadata_db()
    print(f"[OK] SQLite metadata DB initialized at {db_path}")

    frontend_dir = REPO_ROOT / "frontend"
    if (frontend_dir / "package.json").exists() and npm_exe:
        if prompt_yes_no("Install frontend dependencies and build dashboard?", auto_yes):
            res_fe = subprocess.run([npm_exe, "install"], cwd=str(frontend_dir), check=False)
            if res_fe.returncode != 0:
                print("[FAIL] Frontend npm install failed.")
                return 1
            res_build = subprocess.run([npm_exe, "run", "build"], cwd=str(frontend_dir), check=False)
            if res_build.returncode != 0:
                print("[FAIL] Frontend build failed.")
                return 1
            print("[OK] Frontend dashboard built.")

    # Create wm.bat launcher and register in User PATH
    launcher = create_wm_launcher(Path(cfg.bin_dir), sys.executable)
    print(f"[OK] Created launcher: {launcher}")
    ok_path, path_msg = register_user_path(Path(cfg.bin_dir))
    if not ok_path:
        print(f"[WARN] {path_msg}")
    else:
        print(f"[OK] {path_msg}")

    # Optional desktop shortcut
    should_shortcut = create_shortcut if create_shortcut is not None else prompt_yes_no(
        "Create a Desktop shortcut named 'WEBMASTER CLI'?", auto_yes
    )
    if should_shortcut:
        ok_sc, sc_msg = create_desktop_shortcut(REPO_ROOT)
        print(f"[{'OK' if ok_sc else 'WARN'}] {sc_msg}")

    # Non-intrusive WinFsp driver check for WEBMASTER DRIVE virtual drive support
    winfsp_status = check_winfsp_driver()
    if winfsp_status.get("available"):
        print(f"[OK] WinFsp virtual drive driver ready ({winfsp_status.get('dll_path')}).")
    else:
        print(
            "[INFO] WinFsp virtual drive driver not detected. WEBMASTER DRIVE uses folder/subst fallback mode.\n"
            f"       To enable native WinFsp W:\\ mounting (requires UAC consent), run: {REPO_ROOT / 'scripts' / 'install_winfsp.bat'}"
        )

    record_activity("success", "installer", "install", "WEBMASTER CLI installed successfully.")
    record_audit("installer", "install", "platform", target_id="webmaster-cli")
    print("\nInstallation completed. Open a NEW CMD or PowerShell window and run: wm doctor")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="WEBMASTER CLI Windows Installer")
    parser.add_argument("--yes", "-y", action="store_true", help="Non-interactive mode (accept defaults)")
    parser.add_argument("--no-shortcut", action="store_true", help="Skip desktop shortcut creation")
    args = parser.parse_args()
    shortcut_flag: bool | None = False if args.no_shortcut else None
    return run_install(auto_yes=args.yes, create_shortcut=shortcut_flag)


if __name__ == "__main__":
    raise SystemExit(main())
