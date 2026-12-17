# WEBMASTER DRIVE — Windows Virtual Storage & Desktop Integration

**WEBMASTER DRIVE** adds a dedicated local storage engine, a 15 GB expandable logical quota system, a Windows directory junction (`Desktop\WEBMASTER DRIVE`), and optional virtual drive mounting (`W:\`) powered by **WinFsp** (`winfspy`) or an explicit Windows `subst` fallback.

---

## 1. Architecture Overview

| Component | Default Location / Value | Purpose |
| :--- | :--- | :--- |
| Physical Storage Backend | `D:\WEBMASTER-DATA` (configurable) | Stores real user files, folders, `.wm_backups`, and `.wm_staging` |
| Desktop Shared Folder | `D:\WEBMASTER-DATA\Desktop` | Shared directory exposed simultaneously at `Desktop\WEBMASTER DRIVE` and `W:\Desktop` |
| Windows Desktop Junction | `%USERPROFILE%\Desktop\WEBMASTER DRIVE` (or OneDrive Desktop) | Windows directory junction (`mklink /J`) pointing directly to `D:\WEBMASTER-DATA\Desktop` |
| Virtual Drive Mount | `W:\` (configurable letter) | Mounted via WinFsp (`winfspy`) when installed, or explicit `subst` fallback / folder mode |
| SQLite Metadata Index | `<WEBMASTER_HOME>\data\webmaster_drive.db` | Stores file index, operation history, backup manifests, and junction ownership (`drive_junctions`); **no file contents are stored in SQLite** |
| Initial Logical Quota | `15 GB` (expandable) | Enforces logical write limits without preallocating 15 GB on disk |

---

## 2. WinFsp Virtual Drive Driver Setup (Windows)

WEBMASTER DRIVE checks for WinFsp (`winfsp-x64.dll`, Windows Registry entries, and the Python `winfspy` package). It **never** silently installs drivers or elevates UAC permissions without your consent.

### Automatic Guided Setup (Recommended)
Run the interactive setup script with Administrator/UAC approval when prompted:

```cmd
scripts\install_winfsp.bat
```

What `scripts\install_winfsp.bat` performs after you confirm `(y/N)`:
1. Runs `winget install -e --id WinFsp.WinFsp --accept-source-agreements --accept-package-agreements`.
2. Verifies `C:\Program Files (x86)\WinFsp\bin\winfsp-x64.dll` (or `C:\Program Files\WinFsp\bin\winfsp-x64.dll`).
3. Runs `python -m pip install --upgrade winfspy`.
4. Verifies `wm drive check` driver readiness.

### Manual Setup
1. Download and install the latest WinFsp installer (`.msi`) from https://winfsp.dev/rel/ (include Core + Developer components).
2. Install the Python bindings:
   ```cmd
   python -m pip install winfspy
   ```
3. Verify detection:
   ```cmd
   wm drive check
   ```

### Fallback Mode When WinFsp Is Absent
If WinFsp is not installed:
- Standard `wm drive mount` supports explicit Windows `subst` mapping (`mode: "subst_fallback"`) to map `W:` to `D:\WEBMASTER-DATA`, or `--no-fallback` to remain cleanly in folder-only mode (`mode: "folder"`).
- WEBMASTER DRIVE **never** reports `mounted: true` unless Windows confirms `W:\` exists on disk.

---

## 3. Storage Quota & Physical Disk Checks

- **Initial logical quota**: `15 GB` (never preallocated as dummy files).
- **Physical disk verification**: Before changing storage path or expanding quota, WEBMASTER checks real physical free space on the target drive and lists alternative drives if space is insufficient.
- **Quota enforcement**: Every file write, upload, copy, new file, or WinFsp write validates both the remaining logical quota and real physical free space. Exceeding quota fails cleanly without corrupting files.
- **Warning thresholds**: Warnings trigger at **80%**, **90%**, and **95%** quota usage in both CLI diagnostics and the Dashboard.

---

## 4. Windows Desktop Integration (Junction)

Enabling Desktop integration creates a **Windows Directory Junction** at `<Desktop>\WEBMASTER DRIVE` pointing to `D:\WEBMASTER-DATA\Desktop` (also accessible as `W:\Desktop` when mounted):

- Changes in `Desktop\WEBMASTER DRIVE` and `W:\Desktop` refer to the **same underlying directory** — updates appear immediately in both directions with zero duplicate copies.
- If a non-junction folder or unrelated directory already exists at `Desktop\WEBMASTER DRIVE`, WEBMASTER refuses to overwrite or delete it.
- Disabling integration verifies junction ownership in `webmaster_drive.db` (`drive_junctions`) and removes only the junction link without deleting your data inside `D:\WEBMASTER-DATA\Desktop`.

Commands:
```cmd
wm drive desktop enable
wm drive desktop status
wm drive desktop disable
```

---

## 5. CMD Command Reference (`wm drive`)

| Command | Description |
| :--- | :--- |
| `wm drive status` | Show virtual drive mount state, physical storage path, quota usage, Desktop junction status, and warnings |
| `wm drive mount` | Mount virtual drive (WinFsp when available, or explicit `subst` fallback unless `--no-fallback`) |
| `wm drive unmount` | Safely unmount virtual drive `W:` |
| `wm drive storage` | Inspect or configure physical storage path and quota allocation |
| `wm drive create-folder <PATH>` | Create a folder inside WEBMASTER DRIVE physical storage |
| `wm drive desktop enable` | Create safe Windows Desktop junction (`Desktop\WEBMASTER DRIVE` -> `D:\WEBMASTER-DATA\Desktop`) |
| `wm drive desktop disable` | Safely remove WEBMASTER-owned Desktop junction while preserving files |
| `wm drive desktop status` | Inspect Desktop junction state and ownership verification |
| `wm drive backup` | Create and SHA-256 verify a ZIP backup of WEBMASTER DRIVE |
| `wm drive check` | Run full diagnostics: WinFsp driver, mount confirmation, physical path, quota thresholds, and Desktop junction |

---

## 6. Windows Startup Recovery & Security

- **Optional Startup Mount**: You can opt in via the Dashboard (**Drive Settings**) or CLI to register a current-user startup entry (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`) after explicit confirmation.
- **Automatic Recovery on Backend Start**: When WEBMASTER Backend starts, it runs startup recovery (`drive.recover`) if enabled in configuration.
- **Safety Protections**:
  - Path traversal (`..`) and Windows system folder protection (`C:\Windows`, `Program Files`, etc.).
  - Atomic writes via temporary file + `fsync` + `os.replace`.
  - Automatic safety ZIP backup before destructive file deletions or restores.
  - Junction ownership verification prior to removal.

---

## 7. Troubleshooting

### `wm drive check` reports WinFsp unavailable
- **Cause**: WinFsp driver/DLL (`winfsp-x64.dll`) or Python `winfspy` package is not installed.
- **Fix**: Run `scripts\install_winfsp.bat` with UAC consent, then open a new terminal and run `wm drive check`.

### `Desktop\WEBMASTER DRIVE` refuses to enable
- **Cause**: An existing physical folder or non-WEBMASTER junction already exists at `Desktop\WEBMASTER DRIVE`.
- **Fix**: Move or rename your existing Desktop folder first so WEBMASTER never overwrites your existing files, then run `wm drive desktop enable`.

### Virtual drive `W:` shows unmounted after reboot
- **Cause**: Windows `subst` mappings do not persist automatically across reboots unless startup recovery is enabled.
- **Fix**: Run `wm drive mount`, or enable **Windows Startup Recovery** in Dashboard -> **WEBMASTER DRIVE** -> **Settings**.

### Writes fail with quota exceeded
- **Cause**: Logical 15 GB quota (or physical free space on target drive) has been reached.
- **Fix**: Delete unneeded files, create a backup first, or expand quota / move primary storage to a drive with more free space via `wm drive storage` or the Dashboard.
