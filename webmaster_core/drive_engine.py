"""WEBMASTER DRIVE physical storage, 15GB quota engine, atomic file manager, and backups."""

from __future__ import annotations

import base64
import json
import os
import platform
import shutil
import tempfile
import zipfile
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from webmaster_core.db import new_id
from webmaster_core.drive_config import (
    DriveConfig,
    assert_not_system_folder,
    load_drive_config,
    save_drive_config,
    update_drive_config,
)
from webmaster_core.drive_db import get_drive_connection, record_drive_operation
from webmaster_core.models import utc_now_iso
from webmaster_core.registry import compute_dir_size
from webmaster_core.security import (
    SecurityError,
    resolve_within_root,
    safe_extract_zip,
    sha256_file,
    validate_safe_name,
)

_INTERNAL_DRIVE_DIRS = {".wm_recycle", ".wm_drive_meta", ".wm_backups"}

_CATEGORY_EXTS: dict[str, set[str]] = {
    "documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".csv", ".xlsx", ".xls", ".ppt", ".pptx"},
    "images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico"},
    "videos": {".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv"},
    "audio": {".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a"},
    "code": {".py", ".ts", ".tsx", ".js", ".jsx", ".html", ".css", ".json", ".yaml", ".yml", ".toml", ".sql", ".sh", ".bat", ".ps1"},
    "archives": {".zip", ".tar", ".gz", ".7z", ".rar", ".bz2"},
}

_TEXT_PREVIEW_EXTS = _CATEGORY_EXTS["code"] | {".txt", ".md", ".csv", ".log", ".env", ".xml", ".ini", ".cfg"}
_IMAGE_PREVIEW_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}


class QuotaExceededError(OSError):
    """Raised when a write would exceed the configured WEBMASTER DRIVE quota or physical disk space."""


def classify_category(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    for cat, exts in _CATEGORY_EXTS.items():
        if ext in exts:
            return cat
    return "other"


class CloudStorageAdapter(ABC):
    name: str = "base"

    @abstractmethod
    def status(self) -> dict[str, Any]:
        """Return adapter readiness and required credential hints."""


class S3CloudAdapter(CloudStorageAdapter):
    name = "s3"

    def status(self) -> dict[str, Any]:
        configured = bool(os.environ.get("AWS_ACCESS_KEY_ID") and os.environ.get("AWS_SECRET_ACCESS_KEY"))
        return {"adapter": self.name, "configured": configured, "env_vars": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "WEBMASTER_S3_BUCKET"]}


