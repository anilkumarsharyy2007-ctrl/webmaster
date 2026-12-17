"""Two-way synchronization engine between WEBMASTER DRIVE and Windows Desktop\\WEBMASTER DRIVE."""

from __future__ import annotations

import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from webmaster_core.db import new_id
from webmaster_core.drive_config import load_drive_config, update_drive_config
from webmaster_core.drive_db import get_drive_connection, record_drive_operation
from webmaster_core.drive_engine import _INTERNAL_DRIVE_DIRS, _safe_walk_drive, index_drive, is_drive_connected
from webmaster_core.models import utc_now_iso

_SYNC_LOCK = threading.Lock()


def _snapshot_tree(root: Path) -> dict[str, dict[str, Any]]:
    """Build a map of relative_path -> metadata dict for `root`."""
    if not root.exists():
        return {}
    result: dict[str, dict[str, Any]] = {}
    for item in _safe_walk_drive(root):
        if ".conflict-" in item["name"]:
            # Sync conflict copies normally so both locations stay consistent,
            # unless we want to avoid re-conflicting them (handled by baseline).
            pass
        result[item["relative_path"]] = item
    return result


def _copy_preserving_timestamps(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _archive_to_recycle(root: Path, target: Path) -> None:
    recycle = root / ".wm_recycle"
    recycle.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_dest = recycle / f"{stamp}_{target.name}"
    if target.is_dir():
        shutil.copytree(target, backup_dest, dirs_exist_ok=True)
        shutil.rmtree(target)
    else:
        shutil.copy2(target, backup_dest)
        target.unlink()


def sync_once(home_dir: Path | None = None) -> dict[str, Any]:
    """Perform one deterministic two-way sync pass between Primary Drive and Desktop folder."""
    with _SYNC_LOCK:
        cfg = load_drive_config(home_dir)
        if not cfg.sync_enabled:
            return {"ok": True, "status": "disabled", "changes": []}
        if cfg.sync_paused:
            return {"ok": True, "status": "paused", "changes": []}

        primary_root = Path(cfg.primary_path)
        desktop_root = Path(cfg.desktop_sync_path)

        # Handle disconnected external/primary drive safely: NEVER delete Desktop files!
        if not is_drive_connected(cfg.primary_path) or not primary_root.exists():
            return {
                "ok": False,
                "status": "disconnected",
                "error": f"Primary drive '{cfg.primary_path}' is disconnected or missing. Sync paused safely.",
                "changes": [],
            }

        desktop_root.mkdir(parents=True, exist_ok=True)
        (primary_root / ".wm_recycle").mkdir(parents=True, exist_ok=True)

        p_snap = _snapshot_tree(primary_root)
        d_snap = _snapshot_tree(desktop_root)

        with get_drive_connection(home_dir) as conn:
            base_rows = conn.execute("SELECT * FROM drive_sync_state").fetchall()
            baseline: dict[str, dict[str, Any]] = {r["relative_path"]: dict(r) for r in base_rows}

        changes: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        handled_paths: set[str] = set()

        # 1. Detect renames on Primary (missing in p_snap, new in p_snap with same hash)
        p_missing = [rel for rel, b in baseline.items() if not b["is_dir"] and rel not in p_snap and rel in d_snap]
        p_added = [rel for rel, meta in p_snap.items() if not meta["is_dir"] and rel not in baseline and rel not in d_snap]
        for old_rel in p_missing:
            old_hash = baseline[old_rel]["primary_hash"]
            match_new = next((nr for nr in p_added if p_snap[nr]["sha256"] == old_hash), None)
            if match_new and (desktop_root / old_rel).exists():
                dst_d = desktop_root / match_new
                dst_d.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(desktop_root / old_rel), str(dst_d))
                d_snap = _snapshot_tree(desktop_root)
                handled_paths.update({old_rel, match_new})
                p_added.remove(match_new)
                changes.append({"action": "rename_to_desktop", "from": old_rel, "to": match_new})

        # 2. Detect renames on Desktop (missing in d_snap, new in d_snap with same hash)
        d_missing = [
            rel for rel, b in baseline.items() if not b["is_dir"] and rel not in d_snap and rel in p_snap and rel not in handled_paths
        ]
        d_added = [rel for rel, meta in d_snap.items() if not meta["is_dir"] and rel not in baseline and rel not in p_snap]
        for old_rel in d_missing:
            old_hash = baseline[old_rel]["desktop_hash"]
            match_new = next((nr for nr in d_added if d_snap[nr]["sha256"] == old_hash), None)
            if match_new and (primary_root / old_rel).exists():
                dst_p = primary_root / match_new
                dst_p.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(primary_root / old_rel), str(dst_p))
                p_snap = _snapshot_tree(primary_root)
                handled_paths.update({old_rel, match_new})
                d_added.remove(match_new)
                changes.append({"action": "rename_to_primary", "from": old_rel, "to": match_new})

        # 3. Reconcile directories first (sorted by depth ascending)
        all_dirs = sorted(
            {r for r, m in p_snap.items() if m["is_dir"]}
            | {r for r, m in d_snap.items() if m["is_dir"]}
            | {r for r, b in baseline.items() if b["is_dir"]},
            key=lambda p: p.count("/"),
        )
        for rel in all_dirs:
            in_p = rel in p_snap and p_snap[rel]["is_dir"]
            in_d = rel in d_snap and d_snap[rel]["is_dir"]
            in_b = rel in baseline and bool(baseline[rel]["is_dir"])

            if in_p and not in_d:
                if not in_b:
                    (desktop_root / rel).mkdir(parents=True, exist_ok=True)
                    changes.append({"action": "mkdir_desktop", "path": rel})
                else:
                    # Deleted on Desktop -> archive & remove from Primary
                    _archive_to_recycle(primary_root, primary_root / rel)
                    changes.append({"action": "rmdir_primary_from_desktop", "path": rel})
            elif in_d and not in_p:
                if not in_b:
                    (primary_root / rel).mkdir(parents=True, exist_ok=True)
                    changes.append({"action": "mkdir_primary", "path": rel})
                else:
                    # Deleted on Primary -> archive & remove from Desktop
                    _archive_to_recycle(primary_root, desktop_root / rel)
                    changes.append({"action": "rmdir_desktop_from_primary", "path": rel})

        # Refresh snapshots after dir sync
        p_snap = _snapshot_tree(primary_root)
        d_snap = _snapshot_tree(desktop_root)

        # 4. Reconcile files (3-way merge)
        all_files = sorted(
            {r for r, m in p_snap.items() if not m["is_dir"]}
            | {r for r, m in d_snap.items() if not m["is_dir"]}
            | {r for r, b in baseline.items() if not b["is_dir"]}
        )
        for rel in all_files:
            if rel in handled_paths:
                continue
            p_meta = p_snap.get(rel)
            d_meta = d_snap.get(rel)
            b_meta = baseline.get(rel)

            p_file = primary_root / rel
            d_file = desktop_root / rel

            if p_meta and not d_meta:
                if not b_meta:
                    _copy_preserving_timestamps(p_file, d_file)
                    changes.append({"action": "copy_to_desktop", "path": rel})
                else:
                    # Deleted on Desktop: check if Primary modified after last sync
                    p_changed = p_meta["sha256"] != b_meta["primary_hash"]
                    if p_changed:
                        _copy_preserving_timestamps(p_file, d_file)
                        changes.append({"action": "restore_modified_to_desktop", "path": rel})
                    else:
                        _archive_to_recycle(primary_root, p_file)
                        changes.append({"action": "delete_primary_from_desktop", "path": rel})

            elif d_meta and not p_meta:
                if not b_meta:
                    _copy_preserving_timestamps(d_file, p_file)
                    changes.append({"action": "copy_to_primary", "path": rel})
                else:
                    d_changed = d_meta["sha256"] != b_meta["desktop_hash"]
                    if d_changed:
                        _copy_preserving_timestamps(d_file, p_file)
                        changes.append({"action": "restore_modified_to_primary", "path": rel})
                    else:
                        _archive_to_recycle(primary_root, d_file)
                        changes.append({"action": "delete_desktop_from_primary", "path": rel})

            elif p_meta and d_meta:
                if p_meta["sha256"] == d_meta["sha256"]:
                    continue  # Already identical

                p_changed = (not b_meta) or (p_meta["sha256"] != b_meta["primary_hash"])
                d_changed = (not b_meta) or (d_meta["sha256"] != b_meta["desktop_hash"])

                if p_changed and not d_changed:
                    _copy_preserving_timestamps(p_file, d_file)
                    changes.append({"action": "update_desktop", "path": rel})
                elif d_changed and not p_changed:
                    _copy_preserving_timestamps(d_file, p_file)
                    changes.append({"action": "update_primary", "path": rel})
                else:
                    # BOTH modified differently -> Conflict! Preserve both files.
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                    rel_p = Path(rel)
                    conflict_name = f"{rel_p.stem}.conflict-desktop-{stamp}{rel_p.suffix}"
                    conflict_rel = str((rel_p.parent / conflict_name)).replace("\\", "/").lstrip("./")
                    _copy_preserving_timestamps(d_file, primary_root / conflict_rel)
                    _copy_preserving_timestamps(d_file, desktop_root / conflict_rel)
                    _copy_preserving_timestamps(p_file, d_file)

                    cid = new_id("cnf")
                    conflicts.append(
                        {
                            "id": cid,
                            "relative_path": rel,
                            "conflict_copy_path": conflict_rel,
                            "reason": "Both Primary Drive and Desktop copies modified independently.",
                        }
                    )
                    with get_drive_connection(home_dir) as conn:
                        conn.execute(
                            """
                            INSERT INTO drive_conflicts (id, relative_path, conflict_copy_path, reason, resolved, detected_at)
                            VALUES (?, ?, ?, ?, 0, ?)
                            """,
                            (cid, rel, conflict_rel, "Both sides modified independently.", utc_now_iso()),
                        )
                    changes.append({"action": "conflict_preserved", "path": rel, "conflict_copy": conflict_rel})

        # 5. Persist new exact baseline state from final disk trees
        final_p = _snapshot_tree(primary_root)
        final_d = _snapshot_tree(desktop_root)
        now = utc_now_iso()
        with get_drive_connection(home_dir) as conn:
            conn.execute("DELETE FROM drive_sync_state")
            common = set(final_p.keys()) & set(final_d.keys())
            for rel in sorted(common):
                pm = final_p[rel]
                dm = final_d[rel]
                conn.execute(
                    """
                    INSERT INTO drive_sync_state (
                        relative_path, is_dir,
                        primary_mtime_ns, primary_size, primary_hash,
                        desktop_mtime_ns, desktop_size, desktop_hash,
                        last_synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rel,
                        1 if pm["is_dir"] else 0,
                        pm["mtime_ns"],
                        pm["size_bytes"],
                        pm["sha256"],
                        dm["mtime_ns"],
                        dm["size_bytes"],
                        dm["sha256"],
                        now,
                    ),
                )

        if changes:
            record_drive_operation(
                "sync",
                details={"change_count": len(changes), "conflict_count": len(conflicts)},
                home_dir=home_dir,
            )
            index_drive(home_dir)

        return {
            "ok": True,
            "status": "synced",
            "synced_at": now,
            "primary_path": str(primary_root),
            "desktop_sync_path": str(desktop_root),
            "changes": changes,
            "conflicts": conflicts,
        }


def pause_sync(home_dir: Path | None = None) -> dict[str, Any]:
    cfg = update_drive_config({"sync_paused": True}, home_dir=home_dir)
    record_drive_operation("sync.pause", home_dir=home_dir)
    return {"sync_paused": cfg.sync_paused}


def resume_sync(home_dir: Path | None = None) -> dict[str, Any]:
    cfg = update_drive_config({"sync_paused": False, "sync_enabled": True}, home_dir=home_dir)
    record_drive_operation("sync.resume", home_dir=home_dir)
    res = sync_once(home_dir)
    return {"sync_paused": cfg.sync_paused, "sync_result": res}


def list_conflicts(include_resolved: bool = False, home_dir: Path | None = None) -> list[dict[str, Any]]:
    with get_drive_connection(home_dir) as conn:
        if include_resolved:
            rows = conn.execute("SELECT * FROM drive_conflicts ORDER BY detected_at DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM drive_conflicts WHERE resolved = 0 ORDER BY detected_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]


def resolve_conflict(conflict_id: str, home_dir: Path | None = None) -> dict[str, Any]:
    with get_drive_connection(home_dir) as conn:
        conn.execute("UPDATE drive_conflicts SET resolved = 1 WHERE id = ?", (conflict_id,))
    return {"resolved": True, "id": conflict_id}


def get_sync_status(home_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_drive_config(home_dir)
    primary_ok = is_drive_connected(cfg.primary_path) and Path(cfg.primary_path).exists()
    desktop_ok = Path(cfg.desktop_sync_path).exists()
    with get_drive_connection(home_dir) as conn:
        synced_count = conn.execute("SELECT COUNT(*) FROM drive_sync_state").fetchone()[0]
        last_row = conn.execute("SELECT MAX(last_synced_at) AS ts FROM drive_sync_state").fetchone()
    open_conflicts = list_conflicts(include_resolved=False, home_dir=home_dir)

    state = "active"
    if not cfg.sync_enabled:
        state = "disabled"
    elif cfg.sync_paused:
        state = "paused"
    elif not primary_ok:
        state = "disconnected"

    return {
        "state": state,
        "sync_enabled": cfg.sync_enabled,
        "sync_paused": cfg.sync_paused,
        "primary_path": cfg.primary_path,
        "primary_connected": primary_ok,
        "desktop_sync_path": cfg.desktop_sync_path,
        "desktop_exists": desktop_ok,
        "synced_entries": int(synced_count),
        "last_synced_at": last_row["ts"] if last_row else None,
        "open_conflicts": open_conflicts,
    }


def watch_sync_loop(stop_event: threading.Event, home_dir: Path | None = None) -> None:
    """Background sync worker honoring configurable interval and pause state."""
    while not stop_event.is_set():
        cfg = load_drive_config(home_dir)
        if cfg.sync_enabled and not cfg.sync_paused:
            try:
                sync_once(home_dir)
            except Exception:
                pass
        stop_event.wait(max(1.0, float(cfg.sync_interval_seconds)))
