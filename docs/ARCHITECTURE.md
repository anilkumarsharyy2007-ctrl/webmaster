# Architecture Documentation

## System Overview

WEBMASTER CLI uses a three-layer local architecture designed for Windows 10/11:

1. **Core Management Engine & CLI (`webmaster_core/`)**:
   - Python 3.12+ with Typer, Rich, Pydantic, and `psutil`.
   - Implements project detection (`detector.py`), approval-gated dependency installation (`installer_engine.py`), detached Windows process management (`process_manager.py`), SQLite DB management (`database_manager.py`), safe storage operations (`storage_manager.py`), ZIP/SHA-256 backup & restore (`backup_engine.py`), deployment adapters (`deployment_engine.py`), system telemetry (`monitor.py`), and diagnostics (`doctor.py`).
   - Exposes a controlled JSON-over-stdin bridge (`webmaster_core/bridge.py`) with an explicit allowlist of actions and NDJSON progress streaming.

2. **Node.js API & Security Gateway (`backend/`)**:
   - Express.js + Prisma ORM + Zod validation + `ws` WebSocket & SSE (`/api/events`).
   - Binds strictly to `127.0.0.1` by default.
   - Enforces `scrypt` authentication, `HttpOnly` sessions, `x-csrf-token` validation, sliding-window rate limiting, per-project operation locks, and immutable audit logging.
   - Communicates with `webmaster_core.bridge` using `child_process.spawn(..., { shell: false })` — never exposing unrestricted shell execution over HTTP.

3. **Web Management Dashboard (`frontend/`)**:
   - React + TypeScript + Vite + Tailwind CSS + Framer Motion + Lucide + Recharts.
   - Served directly by the Express backend in production (`frontend/dist`) or via Vite dev proxy during development.

## Shared State Model

- **Application Home**: `%USERPROFILE%\.webmaster` (overridable via `WEBMASTER_HOME`).
- **Metadata SQLite DB**: `<WEBMASTER_HOME>\data\webmaster.db` (WAL mode, managed by Prisma migrations and accessed identically by Python `sqlite3` and Prisma Client).
- **Managed Website Databases**: `<WEBMASTER_HOME>\databases\<name>.db` (completely isolated from `webmaster.db`).
- **Backups**: `<WEBMASTER_HOME>\backups\*.zip`
- **Logs**: `<WEBMASTER_HOME>\logs\webmaster.log` and `<project_id>.stdout.log` / `<project_id>.stderr.log`
