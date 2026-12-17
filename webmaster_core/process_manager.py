"""Real Windows process manager for managed website applications."""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from webmaster_core.config import load_config
from webmaster_core.db import get_connection, new_id, record_activity, record_audit
from webmaster_core.detector import find_project_venv_python
from webmaster_core.models import utc_now_iso
from webmaster_core.registry import get_project, is_port_in_use, update_project_fields
from webmaster_core.security import redact_secrets, validate_port


def _resolve_command_tokens(cmd: str, port: int, cwd: Path | None = None) -> list[str]:
    rendered = cmd.replace("{PORT}", str(port))
    tokens = [t.strip('"') for t in shlex.split(rendered, posix=False)]
    if not tokens:
        raise ValueError("Empty start command.")
    exe = tokens[0]
    venv_py = find_project_venv_python(cwd) if cwd else None
    if exe.lower() in {"python", "python3"}:
        tokens[0] = str(venv_py) if venv_py else sys.executable
    elif venv_py and (venv_py.parent / (f"{exe}.exe" if platform.system() == "Windows" and not exe.endswith(".exe") else exe)).exists():
        tokens[0] = str(venv_py.parent / (f"{exe}.exe" if platform.system() == "Windows" and not exe.endswith(".exe") else exe))
    elif platform.system() == "Windows" and exe.lower() in {"npm", "npx", "pnpm", "yarn"}:
        tokens[0] = shutil.which(f"{exe}.cmd") or shutil.which(exe) or exe
    else:
        tokens[0] = shutil.which(exe) or exe
    return tokens


def _is_managed_pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def _compute_uptime_seconds(started_at: str | None) -> int:
    if not started_at:
        return 0
    try:
        dt = datetime.fromisoformat(started_at)
        return max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
    except Exception:
        return 0


def sync_process_state(project_id: str, home_dir: Path | None = None) -> dict[str, Any]:
    """Check real OS process liveness and reconcile DB state if a process terminated unexpectedly."""
    proj = get_project(project_id, home_dir)
    with get_connection(home_dir) as conn:
        row = conn.execute("SELECT * FROM processes WHERE project_id = ?", (proj.id,)).fetchone()
        if not row:
            if proj.running_status == "running":
                update_project_fields(proj.id, home_dir=home_dir, running_status="stopped")
            return {
                "project_id": proj.id,
                "project_name": proj.name,
                "status": "stopped",
                "pid": None,
                "port": proj.assigned_port,
                "uptime_seconds": 0,
            }
        rec = dict(row)

    alive = _is_managed_pid_alive(rec.get("pid"))
    if rec["status"] == "running" and not alive:
        now = utc_now_iso()
        with get_connection(home_dir) as conn:
            conn.execute(
                "UPDATE processes SET status = 'crashed', stopped_at = ? WHERE project_id = ?",
                (now, proj.id),
            )
        update_project_fields(proj.id, home_dir=home_dir, running_status="crashed")
        record_activity(
            "error",
            "process",
            "unexpected_exit",
            f"Process for '{proj.name}' (PID {rec.get('pid')}) terminated unexpectedly.",
            project_id=proj.id,
            home_dir=home_dir,
        )
        rec["status"] = "crashed"
        rec["stopped_at"] = now

    uptime = _compute_uptime_seconds(rec.get("started_at")) if rec["status"] == "running" else 0
    return {
        **rec,
        "project_name": proj.name,
        "uptime_seconds": uptime,
        "url": f"http://127.0.0.1:{rec['port']}" if rec["status"] == "running" and rec.get("port") else None,
    }


