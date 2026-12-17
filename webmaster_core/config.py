"""Configuration management for WEBMASTER CLI."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


def get_repo_root() -> Path:
    """Return the root directory of the webmaster repository."""
    return Path(__file__).resolve().parent.parent


def get_webmaster_home() -> Path:
    """Return the Webmaster application home directory."""
    env_home = os.environ.get("WEBMASTER_HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.home() / ".webmaster").resolve()


class WebmasterConfig(BaseModel):
    """Persistent configuration for WEBMASTER CLI."""

    version: str = "1.0.0"
    home_dir: str = Field(default_factory=lambda: str(get_webmaster_home()))
    data_dir: str = ""
    metadata_db_path: str = ""
    managed_dbs_dir: str = ""
    storage_dir: str = ""
    backups_dir: str = ""
    logs_dir: str = ""
    deployments_dir: str = ""
    bin_dir: str = ""
    api_host: str = "127.0.0.1"
    api_port: int = 4310
    dashboard_port: int = 4310
    default_backup_retention: int = 10
    max_upload_bytes: int = 52_428_800  # 50 MB
    session_secret: str = ""
    default_restart_policy: str = "on-failure"
    allowed_storage_roots: list[str] = Field(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        base = Path(self.home_dir)
        if not self.data_dir:
            self.data_dir = str(base / "data")
        if not self.metadata_db_path:
            self.metadata_db_path = str(Path(self.data_dir) / "webmaster.db")
        if not self.managed_dbs_dir:
            self.managed_dbs_dir = str(base / "databases")
        if not self.storage_dir:
            self.storage_dir = str(base / "storage")
        if not self.backups_dir:
            self.backups_dir = str(base / "backups")
        if not self.logs_dir:
            self.logs_dir = str(base / "logs")
        if not self.deployments_dir:
            self.deployments_dir = str(base / "deployments")
        if not self.bin_dir:
            self.bin_dir = str(base / "bin")
        if not self.session_secret:
            self.session_secret = secrets.token_hex(32)
        if not self.allowed_storage_roots:
            self.allowed_storage_roots = [self.storage_dir]

    def ensure_directories(self) -> None:
        """Create all required application directories if they do not exist."""
        for path_str in [
            self.home_dir,
            self.data_dir,
            self.managed_dbs_dir,
            self.storage_dir,
            self.backups_dir,
            self.logs_dir,
            self.deployments_dir,
            self.bin_dir,
        ]:
            Path(path_str).mkdir(parents=True, exist_ok=True)


def get_config_path(home_dir: Path | None = None) -> Path:
    base = home_dir or get_webmaster_home()
    return base / "config.json"


def load_config(home_dir: Path | None = None) -> WebmasterConfig:
    """Load configuration from config.json or return defaults."""
    base = (home_dir or get_webmaster_home()).resolve()
    cfg_path = get_config_path(base)
    if cfg_path.exists():
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        raw.setdefault("home_dir", str(base))
        return WebmasterConfig(**raw)
    return WebmasterConfig(home_dir=str(base))


def save_config(cfg: WebmasterConfig, home_dir: Path | None = None) -> Path:
    """Persist configuration to config.json."""
    base = (home_dir or Path(cfg.home_dir)).resolve()
    cfg.home_dir = str(base)
    cfg.ensure_directories()
    cfg_path = get_config_path(base)
    cfg_path.write_text(
        json.dumps(cfg.model_dump(), indent=2),
        encoding="utf-8",
    )
    return cfg_path


def update_config_value(key: str, value: Any, home_dir: Path | None = None) -> WebmasterConfig:
    """Update a single configuration setting with Pydantic validation."""
    cfg = load_config(home_dir)
    data = cfg.model_dump()
    if key not in data:
        raise KeyError(f"Unknown configuration key: {key}")
    data[key] = value
    updated = WebmasterConfig(**data)
    save_config(updated, home_dir)
    return updated
