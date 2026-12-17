"""Configuration and safety guards for WEBMASTER DRIVE (Final Production Implementation)."""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from webmaster_core.config import get_webmaster_home
from webmaster_core.security import SecurityError


def get_active_desktop_dir() -> Path:
    """Resolve the active Windows Desktop folder (including OneDrive Desktop redirection)."""
    if platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value:
                return Path(buf.value).resolve()
        except Exception:
            pass
        one_drive = Path.home() / "OneDrive" / "Desktop"
        if one_drive.exists():
            return one_drive.resolve()
    return (Path.home() / "Desktop").resolve()


def default_primary_drive_path() -> str:
    if platform.system() == "Windows":
        if Path("D:\\").exists():
            return r"D:\WEBMASTER-DATA"
        return r"C:\WEBMASTER-DATA"
    return str((get_webmaster_home() / "WEBMASTER-DATA").resolve())


def default_desktop_sync_path() -> str:
    return str(get_active_desktop_dir() / "WEBMASTER DRIVE")


_FORBIDDEN_SYSTEM_PATHS_WIN = [
    r"C:\Windows",
    r"C:\Program Files",
    r"C:\Program Files (x86)",
    r"C:\ProgramData",
    r"C:\Recovery",
    r"C:\System Volume Information",
]


def assert_not_system_folder(target_path: Path | str) -> Path:
    """Reject Windows system directories and bare drive roots as storage locations."""
    resolved = Path(target_path).expanduser().resolve()
    if resolved == resolved.parent:
        raise SecurityError(f"Cannot use bare drive root '{resolved}' as WEBMASTER DRIVE location.")
    if platform.system() == "Windows":
        norm = os.path.normcase(str(resolved))
        for sys_dir in _FORBIDDEN_SYSTEM_PATHS_WIN:
            sys_norm = os.path.normcase(sys_dir)
            if norm == sys_norm or norm.startswith(sys_norm + os.sep):
                raise SecurityError(f"Protected system directory cannot be used: {resolved}")
    return resolved


class DriveConfig(BaseModel):
    """Persistent configuration for WEBMASTER DRIVE."""

    primary_path: str = Field(default_factory=default_primary_drive_path)
    secondary_path: str | None = None
    external_path: str | None = None
    desktop_sync_path: str = Field(default_factory=default_desktop_sync_path)
    desktop_integration_enabled: bool = False
    allocation_target_gb: float = 15.0
    allocated_verified: bool = False
    allocated_bytes: int = 0
    virtual_drive_enabled: bool = False
    virtual_drive_letter: str = "W:"
    allow_subst_fallback: bool = True
    winfsp_pid: int | None = None
    startup_enabled: bool = False
    sync_enabled: bool = True
    sync_paused: bool = False
    sync_interval_seconds: float = 2.0
    auto_backup: bool = True
    warning_threshold_percent: float = 80.0
    backups_dir: str = ""
    cloud_adapter: str | None = None

    def model_post_init(self, __context: Any) -> None:
        if not self.backups_dir:
            self.backups_dir = str((Path(self.primary_path) / ".wm_backups").resolve())
        if self.virtual_drive_letter:
            letter = self.virtual_drive_letter.strip().upper()
            if len(letter) == 1 and letter.isalpha():
                letter += ":"
            self.virtual_drive_letter = letter


def get_drive_config_path(home_dir: Path | None = None) -> Path:
    base = (home_dir or get_webmaster_home()).resolve()
    return base / "drive_config.json"


def load_drive_config(home_dir: Path | None = None) -> DriveConfig:
    cfg_path = get_drive_config_path(home_dir)
    if cfg_path.exists():
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        return DriveConfig(**raw)
    return DriveConfig()


def save_drive_config(cfg: DriveConfig, home_dir: Path | None = None) -> Path:
    assert_not_system_folder(cfg.primary_path)
    if cfg.secondary_path:
        assert_not_system_folder(cfg.secondary_path)
    if cfg.external_path:
        assert_not_system_folder(cfg.external_path)
    assert_not_system_folder(cfg.desktop_sync_path)

    cfg_path = get_drive_config_path(home_dir)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(cfg.model_dump(), indent=2), encoding="utf-8")
    return cfg_path


def update_drive_config(updates: dict[str, Any], home_dir: Path | None = None) -> DriveConfig:
    cfg = load_drive_config(home_dir)
    data = cfg.model_dump()
    for k, v in updates.items():
        if k not in data:
            raise KeyError(f"Unknown drive config key: {k}")
        data[k] = v
    updated = DriveConfig(**data)
    save_drive_config(updated, home_dir)
    return updated
