"""Security utilities: path traversal prevention, safe archive extraction, and secret redaction."""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
from pathlib import Path
from typing import Iterable


class SecurityError(ValueError):
    """Raised when a security constraint is violated."""


_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|auth|bearer)\s*([=:])\s*['\"]?([^\s'\",;]+)['\"]?"), r"\1\2***REDACTED***"),
    (re.compile(r"(?i)(bearer\s+)([A-Za-z0-9\-._~+/]+=*)"), r"\1***REDACTED***"),
    (re.compile(r"(?i)((?:postgres|mysql|mongodb|redis|ftp|sftp)://[^:]+:)([^@]+)(@)"), r"\1***REDACTED***\3"),
]

_VALID_IDENTIFIER_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")


def redact_secrets(text: str) -> str:
    """Redact common credential and token patterns from logs and output."""
    if not text:
        return text
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def validate_safe_name(name: str, label: str = "name") -> str:
    """Validate that a user-supplied name has no path separators or traversal characters."""
    cleaned = name.strip()
    if not cleaned:
        raise SecurityError(f"{label} cannot be empty.")
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
        raise SecurityError(f"Invalid {label}: path traversal or separator characters are forbidden.")
    if not _VALID_IDENTIFIER_RE.match(cleaned):
        raise SecurityError(
            f"Invalid {label}: '{cleaned}'. Use alphanumeric characters, '.', '_', or '-'."
        )
    return cleaned


def resolve_within_root(root: Path | str, target: Path | str) -> Path:
    """Resolve `target` relative to `root` and ensure it stays strictly inside `root`."""
    root_resolved = Path(root).resolve()
    target_path = Path(target)
    if target_path.is_absolute():
        candidate = target_path.resolve()
    else:
        candidate = (root_resolved / target_path).resolve()

    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise SecurityError(
            f"Path traversal blocked: '{target}' escapes allowed directory '{root_resolved}'."
        ) from exc

    return candidate


def resolve_within_roots(roots: Iterable[Path | str], target: Path | str) -> Path:
    """Ensure `target` resolves inside at least one of the allowed roots."""
    last_err: Exception | None = None
    for root in roots:
        try:
            return resolve_within_root(root, target)
        except SecurityError as exc:
            last_err = exc
    raise SecurityError(str(last_err or "Target path is outside allowed storage roots."))


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_extract_zip(archive_path: Path, destination: Path, max_total_bytes: int = 2_147_483_648) -> list[str]:
    """Safely extract a ZIP archive, preventing ZipSlip path traversal and zip-bomb expansion."""
    dest_resolved = destination.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    extracted: list[str] = []
    total_uncompressed = 0

    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            member_name = info.filename
            # Reject absolute paths or Windows drive prefixes
            if member_name.startswith(("/", "\\")) or (len(member_name) > 1 and member_name[1] == ":"):
                raise SecurityError(f"Unsafe archive entry (absolute path): {member_name}")
            if ".." in Path(member_name).parts:
                raise SecurityError(f"Unsafe archive entry (path traversal): {member_name}")

            # Reject symlinks inside zip (Unix mode 0o120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise SecurityError(f"Unsafe archive entry (symlink rejected): {member_name}")

            total_uncompressed += info.file_size
            if total_uncompressed > max_total_bytes:
                raise SecurityError(
                    f"Archive exceeds maximum uncompressed size limit ({max_total_bytes} bytes)."
                )

            target_path = resolve_within_root(dest_resolved, member_name)
            if info.is_dir():
                target_path.mkdir(parents=True, exist_ok=True)
            else:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target_path.open("wb") as dst:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        dst.write(chunk)
                extracted.append(str(target_path))

    return extracted


def validate_port(port: int) -> int:
    """Ensure port is within valid unprivileged/standard range."""
    if not (1 <= port <= 65535):
        raise SecurityError(f"Port must be between 1 and 65535, got {port}.")
    return port
