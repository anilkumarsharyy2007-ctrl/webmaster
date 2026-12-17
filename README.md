# WEBMASTER CLI — Production-Ready Website Management Platform

**WEBMASTER CLI** (`wm`) is a Windows-native website management platform combining a Python Typer + Rich command-line engine, an Express + Prisma + Zod Node.js API server, an isolated SQLite metadata and website database layer, and a dark-theme React + TypeScript management dashboard.

## Core Capabilities

- **Windows CMD & PowerShell Runner (`wm`)**: 24 commands with structured JSON logging, Rich progress UI, exit codes, interactive & non-interactive (`--yes`, `--json`) modes.
- **Universal Website Detection & Approval-Gated Installer**: Automatically detects Static HTML/CSS/JS, React, Vite, Next.js, Node.js, Express.js, Python, Flask, and Django projects via an extensible plugin architecture, presenting the installation plan before executing any script.
- **Project Registry**: Register existing websites without modifying source files, or scaffold new projects from templates (`static`, `express`, `flask`, `react-vite`).
- **Local SQLite Database Manager**: Keeps WEBMASTER's internal metadata database (`webmaster.db`) strictly isolated from managed website databases; supports creation, registration, connection tests, table/schema inspection, SQL migrations, integrity checks, and extensible MySQL/PostgreSQL adapters.
- **Local File Storage Manager**: Safe browsing, upload, download, rename, move, copy, delete, search, SHA-256 duplicate detection, missing file detection, and path traversal prevention.
- **Real Windows Process Manager**: Detached child processes, PID tracking, port conflict detection, stdout/stderr log capture, uptime tracking, restart policies, and isolated process-tree termination.
- **Backup & Restore Engine**: Verified ZIP archives with SHA-256 manifests, restore previews, alternate-directory restore, retention policies, and pre-destructive safety snapshots.
- **Deployment Center**: Local release deployments with rollback plus extensible Vercel, Netlify, Firebase Hosting, FTP, and SFTP adapters (credentials read strictly from environment variables).
- **System Monitor & Diagnostic Engine (`wm doctor`)**: Real CPU, RAM, disk, process, DB, and storage telemetry plus automated root-cause diagnostics and remediation suggestions.
- **Security Hardening**: Localhost-only (`127.0.0.1`) binding by default, `scrypt` password hashing, `HttpOnly` `SameSite=Strict` sessions, CSRF tokens, rate limiting, secret redaction, ZipSlip protection, and audit logging.
- **WEBMASTER DRIVE (`wm drive`)**: Dedicated storage backend (`D:\WEBMASTER-DATA`), 15 GB expandable logical quota with 80%/90%/95% warnings, Windows Desktop directory junction (`Desktop\WEBMASTER DRIVE`), optional WinFsp virtual drive (`W:\`) with explicit fallback mode, full web File Explorer, and Windows startup recovery.

## Quick Start (Windows 10/11)

1. Run the Windows installer:
   ```cmd
   install.bat
   ```
   *(Pass `--yes` for non-interactive defaults, or `--no-shortcut` to skip the Desktop shortcut.)*

2. Open a **new** Windows CMD or PowerShell window and verify installation:
   ```cmd
   wm version
   wm doctor
   ```

3. Register and manage a website:
   ```cmd
   wm add "C:\Projects\MyWebsite"
   wm inspect MyWebsite
   wm install MyWebsite
   wm start MyWebsite
   wm status
   ```

4. Launch the Web Dashboard:
   ```cmd
   wm dashboard
   ```
   Or double-click `start.bat` (opens `http://127.0.0.1:4310`).

## Documentation Index

- [Installation Guide](docs/INSTALLATION.md)
- [CMD Command Reference](docs/CLI_REFERENCE.md)
- [Architecture Documentation](docs/ARCHITECTURE.md)
- [Database Documentation](docs/DATABASE.md)
- [Storage Documentation](docs/STORAGE.md)
- [WEBMASTER DRIVE Documentation](docs/WEBMASTER_DRIVE.md)
- [Security Documentation](docs/SECURITY.md)
- [Troubleshooting Guide](docs/TROUBLESHOOTING.md)
- [Developer Extension Guide](docs/EXTENSION_GUIDE.md)