class GoogleDriveCloudAdapter(CloudStorageAdapter):
    name = "gdrive"

    def status(self) -> dict[str, Any]:
        configured = bool(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"))
        return {"adapter": self.name, "configured": configured, "env_vars": ["GOOGLE_APPLICATION_CREDENTIALS"]}


class WebDavCloudAdapter(CloudStorageAdapter):
    name = "webdav"

    def status(self) -> dict[str, Any]:
        configured = bool(os.environ.get("WEBMASTER_WEBDAV_URL"))
        return {"adapter": self.name, "configured": configured, "env_vars": ["WEBMASTER_WEBDAV_URL", "WEBMASTER_WEBDAV_USER", "WEBMASTER_WEBDAV_PASS"]}


CLOUD_ADAPTERS: dict[str, CloudStorageAdapter] = {
    "s3": S3CloudAdapter(),
    "gdrive": GoogleDriveCloudAdapter(),
    "webdav": WebDavCloudAdapter(),
}


def list_physical_drives(min_target_gb: float = 15.0) -> list[dict[str, Any]]:
    """Detect connected local/external Windows drives and actual free capacity."""
    min_bytes = int(min_target_gb * (1024**3))
    drives: list[dict[str, Any]] = []

    if platform.system() == "Windows":
        import ctypes

        drive_type_names = {
            2: "external_removable",
            3: "fixed_hdd_ssd",
            4: "network",
            5: "cdrom",
            6: "ramdisk",
        }
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            letter = chr(ord("A") + idx)
            root = f"{letter}:\\"
            dtype = ctypes.windll.kernel32.GetDriveTypeW(root)
            # Skip unknown (0), unmounted (1), network shares (4, can stall offline), and CD/DVD (5)
            if dtype in (0, 1, 4, 5):
                continue
            try:
                usage = shutil.disk_usage(root)
            except OSError:
                continue
            drives.append(
                {
                    "letter": f"{letter}:",
                    "root": root,
                    "type": drive_type_names.get(dtype, "other"),
                    "is_external": dtype == 2,
                    "total_bytes": usage.total,
                    "used_bytes": usage.used,
                    "free_bytes": usage.free,
                    "meets_target": usage.free >= min_bytes,
                }
            )
    else:
        usage = shutil.disk_usage("/")
        drives.append(
            {
                "letter": "/",
                "root": "/",
                "type": "fixed_hdd_ssd",
                "is_external": False,
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "meets_target": usage.free >= min_bytes,
            }
        )
    return drives


def _existing_probe_dir(target: Path) -> Path:
    probe = target
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return probe


def is_drive_connected(path_str: str | None) -> bool:
    if not path_str:
        return False
    p = Path(path_str)
    anchor = Path(p.anchor) if p.anchor else p
    return anchor.exists()


def _assert_primary_ready(cfg: DriveConfig) -> Path:
    primary = assert_not_system_folder(cfg.primary_path)
    if not is_drive_connected(str(primary)):
        raise FileNotFoundError(f"Physical storage drive is disconnected or unreachable: {primary}")
    primary.mkdir(parents=True, exist_ok=True)
    (primary / "Desktop").mkdir(exist_ok=True)
    (primary / ".wm_drive_meta").mkdir(exist_ok=True)
    (primary / ".wm_recycle").mkdir(exist_ok=True)
    (primary / ".wm_backups").mkdir(exist_ok=True)
    return primary


def atomic_write_bytes(target: Path, data: bytes) -> None:
    """Write bytes atomically using a staging temp file in the target directory + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".wm_tmp_", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp_path), str(target))
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


_SCAN_CACHE: dict[str, tuple[float, Any]] = {}


def _invalidate_drive_scan_cache() -> None:
    _SCAN_CACHE.clear()


def compute_user_used_bytes(root: Path) -> int:
    """Compute actual bytes used by user files in WEBMASTER DRIVE (excluding internal backups/recycle)."""
    if not root.exists():
        return 0
    total = 0
    stack = [str(root)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    name = entry.name
                    if name in _INTERNAL_DRIVE_DIRS or name.startswith(".wm_tmp_"):
                        continue
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def enforce_write_quota(
    additional_bytes: int,
    replacing_bytes: int = 0,
    home_dir: Path | None = None,
) -> None:
    """Enforce logical storage quota and physical disk free space before writing."""
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    quota_bytes = int(cfg.allocation_target_gb * (1024**3))
    used_bytes = compute_user_used_bytes(root)
    net_delta = max(0, additional_bytes - replacing_bytes)

    if used_bytes + net_delta > quota_bytes:
        raise QuotaExceededError(
            f"Storage quota exceeded: {used_bytes + net_delta} bytes requested exceeds "
            f"{cfg.allocation_target_gb:.1f} GB quota ({quota_bytes} bytes)."
        )

    probe = _existing_probe_dir(root)
    disk_free = shutil.disk_usage(probe).free
    if disk_free < net_delta:
        raise QuotaExceededError(
            f"Insufficient physical disk space on {probe}: {disk_free} bytes free, {net_delta} bytes required."
        )


def allocate_drive_storage(
    target_path: str | Path | None = None,
    target_gb: float = 15.0,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Initialize physical storage backend and verify logical quota (never preallocating 15GB)."""
    if target_gb < 15.0:
        raise ValueError("Minimum logical storage quota for WEBMASTER DRIVE is 15 GB.")

    cfg = load_drive_config(home_dir)
    raw_target = str(target_path).strip().strip('"').strip("'") if target_path is not None else ""
    if raw_target and not any(sep in raw_target for sep in ("/", "\\", ":")) and raw_target not in {".", ".."}:
        base_parent = Path(cfg.primary_path).expanduser().resolve().parent
        dest = assert_not_system_folder(base_parent / raw_target)
    else:
        dest = assert_not_system_folder(raw_target or cfg.primary_path)

    if not is_drive_connected(str(dest)):
        return {
            "ok": False,
            "error": f"Target drive '{dest.anchor or dest}' is not connected.",
            "target_path": str(dest),
            "target_gb": target_gb,
            "alternative_drives": [d for d in list_physical_drives(target_gb) if d["meets_target"]],
        }

    probe = _existing_probe_dir(dest)
    usage = shutil.disk_usage(probe)
    required_bytes = int(target_gb * (1024**3))
    if usage.free >= required_bytes:
        current_used = 0
        effective_available = usage.free
    else:
        current_used = compute_user_used_bytes(dest) if dest.exists() else 0
        effective_available = usage.free + current_used

    if effective_available < required_bytes:
        alternatives = [
            d
            for d in list_physical_drives(target_gb)
            if d["meets_target"] and d["root"].lower() != str(dest.anchor).lower()
        ]
        record_drive_operation(
            "allocate",
            dest_path=str(dest),
            status="failed",
            details={
                "reason": "insufficient_disk_space",
                "free_bytes": usage.free,
                "required_bytes": required_bytes,
            },
            home_dir=home_dir,
        )
        return {
            "ok": False,
            "error": (
                f"Insufficient physical disk space at {probe}: "
                f"{usage.free / (1024**3):.2f} GB free, {target_gb:.1f} GB quota target requested."
            ),
            "target_path": str(dest),
            "target_gb": target_gb,
            "free_bytes": usage.free,
            "required_bytes": required_bytes,
            "alternative_drives": alternatives,
        }

    # Initialize directory layout without preallocating any 15GB dummy files
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "Desktop").mkdir(exist_ok=True)
    (dest / ".wm_drive_meta").mkdir(exist_ok=True)
    (dest / ".wm_recycle").mkdir(exist_ok=True)
    (dest / ".wm_backups").mkdir(exist_ok=True)

    old_primary = Path(cfg.primary_path).resolve()
    cfg.primary_path = str(dest)
    if str(Path(cfg.backups_dir).resolve()).startswith(str(old_primary)) or not cfg.backups_dir:
        cfg.backups_dir = str((dest / ".wm_backups").resolve())
    cfg.allocation_target_gb = float(target_gb)
    cfg.allocated_verified = True
    cfg.allocated_bytes = required_bytes
    save_drive_config(cfg, home_dir)
    _invalidate_drive_scan_cache()

    record_drive_operation(
        "allocate",
        dest_path=str(dest),
        status="success",
        details={"target_gb": target_gb, "free_bytes": usage.free, "preallocated": False},
        home_dir=home_dir,
    )
    return {
        "ok": True,
        "target_path": str(dest),
        "desktop_folder": str(dest / "Desktop"),
        "target_gb": target_gb,
        "allocated_bytes": required_bytes,
        "physical_free_bytes": usage.free,
        "used_bytes": current_used,
    }


