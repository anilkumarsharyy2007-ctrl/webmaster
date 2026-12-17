"""WEBMASTER CLI — Full Typer + Rich command-line interface."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any, Optional

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from webmaster_core import __app_name__, __version__
from webmaster_core.backup_engine import (
    create_backup,
    list_backups,
    preview_restore,
    restore_backup,
    verify_backup,
)
from webmaster_core.config import get_repo_root, load_config, save_config, update_config_value
from webmaster_core.database_manager import (
    apply_sqlite_migration,
    check_database_integrity,
    create_sqlite_database,
    delete_database,
    inspect_database_tables,
    list_databases,
    register_database,
    test_database_connection,
)
from webmaster_core.db import init_metadata_db, list_activities
from webmaster_core.deployment_engine import (
    deploy_project,
    list_deployment_adapters,
    list_deployments,
    rollback_deployment,
)
from webmaster_core.detector import detect_project
from webmaster_core.doctor import run_diagnostics
from webmaster_core.drive_config import load_drive_config, update_drive_config
from webmaster_core.drive_engine import (
    allocate_drive_storage,
    backup_drive,
    copy_drive_entries,
    create_drive_file,
    create_drive_folder,
    delete_drive_entries,
    get_drive_dashboard_stats,
    get_drive_entry_properties,
    index_drive,
    list_drive_backups,
    list_drive_entries,
    list_physical_drives,
    move_drive_entries,
    rename_drive_entry,
    restore_drive_backup,
    verify_drive_integrity,
)
from webmaster_core.drive_desktop import (
    disable_desktop_integration,
    enable_desktop_integration,
    get_desktop_integration_status,
)
from webmaster_core.drive_virtual import (
    get_virtual_drive_status,
    mount_virtual_drive,
    recover_drive_on_startup,
    run_drive_diagnostics,
    set_windows_startup,
    unmount_virtual_drive,
)
from webmaster_core.installer_engine import build_installation_plan, execute_installation_plan
from webmaster_core.logger import read_system_logs
from webmaster_core.monitor import get_system_metrics
from webmaster_core.process_manager import (
    list_all_processes,
    read_project_logs,
    restart_project,
    start_project,
    stop_project,
    sync_process_state,
)
from webmaster_core.registry import (
    create_project_from_template,
    get_project,
    list_projects,
    redetect_project,
    register_project,
    remove_project,
)
from webmaster_core.storage_manager import (
    browse_directory,
    configure_storage_path,
    copy_entry,
    delete_entry,
    detect_missing_project_paths,
    find_duplicate_files,
    get_file_properties,
    get_storage_summary,
    move_entry,
    rename_entry,
    search_files,
    upload_file,
)
from webmaster_core.templates import AVAILABLE_TEMPLATES

console = Console()
err_console = Console(stderr=True)

app = typer.Typer(
    name="wm",
    help="WEBMASTER CLI — Production-Ready Website Management Platform for Windows.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

database_app = typer.Typer(help="Manage local SQLite databases and future database adapters.")
storage_app = typer.Typer(help="Manage local website storage, files, sizes, and duplicates.")
drive_app = typer.Typer(
    help="Manage WEBMASTER DRIVE virtual drive (W:), physical storage, 15GB quota, and Desktop junction.",
    no_args_is_help=True,
)
drive_desktop_app = typer.Typer(help="Enable, disable, or inspect Desktop\\WEBMASTER DRIVE junction.")
drive_app.add_typer(drive_desktop_app, name="desktop")
config_app = typer.Typer(help="Inspect and update WEBMASTER configuration.")

app.add_typer(database_app, name="database")
app.add_typer(storage_app, name="storage")
app.add_typer(drive_app, name="drive")
app.add_typer(config_app, name="config")


def _emit_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, default=str))


def _fail(message: str, code: int = 1, as_json: bool = False) -> None:
    if as_json:
        _emit_json({"ok": False, "error": message})
    else:
        err_console.print(f"[bold red]Error:[/bold red] {message}")
    raise typer.Exit(code=code)


def _format_bytes(num: int) -> str:
    val = float(num)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if val < 1024 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024
    return f"{num} B"


@app.command("init")
def cmd_init(
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Initialize WEBMASTER directories, configuration, and SQLite metadata database."""
    try:
        cfg = load_config()
        cfg.ensure_directories()
        cfg_path = save_config(cfg)
        db_path = init_metadata_db()
        payload = {
            "ok": True,
            "home_dir": cfg.home_dir,
            "config_path": str(cfg_path),
            "metadata_db": str(db_path),
        }
        if json_out:
            _emit_json(payload)
        else:
            console.print(
                Panel.fit(
                    f"[bold cyan]WEBMASTER Initialized[/bold cyan]\n"
                    f"Home: [white]{cfg.home_dir}[/white]\n"
                    f"Config: [white]{cfg_path}[/white]\n"
                    f"Metadata DB: [white]{db_path}[/white]",
                    border_style="cyan",
                )
            )
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("version")
def cmd_version(
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Show WEBMASTER CLI version and environment summary."""
    info = {
        "name": __app_name__,
        "version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    if json_out:
        _emit_json(info)
    else:
        console.print(f"[bold cyan]{__app_name__}[/bold cyan] v{__version__} (Python {info['python']} on {platform.system()})")


@app.command("help")
def cmd_help(
    ctx: typer.Context,
    command_name: Optional[str] = typer.Argument(None, help="Optional command name to inspect."),
) -> None:
    """Show CLI help or detailed help for a specific command."""
    if command_name:
        cmd = app.registered_commands
        # Invoke Click help for specific subcommand
        root_ctx = ctx.parent or ctx
        sub_args = [command_name, "--help"]
        try:
            app(sub_args, standalone_mode=False)
        except SystemExit:
            pass
        return
    if ctx.parent:
        typer.echo(ctx.parent.get_help())
    else:
        typer.echo(ctx.get_help())


def _find_chrome_executable() -> str | None:
    """Locate Google Chrome on Windows if installed."""
    in_path = shutil.which("chrome") or shutil.which("chrome.exe")
    if in_path:
        return in_path
    if platform.system() == "Windows":
        candidates = [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
        for c in candidates:
            if c.exists():
                return str(c)
    return None


def _find_edge_executable() -> str | None:
    """Locate Microsoft Edge on Windows if installed."""
    in_path = shutil.which("msedge") or shutil.which("msedge.exe")
    if in_path:
        return in_path
    if platform.system() == "Windows":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        ]
        for c in candidates:
            if c.exists():
                return str(c)
    return None


def _open_dashboard_browser(url: str, app_mode: bool = True) -> str:
    """Open the dashboard as a standalone tabless desktop window (Chrome/Edge --app) or browser tab."""
    chrome = _find_chrome_executable()
    edge = _find_edge_executable()
    flags = [f"--app={url}", "--new-window", "--window-size=1440,900"] if app_mode else [url]
    target_exe = chrome or edge
    label = "Google Chrome" if chrome else "Microsoft Edge"
    if target_exe:
        creation_flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if platform.system() == "Windows" else 0
        subprocess.Popen(
            [target_exe, *flags],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
        )
        return f"{label} (Desktop App Window)" if app_mode else label
    webbrowser.open(url)
    return "default browser"


def _wait_for_health(url: str, timeout_seconds: float = 15.0) -> bool:
    import time
    import urllib.request

    deadline = time.monotonic() + timeout_seconds
    health_url = f"{url.rstrip('/')}/api/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


@app.command("dashboard")
def cmd_dashboard(
    port: int = typer.Option(4310, "--port", help="Dashboard/API port on 127.0.0.1."),
    no_open: bool = typer.Option(False, "--no-open", help="Do not automatically open the desktop window."),
    tabs: bool = typer.Option(False, "--tabs", help="Open in normal browser tabs instead of a standalone desktop window."),
    detach: bool = typer.Option(False, "--detach", help="Start the dashboard server in the background and return."),
) -> None:
    """Start the WEBMASTER Node.js backend and open the dashboard directly on your desktop (no tabs)."""
    repo_root = get_repo_root()
    backend_dir = repo_root / "backend"
    frontend_dir = repo_root / "frontend"
    dist_entry = backend_dir / "dist" / "index.js"
    frontend_dist = frontend_dir / "dist" / "index.html"
    node_exe = shutil.which("node")
    if not node_exe:
        _fail("Node.js was not found in PATH. Install Node.js LTS to run the web dashboard.")

    npm_exe = shutil.which("npm.cmd" if platform.system() == "Windows" else "npm")
    prisma_client_dir = backend_dir / "node_modules" / ".prisma" / "client"
    if not dist_entry.exists() or not prisma_client_dir.exists():
        if not npm_exe or not (backend_dir / "package.json").exists():
            _fail("Backend has not been built yet. Run `npm --prefix backend install && npm --prefix backend run build`.")
        if not (backend_dir / "node_modules").exists():
            console.print("[cyan]Installing backend dependencies before starting dashboard...[/cyan]")
            res_inst = subprocess.run([npm_exe, "install"], cwd=str(backend_dir), check=False)
            if res_inst.returncode != 0:
                _fail("Backend dependency installation (`npm install`) failed.")
        console.print("[cyan]Building backend before starting dashboard...[/cyan]")
        res = subprocess.run([npm_exe, "run", "build"], cwd=str(backend_dir), check=False)
        if res.returncode != 0:
            _fail("Backend build failed.")

    if not frontend_dist.exists() and (frontend_dir / "package.json").exists() and npm_exe:
        if not (frontend_dir / "node_modules").exists():
            console.print("[cyan]Installing frontend dependencies...[/cyan]")
            res_fe_inst = subprocess.run([npm_exe, "install"], cwd=str(frontend_dir), check=False)
            if res_fe_inst.returncode != 0:
                _fail("Frontend dependency installation (`npm install`) failed.")
        console.print("[cyan]Building frontend dashboard...[/cyan]")
        res_fe = subprocess.run([npm_exe, "run", "build"], cwd=str(frontend_dir), check=False)
        if res_fe.returncode != 0:
            _fail("Frontend build failed.")

    def _is_port_open(p: int) -> bool:
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.4)
            return s.connect_ex(("127.0.0.1", p)) == 0

    url = f"http://127.0.0.1:{port}"
    if _is_port_open(port):
        healthy = _wait_for_health(url, timeout_seconds=1.5)
        restarted_stale = False
        try:
            import time as _time
            import psutil

            dist_mtime = dist_entry.stat().st_mtime
            dist_norm = os.path.normcase(str(dist_entry.resolve()))
            for proc_item in psutil.process_iter(["pid", "name", "cmdline", "create_time"]):
                cmdline = " ".join(proc_item.info.get("cmdline") or [])
                cmd_lower = cmdline.lower()
                is_wm_node = "node" in (proc_item.info.get("name") or "").lower() and (
                    "backend\\dist\\index.js" in cmd_lower or "backend/dist/index.js" in cmd_lower
                )
                if not is_wm_node:
                    continue
                same_repo = dist_norm in os.path.normcase(cmdline)
                is_stale = float(proc_item.info.get("create_time") or 0) < dist_mtime
                if not healthy or not same_repo or is_stale:
                    proc_item.terminate()
                    try:
                        proc_item.wait(timeout=4)
                    except Exception:
                        proc_item.kill()
                    restarted_stale = True
            if restarted_stale:
                for _ in range(20):
                    if not _is_port_open(port):
                        break
                    _time.sleep(0.15)
        except Exception:
            restarted_stale = False

        if healthy and not restarted_stale:
            console.print(f"[green]WEBMASTER Dashboard is already running at[/green] [link={url}]{url}[/link]")
            if not no_open:
                browser_name = _open_dashboard_browser(url, app_mode=not tabs)
                console.print(f"[cyan]Opened dashboard in {browser_name}.[/cyan]")
            return
        if _is_port_open(port):
            _fail(f"Port {port} is already in use by another application. Try: wm dashboard --port {port + 1}")
        console.print("[cyan]Restarting older or unhealthy dashboard server with updated build...[/cyan]")

    console.print(f"[bold cyan]Starting WEBMASTER Dashboard at[/bold cyan] [link={url}]{url}[/link]")
    env = os.environ.copy()
    env["HOST"] = "127.0.0.1"
    env["PORT"] = str(port)
    env["WEBMASTER_REPO"] = str(repo_root)

    creation_flags = 0
    if detach and platform.system() == "Windows":
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS

    proc = subprocess.Popen(
        [node_exe, str(dist_entry)],
        cwd=str(repo_root),
        env=env,
        stdout=subprocess.DEVNULL if detach else None,
        stderr=subprocess.DEVNULL if detach else None,
        creationflags=creation_flags,
    )

    if not _wait_for_health(url, timeout_seconds=15.0):
        if proc.poll() is not None:
            _fail(f"Dashboard backend exited prematurely with code {proc.returncode}.")
        _fail("Timed out waiting for WEBMASTER Dashboard backend health check.")

    if not no_open:
        browser_name = _open_dashboard_browser(url, app_mode=not tabs)
        console.print(f"[green]Dashboard ready — opened in {browser_name}:[/green] [link={url}]{url}[/link]")

    if detach:
        console.print(f"[dim]Server running in background (PID={proc.pid}).[/dim]")
        return

    try:
        code = proc.wait()
        raise typer.Exit(code=code)
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait(timeout=5)
        console.print("\n[yellow]WEBMASTER Dashboard stopped.[/yellow]")


@app.command("add")
def cmd_add(
    path: str = typer.Argument(..., help="Path to existing website directory or destination for a new template."),
    name: Optional[str] = typer.Option(None, "--name", "-n", help="Custom project name."),
    port: Optional[int] = typer.Option(None, "--port", "-p", help="Assign specific local port."),
    template: Optional[str] = typer.Option(
        None,
        "--template",
        "-t",
        help=f"Create a new project from template ({', '.join(AVAILABLE_TEMPLATES)}).",
    ),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Register an existing website or create a new project from a template."""
    try:
        if template:
            proj_name = name or Path(path).name
            proj = create_project_from_template(proj_name, template, path, port=port)
        else:
            proj = register_project(path, name=name, port=port)

        if json_out:
            _emit_json(proj.model_dump())
        else:
            console.print(
                Panel.fit(
                    f"[bold green]Registered Project[/bold green]\n"
                    f"ID: [cyan]{proj.id}[/cyan]\n"
                    f"Name: [white]{proj.name}[/white]\n"
                    f"Framework: [magenta]{proj.framework}[/magenta]\n"
                    f"Path: {proj.path}\n"
                    f"Assigned Port: [yellow]{proj.assigned_port}[/yellow]\n"
                    f"Install Status: {proj.install_status}",
                    border_style="green",
                )
            )
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("remove")
def cmd_remove(
    project: str = typer.Argument(..., help="Project ID, name, or path."),
    delete_files: bool = typer.Option(False, "--delete-files", help="Also permanently delete project files on disk."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation prompt."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Remove a project from the WEBMASTER registry (files preserved unless --delete-files is confirmed)."""
    try:
        rec = get_project(project)
        confirmed = yes
        if not yes:
            prompt_msg = (
                f"PERMANENTLY remove '{rec.name}' AND DELETE ALL FILES at '{rec.path}'?"
                if delete_files
                else f"Unregister '{rec.name}' from WEBMASTER (files at '{rec.path}' will NOT be deleted)?"
            )
            confirmed = typer.confirm(prompt_msg, default=False)
            if not confirmed:
                console.print("[yellow]Cancelled.[/yellow]")
                raise typer.Exit(code=0)

        res = remove_project(rec.id, delete_files=delete_files, confirmed=confirmed)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Removed project '{rec.name}' (deleted_files={res['deleted_files']}).[/green]")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("list")
def cmd_list(
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """List all registered websites."""
    try:
        projects = list_projects()
        # Reconcile running status with OS PIDs
        for pr in projects:
            sync_process_state(pr.id)
        projects = list_projects()

        if json_out:
            _emit_json([p.model_dump() for p in projects])
            return

        if not projects:
            console.print("[yellow]No projects registered yet. Run `wm add <path>` to register one.[/yellow]")
            return

        table = Table(title="Registered Websites", box=box.ROUNDED, header_style="bold cyan")
        table.add_column("ID", style="dim")
        table.add_column("Name", style="bold white")
        table.add_column("Framework", style="magenta")
        table.add_column("Install")
        table.add_column("Status")
        table.add_column("Port", justify="right")
        table.add_column("Size", justify="right")
        table.add_column("Path")

        for p in projects:
            status_style = "green" if p.running_status == "running" else ("red" if p.running_status == "crashed" else "dim")
            table.add_row(
                p.id,
                p.name,
                p.framework,
                p.install_status,
                f"[{status_style}]{p.running_status}[/{status_style}]",
                str(p.assigned_port or "-"),
                _format_bytes(p.storage_bytes),
                p.path,
            )
        console.print(table)
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("inspect")
def cmd_inspect(
    target: Optional[str] = typer.Argument(None, help="Project ID/name or directory path (defaults to current dir)."),
    sync: bool = typer.Option(False, "--sync", help="Re-detect framework & commands and update the registered project."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Inspect a project's framework, entry points, commands, dependencies, and status."""
    try:
        lookup = target or os.getcwd()
        proj_rec = None
        try:
            proj_rec = redetect_project(lookup) if sync else get_project(lookup)
            detected = detect_project(proj_rec.path)
        except KeyError:
            detected = detect_project(lookup)

        payload = {
            "registered": proj_rec.model_dump() if proj_rec else None,
            "detected": detected.model_dump(),
        }
        if json_out:
            _emit_json(payload)
            return

        lines = [
            f"[bold]Name:[/bold] {proj_rec.name if proj_rec else detected.project_name}",
            f"[bold]Path:[/bold] {detected.project_path}",
            f"[bold]Framework:[/bold] [magenta]{detected.framework}[/magenta] (adapter={detected.adapter_name}, confidence={detected.confidence:.0%})",
            f"[bold]Package Manager:[/bold] {detected.package_manager or 'None'}",
            f"[bold]Manifests:[/bold] {', '.join(detected.dependency_manifests) or 'None'}",
            f"[bold]Frontend Entry:[/bold] {detected.frontend_entry or '-'}",
            f"[bold]Backend Entry:[/bold] {detected.backend_entry or '-'}",
            f"[bold]Install Cmd:[/bold] {detected.install_command or '-'}",
            f"[bold]Build Cmd:[/bold] {detected.build_command or '-'}",
            f"[bold]Dev Cmd:[/bold] {detected.dev_command or '-'}",
            f"[bold]Prod Cmd:[/bold] {detected.prod_command or '-'}",
            f"[bold]Env Files:[/bold] {', '.join(detected.env_files) or 'None'}",
            f"[bold]DB Deps:[/bold] {', '.join(detected.database_dependencies) or 'None'}",
            f"[bold]Recommended Ports:[/bold] {', '.join(str(p) for p in detected.port_requirements) or '-'}",
        ]
        if proj_rec:
            lines.insert(0, f"[bold]Project ID:[/bold] [cyan]{proj_rec.id}[/cyan]")
            lines.append(f"[bold]Install Status:[/bold] {proj_rec.install_status} | [bold]Running:[/bold] {proj_rec.running_status} | [bold]Port:[/bold] {proj_rec.assigned_port}")
        if detected.warnings:
            lines.append(f"[yellow]Warnings:[/yellow] {'; '.join(detected.warnings)}")

        console.print(Panel("\n".join(lines), title="Project Inspection", border_style="cyan"))
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("install")
def cmd_install(
    project: Optional[str] = typer.Argument(None, help="Registered project ID, name, or path (defaults to cwd)."),
    build: bool = typer.Option(False, "--build", help="Also run production build step after installing."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Approve the detected installation plan non-interactively."),
    plan_only: bool = typer.Option(False, "--plan-only", help="Only display the installation plan without executing."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Detect dependencies, show installation plan, obtain approval, and install."""
    try:
        lookup = project or os.getcwd()
        proj = get_project(lookup)
        plan = build_installation_plan(proj.id, include_build=build)

        if plan_only:
            if json_out:
                _emit_json(plan.model_dump())
            else:
                _print_install_plan(plan)
            return

        if not json_out:
            _print_install_plan(plan)

        approved = yes
        if not approved:
            if json_out:
                _fail("Non-interactive JSON mode requires --yes to approve installation plan.", code=2, as_json=True)
            approved = typer.confirm("Approve and execute this installation plan?", default=False)
            if not approved:
                console.print("[yellow]Installation aborted by user.[/yellow]")
                raise typer.Exit(code=0)

        if json_out:
            res = execute_installation_plan(proj.id, approved=True, include_build=build)
            _emit_json(res)
            if not res["success"]:
                raise typer.Exit(code=1)
        else:
            with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as prog:
                task = prog.add_task(f"Installing {proj.name}...", total=None)
                res = execute_installation_plan(
                    proj.id,
                    approved=True,
                    include_build=build,
                    on_output=lambda line: console.print(f"[dim]{line}[/dim]"),
                )
                prog.update(task, completed=1)
            if res["success"]:
                console.print(f"[bold green]Successfully installed '{proj.name}'.[/bold green]")
            else:
                _fail(res.get("error", "Installation failed."))
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


def _print_install_plan(plan: Any) -> None:
    table = Table(title=f"Installation Plan — {plan.project_name} ({plan.framework})", box=box.ROUNDED)
    table.add_column("#", justify="right")
    table.add_column("Step", style="bold")
    table.add_column("Command", style="cyan")
    table.add_column("Working Directory", style="dim")
    for idx, step in enumerate(plan.steps, 1):
        table.add_row(str(idx), step.title, step.command or "(none)", step.cwd)
    console.print(table)
    for w in plan.warnings:
        console.print(f"[yellow]Warning:[/yellow] {w}")


@app.command("start")
def cmd_start(
    project: Optional[str] = typer.Argument(None, help="Project ID, name, or path (defaults to cwd)."),
    mode: str = typer.Option("prod", "--mode", help="Run mode: prod or dev."),
    port: Optional[int] = typer.Option(None, "--port", "-p", help="Override assigned port."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Start a registered website as a managed background process."""
    try:
        lookup = project or os.getcwd()
        res = start_project(lookup, mode=mode, port_override=port)
        if json_out:
            _emit_json(res)
        else:
            console.print(
                f"[bold green]Started '{res['project_name']}'[/bold green] "
                f"PID=[cyan]{res['pid']}[/cyan] URL=[link={res['url']}]{res['url']}[/link]"
            )
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("stop")
def cmd_stop(
    project: Optional[str] = typer.Argument(None, help="Project ID, name, or path (defaults to cwd)."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Stop only the selected managed website process."""
    try:
        lookup = project or os.getcwd()
        res = stop_project(lookup)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[yellow]Stopped '{res['project_name']}'.[/yellow]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("restart")
def cmd_restart(
    project: Optional[str] = typer.Argument(None, help="Project ID, name, or path (defaults to cwd)."),
    mode: str = typer.Option("prod", "--mode", help="Run mode: prod or dev."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Restart a managed website process."""
    try:
        lookup = project or os.getcwd()
        res = restart_project(lookup, mode=mode)
        if json_out:
            _emit_json(res)
        else:
            console.print(
                f"[bold green]Restarted '{res['project_name']}'[/bold green] "
                f"PID=[cyan]{res['pid']}[/cyan] URL=[link={res['url']}]{res['url']}[/link]"
            )
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("status")
def cmd_status(
    project: Optional[str] = typer.Argument(None, help="Optional project ID/name; omit for all."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Show live process status, PID, port, and uptime for managed websites."""
    try:
        if project:
            proj = get_project(project)
            items = [sync_process_state(proj.id)]
        else:
            items = list_all_processes()

        if json_out:
            _emit_json(items)
            return

        if not items:
            console.print("[yellow]No managed projects registered.[/yellow]")
            return

        table = Table(title="Managed Website Processes", box=box.ROUNDED, header_style="bold cyan")
        table.add_column("Project")
        table.add_column("Status")
        table.add_column("PID", justify="right")
        table.add_column("Port", justify="right")
        table.add_column("Uptime (s)", justify="right")
        table.add_column("URL")
        for it in items:
            st = it["status"]
            color = "green" if st == "running" else ("red" if st == "crashed" else "dim")
            table.add_row(
                it["project_name"],
                f"[{color}]{st}[/{color}]",
                str(it.get("pid") or "-"),
                str(it.get("port") or "-"),
                str(it.get("uptime_seconds", 0)),
                it.get("url") or "-",
            )
        console.print(table)
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


# === DATABASE SUBCOMMANDS ===

@database_app.command("create")
def db_create(
    name: str = typer.Argument(..., help="Database name."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Link to project ID/name."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Create a new isolated local SQLite database."""
    try:
        rec = create_sqlite_database(name, project_identifier=project)
        if json_out:
            _emit_json(rec.model_dump())
        else:
            console.print(f"[green]Created SQLite database '{rec.name}' at {rec.file_path}[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@database_app.command("register")
def db_register(
    name: str = typer.Argument(..., help="Database name."),
    file_path: Optional[str] = typer.Option(None, "--file", "-f", help="Path to existing SQLite .db file."),
    engine: str = typer.Option("sqlite", "--engine", "-e", help="sqlite | mysql | postgresql"),
    uri: Optional[str] = typer.Option(None, "--uri", help="Connection URI for MySQL/PostgreSQL."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Link to project ID/name."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Register an existing database with WEBMASTER."""
    try:
        proj_id = get_project(project).id if project else None
        rec = register_database(name, engine=engine, file_path=file_path, connection_uri=uri, project_id=proj_id)
        if json_out:
            _emit_json(rec.model_dump())
        else:
            console.print(f"[green]Registered {rec.engine} database '{rec.name}' (id={rec.id})[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@database_app.command("list")
def db_list(
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """List all registered managed databases."""
    try:
        dbs = list_databases()
        if json_out:
            _emit_json([d.model_dump() for d in dbs])
            return
        table = Table(title="Managed Databases", box=box.ROUNDED, header_style="bold cyan")
        table.add_column("ID", style="dim")
        table.add_column("Name", style="bold")
        table.add_column("Engine")
        table.add_column("Status")
        table.add_column("Tables", justify="right")
        table.add_column("Size", justify="right")
        table.add_column("Path / URI")
        for d in dbs:
            table.add_row(
                d.id,
                d.name,
                d.engine,
                d.status,
                str(d.table_count),
                _format_bytes(d.size_bytes),
                d.file_path or "(uri)",
            )
        console.print(table)
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@database_app.command("test")
def db_test(
    database: str = typer.Argument(..., help="Database ID or name."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Test connectivity and update metrics for a managed database."""
    try:
        res = test_database_connection(database)
        if json_out:
            _emit_json(res)
        elif res.get("ok"):
            console.print(f"[green]Database '{res['database']}' OK ({res.get('table_count', 0)} tables, {_format_bytes(res.get('size_bytes', 0))})[/green]")
        else:
            _fail(res.get("error", "Connection failed."))
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@database_app.command("inspect")
def db_inspect(
    database: str = typer.Argument(..., help="Database ID or name."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Inspect tables, columns, and row counts in a managed database."""
    try:
        res = inspect_database_tables(database)
        if json_out:
            _emit_json(res)
            return
        table = Table(title=f"Tables in {res['database']}", box=box.ROUNDED)
        table.add_column("Table", style="bold cyan")
        table.add_column("Rows", justify="right")
        table.add_column("Columns")
        for t in res["tables"]:
            cols = ", ".join(f"{c['name']}:{c['type']}" for c in t["columns"])
            table.add_row(t["table"], str(t["row_count"]), cols)
        console.print(table)
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@database_app.command("integrity")
def db_integrity(
    database: str = typer.Argument(..., help="Database ID or name."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Run SQLite PRAGMA integrity_check on a managed database."""
    try:
        res = check_database_integrity(database)
        if json_out:
            _emit_json(res)
        elif res.get("ok"):
            console.print(f"[green]Integrity check PASSED for '{res['database']}'.[/green]")
        else:
            _fail(f"Integrity issues: {res.get('messages')}")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@database_app.command("migrate")
def db_migrate(
    database: str = typer.Argument(..., help="Database ID or name."),
    sql_file: Path = typer.Argument(..., help="Path to .sql migration file."),
    name: Optional[str] = typer.Option(None, "--name", help="Migration identifier."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Apply a SQL migration file to a managed SQLite database."""
    try:
        if not sql_file.exists():
            _fail(f"Migration file not found: {sql_file}", as_json=json_out)
        mig_name = name or sql_file.stem
        sql_text = sql_file.read_text(encoding="utf-8")
        res = apply_sqlite_migration(database, mig_name, sql_text)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]{res}[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@database_app.command("delete")
def db_delete(
    database: str = typer.Argument(..., help="Database ID or name."),
    delete_file: bool = typer.Option(False, "--delete-file", help="Also delete the SQLite file on disk."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm destructive deletion."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Unregister or delete a managed database (requires explicit confirmation)."""
    try:
        confirmed = yes or typer.confirm(f"Confirm deletion of database '{database}' (delete_file={delete_file})?", default=False)
        if not confirmed:
            console.print("[yellow]Cancelled.[/yellow]")
            raise typer.Exit(code=0)
        res = delete_database(database, delete_file=delete_file, confirmed=True)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Removed database '{res['name']}'.[/green]")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


# === STORAGE SUBCOMMANDS ===

@storage_app.command("summary")
def storage_summary(json_out: bool = typer.Option(False, "--json", help="Output JSON.")) -> None:
    """Show storage consumption across managed storage, backups, DBs, and projects."""
    try:
        summary = get_storage_summary()
        if json_out:
            _emit_json(summary)
            return
        console.print(
            Panel.fit(
                f"[bold cyan]Storage Summary[/bold cyan]\n"
                f"Storage Dir: {summary['storage_dir']}\n"
                f"Managed Storage: {_format_bytes(summary['managed_storage_bytes'])}\n"
                f"Backups: {_format_bytes(summary['backups_bytes'])}\n"
                f"Databases: {_format_bytes(summary['databases_bytes'])}\n"
                f"Logs: {_format_bytes(summary['logs_bytes'])}\n"
                f"Projects Total: {_format_bytes(summary['projects_total_bytes'])}\n"
                f"[bold]Total Footprint: {_format_bytes(summary['total_bytes'])}[/bold]",
                border_style="cyan",
            )
        )
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("browse")
def storage_browse(
    rel_path: str = typer.Argument("", help="Relative path inside project or storage root."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Browse inside specific project."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Safely browse folders and files."""
    try:
        res = browse_directory(rel_path, project_identifier=project)
        if json_out:
            _emit_json(res)
            return
        table = Table(title=f"Files: {res['root']} / {res['current_path']}", box=box.ROUNDED)
        table.add_column("Type", width=6)
        table.add_column("Name", style="bold")
        table.add_column("Size", justify="right")
        table.add_column("Modified")
        for e in res["entries"]:
            table.add_row(
                "DIR" if e["is_dir"] else "FILE",
                e["name"],
                _format_bytes(e["size_bytes"]),
                e["modified_at"],
            )
        console.print(table)
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("search")
def storage_search(
    query: str = typer.Argument(..., help="Filename substring to search."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Search inside specific project."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Search for files safely inside storage or project directory."""
    try:
        matches = search_files(query, project_identifier=project)
        if json_out:
            _emit_json(matches)
            return
        for m in matches:
            console.print(f"{m['relative_path']} ({_format_bytes(m['size_bytes'])})")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("duplicates")
def storage_duplicates(
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Scan inside specific project."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Detect duplicate files using SHA-256 content hashes."""
    try:
        dups = find_duplicate_files(project_identifier=project)
        if json_out:
            _emit_json(dups)
            return
        if not dups:
            console.print("[green]No duplicate files detected.[/green]")
            return
        for d in dups:
            console.print(f"[yellow]SHA-256 {d['sha256'][:12]}... ({d['count']} copies):[/yellow] {', '.join(d['files'])}")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("missing")
def storage_missing(json_out: bool = typer.Option(False, "--json", help="Output JSON.")) -> None:
    """Detect missing registered project directories or entry files."""
    try:
        missing = detect_missing_project_paths()
        if json_out:
            _emit_json(missing)
            return
        if not missing:
            console.print("[green]All registered project files and entry points exist.[/green]")
            return
        for m in missing:
            console.print(f"[red]Missing ({m['kind']}):[/red] {m['project_name']} -> {m['missing_path']}")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("set-path")
def storage_set_path(
    new_path: str = typer.Argument(..., help="New storage root directory."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Configure the managed storage root directory."""
    try:
        updated = configure_storage_path(new_path)
        if json_out:
            _emit_json({"storage_dir": updated})
        else:
            console.print(f"[green]Storage directory set to {updated}[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("props")
def storage_props(
    rel_path: str = typer.Argument(..., help="Relative file or directory path."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID/name."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """View file or directory properties including SHA-256 hash."""
    try:
        props = get_file_properties(rel_path, project_identifier=project)
        if json_out:
            _emit_json(props)
        else:
            console.print(Panel.fit(json.dumps(props, indent=2), title="File Properties"))
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("upload")
def storage_upload(
    local_file: Path = typer.Argument(..., help="Source local file to upload."),
    dest_rel: str = typer.Argument(..., help="Destination relative path in storage."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID/name."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite if exists."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Upload a local file into managed storage or project directory."""
    try:
        if not local_file.exists() or not local_file.is_file():
            _fail(f"Source file not found: {local_file}", as_json=json_out)
        res = upload_file(dest_rel, local_file.read_bytes(), project_identifier=project, overwrite=overwrite)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Uploaded '{res['relative_path']}' ({_format_bytes(res['size_bytes'])})[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("rename")
def storage_rename(
    rel_path: str = typer.Argument(..., help="Current relative path."),
    new_name: str = typer.Argument(..., help="New filename."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID/name."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Rename a file or directory safely."""
    try:
        res = rename_entry(rel_path, new_name, project_identifier=project)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Renamed to '{res['relative_path']}'[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("move")
def storage_move(
    src_rel: str = typer.Argument(..., help="Source relative path."),
    dst_rel: str = typer.Argument(..., help="Destination relative path."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID/name."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite if exists."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Move a file or directory safely within storage."""
    try:
        res = move_entry(src_rel, dst_rel, project_identifier=project, overwrite=overwrite)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Moved to '{res['relative_path']}'[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("copy")
def storage_copy(
    src_rel: str = typer.Argument(..., help="Source relative path."),
    dst_rel: str = typer.Argument(..., help="Destination relative path."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID/name."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite if exists."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Copy a file or directory safely within storage."""
    try:
        res = copy_entry(src_rel, dst_rel, project_identifier=project, overwrite=overwrite)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Copied to '{res['relative_path']}'[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@storage_app.command("delete")
def storage_delete(
    rel_path: str = typer.Argument(..., help="Relative path to delete."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID/name."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm deletion."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Delete a file or directory safely (requires confirmation)."""
    try:
        confirmed = yes or typer.confirm(f"Delete '{rel_path}'?", default=False)
        if not confirmed:
            raise typer.Exit(code=0)
        res = delete_entry(rel_path, project_identifier=project, confirmed=True)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Deleted '{res['path']}'[/green]")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


# === BACKUP & RESTORE ===

@app.command("backup")
def cmd_backup(
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID or name."),
    database: Optional[str] = typer.Option(None, "--database", "-d", help="Database ID or name."),
    backup_type: str = typer.Option("full", "--type", "-t", help="full | database | storage"),
    notes: Optional[str] = typer.Option(None, "--notes", help="Optional backup description."),
    list_only: bool = typer.Option(False, "--list", help="List existing backups instead of creating one."),
    verify_id: Optional[str] = typer.Option(None, "--verify", help="Verify an existing backup ID."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Create, list, or verify ZIP backup archives with SHA-256 manifests."""
    try:
        if list_only:
            items = list_backups()
            if json_out:
                _emit_json([b.model_dump() for b in items])
                return
            table = Table(title="Backups", box=box.ROUNDED, header_style="bold cyan")
            table.add_column("ID", style="dim")
            table.add_column("Type")
            table.add_column("Files", justify="right")
            table.add_column("Size", justify="right")
            table.add_column("Verified")
            table.add_column("Created")
            table.add_column("Archive")
            for b in items:
                table.add_row(
                    b.id,
                    b.backup_type,
                    str(b.file_count),
                    _format_bytes(b.size_bytes),
                    "yes" if b.verified else "no",
                    b.created_at,
                    b.archive_path,
                )
            console.print(table)
            return

        if verify_id:
            res = verify_backup(verify_id)
            if json_out:
                _emit_json(res)
            elif res["ok"]:
                console.print(f"[green]Backup '{verify_id}' verified OK ({res['file_count']} files).[/green]")
            else:
                _fail(res.get("error", "Verification failed."))
            return

        rec = create_backup(
            backup_type=backup_type,
            project_identifier=project,
            database_identifier=database,
            notes=notes,
        )
        if json_out:
            _emit_json(rec.model_dump())
        else:
            console.print(f"[green]Created verified backup '{rec.id}' at {rec.archive_path} ({rec.file_count} files)[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("restore")
def cmd_restore(
    backup_id: str = typer.Argument(..., help="Backup ID to restore."),
    target_dir: Optional[str] = typer.Option(None, "--target", "-t", help="Optional alternate restore directory."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Allow overwriting existing files."),
    preview: bool = typer.Option(False, "--preview", help="Preview restore contents without extracting."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm restoration."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Preview and restore a verified backup archive."""
    try:
        prev = preview_restore(backup_id)
        if preview:
            if json_out:
                _emit_json(prev)
            else:
                console.print(Panel.fit(json.dumps(prev, indent=2), title=f"Restore Preview: {backup_id}"))
            return

        if not prev["verified"]:
            _fail(f"Backup verification failed: {prev['verification'].get('error')}", as_json=json_out)

        confirmed = yes
        if not confirmed:
            if json_out:
                _fail("Non-interactive JSON mode requires --yes to confirm restore.", code=2, as_json=True)
            dest_label = target_dir or prev.get("default_project_path") or "original location"
            confirmed = typer.confirm(
                f"Restore backup '{backup_id}' ({prev['file_count']} files) to '{dest_label}' (overwrite={overwrite})?",
                default=False,
            )
            if not confirmed:
                console.print("[yellow]Restore cancelled.[/yellow]")
                raise typer.Exit(code=0)

        res = restore_backup(backup_id, target_dir=target_dir, overwrite=overwrite, confirmed=True)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Restored backup '{backup_id}' to {', '.join(res['restored_paths'])}[/green]")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


# === LOGS, MONITOR, DEPLOY, UPDATE, DOCTOR, CONFIG, UNINSTALL ===

@app.command("logs")
def cmd_logs(
    project: Optional[str] = typer.Argument(None, help="Project ID/name; omit for system logs."),
    lines: int = typer.Option(50, "--lines", "-n", help="Number of trailing log lines."),
    level: Optional[str] = typer.Option(None, "--level", help="Filter system logs by level."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """View project stdout/stderr logs or structured WEBMASTER system logs."""
    try:
        if project:
            res = read_project_logs(project, lines=lines)
            if json_out:
                _emit_json(res)
                return
            console.print(Panel("\n".join(res["stdout"]) or "(empty)", title=f"{res['project_name']} STDOUT"))
            if res["stderr"]:
                console.print(Panel("\n".join(res["stderr"]), title=f"{res['project_name']} STDERR", border_style="red"))
        else:
            entries = read_system_logs(limit=lines, level=level)
            if json_out:
                _emit_json(entries)
                return
            for e in reversed(entries):
                console.print(f"[dim]{e.get('timestamp', '')}[/dim] [{e.get('level', 'info')}] {e.get('category')}/{e.get('action')}: {e.get('message')}")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("monitor")
def cmd_monitor(json_out: bool = typer.Option(False, "--json", help="Output JSON.")) -> None:
    """Display real-time CPU, memory, disk, process, database, and storage metrics."""
    try:
        metrics = get_system_metrics()
        if json_out:
            _emit_json(metrics)
            return
        ov = metrics["overview"]
        mem = metrics["memory"]
        disk = metrics["disk"]
        console.print(
            Panel.fit(
                f"[bold cyan]WEBMASTER System Monitor[/bold cyan] ({metrics['platform']['hostname']})\n"
                f"CPU Usage: [yellow]{metrics['cpu_percent']:.1f}%[/yellow] ({metrics['platform']['cpu_count']} cores)\n"
                f"Memory: [yellow]{mem['percent']:.1f}%[/yellow] ({_format_bytes(mem['used_bytes'])} / {_format_bytes(mem['total_bytes'])})\n"
                f"Disk: [yellow]{disk['percent']:.1f}%[/yellow] ({_format_bytes(disk['free_bytes'])} free)\n"
                f"Projects: {ov['total_projects']} total | [green]{ov['running_projects']} running[/green] | {ov['stopped_projects']} stopped\n"
                f"Databases: {ov['database_count']} ({_format_bytes(ov['database_total_bytes'])})\n"
                f"Total Storage: {_format_bytes(ov['storage_total_bytes'])}",
                border_style="cyan",
            )
        )
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("deploy")
def cmd_deploy(
    project: str = typer.Argument(..., help="Project ID or name."),
    adapter: str = typer.Option("local", "--adapter", "-a", help=f"Deployment adapter ({', '.join(list_deployment_adapters())})."),
    environment: str = typer.Option("production", "--env", help="Target environment."),
    rollback_id: Optional[str] = typer.Option(None, "--rollback", help="Rollback to a previous deployment ID."),
    history: bool = typer.Option(False, "--history", help="Show deployment history for the project."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm deployment."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Build and deploy a project using local or cloud adapters, or inspect/rollback deployments."""
    try:
        proj = get_project(project)
        if history:
            deps = list_deployments(project_id=proj.id)
            if json_out:
                _emit_json([d.model_dump() for d in deps])
                return
            table = Table(title=f"Deployments — {proj.name}", box=box.ROUNDED)
            table.add_column("ID", style="dim")
            table.add_column("Adapter")
            table.add_column("Status")
            table.add_column("Target URL")
            table.add_column("Created")
            for d in deps:
                table.add_row(d.id, d.adapter, d.status, d.target_url or "-", d.created_at)
            console.print(table)
            return

        if rollback_id:
            confirmed = yes or typer.confirm(f"Rollback '{proj.name}' to deployment '{rollback_id}'?", default=False)
            if not confirmed:
                raise typer.Exit(code=0)
            res = rollback_deployment(rollback_id, confirmed=True)
            if json_out:
                _emit_json(res)
            else:
                console.print(f"[green]Rolled back to {res['deployment_id']} ({res['artifact_path']})[/green]")
            return

        confirmed = yes
        if not confirmed:
            if json_out:
                _fail("Non-interactive JSON mode requires --yes to confirm deployment.", code=2, as_json=True)
            confirmed = typer.confirm(
                f"Build and deploy '{proj.name}' via '{adapter}' ({environment})?",
                default=False,
            )
            if not confirmed:
                console.print("[yellow]Deployment cancelled.[/yellow]")
                raise typer.Exit(code=0)

        rec = deploy_project(proj.id, adapter_name=adapter, environment=environment, confirmed=True)
        if json_out:
            _emit_json(rec.model_dump())
        else:
            console.print(f"[bold green]Deployment '{rec.id}' succeeded:[/bold green] {rec.target_url}")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("update")
def cmd_update(
    project: Optional[str] = typer.Argument(None, help="Optional project to re-install/update; omit to check WEBMASTER platform status."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm update operations."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Update a registered project's dependencies or refresh WEBMASTER platform metadata."""
    try:
        if project:
            proj = get_project(project)
            confirmed = yes or typer.confirm(f"Re-run dependency installation/update for '{proj.name}'?", default=False)
            if not confirmed:
                raise typer.Exit(code=0)
            res = execute_installation_plan(proj.id, approved=True, include_build=bool(proj.build_command))
            if json_out:
                _emit_json(res)
            elif res["success"]:
                console.print(f"[green]Updated '{proj.name}' successfully.[/green]")
            else:
                _fail(res.get("error", "Update failed."))
            return

        repo = get_repo_root()
        git_exe = shutil.which("git")
        git_status = "git unavailable"
        if git_exe and (repo / ".git").exists():
            proc = subprocess.run([git_exe, "status", "--short"], cwd=str(repo), capture_output=True, text=True, check=False)
            git_status = proc.stdout.strip() or "clean"
        payload = {"version": __version__, "repo": str(repo), "git_status": git_status}
        if json_out:
            _emit_json(payload)
        else:
            console.print(f"[cyan]WEBMASTER CLI v{__version__}[/cyan] ({repo}) — git: {git_status}")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("doctor")
def cmd_doctor(json_out: bool = typer.Option(False, "--json", help="Output JSON.")) -> None:
    """Run system diagnostics to detect missing dependencies, port conflicts, DB/backup issues, and fixes."""
    try:
        report = run_diagnostics()
        if json_out:
            _emit_json(report)
            return

        color = "green" if report["status"] == "healthy" else ("yellow" if report["status"] == "degraded" else "red")
        console.print(
            f"[bold {color}]Diagnostic Status: {report['status'].upper()}[/bold {color}] "
            f"(passed={report['checks_passed']}, issues={report['issue_count']})"
        )
        for idx, issue in enumerate(report["issues"], 1):
            sev_color = "red" if issue["severity"] == "critical" else "yellow"
            console.print(
                Panel(
                    f"[bold]{issue['description']}[/bold]\n"
                    f"Cause: {issue.get('cause') or 'Unknown'}\n"
                    f"Fix: [cyan]{issue['recommended_fix']}[/cyan]"
                    + (f"\nRetry: [green]{issue['retry_command']}[/green]" if issue.get("retry_command") else ""),
                    title=f"{idx}. [{sev_color}]{issue['severity'].upper()}[/{sev_color}] {issue['title']}",
                    border_style=sev_color,
                )
            )
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@config_app.command("show")
def config_show(json_out: bool = typer.Option(False, "--json", help="Output JSON.")) -> None:
    """Show current WEBMASTER configuration (with secrets redacted)."""
    cfg = load_config().model_dump()
    cfg["session_secret"] = "***REDACTED***"
    if json_out:
        _emit_json(cfg)
    else:
        console.print(Panel.fit(json.dumps(cfg, indent=2), title="WEBMASTER Configuration"))


@config_app.command("set")
def config_set(
    key: str = typer.Argument(..., help="Configuration key name."),
    value: str = typer.Argument(..., help="New value."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Update a WEBMASTER configuration value."""
    try:
        parsed: Any = value
        if value.isdigit():
            parsed = int(value)
        elif value.lower() in {"true", "false"}:
            parsed = value.lower() == "true"
        updated = update_config_value(key, parsed).model_dump()
        updated["session_secret"] = "***REDACTED***"
        if json_out:
            _emit_json(updated)
        else:
            console.print(f"[green]Updated config '{key}' = {parsed}[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@app.command("uninstall")
def cmd_uninstall(
    purge_data: bool = typer.Option(False, "--purge-data", help="Delete ~/.webmaster data directory as well."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm uninstallation."),
) -> None:
    """Uninstall global `wm` PATH registration and shortcuts cleanly."""
    repo_root = str(get_repo_root())
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from scripts.windows_uninstaller import run_uninstall

    code = run_uninstall(auto_yes=yes, purge_data=purge_data)
    raise typer.Exit(code=code)


# === WEBMASTER DRIVE SUBCOMMANDS ===

@drive_app.command("init")
def drive_init(
    path: Optional[str] = typer.Option(None, "--path", "-p", help="Target storage directory (e.g. C:\\WEBMASTER-DRIVE or D:\\WEBMASTER-DRIVE)."),
    size_gb: float = typer.Option(15.0, "--size", "-s", help="Allocation target in GB (minimum 15 GB)."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Verify physical disk capacity and initialize WEBMASTER DRIVE."""
    try:
        res = allocate_drive_storage(target_path=path, target_gb=size_gb)
        if json_out:
            _emit_json(res)
            if not res.get("ok"):
                raise typer.Exit(code=1)
            return
        if not res.get("ok"):
            err_console.print(f"[bold red]Allocation failed:[/bold red] {res.get('error')}")
            for alt in res.get("alternative_drives", []):
                console.print(f"  [cyan]Available drive:[/cyan] {alt['root']} ({_format_bytes(alt['free_bytes'])} free)")
            raise typer.Exit(code=1)
        console.print(f"[green]WEBMASTER DRIVE allocated at {res['target_path']} ({res['target_gb']:.1f} GB target verified).[/green]")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("status")
def drive_status(json_out: bool = typer.Option(False, "--json", help="Output JSON.")) -> None:
    """Show WEBMASTER DRIVE capacity, quota, Desktop junction, and virtual drive status."""
    try:
        stats = get_drive_dashboard_stats()
        stats["desktop"] = get_desktop_integration_status()
        stats["virtual_drive"] = get_virtual_drive_status()
        if json_out:
            _emit_json(stats)
            return
        cfg = stats["config"]
        console.print(
            Panel.fit(
                f"[bold cyan]WEBMASTER DRIVE Status[/bold cyan]\n"
                f"Physical Storage: {cfg['primary_path']} ({'connected' if stats['primary_connected'] else '[red]disconnected[/red]'})\n"
                f"Desktop Junction: {stats['desktop']['junction_path']} ({stats['desktop']['state']})\n"
                f"Logical Quota: {cfg['allocation_target_gb']:.1f} GB (verified={stats['allocation_verified']})\n"
                f"Used: {_format_bytes(stats['used_bytes'])} / {_format_bytes(stats['total_capacity_bytes'])} ({stats['usage_percent']}%)\n"
                f"Available Quota: {_format_bytes(stats['available_quota_bytes'])} | Physical Disk Free: {_format_bytes(stats['physical_disk_free_bytes'])}\n"
                f"Files: {stats['file_count']} | Folders: {stats['folder_count']}\n"
                f"Virtual Drive: {stats['virtual_drive']['mode']} ({stats['virtual_drive']['letter']}, mounted={stats['virtual_drive']['mounted']})",
                border_style="cyan",
            )
        )
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("storage")
def drive_storage(
    path: Optional[str] = typer.Option(None, "--path", "-p", help="Relocate or initialize physical storage (e.g. D:\\WEBMASTER-DATA)."),
    quota_gb: Optional[float] = typer.Option(None, "--quota", "-q", help="Set/expand logical quota in GB (minimum 15 GB)."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """Inspect or configure WEBMASTER DRIVE physical storage path and logical quota."""
    try:
        cfg = load_drive_config()
        if path or quota_gb is not None:
            res = allocate_drive_storage(
                target_path=path or cfg.primary_path,
                target_gb=quota_gb if quota_gb is not None else cfg.allocation_target_gb,
            )
            if json_out:
                _emit_json(res)
                if not res.get("ok"):
                    raise typer.Exit(code=1)
                return
            if not res.get("ok"):
                _fail(res.get("error", "Storage configuration failed."))
            console.print(f"[green]Storage configured at {res['target_path']} ({res['target_gb']:.1f} GB quota).[/green]")
            return

        stats = get_drive_dashboard_stats()
        if json_out:
            _emit_json(stats)
            return
        console.print(
            Panel.fit(
                f"[bold cyan]Physical Storage & Quota[/bold cyan]\n"
                f"Location: {stats['config']['primary_path']}\n"
                f"Quota: {stats['config']['allocation_target_gb']:.1f} GB ({_format_bytes(stats['total_capacity_bytes'])})\n"
                f"Used: {_format_bytes(stats['used_bytes'])} ({stats['usage_percent']}%)\n"
                f"Available Quota: {_format_bytes(stats['available_quota_bytes'])}\n"
                f"Physical Disk Free: {_format_bytes(stats['physical_disk_free_bytes'])}",
                border_style="cyan",
            )
        )
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("create-folder")
def drive_create_folder_cmd(
    rel_path: str = typer.Argument(..., help="Relative folder path inside WEBMASTER DRIVE."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Create a folder inside WEBMASTER DRIVE."""
    drive_mkdir(rel_path=rel_path, json_out=json_out)


@drive_app.command("drives")
def drive_list_drives(json_out: bool = typer.Option(False, "--json", help="Output JSON.")) -> None:
    """List physical & external drives with free capacity."""
    try:
        cfg = load_drive_config()
        drives = list_physical_drives(cfg.allocation_target_gb)
        if json_out:
            _emit_json(drives)
            return
        table = Table(title="Available Storage Drives", box=box.ROUNDED)
        table.add_column("Drive")
        table.add_column("Type")
        table.add_column("Total", justify="right")
        table.add_column("Free", justify="right")
        table.add_column(f">= {cfg.allocation_target_gb:.0f} GB")
        for d in drives:
            table.add_row(
                d["root"],
                d["type"],
                _format_bytes(d["total_bytes"]),
                _format_bytes(d["free_bytes"]),
                "yes" if d["meets_target"] else "no",
            )
        console.print(table)
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("ls")
def drive_ls(
    rel_path: str = typer.Argument("", help="Relative path inside WEBMASTER DRIVE."),
    search: str = typer.Option("", "--search", "-q", help="Search substring."),
    category: str = typer.Option("all", "--category", "-c", help="Filter category."),
    json_out: bool = typer.Option(False, "--json", help="Output JSON."),
) -> None:
    """List or search files inside WEBMASTER DRIVE."""
    try:
        res = list_drive_entries(rel_path=rel_path, search=search, category=category)
        if json_out:
            _emit_json(res)
            return
        table = Table(title=f"WEBMASTER DRIVE: {res['root']} / {res['current_path']}", box=box.ROUNDED)
        table.add_column("Type", width=6)
        table.add_column("Name", style="bold")
        table.add_column("Category")
        table.add_column("Size", justify="right")
        for e in res["entries"]:
            table.add_row("DIR" if e["is_dir"] else "FILE", e["name"], e["category"], _format_bytes(e["size_bytes"]))
        console.print(table)
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("mkdir")
def drive_mkdir(rel_path: str = typer.Argument(...), json_out: bool = typer.Option(False, "--json")) -> None:
    """Create a folder inside WEBMASTER DRIVE."""
    try:
        res = create_drive_folder(rel_path)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Created folder '{res['relative_path']}'[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("touch")
def drive_touch(
    rel_path: str = typer.Argument(...),
    content: str = typer.Option("", "--content", help="Optional text content."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Create a file inside WEBMASTER DRIVE."""
    try:
        res = create_drive_file(rel_path, content=content, overwrite=True)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Created file '{res['relative_path']}'[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("rename")
def drive_rename(rel_path: str, new_name: str, json_out: bool = typer.Option(False, "--json")) -> None:
    """Rename a file or folder inside WEBMASTER DRIVE."""
    try:
        res = rename_drive_entry(rel_path, new_name)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Renamed to '{res['relative_path']}'[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("copy")
def drive_copy(src_rel: str, dest_dir: str = "", json_out: bool = typer.Option(False, "--json")) -> None:
    """Copy a file or folder inside WEBMASTER DRIVE."""
    try:
        res = copy_drive_entries([src_rel], dest_dir)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Copied '{src_rel}'[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("move")
def drive_move(src_rel: str, dest_dir: str = "", json_out: bool = typer.Option(False, "--json")) -> None:
    """Move a file or folder inside WEBMASTER DRIVE."""
    try:
        res = move_drive_entries([src_rel], dest_dir)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Moved '{src_rel}'[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("delete")
def drive_delete(
    rel_path: str,
    permanent: bool = typer.Option(False, "--permanent"),
    yes: bool = typer.Option(False, "--yes", "-y"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Delete a file or folder in WEBMASTER DRIVE (requires confirmation)."""
    try:
        confirmed = yes or typer.confirm(f"Delete '{rel_path}' (permanent={permanent})?", default=False)
        if not confirmed:
            raise typer.Exit(code=0)
        res = delete_drive_entries([rel_path], confirmed=True, permanent=permanent)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Deleted {res['deleted']}[/green]")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_desktop_app.command("enable")
def drive_desktop_enable(json_out: bool = typer.Option(False, "--json")) -> None:
    """Create Desktop\\WEBMASTER DRIVE as a safe Windows directory junction."""
    try:
        res = enable_desktop_integration()
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Desktop junction active: {res['junction_path']} -> {res['target_path']}[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_desktop_app.command("disable")
def drive_desktop_disable(json_out: bool = typer.Option(False, "--json")) -> None:
    """Safely remove the WEBMASTER-owned Desktop junction without deleting files."""
    try:
        res = disable_desktop_integration()
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[yellow]Desktop integration disabled (removed_junction={res['removed']}).[/yellow]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_desktop_app.command("status")
def drive_desktop_status(json_out: bool = typer.Option(False, "--json")) -> None:
    """Inspect Desktop junction ownership and target status."""
    try:
        res = get_desktop_integration_status()
        if json_out:
            _emit_json(res)
        else:
            console.print(Panel.fit(json.dumps(res, indent=2), title="Desktop Integration"))
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("check")
def drive_check(json_out: bool = typer.Option(False, "--json")) -> None:
    """Check WinFsp driver, physical storage, quota warnings, Desktop junction, and file integrity."""
    try:
        res = run_drive_diagnostics()
        if json_out:
            _emit_json(res)
            return
        color = "green" if res["status"] == "healthy" else ("yellow" if res["status"] == "degraded" else "red")
        console.print(f"[bold {color}]WEBMASTER DRIVE Check: {res['status'].upper()}[/bold {color}] (passed={res['checks_passed']}, issues={res['issue_count']})")
        for issue in res["issues"]:
            console.print(f"  [{issue['severity']}] {issue['check']}: {issue['message']} -> [cyan]{issue['fix']}[/cyan]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("recover")
def drive_recover(json_out: bool = typer.Option(False, "--json")) -> None:
    """Recover configured virtual drive mount and Desktop junction after restart."""
    try:
        res = recover_drive_on_startup()
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Drive recovery: {res}[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("startup")
def drive_startup(
    enable: bool = typer.Option(True, "--enable/--disable", help="Enable or disable Windows startup recovery."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Confirm startup registry update."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Configure optional Windows startup recovery (requires explicit consent)."""
    try:
        confirmed = yes or typer.confirm(f"{'Enable' if enable else 'Disable'} WEBMASTER DRIVE startup recovery?", default=False)
        if not confirmed:
            raise typer.Exit(code=0)
        res = set_windows_startup(enable=enable, confirmed=True)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Windows startup recovery enabled={res['startup_enabled']}[/green]")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("mount")
def drive_mount(
    letter: str = typer.Argument("W:", help="Drive letter (e.g. W:)."),
    no_fallback: bool = typer.Option(False, "--no-fallback", help="Fail if WinFsp driver is unavailable instead of using folder-map fallback."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Mount WEBMASTER DRIVE as W:\\ (WinFsp when available, or folder-map fallback)."""
    try:
        res = mount_virtual_drive(letter, allow_subst_fallback=not no_fallback)
        if json_out:
            _emit_json(res)
            if not res.get("mounted"):
                raise typer.Exit(code=1)
            return
        if res.get("mounted"):
            console.print(f"[green]Mounted {res['letter']} ({res['mode']}) -> {res['target_path']}[/green]")
            if res.get("notice"):
                console.print(f"[yellow]{res['notice']}[/yellow]")
        else:
            _fail(res.get("error", "Mount failed."))
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("unmount")
def drive_unmount(
    letter: str = typer.Argument("W:", help="Drive letter (e.g. W:)."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Unmount an optional WEBMASTER DRIVE virtual letter."""
    try:
        res = unmount_virtual_drive(letter)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[yellow]Unmounted {res['letter']}[/yellow]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("backup")
def drive_backup(
    notes: Optional[str] = typer.Option(None, "--notes"),
    list_only: bool = typer.Option(False, "--list"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Create or list WEBMASTER DRIVE ZIP backups."""
    try:
        if list_only:
            items = list_drive_backups()
            if json_out:
                _emit_json(items)
            else:
                for b in items:
                    console.print(f"{b['id']} | {b['file_count']} files | {_format_bytes(b['size_bytes'])} | {b['archive_path']}")
            return
        res = backup_drive(notes=notes)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Created Drive backup {res['id']} at {res['archive_path']}[/green]")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("restore")
def drive_restore(
    backup_id: str = typer.Argument(...),
    target: Optional[str] = typer.Option(None, "--target"),
    overwrite: bool = typer.Option(False, "--overwrite"),
    yes: bool = typer.Option(False, "--yes", "-y"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Restore a verified WEBMASTER DRIVE backup."""
    try:
        confirmed = yes or typer.confirm(f"Restore Drive backup '{backup_id}' (overwrite={overwrite})?", default=False)
        if not confirmed:
            raise typer.Exit(code=0)
        res = restore_drive_backup(backup_id, target_path=target, overwrite=overwrite, confirmed=True)
        if json_out:
            _emit_json(res)
        else:
            console.print(f"[green]Restored Drive backup '{backup_id}' to {res['target_path']}[/green]")
    except typer.Exit:
        raise
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


@drive_app.command("verify")
def drive_verify(json_out: bool = typer.Option(False, "--json")) -> None:
    """Index and verify SHA-256 integrity of WEBMASTER DRIVE files."""
    try:
        index_drive()
        res = verify_drive_integrity()
        if json_out:
            _emit_json(res)
        elif res.get("ok"):
            console.print(f"[green]Drive integrity OK ({res['checked_files']} files verified).[/green]")
        else:
            _fail(f"Integrity issues: {res}")
    except Exception as exc:
        _fail(str(exc), as_json=json_out)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
