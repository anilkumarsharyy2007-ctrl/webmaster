"""Real-time system resource monitoring for WEBMASTER CLI."""

from __future__ import annotations

import platform
from pathlib import Path
from typing import Any

import psutil

from webmaster_core.config import load_config
from webmaster_core.database_manager import list_databases
from webmaster_core.db import list_activities
from webmaster_core.models import utc_now_iso
from webmaster_core.process_manager import list_all_processes
from webmaster_core.registry import list_projects
from webmaster_core.storage_manager import get_storage_summary


_CPU_PRIMED = False


def get_system_metrics(home_dir: Path | None = None) -> dict[str, Any]:
    """Collect real OS CPU, memory, disk, process, database, and storage metrics."""
    global _CPU_PRIMED
    cfg = load_config(home_dir)
    if not _CPU_PRIMED:
        cpu_percent = psutil.cpu_percent(interval=0.05)
        _CPU_PRIMED = True
    else:
        cpu_percent = psutil.cpu_percent(interval=None)
    mem = psutil.virtual_memory()
    disk_target = Path(cfg.home_dir)
    if not disk_target.exists():
        disk_target = Path.home()
    disk = psutil.disk_usage(str(disk_target))

    projects = list_projects(home_dir)
    processes = list_all_processes(home_dir)
    databases = list_databases(home_dir)
    storage = get_storage_summary(home_dir)
    recent_errors = list_activities(limit=10, level="error", home_dir=home_dir)
    recent_activities = list_activities(limit=15, home_dir=home_dir)

    running_count = sum(1 for p in processes if p["status"] == "running")
    stopped_count = sum(1 for p in processes if p["status"] != "running")
    installing_count = sum(1 for pr in projects if pr.install_status == "installing")

    return {
        "timestamp": utc_now_iso(),
        "platform": {
            "os": platform.system(),
            "release": platform.release(),
            "hostname": platform.node(),
            "cpu_count": psutil.cpu_count(logical=True),
        },
        "cpu_percent": cpu_percent,
        "memory": {
            "total_bytes": mem.total,
            "used_bytes": mem.used,
            "available_bytes": mem.available,
            "percent": mem.percent,
        },
        "disk": {
            "total_bytes": disk.total,
            "used_bytes": disk.used,
            "free_bytes": disk.free,
            "percent": disk.percent,
        },
        "overview": {
            "total_projects": len(projects),
            "running_projects": running_count,
            "stopped_projects": stopped_count,
            "installing_projects": installing_count,
            "database_count": len(databases),
            "database_total_bytes": sum(d.size_bytes for d in databases),
            "storage_total_bytes": storage["total_bytes"],
        },
        "processes": processes,
        "recent_errors": recent_errors,
        "recent_activities": recent_activities,
    }
