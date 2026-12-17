"""Comprehensive tests for WEBMASTER DRIVE covering all 12 required scenarios."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from webmaster_core.cli import app
from webmaster_core.drive_config import DriveConfig, save_drive_config
from webmaster_core.drive_desktop import (
    disable_desktop_integration,
    enable_desktop_integration,
    get_desktop_integration_status,
    is_windows_junction,
)
from webmaster_core.drive_engine import (
    QuotaExceededError,
    allocate_drive_storage,
    backup_drive,
    copy_drive_entries,
    create_drive_file,
    create_drive_folder,
    delete_drive_entries,
    get_drive_dashboard_stats,
    get_drive_entry_properties,
    index_drive,
    list_drive_entries,
    move_drive_entries,
    preview_drive_file,
    rename_drive_entry,
    restore_drive_backup,
    verify_drive_integrity,
)
from webmaster_core.drive_virtual import (
    get_virtual_drive_status,
    mount_virtual_drive,
    recover_drive_on_startup,
    run_drive_diagnostics,
    unmount_virtual_drive,
)
from webmaster_core.drive_winfsp import check_winfsp_driver
from webmaster_core.security import SecurityError

runner = CliRunner()


@pytest.fixture()
def drive_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path, str]:
    wm_home = tmp_path / "wm_home"
    monkeypatch.setenv("WEBMASTER_HOME", str(wm_home))
    primary = tmp_path / "WEBMASTER-DATA"
    desktop_junction = tmp_path / "Desktop" / "WEBMASTER DRIVE"
    backups = primary / ".wm_backups"

    # Pick W: if free on Windows, otherwise V:
    letter = "W:" if not Path("W:\\").exists() else "V:"

    cfg = DriveConfig(
        primary_path=str(primary),
        desktop_sync_path=str(desktop_junction),
        backups_dir=str(backups),
        allocation_target_gb=15.0,
        virtual_drive_letter=letter,
        allow_subst_fallback=True,
    )
    save_drive_config(cfg)
    primary.mkdir(parents=True, exist_ok=True)
    (primary / "Desktop").mkdir(exist_ok=True)
    desktop_junction.parent.mkdir(parents=True, exist_ok=True)
    return primary, desktop_junction, wm_home, letter


def test_virtual_drive_mount_unmount_desktop_junction_and_recovery(
    drive_env: tuple[Path, Path, Path, str],
) -> None:
    primary, desktop_junction, _, letter = drive_env
    drive_root = Path(f"{letter}\\")

    # Check driver availability honestly
    winfsp = check_winfsp_driver()
    if not winfsp["available"]:
        no_fb = mount_virtual_drive(letter, allow_subst_fallback=False)
        assert no_fb["mounted"] is False
        assert no_fb["mode"] == "folder"

    try:
        # 1. Mount W: (or free letter) successfully
        mounted = mount_virtual_drive(letter, allow_subst_fallback=True)
        assert mounted["mounted"] is True
        assert drive_root.exists()
        assert get_virtual_drive_status()["mounted"] is True

        # 2. Create a file through W:
        w_file = drive_root / "from_virtual.txt"
        w_file.write_text("written through virtual drive", encoding="utf-8")

        # 3. Read the same file from physical storage
        phys_file = primary / "from_virtual.txt"
        assert phys_file.exists()
        assert phys_file.read_text(encoding="utf-8") == "written through virtual drive"

        # Enable Desktop integration (Windows directory junction)
        desk_res = enable_desktop_integration()
        assert desk_res["enabled"] is True
        assert is_windows_junction(desktop_junction) is True
        assert get_desktop_integration_status()["ownership_verified"] is True

        # 4. Create a folder through WEBMASTER Desktop (W:\Desktop)
        (drive_root / "Desktop" / "folder_from_w").mkdir()
        # 5. Verify the folder appears in Windows Desktop immediately (no duplicate sync copy)
        assert (desktop_junction / "folder_from_w").is_dir()

        # 6. Create a folder on Windows Desktop
        (desktop_junction / "folder_from_desktop").mkdir()
        # 7. Verify it appears in W:\Desktop immediately
        assert (drive_root / "Desktop" / "folder_from_desktop").is_dir()

        # 8. Rename and edit files from both locations
        shared_w = drive_root / "Desktop" / "shared_note.txt"
        shared_d = desktop_junction / "shared_note.txt"
        shared_w.write_text("v1 from W", encoding="utf-8")
        assert shared_d.read_text(encoding="utf-8") == "v1 from W"

        shared_d.write_text("v2 from Desktop", encoding="utf-8")
        assert shared_w.read_text(encoding="utf-8") == "v2 from Desktop"

        renamed_d = desktop_junction / "shared_renamed.txt"
        shared_d.rename(renamed_d)
        assert (drive_root / "Desktop" / "shared_renamed.txt").exists()
        assert not shared_w.exists()

        # 10. Test drive unmounting
        unmounted = unmount_virtual_drive(letter)
        assert unmounted["ok"] is True
        assert unmounted["mounted"] is False
        assert not drive_root.exists()

        # 11. Test restarting Windows recovery (re-enables mount & verifies junction)
        save_drive_config(
            DriveConfig(
                primary_path=str(primary),
                desktop_sync_path=str(desktop_junction),
                backups_dir=str(primary / ".wm_backups"),
                virtual_drive_enabled=True,
                virtual_drive_letter=letter,
                desktop_integration_enabled=True,
                allow_subst_fallback=True,
            )
        )
        rec = recover_drive_on_startup()
        assert rec["ok"] is True
        assert drive_root.exists()
        assert (drive_root / "Desktop" / "shared_renamed.txt").read_text(encoding="utf-8") == "v2 from Desktop"

        # Disable Desktop integration safely removes ONLY the junction, preserving files in physical Desktop
        dis = disable_desktop_integration()
        assert dis["removed"] is True
        assert not desktop_junction.exists()
        assert (primary / "Desktop" / "shared_renamed.txt").exists()
    finally:
        unmount_virtual_drive(letter)


def test_desktop_junction_protects_existing_user_folder(drive_env: tuple[Path, Path, Path, str]) -> None:
    _, desktop_junction, _, _ = drive_env
    # Pre-create a real user folder at Desktop\WEBMASTER DRIVE
    desktop_junction.mkdir(parents=True, exist_ok=True)
    user_file = desktop_junction / "my_important_doc.txt"
    user_file.write_text("do not delete", encoding="utf-8")

    # Enabling must refuse to overwrite existing folder
    with pytest.raises(FileExistsError):
        enable_desktop_integration()
    assert user_file.read_text(encoding="utf-8") == "do not delete"

    # Disabling must refuse to delete a non-WEBMASTER real folder
    with pytest.raises(PermissionError):
        disable_desktop_integration()
    assert user_file.exists()


def test_quota_warnings_insufficient_storage_and_file_manager(
    drive_env: tuple[Path, Path, Path, str],
) -> None:
    primary, _, _, _ = drive_env

    # 9. Insufficient physical disk space rejected honestly
    fail_alloc = allocate_drive_storage(target_path=primary, target_gb=999999.0)
    assert fail_alloc["ok"] is False
    assert "Insufficient physical disk space" in fail_alloc["error"]

    with pytest.raises(ValueError, match="15 GB"):
        allocate_drive_storage(target_path=primary, target_gb=5.0)

    # Test quota write prevention & 80/90/95% warnings using a tiny simulated quota in config
    # (directly in DriveConfig for unit testing quota math without writing 15 GB to disk!)
    save_drive_config(
        DriveConfig(
            primary_path=str(primary),
            desktop_sync_path=str(primary.parent / "Desktop" / "WEBMASTER DRIVE"),
            backups_dir=str(primary / ".wm_backups"),
            allocation_target_gb=0.00001,  # ~10.7 KB quota
            allocated_verified=True,
        )
    )
    create_drive_file("a.txt", content="x" * 9000)  # ~84% -> >= 80% warning
    st80 = get_drive_dashboard_stats()
    assert st80["usage_percent"] >= 80.0
    assert st80["warning_level"] == "warning"

    create_drive_file("b.txt", content="y" * 1300)  # ~96% -> >= 95% critical
    st95 = get_drive_dashboard_stats()
    assert st95["usage_percent"] >= 95.0
    assert st95["warning_level"] == "critical"

    with pytest.raises(QuotaExceededError):
        create_drive_file("overflow.txt", content="z" * 5000)


def test_backup_restore_and_security(drive_env: tuple[Path, Path, Path, str]) -> None:
    primary, _, _, _ = drive_env
    create_drive_folder("projects")
    create_drive_file("projects/app.py", content="print('hello')")
    assert preview_drive_file("projects/app.py")["kind"] == "text"
    copy_drive_entries(["projects/app.py"], "")
    rename_drive_entry("app.py", "app_copy.py")
    move_drive_entries(["app_copy.py"], "projects")
    assert len(list_drive_entries(search="app_copy", category="code")["entries"]) == 1

    index_drive()
    assert verify_drive_integrity()["ok"] is True

    # 12. Backup & Restoration
    bkp = backup_drive(notes="pre-delete")
    assert bkp["file_count"] >= 2

    delete_drive_entries(["projects/app.py"], confirmed=True, permanent=True)
    assert not (primary / "projects" / "app.py").exists()

    restored = restore_drive_backup(bkp["id"], overwrite=True, confirmed=True)
    assert restored["restored"] is True
    assert (primary / "projects" / "app.py").read_text(encoding="utf-8") == "print('hello')"

    # Security checks
    with pytest.raises(SecurityError):
        get_drive_entry_properties("../../Windows/System32")
    with pytest.raises(SecurityError):
        allocate_drive_storage(target_path=r"C:\Windows\WEBMASTER-DATA", target_gb=15.0)


def test_required_drive_cli_commands(drive_env: tuple[Path, Path, Path, str]) -> None:
    _, desktop_junction, _, letter = drive_env

    r1 = runner.invoke(app, ["drive", "status", "--json"])
    assert r1.exit_code == 0, r1.output
    r2 = runner.invoke(app, ["drive", "create-folder", "cli_dir", "--json"])
    assert r2.exit_code == 0, r2.output
    r3 = runner.invoke(app, ["drive", "desktop", "enable", "--json"])
    assert r3.exit_code == 0, r3.output
    assert is_windows_junction(desktop_junction)
    r4 = runner.invoke(app, ["drive", "backup", "--json"])
    assert r4.exit_code == 0, r4.output
    r5 = runner.invoke(app, ["drive", "check", "--json"])
    assert r5.exit_code == 0, r5.output
    r6 = runner.invoke(app, ["drive", "mount", letter, "--json"])
    assert r6.exit_code == 0, r6.output
    r7 = runner.invoke(app, ["drive", "unmount", letter, "--json"])
    assert r7.exit_code == 0, r7.output
    r8 = runner.invoke(app, ["drive", "desktop", "disable", "--json"])
    assert r8.exit_code == 0, r8.output
