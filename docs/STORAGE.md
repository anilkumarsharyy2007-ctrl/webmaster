# Storage Documentation

## Storage Layout

- **Managed Storage Root**: `<WEBMASTER_HOME>\storage` (configurable via `wm storage set-path <dir>` or Dashboard Settings).
- **Per-Project Storage**: `<WEBMASTER_HOME>\storage\<project_id>` created when registering a project; existing user project files remain in their original location and are never silently moved.

## Capabilities & Safety Controls

- **Path Traversal Prevention**: Every file operation resolves paths through `resolve_within_root()`, rejecting `..`, absolute escapes, and symlinks outside the active root (`SecurityError` -> HTTP 400).
- **File Operations**: Browse directories, upload (50 MB configurable cap), download, rename, move, copy, and confirmation-gated delete.
- **Duplicate Detection**: `wm storage duplicates` uses two-phase size bucketing + SHA-256 content hashing to identify identical files.
- **Missing Path Detection**: `wm storage missing` verifies every registered project's root folder and detected `frontend_entry`/`backend_entry` still exist on disk.
- **Consumption Tracking**: Real byte counts across managed storage, backups, databases, logs, and registered project directories.
