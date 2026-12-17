"""Approval-gated universal website installation engine."""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from webmaster_core.db import record_activity, record_audit
from webmaster_core.detector import detect_project, find_project_venv_python
from webmaster_core.models import InstallationPlan, InstallationStep
from webmaster_core.registry import compute_dir_size, get_project, update_project_fields
from webmaster_core.security import redact_secrets


def _resolve_windows_executable(exe: str, cwd: Path | None = None) -> str:
    """Resolve virtual-env executables or Windows .cmd/.exe wrappers."""
    if cwd:
        venv_py = find_project_venv_python(cwd)
        if venv_py:
            if exe.lower() in {"python", "python3"}:
                return str(venv_py)
            venv_tool = venv_py.parent / (f"{exe}.exe" if platform.system() == "Windows" and not exe.endswith(".exe") else exe)
            if venv_tool.exists():
                return str(venv_tool)
    if exe.lower() in {"python", "python3"}:
        return sys.executable
    if platform.system() == "Windows":
        if exe in {"npm", "npx", "pnpm", "yarn"}:
            found = shutil.which(f"{exe}.cmd") or shutil.which(exe)
            if found:
                return found
    found = shutil.which(exe)
    return found or exe


def _append_install_steps_for_target(
    steps: list[InstallationStep],
    install_cmd: str | None,
    pkg_manager: str | None,
    target_dir: Path,
    label_prefix: str = "",
) -> None:
    if not install_cmd:
        return

    prefix = f"[{label_prefix}] " if label_prefix else ""
    stripped = install_cmd.strip()
    if stripped.startswith("pip "):
        venv_py = find_project_venv_python(target_dir)
        expected_py = venv_py or (
            target_dir / ".venv" / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python")
        )
        if not venv_py:
            steps.append(
                InstallationStep(
                    title=f"{prefix}Create isolated Python virtual environment (.venv)",
                    command=f'"{sys.executable}" -m venv .venv',
                    cwd=str(target_dir),
                    description="Create isolated .venv so dependencies do not conflict with system Python.",
                    requires_approval=True,
                )
            )
        pip_args = stripped[4:].strip()
        steps.append(
            InstallationStep(
                title=f"{prefix}Install Python dependencies into .venv",
                command=f'"{expected_py}" -m pip {pip_args}',
                cwd=str(target_dir),
                description="Install dependencies inside the project virtual environment.",
                requires_approval=True,
            )
        )
        return

    steps.append(
        InstallationStep(
            title=f"{prefix}Install project dependencies",
            command=install_cmd,
            cwd=str(target_dir),
            description=f"Install dependencies using {pkg_manager or 'detected tool'}",
            requires_approval=True,
        )
    )


def build_installation_plan(
    project_or_path: str | Path,
    include_build: bool = False,
    home_dir: Path | None = None,
) -> InstallationPlan:
    """Inspect a project and generate an approval-ready installation plan without running scripts."""
    project_id: str | None = None
    custom_override = False
    try:
        proj = get_project(str(project_or_path), home_dir)
        target_dir = Path(proj.path)
        project_id = proj.id
        detected = detect_project(target_dir)
        auto_install = detected.install_command
        if proj.install_command and proj.install_command != auto_install:
            detected.install_command = proj.install_command
            custom_override = True
        if proj.build_command:
            detected.build_command = proj.build_command
    except KeyError:
        target_dir = Path(project_or_path).expanduser().resolve()
        detected = detect_project(target_dir)

    steps: list[InstallationStep] = []
    warnings = list(detected.warnings)

    subprojects = detected.metadata.get("subprojects") or []

    if subprojects and not custom_override:
        for sp in subprojects:
            sp_dir = Path(sp["cwd"])
            _append_install_steps_for_target(
                steps,
                sp.get("install_command"),
                sp.get("package_manager"),
                sp_dir,
                label_prefix=sp["subdir"],
            )
            if include_build and sp.get("build_command"):
                steps.append(
                    InstallationStep(
                        title=f"[{sp['subdir']}] Build production bundle",
                        command=sp["build_command"],
                        cwd=str(sp_dir),
                        description="Run subproject production build step.",
                        requires_approval=True,
                    )
                )
    elif detected.install_command:
        _append_install_steps_for_target(
            steps,
            detected.install_command,
            detected.package_manager,
            target_dir,
        )

    if not steps:
        steps.append(
            InstallationStep(
                title="Verify static/zero-dependency project",
                command=None,
                cwd=str(target_dir),
                description="No external dependency installation required.",
                requires_approval=False,
            )
        )

    if include_build and not subprojects and detected.build_command:
        steps.append(
            InstallationStep(
                title="Build production bundle",
                command=detected.build_command,
                cwd=str(target_dir),
                description="Run framework production build step.",
                requires_approval=True,
            )
        )

    if detected.env_files and ".env" not in detected.env_files and ".env.example" in detected.env_files:
        warnings.append("Found .env.example but no .env file; review environment configuration before starting.")

    return InstallationPlan(
        project_id=project_id,
        project_name=detected.project_name,
        project_path=str(target_dir),
        framework=detected.framework,
        package_manager=detected.package_manager,
        steps=steps,
        warnings=warnings,
        detected=detected,
    )