def start_project(
    identifier: str,
    mode: str = "prod",
    port_override: int | None = None,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Launch a registered website as an isolated detached child process."""
    proj = get_project(identifier, home_dir)
    current = sync_process_state(proj.id, home_dir)
    if current["status"] == "running":
        return {**current, "already_running": True}

    port = validate_port(port_override or proj.assigned_port or 8080)
    if is_port_in_use(port):
        raise RuntimeError(
            f"Port {port} is already in use on 127.0.0.1. Assign another port or stop the conflicting process."
        )

    cmd = proj.dev_command if mode == "dev" and proj.dev_command else (proj.prod_command or proj.dev_command)
    if not cmd:
        raise ValueError(
            f"Project '{proj.name}' has no start command configured. Set prod_command or dev_command first."
        )

    tokens = _resolve_command_tokens(cmd, port, Path(proj.path))
    cfg = load_config(home_dir)
    logs_dir = Path(cfg.logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    stdout_path = logs_dir / f"{proj.id}.stdout.log"
    stderr_path = logs_dir / f"{proj.id}.stderr.log"

    env = os.environ.copy()
    venv_py = find_project_venv_python(Path(proj.path))
    if venv_py:
        env["VIRTUAL_ENV"] = str(venv_py.parent.parent)
        env["PATH"] = f"{venv_py.parent}{os.pathsep}{env.get('PATH', '')}"
    env["PORT"] = str(port)
    env["HOST"] = "127.0.0.1"
    env.setdefault("PYTHONUNBUFFERED", "1")

    # Load .env file variables into child env if present (without modifying project files)
    if proj.env_file:
        env_path = Path(proj.path) / proj.env_file
        if env_path.exists() and proj.env_file != ".env.example":
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                k, v = stripped.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")

    creation_flags = 0
    if platform.system() == "Windows":
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS

    stdout_fh = stdout_path.open("a", encoding="utf-8")
    stderr_fh = stderr_path.open("a", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            tokens,
            cwd=proj.path,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=stdout_fh,
            stderr=stderr_fh,
            shell=False,
            creationflags=creation_flags,
        )
    finally:
        stdout_fh.close()
        stderr_fh.close()

    # Brief wait to catch immediate startup crash
    time.sleep(0.4)
    poll_code = proc.poll()
    if poll_code is not None:
        err_tail = stderr_path.read_text(encoding="utf-8", errors="replace")[-1000:]
        update_project_fields(proj.id, home_dir=home_dir, running_status="crashed", assigned_port=port)
        record_activity(
            "error",
            "process",
            "start.failed",
            f"Project '{proj.name}' exited immediately with code {poll_code}",
            project_id=proj.id,
            details={"stderr": err_tail},
            home_dir=home_dir,
        )
        raise RuntimeError(
            f"Process for '{proj.name}' exited immediately (code {poll_code}). Logs: {redact_secrets(err_tail)}"
        )

    now = utc_now_iso()
    proc_id = new_id("prc")
    with get_connection(home_dir) as conn:
        conn.execute(
            """
            INSERT INTO processes (
                id, project_id, pid, port, command, cwd, status,
                restart_policy, restart_count, stdout_log, stderr_log,
                started_at, stopped_at, exit_code
            ) VALUES (?, ?, ?, ?, ?, ?, 'running', ?, 0, ?, ?, ?, NULL, NULL)
            ON CONFLICT(project_id) DO UPDATE SET
                pid = excluded.pid,
                port = excluded.port,
                command = excluded.command,
                cwd = excluded.cwd,
                status = 'running',
                stdout_log = excluded.stdout_log,
                stderr_log = excluded.stderr_log,
                started_at = excluded.started_at,
                stopped_at = NULL,
                exit_code = NULL
            """,
            (
                proc_id,
                proj.id,
                proc.pid,
                port,
                " ".join(tokens),
                proj.path,
                proj.restart_policy,
                str(stdout_path),
                str(stderr_path),
                now,
            ),
        )

    update_project_fields(proj.id, home_dir=home_dir, running_status="running", assigned_port=port)
    record_activity(
        "success",
        "process",
        "start",
        f"Started '{proj.name}' on http://127.0.0.1:{port} (PID {proc.pid})",
        project_id=proj.id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "process.start",
        "project",
        target_id=proj.id,
        details={"pid": proc.pid, "port": port},
        home_dir=home_dir,
    )
    return sync_process_state(proj.id, home_dir)


def stop_project(
    identifier: str,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Stop ONLY the managed child process tree for the selected project."""
    proj = get_project(identifier, home_dir)
    state = sync_process_state(proj.id, home_dir)
    pid = state.get("pid")

    terminated_pids: list[int] = []
    if pid and _is_managed_pid_alive(pid):
        try:
            parent = psutil.Process(pid)
            children = parent.children(recursive=True)
            for child in children:
                try:
                    child.terminate()
                    terminated_pids.append(child.pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            parent.terminate()
            terminated_pids.append(parent.pid)

            _, alive = psutil.wait_procs([parent, *children], timeout=5)
            for p in alive:
                try:
                    p.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    now = utc_now_iso()
    with get_connection(home_dir) as conn:
        conn.execute(
            "UPDATE processes SET status = 'stopped', stopped_at = ? WHERE project_id = ?",
            (now, proj.id),
        )
    update_project_fields(proj.id, home_dir=home_dir, running_status="stopped")
    record_activity(
        "info",
        "process",
        "stop",
        f"Stopped '{proj.name}' (PIDs: {terminated_pids or 'none active'})",
        project_id=proj.id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "process.stop",
        "project",
        target_id=proj.id,
        details={"terminated_pids": terminated_pids},
        home_dir=home_dir,
    )
    return sync_process_state(proj.id, home_dir)


def restart_project(
    identifier: str,
    mode: str = "prod",
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    proj = get_project(identifier, home_dir)
    stop_project(proj.id, actor=actor, home_dir=home_dir)
    res = start_project(proj.id, mode=mode, actor=actor, home_dir=home_dir)
    with get_connection(home_dir) as conn:
        conn.execute(
            "UPDATE processes SET restart_count = restart_count + 1 WHERE project_id = ?",
            (proj.id,),
        )
    return sync_process_state(proj.id, home_dir)


def list_all_processes(home_dir: Path | None = None) -> list[dict[str, Any]]:
    with get_connection(home_dir) as conn:
        rows = conn.execute("SELECT id FROM projects ORDER BY name").fetchall()
    return [sync_process_state(r["id"], home_dir) for r in rows]


def read_project_logs(
    identifier: str,
    lines: int = 100,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    proj = get_project(identifier, home_dir)
    cfg = load_config(home_dir)
    logs_dir = Path(cfg.logs_dir)
    stdout_path = logs_dir / f"{proj.id}.stdout.log"
    stderr_path = logs_dir / f"{proj.id}.stderr.log"

    def _tail(p: Path) -> list[str]:
        if not p.exists():
            return []
        content = p.read_text(encoding="utf-8", errors="replace").splitlines()
        return [redact_secrets(line) for line in content[-lines:]]

    return {
        "project_id": proj.id,
        "project_name": proj.name,
        "stdout": _tail(stdout_path),
        "stderr": _tail(stderr_path),
    }


def set_restart_policy(
    identifier: str,
    policy: str,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    if policy not in {"always", "on-failure", "never"}:
        raise ValueError("Restart policy must be one of: always, on-failure, never.")
    proj = get_project(identifier, home_dir)
    update_project_fields(proj.id, home_dir=home_dir, restart_policy=policy)
    with get_connection(home_dir) as conn:
        conn.execute(
            "UPDATE processes SET restart_policy = ? WHERE project_id = ?",
            (policy, proj.id),
        )
    return {"project_id": proj.id, "restart_policy": policy}
