"""Controlled JSON-over-stdin bridge for the Node.js backend service layer."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any, Callable

from webmaster_core.backup_engine import (
    create_backup,
    list_backups,
    preview_restore,
    restore_backup,
    verify_backup,
)
from webmaster_core.config import load_config, update_config_value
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
from webmaster_core.db import init_metadata_db, list_activities, list_audit_logs
from webmaster_core.drive_config import load_drive_config, update_drive_config
from webmaster_core.drive_db import list_drive_operations
from webmaster_core.drive_engine import (
    QuotaExceededError,
    allocate_drive_storage,
    backup_drive,
    copy_drive_entries,
    create_drive_file,
    create_drive_folder,
    delete_drive_entries,
    download_drive_file,
    get_drive_dashboard_stats,
    get_drive_entry_properties,
    index_drive,
    list_drive_backups,
    list_drive_entries,
    list_physical_drives,
    move_drive_entries,
    preview_drive_file,
    rename_drive_entry,
    restore_drive_backup,
    upload_drive_file,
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
from webmaster_core.deployment_engine import (
    deploy_project,
    list_deployment_adapters,
    list_deployments,
    rollback_deployment,
)
from webmaster_core.detector import detect_project
from webmaster_core.doctor import run_diagnostics
from webmaster_core.installer_engine import build_installation_plan, execute_installation_plan
from webmaster_core.logger import read_system_logs
from webmaster_core.monitor import get_system_metrics
from webmaster_core.process_manager import (
    list_all_processes,
    read_project_logs,
    restart_project,
    set_restart_policy,
    start_project,
    stop_project,
    sync_process_state,
)
from webmaster_core.registry import (
    create_project_from_template,
    get_project,
    list_projects,
    read_project_env,
    redetect_project,
    register_project,
    remove_project,
    save_project_env,
    update_project_fields,
)
from webmaster_core.security import validate_port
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
    read_file_bytes,
    rename_entry,
    search_files,
    upload_file,
)


def _emit(event_type: str, payload: Any) -> None:
    sys.stdout.write(json.dumps({"type": event_type, "payload": payload}, default=str) + "\n")
    sys.stdout.flush()


def _serialize(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if isinstance(obj, list):
        return [_serialize(i) for i in obj]
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    return obj


def _handle_action(action: str, params: dict[str, Any]) -> Any:
    actor = str(params.get("actor") or "dashboard")

    if action == "init":
        cfg = load_config()
        cfg.ensure_directories()
        db_path = init_metadata_db()
        return {"home_dir": cfg.home_dir, "metadata_db": str(db_path)}

    if action == "projects.list":
        projs = list_projects()
        for p in projs:
            sync_process_state(p.id)
        return list_projects()

    if action == "projects.get":
        proj = get_project(params["id"])
        proc = sync_process_state(proj.id)
        return {"project": proj, "process": proc}

    if action == "projects.inspect":
        proj = get_project(params["id"])
        return {"project": proj, "detected": detect_project(proj.path)}

    if action == "projects.redetect":
        return redetect_project(params["id"], actor=actor)

    if action == "projects.update_config":
        proj = get_project(params["id"])
        updates: dict[str, Any] = {}
        for field in ("install_command", "build_command", "dev_command", "prod_command", "restart_policy"):
            if field in params:
                updates[field] = params[field] or None
        if "assigned_port" in params and params["assigned_port"] is not None:
            updates["assigned_port"] = validate_port(int(params["assigned_port"]))
        return update_project_fields(proj.id, **updates)

    if action == "projects.env_get":
        return read_project_env(params["id"])

    if action == "projects.env_save":
        return save_project_env(params["id"], params["content"], actor=actor)

    if action == "projects.detect":
        return detect_project(params["path"])

    if action == "projects.register":
        return register_project(
            params["path"],
            name=params.get("name"),
            port=params.get("port"),
            actor=actor,
        )

    if action == "projects.create_template":
        return create_project_from_template(
            name=params["name"],
            template=params["template"],
            destination=params["destination"],
            port=params.get("port"),
            actor=actor,
        )

    if action == "projects.remove":
        return remove_project(
            params["id"],
            delete_files=bool(params.get("delete_files", False)),
            confirmed=bool(params.get("confirmed", False)),
            actor=actor,
        )

    if action == "projects.install_plan":
        return build_installation_plan(params["id"], include_build=bool(params.get("include_build", False)))

    if action == "projects.install":
        return execute_installation_plan(
            params["id"],
            approved=bool(params.get("approved", False)),
            include_build=bool(params.get("include_build", False)),
            on_output=lambda line: _emit("progress", {"project_id": params["id"], "line": line}),
            actor=actor,
        )

    if action == "projects.start":
        return start_project(
            params["id"],
            mode=params.get("mode", "prod"),
            port_override=params.get("port"),
            actor=actor,
        )

    if action == "projects.stop":
        return stop_project(params["id"], actor=actor)

    if action == "projects.restart":
        return restart_project(params["id"], mode=params.get("mode", "prod"), actor=actor)

    if action == "projects.restart_policy":
        return set_restart_policy(params["id"], params["policy"])

    if action == "projects.logs":
        return read_project_logs(params["id"], lines=int(params.get("lines", 150)))

    if action == "processes.list":
        return list_all_processes()

    if action == "databases.list":
        return list_databases()

    if action == "databases.create":
        return create_sqlite_database(
            params["name"],
            project_identifier=params.get("project_id"),
            actor=actor,
        )

    if action == "databases.register":
        return register_database(
            name=params["name"],
            engine=params.get("engine", "sqlite"),
            file_path=params.get("file_path"),
            connection_uri=params.get("connection_uri"),
            project_id=params.get("project_id"),
            actor=actor,
        )

    if action == "databases.test":
        return test_database_connection(params["id"])

    if action == "databases.tables":
        return inspect_database_tables(params["id"])

    if action == "databases.integrity":
        return check_database_integrity(params["id"])

    if action == "databases.migrate":
        return apply_sqlite_migration(
            params["id"],
            params["migration_name"],
            params["sql_script"],
            actor=actor,
        )

    if action == "databases.delete":
        return delete_database(
            params["id"],
            delete_file=bool(params.get("delete_file", False)),
            confirmed=bool(params.get("confirmed", False)),
            actor=actor,
        )

    if action == "storage.summary":
        return get_storage_summary()

    if action == "storage.browse":
        return browse_directory(params.get("rel_path", ""), project_identifier=params.get("project_id"))

    if action == "storage.properties":
        return get_file_properties(params["rel_path"], project_identifier=params.get("project_id"))

    if action == "storage.upload":
        raw = base64.b64decode(params["content_base64"])
        return upload_file(
            params["rel_path"],
            raw,
            project_identifier=params.get("project_id"),
            overwrite=bool(params.get("overwrite", False)),
            actor=actor,
        )

    if action == "storage.download":
        name, data = read_file_bytes(params["rel_path"], project_identifier=params.get("project_id"))
        return {"name": name, "content_base64": base64.b64encode(data).decode("ascii")}

    if action == "storage.rename":
        return rename_entry(params["rel_path"], params["new_name"], project_identifier=params.get("project_id"), actor=actor)

    if action == "storage.move":
        return move_entry(
            params["src_rel_path"],
            params["dst_rel_path"],
            project_identifier=params.get("project_id"),
            overwrite=bool(params.get("overwrite", False)),
            actor=actor,
        )

    if action == "storage.copy":
        return copy_entry(
            params["src_rel_path"],
            params["dst_rel_path"],
            project_identifier=params.get("project_id"),
            overwrite=bool(params.get("overwrite", False)),
            actor=actor,
        )

    if action == "storage.delete":
        return delete_entry(
            params["rel_path"],
            project_identifier=params.get("project_id"),
            confirmed=bool(params.get("confirmed", False)),
            actor=actor,
        )

    if action == "storage.search":
        return search_files(params["query"], project_identifier=params.get("project_id"))

    if action == "storage.duplicates":
        return find_duplicate_files(project_identifier=params.get("project_id"))

    if action == "storage.missing":
        return detect_missing_project_paths()

    if action == "storage.configure_path":
        return {"storage_dir": configure_storage_path(params["storage_dir"])}

    if action == "backups.list":
        return list_backups(project_id=params.get("project_id"))

    if action == "backups.create":
        return create_backup(
            backup_type=params.get("backup_type", "full"),
            project_identifier=params.get("project_id"),
            database_identifier=params.get("database_id"),
            notes=params.get("notes"),
            actor=actor,
        )

    if action == "backups.verify":
        return verify_backup(params["id"])

    if action == "backups.preview":
        return preview_restore(params["id"])

    if action == "backups.restore":
        return restore_backup(
            params["id"],
            target_dir=params.get("target_dir"),
            overwrite=bool(params.get("overwrite", False)),
            confirmed=bool(params.get("confirmed", False)),
            actor=actor,
        )

    if action == "deployments.adapters":
        return list_deployment_adapters()

    if action == "deployments.list":
        return list_deployments(project_id=params.get("project_id"))

    if action == "deployments.deploy":
        return deploy_project(
            params["project_id"],
            adapter_name=params.get("adapter", "local"),
            environment=params.get("environment", "production"),
            config=params.get("config") or {},
            confirmed=bool(params.get("confirmed", False)),
            actor=actor,
        )

    if action == "deployments.rollback":
        return rollback_deployment(
            params["id"],
            confirmed=bool(params.get("confirmed", False)),
            actor=actor,
        )

    if action == "monitor.metrics":
        return get_system_metrics()

    if action == "doctor.run":
        return run_diagnostics()

    if action == "logs.system":
        return read_system_logs(limit=int(params.get("limit", 200)), level=params.get("level"))

    if action == "activities.list":
        return list_activities(limit=int(params.get("limit", 100)), level=params.get("level"))

    if action == "audit.list":
        return list_audit_logs(limit=int(params.get("limit", 100)))

    if action == "settings.get":
        cfg = load_config().model_dump()
        cfg["session_secret"] = "***REDACTED***"
        return cfg

    if action == "settings.update":
        updated = update_config_value(params["key"], params["value"]).model_dump()
        updated["session_secret"] = "***REDACTED***"
        return updated

    # === WEBMASTER DRIVE ===
    if action == "drive.status":
        stats = get_drive_dashboard_stats()
        stats["desktop"] = get_desktop_integration_status()
        stats["sync"] = stats["desktop"]  # backward-compatible UI alias
        stats["virtual_drive"] = get_virtual_drive_status()
        return stats

    if action == "drive.config_get":
        return load_drive_config().model_dump()

    if action == "drive.config_update":
        return update_drive_config(params.get("updates") or {}).model_dump()

    if action == "drive.allocate":
        return allocate_drive_storage(
            target_path=params.get("target_path"),
            target_gb=float(params.get("target_gb", 15.0)),
        )

    if action == "drive.drives":
        cfg = load_drive_config()
        return list_physical_drives(cfg.allocation_target_gb)

    if action == "drive.index":
        return index_drive()

    if action == "drive.verify":
        return verify_drive_integrity()

    if action == "drive.files":
        return list_drive_entries(
            rel_path=params.get("rel_path", ""),
            search=params.get("search", ""),
            category=params.get("category", "all"),
            sort_by=params.get("sort_by", "name"),
            sort_dir=params.get("sort_dir", "asc"),
        )

    if action == "drive.properties":
        return get_drive_entry_properties(params["rel_path"])

    if action == "drive.preview":
        return preview_drive_file(params["rel_path"])

    if action == "drive.mkdir":
        return create_drive_folder(params["rel_path"])

    if action == "drive.create_file":
        return create_drive_file(
            params["rel_path"],
            content=params.get("content", ""),
            overwrite=bool(params.get("overwrite", False)),
        )

    if action == "drive.upload":
        raw = base64.b64decode(params["content_base64"])
        return upload_drive_file(
            params["rel_path"],
            raw,
            overwrite=bool(params.get("overwrite", False)),
        )

    if action == "drive.download":
        name, data = download_drive_file(params["rel_path"])
        return {"name": name, "content_base64": base64.b64encode(data).decode("ascii")}

    if action == "drive.rename":
        return rename_drive_entry(params["rel_path"], params["new_name"])

    if action == "drive.copy":
        return copy_drive_entries(
            params["items"],
            params.get("dest_dir_rel", ""),
            overwrite=bool(params.get("overwrite", False)),
        )

    if action == "drive.move":
        return move_drive_entries(
            params["items"],
            params.get("dest_dir_rel", ""),
            overwrite=bool(params.get("overwrite", False)),
        )

    if action == "drive.delete":
        return delete_drive_entries(
            params["items"],
            confirmed=bool(params.get("confirmed", False)),
            permanent=bool(params.get("permanent", False)),
        )

    if action == "drive.sync_once":
        return sync_once()

    if action == "drive.sync_pause":
        return pause_sync()

    if action == "drive.sync_resume":
        return resume_sync()

    if action == "drive.desktop_enable":
        return enable_desktop_integration()

    if action == "drive.desktop_disable":
        return disable_desktop_integration()

    if action == "drive.desktop_status":
        return get_desktop_integration_status()

    if action == "drive.check":
        return run_drive_diagnostics()

    if action == "drive.recover":
        return recover_drive_on_startup()

    if action == "drive.startup":
        return set_windows_startup(
            enable=bool(params.get("enable", False)),
            confirmed=bool(params.get("confirmed", False)),
        )

    if action == "drive.operations":
        return list_drive_operations(limit=int(params.get("limit", 100)))

    if action == "drive.virtual_mount":
        return mount_virtual_drive(
            params.get("letter"),
            allow_subst_fallback=params.get("allow_subst_fallback"),
        )

    if action == "drive.virtual_unmount":
        return unmount_virtual_drive(params.get("letter"))

    if action == "drive.backups_list":
        return list_drive_backups()

    if action == "drive.backup_create":
        return backup_drive(notes=params.get("notes"))

    if action == "drive.backup_restore":
        return restore_drive_backup(
            params["id"],
            target_path=params.get("target_path"),
            overwrite=bool(params.get("overwrite", False)),
            confirmed=bool(params.get("confirmed", False)),
        )

    if action == "fs.browse_local":
        # Safe directory picker helper for selecting an existing website folder on Windows
        raw_path = params.get("path")
        if not raw_path:
            # Return Windows drive roots + User Home
            home = Path.home()
            drives: list[dict[str, Any]] = []
            for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
                dp = Path(f"{letter}:\\")
                if dp.exists():
                    drives.append({"name": f"{letter}:\\", "path": str(dp), "is_dir": True})
            return {"current_path": str(home), "parent_path": str(home.parent), "roots": drives, "entries": _list_dirs(home)}
        target = Path(raw_path).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            raise FileNotFoundError(f"Directory does not exist: {target}")
        return {
            "current_path": str(target),
            "parent_path": str(target.parent) if target.parent != target else None,
            "entries": _list_dirs(target),
        }

    raise ValueError(f"Unknown bridge action: {action}")


def _list_dirs(directory: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        for child in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
            try:
                if child.is_dir() and not child.name.startswith("$"):
                    has_pkg = (child / "package.json").exists() or (child / "index.html").exists() or (child / "requirements.txt").exists() or (child / "manage.py").exists()
                    items.append({"name": child.name, "path": str(child), "is_project_hint": has_pkg})
            except OSError:
                continue
    except OSError:
        pass
    return items[:200]


def _dispatch_payload(action: str, params: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    try:
        data = _handle_action(action, params)
        return 0, {"ok": True, "data": _serialize(data)}
    except PermissionError as exc:
        return 1, {"ok": False, "status": 403, "error": str(exc)}
    except FileNotFoundError as exc:
        return 1, {"ok": False, "status": 404, "error": str(exc)}
    except FileExistsError as exc:
        return 1, {"ok": False, "status": 409, "error": str(exc)}
    except KeyError as exc:
        return 1, {"ok": False, "status": 404, "error": str(exc)}
    except QuotaExceededError as exc:
        return 1, {"ok": False, "status": 400, "error": str(exc)}
    except ValueError as exc:
        return 1, {"ok": False, "status": 400, "error": str(exc)}
    except Exception as exc:
        return 1, {"ok": False, "status": 500, "error": str(exc)}


def _run_server_loop() -> int:
    """Persistent JSON-lines worker mode to eliminate per-request Python cold-start overhead."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id: Any = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            action = str(req.get("action") or "")
            params = req.get("params") or {}
            if not action:
                payload: dict[str, Any] = {"ok": False, "status": 400, "error": "Missing bridge action."}
            else:
                _, payload = _dispatch_payload(action, params)
        except Exception as exc:
            payload = {"ok": False, "status": 400, "error": f"Invalid bridge request: {exc}"}
        sys.stdout.write(json.dumps({"id": req_id, "type": "result", "payload": payload}, default=str) + "\n")
        sys.stdout.flush()
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        _emit("result", {"ok": False, "error": "Missing bridge action argument."})
        return 2
    if sys.argv[1] == "--server":
        return _run_server_loop()
    action = sys.argv[1]
    raw_input = sys.stdin.read().strip()
    params: dict[str, Any] = json.loads(raw_input) if raw_input else {}
    code, payload = _dispatch_payload(action, params)
    _emit("result", payload)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