def execute_installation_plan(
    project_identifier: str,
    approved: bool = False,
    include_build: bool = False,
    on_output: Callable[[str], None] | None = None,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict:
    """Execute an approved installation plan for a registered project."""
    if not approved:
        raise PermissionError(
            "Installation requires explicit user approval after reviewing the detected plan."
        )

    proj = get_project(project_identifier, home_dir)
    plan = build_installation_plan(proj.id, include_build=include_build, home_dir=home_dir)

    update_project_fields(proj.id, home_dir=home_dir, install_status="installing")
    record_activity(
        "info",
        "installer",
        "install.start",
        f"Installing '{proj.name}' ({plan.framework})",
        project_id=proj.id,
        home_dir=home_dir,
    )

    logs: list[str] = []
    try:
        for step in plan.steps:
            if not step.command:
                msg = f"[SKIP] {step.title}: {step.description}"
                logs.append(msg)
                if on_output:
                    on_output(msg)
                continue

            tokens = [t.strip('"') for t in shlex.split(step.command, posix=False)]
            if not tokens:
                continue
            tokens[0] = _resolve_windows_executable(tokens[0], Path(step.cwd))

            header = f"$ {step.command} (cwd={step.cwd})"
            logs.append(header)
            if on_output:
                on_output(header)

            proc = subprocess.Popen(
                tokens,
                cwd=step.cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                env=os.environ.copy(),
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                clean_line = redact_secrets(line.rstrip("\r\n"))
                logs.append(clean_line)
                if on_output:
                    on_output(clean_line)

            exit_code = proc.wait(timeout=600)
            if exit_code != 0:
                raise subprocess.CalledProcessError(exit_code, step.command)

        new_size = compute_dir_size(Path(proj.path))
        update_project_fields(
            proj.id,
            home_dir=home_dir,
            install_status="installed",
            storage_bytes=new_size,
        )
        record_activity(
            "success",
            "installer",
            "install.complete",
            f"Successfully installed '{proj.name}'",
            project_id=proj.id,
            home_dir=home_dir,
        )
        record_audit(
            actor,
            "project.install",
            "project",
            target_id=proj.id,
            details={"steps": [s.command for s in plan.steps if s.command]},
            home_dir=home_dir,
        )
        return {
            "success": True,
            "project_id": proj.id,
            "project_name": proj.name,
            "install_status": "installed",
            "logs": logs,
        }
    except Exception as exc:
        update_project_fields(proj.id, home_dir=home_dir, install_status="failed")
        err_msg = redact_secrets(str(exc))
        record_activity(
            "error",
            "installer",
            "install.failed",
            f"Installation failed for '{proj.name}': {err_msg}",
            project_id=proj.id,
            home_dir=home_dir,
        )
        record_audit(
            actor,
            "project.install",
            "project",
            target_id=proj.id,
            status="failed",
            details={"error": err_msg},
            home_dir=home_dir,
        )
        return {
            "success": False,
            "project_id": proj.id,
            "project_name": proj.name,
            "install_status": "failed",
            "error": err_msg,
            "logs": logs,
        }
