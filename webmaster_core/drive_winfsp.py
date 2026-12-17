"""Genuine WinFsp Python virtual filesystem adapter with logical quota enforcement."""

from __future__ import annotations

import importlib.util
import os
import platform
import sys
from pathlib import Path
from typing import Any

from webmaster_core.drive_engine import compute_user_used_bytes


def check_winfsp_driver() -> dict[str, Any]:
    """Detect whether the WinFsp kernel driver/SDK and Python `winfspy` package are installed."""
    if platform.system() != "Windows":
        return {
            "available": False,
            "driver_installed": False,
            "python_adapter_installed": False,
            "dll_path": None,
            "reason": "WinFsp is only supported on Windows.",
        }

    dll_candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "WinFsp" / "bin" / "winfsp-x64.dll",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "WinFsp" / "bin" / "winfsp-x64.dll",
    ]
    dll_found = next((str(p) for p in dll_candidates if p.exists()), None)
    if not dll_found:
        try:
            import winreg

            for root_path in (r"SOFTWARE\WinFsp", r"SOFTWARE\WOW6432Node\WinFsp"):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root_path) as key:
                        install_dir, _ = winreg.QueryValueEx(key, "InstallDir")
                        probe = Path(install_dir) / "bin" / "winfsp-x64.dll"
                        if probe.exists():
                            dll_found = str(probe)
                            break
                except OSError:
                    continue
        except Exception:
            pass

    py_pkg = importlib.util.find_spec("winfspy") is not None
    available = bool(dll_found and py_pkg)
    reason = None
    if not dll_found:
        reason = "WinFsp driver is not installed (run scripts\\install_winfsp.bat or `winget install WinFsp.WinFsp` with Administrator consent)."
    elif not py_pkg:
        reason = "WinFsp driver found, but Python `winfspy` package is missing (run `pip install winfspy`)."

    return {
        "available": available,
        "driver_installed": bool(dll_found),
        "python_adapter_installed": py_pkg,
        "dll_path": dll_found,
        "reason": reason,
    }


