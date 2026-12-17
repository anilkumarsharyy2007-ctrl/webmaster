# Installation Guide

## Prerequisites

- **Windows 10 or Windows 11**
- **Python 3.12+** (with `pip`)
- **Node.js LTS** (includes `npm`)
- **Git for Windows**

## Automated Installation (`install.bat`)

Run from the repository root:

```cmd
install.bat
```

What `scripts\windows_installer.py` performs:
1. Verifies Windows OS version and Python `>= 3.12`.
2. Checks `node`, `npm`, and `git` availability (offers `winget` installation only with explicit user consent).
3. Verifies free disk space (`>= 200 MB`) and write permissions to `%USERPROFILE%\.webmaster`.
4. Installs Python dependencies from `requirements.txt` and registers `webmaster_core` in editable mode (with user consent).
5. Creates application directories (`data`, `databases`, `storage`, `backups`, `logs`, `deployments`, `bin`) and `config.json`.
6. Initializes the SQLite metadata database and applies Prisma migrations (`npm run prisma:deploy`).
7. Installs backend and frontend npm dependencies and builds production bundles.
8. Generates `wm.bat` / `wm.ps1` launchers and adds `%USERPROFILE%\.webmaster\bin` to the Windows User `PATH` (`HKCU\Environment\Path`).
9. Optionally creates a Desktop shortcut named `WEBMASTER CLI` (`WEBMASTER CLI.lnk`).

## Non-Interactive Install

```cmd
install.bat --yes --no-shortcut
```

## PyInstaller Single-Executable Build (Optional)

To package the CLI into a standalone Windows executable `dist\wm.exe`:

```cmd
pyinstaller webmaster.spec
```

## Uninstalling

```cmd
uninstall.bat
```

To also delete `%USERPROFILE%\.webmaster` (metadata, backups, and managed databases) after explicit confirmation:

```cmd
uninstall.bat --purge-data
```