def _safe_walk_drive(root: Path, compute_hashes: bool = False) -> list[dict[str, Any]]:
    """Walk `root` skipping internal metadata folders, temp files, and symlinks."""
    if not root.exists():
        return []
    import time

    root_str = str(root)
    cache_key = f"walk::{root_str}"
    if not compute_hashes:
        cached = _SCAN_CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < 5.0:
            return cached[1]

    items: list[dict[str, Any]] = []
    stack = [root_str]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                dir_entries = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        for entry in dir_entries:
            name = entry.name
            if name in _INTERNAL_DRIVE_DIRS or name.startswith(".wm_tmp_"):
                continue
            try:
                if entry.is_symlink():
                    continue
                is_dir = entry.is_dir(follow_symlinks=False)
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            rel = os.path.relpath(entry.path, root_str).replace("\\", "/")
            if is_dir:
                stack.append(entry.path)
                items.append(
                    {
                        "relative_path": rel,
                        "name": name,
                        "is_dir": True,
                        "size_bytes": 0,
                        "sha256": None,
                        "mtime_ns": st.st_mtime_ns,
                        "category": "folder",
                    }
                )
            else:
                items.append(
                    {
                        "relative_path": rel,
                        "name": name,
                        "is_dir": False,
                        "size_bytes": st.st_size,
                        "sha256": sha256_file(Path(entry.path)) if compute_hashes else None,
                        "mtime_ns": st.st_mtime_ns,
                        "category": classify_category(name),
                    }
                )
    if not compute_hashes:
        _SCAN_CACHE[cache_key] = (time.monotonic(), items)
    return items