def start_winfsp_filesystem(root_dir: Path, mount_point: str, quota_bytes: int) -> None:
    """Mount `root_dir` as a WinFsp virtual drive at `mount_point` enforcing `quota_bytes`."""
    status = check_winfsp_driver()
    if not status["available"]:
        raise RuntimeError(status["reason"] or "WinFsp is unavailable.")

    import stat as stat_mod
    from winfspy import BaseFileSystemOperations, FILE_ATTRIBUTE, FileSystem, NTStatusDiskFull, NTStatusObjectNameNotFound
    from winfspy.plumbing.win32_filetime import filetime_now

    root_resolved = root_dir.resolve()
    root_resolved.mkdir(parents=True, exist_ok=True)

    class _OpenContext:
        def __init__(self, host_path: Path, is_dir: bool) -> None:
            self.host_path = host_path
            self.is_dir = is_dir

    class QuotaPassthroughFileSystem(BaseFileSystemOperations):
        """WinFsp passthrough filesystem enforcing WEBMASTER DRIVE logical quota."""

        def __init__(self, backing_root: Path, max_quota_bytes: int) -> None:
            super().__init__()
            self.backing_root = backing_root
            self.max_quota_bytes = max_quota_bytes

        def _host(self, file_name: str) -> Path:
            rel = file_name.lstrip("\\/").replace("\\", "/")
            candidate = (self.backing_root / rel).resolve() if rel else self.backing_root
            candidate.relative_to(self.backing_root)
            return candidate

        def _stat_info(self, path: Path) -> dict[str, Any]:
            st = path.stat()
            is_dir = path.is_dir()
            attrs = FILE_ATTRIBUTE.FILE_ATTRIBUTE_DIRECTORY if is_dir else FILE_ATTRIBUTE.FILE_ATTRIBUTE_ARCHIVE
            now_ft = int(st.st_mtime * 10_000_000) + 116_444_736_000_000_000
            return {
                "file_attributes": attrs,
                "allocation_size": 0 if is_dir else ((st.st_size + 4095) // 4096) * 4096,
                "file_size": 0 if is_dir else st.st_size,
                "creation_time": now_ft,
                "last_access_time": now_ft,
                "last_write_time": now_ft,
                "change_time": now_ft,
                "index_number": st.st_ino,
            }

        def get_volume_info(self) -> dict[str, Any]:
            used = compute_user_used_bytes(self.backing_root)
            free_q = max(0, self.max_quota_bytes - used)
            return {
                "total_size": self.max_quota_bytes,
                "free_size": free_q,
                "volume_label": "WEBMASTER DRIVE",
            }

        def get_security_by_name(self, file_name: str):
            p = self._host(file_name)
            if not p.exists():
                raise NTStatusObjectNameNotFound()
            attrs = FILE_ATTRIBUTE.FILE_ATTRIBUTE_DIRECTORY if p.is_dir() else FILE_ATTRIBUTE.FILE_ATTRIBUTE_ARCHIVE
            return attrs, None, 0

        def open(self, file_name: str, create_options: int, granted_access: int):
            p = self._host(file_name)
            if not p.exists():
                raise NTStatusObjectNameNotFound()
            return _OpenContext(p, p.is_dir())

        def create(self, file_name: str, create_options: int, granted_access: int, file_attributes: int, security_descriptor, allocation_size: int):
            p = self._host(file_name)
            is_dir = bool(file_attributes & FILE_ATTRIBUTE.FILE_ATTRIBUTE_DIRECTORY)
            if is_dir:
                p.mkdir(parents=True, exist_ok=True)
            else:
                if allocation_size:
                    used = compute_user_used_bytes(self.backing_root)
                    if used + allocation_size > self.max_quota_bytes:
                        raise NTStatusDiskFull()
                p.parent.mkdir(parents=True, exist_ok=True)
                p.touch()
            return _OpenContext(p, is_dir)

        def read(self, file_context: _OpenContext, offset: int, length: int) -> bytes:
            with file_context.host_path.open("rb") as fh:
                fh.seek(offset)
                return fh.read(length)

        def write(self, file_context: _OpenContext, buffer: bytes, offset: int, write_to_end_of_file: bool, constrained_io: bool) -> int:
            cur_size = file_context.host_path.stat().st_size if file_context.host_path.exists() else 0
            new_end = (cur_size + len(buffer)) if write_to_end_of_file else max(cur_size, offset + len(buffer))
            delta = max(0, new_end - cur_size)
            if delta > 0:
                used = compute_user_used_bytes(self.backing_root)
                if used + delta > self.max_quota_bytes:
                    raise NTStatusDiskFull()
            with file_context.host_path.open("r+b" if file_context.host_path.exists() else "wb") as fh:
                if write_to_end_of_file:
                    fh.seek(0, os.SEEK_END)
                else:
                    fh.seek(offset)
                written = fh.write(buffer)
                fh.flush()
            return written

        def get_file_info(self, file_context: _OpenContext):
            return self._stat_info(file_context.host_path)

        def set_file_size(self, file_context: _OpenContext, new_size: int, set_allocation_size: bool):
            cur_size = file_context.host_path.stat().st_size if file_context.host_path.exists() else 0
            if new_size > cur_size:
                used = compute_user_used_bytes(self.backing_root)
                if used + (new_size - cur_size) > self.max_quota_bytes:
                    raise NTStatusDiskFull()
            with file_context.host_path.open("r+b") as fh:
                fh.truncate(new_size)
            return self._stat_info(file_context.host_path)

        def rename(self, file_context: _OpenContext, file_name: str, new_file_name: str, replace_if_exists: bool):
            new_path = self._host(new_file_name)
            new_path.parent.mkdir(parents=True, exist_ok=True)
            if replace_if_exists:
                os.replace(str(file_context.host_path), str(new_path))
            else:
                file_context.host_path.rename(new_path)
            file_context.host_path = new_path

        def cleanup(self, file_context: _OpenContext, file_name: str, flags: int):
            # Delete-on-close flag (0x1)
            if flags & 0x1 and file_context.host_path.exists():
                if file_context.is_dir:
                    file_context.host_path.rmdir()
                else:
                    file_context.host_path.unlink()

        def close(self, file_context: _OpenContext):
            return None

        def read_directory(self, file_context: _OpenContext, marker: str | None):
            entries = []
            for child in sorted(file_context.host_path.iterdir(), key=lambda p: p.name.lower()):
                if child.name in {".wm_recycle", ".wm_drive_meta", ".wm_backups"} or child.name.startswith(".wm_tmp_"):
                    continue
                entries.append({"file_name": child.name, **self._stat_info(child)})
            if marker:
                idx = next((i + 1 for i, e in enumerate(entries) if e["file_name"] == marker), 0)
                entries = entries[idx:]
            return entries

    ops = QuotaPassthroughFileSystem(root_resolved, quota_bytes)
    fs = FileSystem(
        mount_point,
        ops,
        sector_size=4096,
        sectors_per_allocation_unit=1,
        volume_creation_time=filetime_now(),
        volume_serial_number=0x574D4452,
        file_info_timeout=1000,
        case_sensitive_search=False,
        case_preserved_names=True,
        unicode_on_disk=True,
        persistent_acls=False,
    )
    fs.start()
    try:
        while True:
            import time

            time.sleep(1.0)
    finally:
        fs.stop()


if __name__ == "__main__":
    if len(sys.argv) < 4:
        raise SystemExit("Usage: python -m webmaster_core.drive_winfsp <root_dir> <mount_point> <quota_bytes>")
    start_winfsp_filesystem(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
