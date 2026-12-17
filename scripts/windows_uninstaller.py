"""Genuine Windows uninstaller for WEBMASTER CLI."""

from __future__ import annotations

import argparse
import ctypes
import os
import platform
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from webmaster_core.config import load_config


def unregister_user_path(bin_dir: Path) -> tuple[bool, str]:
    if platform.system() != "Windows":
        return False, "Not running on Windows."
    try:
        import winreg

        bin_norm = os.path.normcase(os.path.normpath(str(bin_dir.resolve())))
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Environment",
            0,
            winreg.KEY_READ | winreg.KEY_WRITE,
        ) as key:
            try:
                current_path, reg_type = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                return True, "User PATH not set."
            parts = [p.strip() for p in current_path.split(";") if p.strip()]
            kept = [p for p in parts if os.path.normcase(os.path.normpath(p)) != bin_norm]
            if len(kept) != len(parts):
                winreg.SetValueEx(key, "Path", 0, reg_type, ";".join(kept))
                ctypes.windll.user32.SendMessageTimeoutW(
                    0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, None
                )
                return True, f"Removed {bin_dir} from User PATH."
            return True, f"{bin_dir} was not present in User PATH."
    except Exception as exc:
        return False, f"Failed to clean User PATH: {exc}"


def remove_desktop_shortcut() -> bool:
    from scripts.windows_installer import get_windows_desktop_dir

    desktop = get_windows_desktop_dir()
    removed = False
    for name in ("WEBMASTER CLI.lnk", "WEBMASTER Dashboard.lnk"):
        lnk = desktop / name
        if lnk.exists():
            lnk.unlink()
            removed = True
    return removed


def run_uninstall(auto_yes: bool = False, purge_data: bool = False) -> int:
    print("=== WEBMASTER CLI Windows Uninstaller ===")
    cfg = load_config()
    bin_dir = Path(cfg.bin_dir)
    home_dir = Path(cfg.home_dir)

    if not auto_yes:
        ans = input("Uninstall WEBMASTER CLI global command and shortcuts? [y/N]: ").strip().lower()
        if ans not in {"y", "yes"}:
            print("Uninstall cancelled.")
            return 0

    ok_path, msg = unregister_user_path(bin_dir)
    print(f"[{'OK' if ok_path else 'WARN'}] {msg}")

    if remove_desktop_shortcut():
        print("[OK] Removed Desktop shortcut.")

    for launcher in [bin_dir / "wm.bat", bin_dir / "wm.ps1"]:
        if launcher.exists():
            launcher.unlink()
            print(f"[OK] Removed {launcher}")

    if purge_data:
        confirm = auto_yes
        if not confirm:
            ans = input(
                f"PERMANENTLY delete all Webmaster metadata, backups, and managed DBs at {home_dir}? Type DELETE to confirm: "
            ).strip()
            confirm = ans == "DELETE"
        if confirm and home_dir.exists():
            shutil.rmtree(home_dir)
            print(f"[OK] Removed {home_dir}")
        else:
            print(f"[SKIP] Preserved data directory {home_dir}")
    else:
        print(f"[INFO] Preserved data directory {home_dir} (pass --purge-data to delete).")

    print("Uninstall complete.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="WEBMASTER CLI Windows Uninstaller")
    parser.add_argument("--yes", "-y", action="store_true", help="Confirm uninstallation")
    parser.add_argument("--purge-data", action="store_true", help="Also delete ~/.webmaster data directory")
    args = parser.parse_args()
    return run_uninstall(auto_yes=args.yes, purge_data=args.purge_data)


if __name__ == "__main__":
    raise SystemExit(main())