def index_drive(home_dir: Path | None = None) -> dict[str, Any]:
    """Scan WEBMASTER DRIVE and refresh metadata index in webmaster_drive.db (no file contents stored)."""
    cfg = load_drive_config(home_dir)
    if not is_drive_connected(cfg.primary_path):
        return {"ok": False, "disconnected": True, "indexed": 0}
    root = _assert_primary_ready(cfg)
    items = _safe_walk_drive(root, compute_hashes=True)
    now = utc_now_iso()

    with get_drive_connection(home_dir) as conn:
        conn.execute("DELETE FROM drive_files WHERE location_tier = 'primary'")
        for it in items:
            conn.execute(
                """
                INSERT INTO drive_files (
                    relative_path, name, is_dir, size_bytes, sha256,
                    mtime_ns, category, location_tier, indexed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'primary', ?)
                """,
                (
                    it["relative_path"],
                    it["name"],
                    1 if it["is_dir"] else 0,
                    it["size_bytes"],
                    it["sha256"],
                    it["mtime_ns"],
                    it["category"],
                    now,
                ),
            )
    return {"ok": True, "indexed": len(items), "indexed_at": now}


def list_drive_entries(
    rel_path: str = "",
    search: str = "",
    category: str = "all",
    sort_by: str = "name",
    sort_dir: str = "asc",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Browse directory or search/filter/sort inside WEBMASTER DRIVE."""
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    entries: list[dict[str, Any]] = []

    if search.strip() or (category and category != "all"):
        q = search.strip().lower()
        cat = category.lower()
        for item in _safe_walk_drive(root):
            if q and q not in item["name"].lower() and q not in item["relative_path"].lower():
                continue
            if cat != "all" and item["category"] != cat:
                continue
            entries.append(
                {
                    **item,
                    "modified_at": datetime.fromtimestamp(item["mtime_ns"] / 1e9, tz=timezone.utc).isoformat(),
                }
            )
    else:
        target = resolve_within_root(root, rel_path or ".")
        if not target.exists() or not target.is_dir():
            raise FileNotFoundError(f"Drive folder not found: {rel_path or '/'}")
        with os.scandir(target) as it:
            import time

            root_str = str(root)
            for entry in it:
                if entry.name in _INTERNAL_DRIVE_DIRS or entry.name.startswith(".wm_tmp_") or entry.is_symlink():
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                is_dir = entry.is_dir(follow_symlinks=False)
                rel = os.path.relpath(entry.path, root_str).replace("\\", "/")
                if is_dir:
                    dkey = f"dirsize::{entry.path}"
                    cached_sz = _SCAN_CACHE.get(dkey)
                    if cached_sz and (time.monotonic() - cached_sz[0]) < 5.0:
                        size_val = cached_sz[1]
                    else:
                        size_val = compute_user_used_bytes(Path(entry.path))
                        _SCAN_CACHE[dkey] = (time.monotonic(), size_val)
                else:
                    size_val = st.st_size
                entries.append(
                    {
                        "name": entry.name,
                        "relative_path": rel,
                        "is_dir": is_dir,
                        "size_bytes": size_val,
                        "category": "folder" if is_dir else classify_category(entry.name),
                        "mtime_ns": st.st_mtime_ns,
                        "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                    }
                )

    reverse = sort_dir.lower() == "desc"
    if sort_by == "size":
        entries.sort(key=lambda e: (not e["is_dir"], e["size_bytes"]), reverse=reverse)
    elif sort_by == "date":
        entries.sort(key=lambda e: (not e["is_dir"], e["mtime_ns"]), reverse=reverse)
    else:
        entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()), reverse=reverse)

    rel_curr = ""
    if not (search.strip() or (category and category != "all")):
        curr_path = resolve_within_root(root, rel_path or ".")
        rc = str(curr_path.relative_to(root)).replace("\\", "/")
        rel_curr = "" if rc == "." else rc

    return {"root": str(root), "current_path": rel_curr, "entries": entries}


def create_drive_folder(rel_path: str, home_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    target = resolve_within_root(root, rel_path)
    if target.exists():
        raise FileExistsError(f"Folder already exists: {rel_path}")
    target.mkdir(parents=True, exist_ok=False)
    _invalidate_drive_scan_cache()
    rel = str(target.relative_to(root)).replace("\\", "/")
    record_drive_operation("mkdir", dest_path=rel, home_dir=home_dir)
    return {"created": True, "relative_path": rel}


def create_drive_file(
    rel_path: str,
    content: str = "",
    overwrite: bool = False,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    return upload_drive_file(rel_path, content.encode("utf-8"), overwrite=overwrite, home_dir=home_dir)


def upload_drive_file(
    rel_path: str,
    raw_bytes: bytes,
    overwrite: bool = False,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    target = resolve_within_root(root, rel_path)
    if target.exists() and not overwrite:
        raise FileExistsError(f"File already exists: {rel_path}")

    existing_size = target.stat().st_size if (target.exists() and target.is_file()) else 0
    enforce_write_quota(len(raw_bytes), replacing_bytes=existing_size, home_dir=home_dir)

    atomic_write_bytes(target, raw_bytes)
    _invalidate_drive_scan_cache()
    rel = str(target.relative_to(root)).replace("\\", "/")
    record_drive_operation("upload", dest_path=rel, details={"size_bytes": len(raw_bytes)}, home_dir=home_dir)
    return get_drive_entry_properties(rel, home_dir=home_dir)


def download_drive_file(rel_path: str, home_dir: Path | None = None) -> tuple[str, bytes]:
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    target = resolve_within_root(root, rel_path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File not found: {rel_path}")
    return target.name, target.read_bytes()


def preview_drive_file(rel_path: str, home_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    target = resolve_within_root(root, rel_path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"File not found: {rel_path}")
    ext = target.suffix.lower()
    size = target.stat().st_size
    if ext in _IMAGE_PREVIEW_EXTS and size <= 5_242_880:
        mime = "image/svg+xml" if ext == ".svg" else f"image/{ext.lstrip('.').replace('jpg', 'jpeg')}"
        b64 = base64.b64encode(target.read_bytes()).decode("ascii")
        return {"kind": "image", "name": target.name, "mime": mime, "data_url": f"data:{mime};base64,{b64}"}
    if ext in _TEXT_PREVIEW_EXTS or size <= 131_072:
        raw = target.read_bytes()[:131_072]
        try:
            text = raw.decode("utf-8")
            return {"kind": "text", "name": target.name, "truncated": size > 131_072, "text": text}
        except UnicodeDecodeError:
            pass
    return {"kind": "binary", "name": target.name, "size_bytes": size, "message": "Preview not available for binary file."}


def get_drive_entry_properties(rel_path: str, home_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    target = resolve_within_root(root, rel_path)
    if not target.exists():
        raise FileNotFoundError(f"Entry not found: {rel_path}")
    st = target.stat(follow_symlinks=False)
    is_dir = target.is_dir()
    rel = str(target.relative_to(root)).replace("\\", "/")
    return {
        "name": target.name,
        "relative_path": rel,
        "absolute_path": str(target),
        "is_dir": is_dir,
        "category": "folder" if is_dir else classify_category(target.name),
        "size_bytes": compute_user_used_bytes(target) if is_dir else st.st_size,
        "sha256": None if is_dir else sha256_file(target),
        "created_at": datetime.fromtimestamp(st.st_ctime, tz=timezone.utc).isoformat(),
        "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
    }


def rename_drive_entry(rel_path: str, new_name: str, home_dir: Path | None = None) -> dict[str, Any]:
    safe_new = validate_safe_name(new_name, "filename")
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    src = resolve_within_root(root, rel_path)
    if not src.exists():
        raise FileNotFoundError(f"Entry not found: {rel_path}")
    if src.name in _INTERNAL_DRIVE_DIRS or src == root / "Desktop":
        raise SecurityError(f"Cannot rename protected Drive folder: {src.name}")
    dst = resolve_within_root(root, src.parent / safe_new)
    if dst.exists():
        raise FileExistsError(f"Destination already exists: {dst.name}")
    src.rename(dst)
    _invalidate_drive_scan_cache()
    new_rel = str(dst.relative_to(root)).replace("\\", "/")
    record_drive_operation("rename", source_path=rel_path, dest_path=new_rel, home_dir=home_dir)
    return get_drive_entry_properties(new_rel, home_dir=home_dir)


def copy_drive_entries(
    items: list[str],
    dest_dir_rel: str,
    overwrite: bool = False,
    home_dir: Path | None = None,
) -> list[dict[str, Any]]:
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    dest_dir = resolve_within_root(root, dest_dir_rel or ".")
    dest_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for rel in items:
        src = resolve_within_root(root, rel)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {rel}")
        src_size = compute_user_used_bytes(src) if src.is_dir() else src.stat().st_size
        enforce_write_quota(src_size, home_dir=home_dir)

        dst = resolve_within_root(root, dest_dir / src.name)
        if dst == src:
            dst = resolve_within_root(root, dest_dir / f"{src.stem}_copy{src.suffix}")
        if dst.exists() and not overwrite:
            raise FileExistsError(f"Destination exists: {dst.name}")
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=overwrite, symlinks=False)
        else:
            shutil.copy2(src, dst)
        new_rel = str(dst.relative_to(root)).replace("\\", "/")
        record_drive_operation("copy", source_path=rel, dest_path=new_rel, home_dir=home_dir)
        results.append(get_drive_entry_properties(new_rel, home_dir=home_dir))
    _invalidate_drive_scan_cache()
    return results


def move_drive_entries(
    items: list[str],
    dest_dir_rel: str,
    overwrite: bool = False,
    home_dir: Path | None = None,
) -> list[dict[str, Any]]:
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    dest_dir = resolve_within_root(root, dest_dir_rel or ".")
    dest_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for rel in items:
        src = resolve_within_root(root, rel)
        if not src.exists():
            raise FileNotFoundError(f"Source not found: {rel}")
        if src == root / "Desktop":
            raise SecurityError("Cannot move the shared Desktop folder.")
        dst = resolve_within_root(root, dest_dir / src.name)
        if dst.exists() and not overwrite:
            raise FileExistsError(f"Destination exists: {dst.name}")
        shutil.move(str(src), str(dst))
        new_rel = str(dst.relative_to(root)).replace("\\", "/")
        record_drive_operation("move", source_path=rel, dest_path=new_rel, home_dir=home_dir)
        results.append(get_drive_entry_properties(new_rel, home_dir=home_dir))
    _invalidate_drive_scan_cache()
    return results


def delete_drive_entries(
    items: list[str],
    confirmed: bool = False,
    permanent: bool = False,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    if not confirmed:
        raise PermissionError("Explicit user confirmation is required before deleting Drive files.")
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)

    if permanent and cfg.auto_backup:
        try:
            backup_drive(notes=f"Pre-delete safety snapshot ({', '.join(items[:3])})", home_dir=home_dir)
        except Exception:
            pass

    recycle_dir = root / ".wm_recycle"
    recycle_dir.mkdir(exist_ok=True)
    deleted: list[str] = []

    for rel in items:
        target = resolve_within_root(root, rel)
        if target == root or target == root / "Desktop" or target.name in _INTERNAL_DRIVE_DIRS:
            raise SecurityError("Cannot delete Drive root, shared Desktop folder, or internal metadata folder.")
        if not target.exists():
            raise FileNotFoundError(f"Target not found: {rel}")
        if permanent:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            trash_dest = recycle_dir / f"{stamp}_{target.name}"
            shutil.move(str(target), str(trash_dest))
        deleted.append(rel)
        record_drive_operation("delete", source_path=rel, details={"permanent": permanent}, home_dir=home_dir)
    _invalidate_drive_scan_cache()

    return {"deleted": deleted, "permanent": permanent}


def backup_drive(notes: str | None = None, home_dir: Path | None = None) -> dict[str, Any]:
    """Create a verified ZIP backup of WEBMASTER DRIVE."""
    cfg = load_drive_config(home_dir)
    root = _assert_primary_ready(cfg)
    backups_dir = Path(cfg.backups_dir)
    backups_dir.mkdir(parents=True, exist_ok=True)

    bkp_id = new_id("dbk")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    archive_path = (backups_dir / f"webmaster_drive_{stamp}_{bkp_id}.zip").resolve()

    hashes: dict[str, str] = {}
    file_count = 0
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in _safe_walk_drive(root):
            if item["is_dir"]:
                continue
            full_f = root / item["relative_path"]
            zf.write(full_f, arcname=item["relative_path"])
            hashes[item["relative_path"]] = item["sha256"]
            file_count += 1
        manifest = {
            "backup_id": bkp_id,
            "created_at": utc_now_iso(),
            "primary_path": str(root),
            "file_count": file_count,
            "files": hashes,
            "notes": notes,
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))

    sha = sha256_file(archive_path)
    sz = archive_path.stat().st_size
    now = utc_now_iso()
    with get_drive_connection(home_dir) as conn:
        conn.execute(
            """
            INSERT INTO drive_backups (id, archive_path, manifest_sha256, size_bytes, file_count, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (bkp_id, str(archive_path), sha, sz, file_count, notes, now),
        )
    record_drive_operation("backup", dest_path=str(archive_path), details={"file_count": file_count}, home_dir=home_dir)
    return {
        "id": bkp_id,
        "archive_path": str(archive_path),
        "manifest_sha256": sha,
        "size_bytes": sz,
        "file_count": file_count,
        "notes": notes,
        "created_at": now,
    }


def list_drive_backups(home_dir: Path | None = None) -> list[dict[str, Any]]:
    with get_drive_connection(home_dir) as conn:
        rows = conn.execute("SELECT * FROM drive_backups ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]


def restore_drive_backup(
    backup_id: str,
    target_path: str | Path | None = None,
    overwrite: bool = False,
    confirmed: bool = False,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    if not confirmed:
        raise PermissionError("Explicit confirmation is required before restoring a Drive backup.")
    with get_drive_connection(home_dir) as conn:
        row = conn.execute("SELECT * FROM drive_backups WHERE id = ?", (backup_id,)).fetchone()
    if not row:
        raise KeyError(f"Drive backup not found: {backup_id}")

    archive = Path(row["archive_path"])
    if not archive.exists():
        raise FileNotFoundError(f"Backup archive missing: {archive}")
    if sha256_file(archive) != row["manifest_sha256"]:
        raise RuntimeError("Backup archive integrity check failed (SHA-256 mismatch).")

    cfg = load_drive_config(home_dir)
    raw_target = str(target_path).strip().strip('"').strip("'") if target_path is not None else ""
    if raw_target and not any(sep in raw_target for sep in ("/", "\\", ":")) and raw_target not in {".", ".."}:
        base_parent = Path(cfg.primary_path).expanduser().resolve().parent
        dest = assert_not_system_folder(base_parent / raw_target)
    else:
        dest = assert_not_system_folder(raw_target or cfg.primary_path)
    if dest.exists():
        has_user_files = any(
            p.name not in _INTERNAL_DRIVE_DIRS and p.name != "Desktop"
            for p in dest.iterdir()
        ) or ((dest / "Desktop").exists() and any((dest / "Desktop").iterdir()))
        if has_user_files and not overwrite:
            raise FileExistsError(f"Restore destination '{dest}' is not empty; pass overwrite=True to replace.")
        if has_user_files and overwrite and cfg.auto_backup:
            try:
                backup_drive(notes=f"Pre-restore safety snapshot before {backup_id}", home_dir=home_dir)
            except Exception:
                pass

    with tempfile.TemporaryDirectory() as tmpdir:
        stage = Path(tmpdir)
        safe_extract_zip(archive, stage)
        manifest_file = stage / "manifest.json"
        if manifest_file.exists():
            manifest_file.unlink()
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copytree(stage, dest, dirs_exist_ok=True)

    _invalidate_drive_scan_cache()
    record_drive_operation("restore", source_path=str(archive), dest_path=str(dest), home_dir=home_dir)
    return {"restored": True, "backup_id": backup_id, "target_path": str(dest)}


def verify_drive_integrity(home_dir: Path | None = None) -> dict[str, Any]:
    """Compare files on disk against indexed SHA-256 checksums."""
    cfg = load_drive_config(home_dir)
    if not is_drive_connected(cfg.primary_path):
        return {"ok": False, "error": "Primary storage drive disconnected."}
    root = Path(cfg.primary_path)
    with get_drive_connection(home_dir) as conn:
        rows = conn.execute("SELECT relative_path, sha256 FROM drive_files WHERE is_dir = 0").fetchall()
    mismatches: list[str] = []
    missing: list[str] = []
    for r in rows:
        p = root / r["relative_path"]
        if not p.exists():
            missing.append(r["relative_path"])
        elif r["sha256"] and sha256_file(p) != r["sha256"]:
            mismatches.append(r["relative_path"])
    return {
        "ok": not mismatches and not missing,
        "checked_files": len(rows),
        "mismatches": mismatches,
        "missing": missing,
    }


def get_drive_dashboard_stats(home_dir: Path | None = None) -> dict[str, Any]:
    """Compute real filesystem capacity, 80/90/95% quota warnings, file/folder counts, and analytics."""
    cfg = load_drive_config(home_dir)
    primary_connected = is_drive_connected(cfg.primary_path)
    external_connected = is_drive_connected(cfg.external_path) if cfg.external_path else False
    secondary_connected = is_drive_connected(cfg.secondary_path) if cfg.secondary_path else False

    used_bytes = 0
    file_count = 0
    folder_count = 0
    categories: dict[str, int] = {}
    all_files: list[dict[str, Any]] = []

    if primary_connected and Path(cfg.primary_path).exists():
        items = _safe_walk_drive(Path(cfg.primary_path))
        for it in items:
            if it["is_dir"]:
                folder_count += 1
            else:
                file_count += 1
                used_bytes += it["size_bytes"]
                cat = it["category"]
                categories[cat] = categories.get(cat, 0) + it["size_bytes"]
                all_files.append(
                    {
                        **it,
                        "modified_at": datetime.fromtimestamp(it["mtime_ns"] / 1e9, tz=timezone.utc).isoformat(),
                    }
                )

    disk_total = 0
    disk_free = 0
    if primary_connected:
        probe = _existing_probe_dir(Path(cfg.primary_path))
        usage = shutil.disk_usage(probe)
        disk_total = usage.total
        disk_free = usage.free

    quota_bytes = int(cfg.allocation_target_gb * (1024**3))
    effective_capacity = min(quota_bytes, used_bytes + disk_free) if primary_connected else 0
    available_quota = max(0, quota_bytes - used_bytes)
    available_bytes = min(available_quota, disk_free) if primary_connected else 0
    percent = round((used_bytes / quota_bytes) * 100.0, 2) if quota_bytes > 0 else 0.0

    warnings: list[str] = []
    warning_level = "normal"
    if not primary_connected:
        warning_level = "critical"
        warnings.append(f"Primary physical storage is disconnected: {cfg.primary_path}")
    else:
        if disk_free < available_quota:
            warning_level = "warning"
            warnings.append(
                f"Physical disk free space ({disk_free / (1024**3):.2f} GB) is smaller than remaining {cfg.allocation_target_gb:.1f} GB logical quota."
            )
        if percent >= 95.0:
            warning_level = "critical"
            warnings.append(f"CRITICAL: Storage quota usage at {percent}% (>= 95%). Expand quota or free space.")
        elif percent >= 90.0:
            warning_level = "critical"
            warnings.append(f"HIGH WARNING: Storage quota usage at {percent}% (>= 90%).")
        elif percent >= 80.0:
            warning_level = "warning"
            warnings.append(f"WARNING: Storage quota usage at {percent}% (>= 80%).")

    largest = sorted(all_files, key=lambda x: x["size_bytes"], reverse=True)[:10]
    recent = sorted(all_files, key=lambda x: x["mtime_ns"], reverse=True)[:10]

    return {
        "config": cfg.model_dump(),
        "primary_connected": primary_connected,
        "secondary_connected": secondary_connected,
        "external_connected": external_connected,
        "allocation_verified": cfg.allocated_verified,
        "allocation_target_bytes": quota_bytes,
        "total_capacity_bytes": quota_bytes,
        "effective_capacity_bytes": effective_capacity,
        "physical_disk_total_bytes": disk_total,
        "physical_disk_free_bytes": disk_free,
        "used_bytes": used_bytes,
        "available_bytes": available_bytes,
        "available_quota_bytes": available_quota,
        "reserved_bytes": available_quota,
        "usage_percent": percent,
        "warning_level": warning_level,
        "file_count": file_count,
        "folder_count": folder_count,
        "categories": [{"name": k, "bytes": v} for k, v in sorted(categories.items(), key=lambda kv: -kv[1])],
        "largest_files": largest,
        "recent_files": recent,
        "warnings": warnings,
        "drives": list_physical_drives(cfg.allocation_target_gb),
        "cloud_adapters": [ad.status() for ad in CLOUD_ADAPTERS.values()],
    }
