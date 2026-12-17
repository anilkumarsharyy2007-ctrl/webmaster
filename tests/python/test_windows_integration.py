"""Windows-specific integration tests for launchers, PATH/ZipSlip security, and deployment adapters."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from scripts.windows_installer import create_wm_launcher
from webmaster_core.deployment_engine import deploy_project, list_deployment_adapters
from webmaster_core.registry import create_project_from_template
from webmaster_core.security import SecurityError, safe_extract_zip


def test_wm_bat_launcher_execution_on_windows(tmp_path: Path) -> None:
    home = tmp_path / "wm_win_home"
    bin_dir = home / "bin"
    launcher = create_wm_launcher(bin_dir, sys.executable)
    assert launcher.exists()

    env = os.environ.copy()
    env["WEBMASTER_HOME"] = str(home)
    proc = subprocess.run(
        ["cmd.exe", "/c", str(launcher), "version", "--json"],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["version"] == "1.0.0"


def test_zipslip_archive_extraction_blocked(tmp_path: Path) -> None:
    malicious_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(malicious_zip, "w") as zf:
        zf.writestr("../../outside.txt", "pwned")

    dest = tmp_path / "extract_here"
    with pytest.raises(SecurityError):
        safe_extract_zip(malicious_zip, dest)
    assert not (tmp_path / "outside.txt").exists()


def test_deployment_adapters_prerequisite_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "wm_dep_home"
    monkeypatch.setenv("WEBMASTER_HOME", str(home))
    adapters = list_deployment_adapters()
    assert {"local", "vercel", "netlify", "firebase", "ftp", "sftp"}.issubset(set(adapters))

    proj = create_project_from_template("dep-check", "static", tmp_path / "site")

    # Ensure confirmation gate works
    with pytest.raises(PermissionError):
        deploy_project(proj.id, adapter_name="local", confirmed=False)

    # FTP without credentials fails cleanly with setup guidance instead of faking success
    monkeypatch.delenv("WEBMASTER_FTP_HOST", raising=False)
    monkeypatch.delenv("WEBMASTER_FTP_USER", raising=False)
    monkeypatch.delenv("WEBMASTER_FTP_PASS", raising=False)
    with pytest.raises(RuntimeError, match="WEBMASTER_FTP_PASS"):
        deploy_project(proj.id, adapter_name="ftp", confirmed=True)
