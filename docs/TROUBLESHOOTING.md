# Troubleshooting Guide

Run `wm doctor` (or click **Run Diagnostics** in the System Monitor page) to diagnose issues automatically.

## Common Issues

### 1. `'wm' is not recognized as an internal or external command`
- **Cause**: Windows CMD/PowerShell session was open before `install.bat` updated `HKCU\Environment\Path`.
- **Fix**: Open a **new** CMD or PowerShell window, or run `"%USERPROFILE%\.webmaster\bin\wm.bat"`.

### 2. Port Conflict When Starting a Website
- **Cause**: Another local service is already listening on the project's `assigned_port`.
- **Fix**: Run `wm start <project> --port <free_port>` or stop the conflicting process.

### 3. Project Exits Immediately (`crashed`)
- **Cause**: Missing `.env` variables, missing dependencies, or syntax error in the target project.
- **Fix**: Run `wm logs <project>` to inspect `stderr`, verify `.env` against `.env.example`, and run `wm install <project>`.

### 4. Backup Verification Fails
- **Cause**: Archive file was moved, deleted, or modified outside WEBMASTER.
- **Fix**: Run `wm backup --project <project>` to create a fresh SHA-256 verified archive.

### 5. External Deployment Fails (Vercel / Netlify / Firebase / FTP)
- **Cause**: Required CLI is missing from `PATH` or credential environment variable (`VERCEL_TOKEN`, `NETLIFY_AUTH_TOKEN`, `FIREBASE_TOKEN`, `WEBMASTER_FTP_PASS`) is not set.
- **Fix**: Install the provider CLI and export the credential in your shell session before deploying.

### 6. WEBMASTER DRIVE Virtual Drive (`W:`) Reports WinFsp Unavailable
- **Cause**: WinFsp system driver or Python `winfspy` bindings are not installed yet.
- **Fix**: Run `scripts\install_winfsp.bat` (with UAC consent) or use fallback mode; verify with `wm drive check`. See [WEBMASTER DRIVE Guide](WEBMASTER_DRIVE.md).
