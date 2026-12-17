# Security Documentation

## Threat Model & Controls

1. **Network Binding**:
   - The Express API and Dashboard bind strictly to `127.0.0.1` by default (`HOST=127.0.0.1`).
2. **Authentication & Sessions**:
   - First-run setup requires creating an administrator password (minimum 8 characters); no default passwords exist in source code.
   - Passwords are salted with 16 random bytes and hashed using `crypto.scryptSync`, verified with constant-time `crypto.timingSafeEqual`.
   - Sessions use random 256-bit tokens stored as SHA-256 hashes in SQLite (`sessions` table) and delivered via `HttpOnly; SameSite=Strict` cookies.
3. **CSRF & Rate Limiting**:
   - All mutating endpoints (`POST`, `PUT`, `PATCH`, `DELETE`) require a valid `x-csrf-token` header matching the active session.
   - Authentication routes and general API routes enforce sliding-window rate limits.
4. **Input Validation & Command Execution**:
   - All REST inputs are validated with Zod schemas.
   - Backend-to-engine calls invoke `python -m webmaster_core.bridge <allowlisted_action>` with `shell: false` and JSON passed over `stdin`. No arbitrary shell execution endpoint exists.
5. **Filesystem & Archive Safety**:
   - Path traversal is blocked by `resolve_within_root()`.
   - ZIP extraction (`safe_extract_zip()`) rejects ZipSlip traversal, Windows drive prefixes, symlinks, and zip-bombs (> 2 GB uncompressed limit).
6. **Secret Redaction & Audit Trail**:
   - Log entries and error responses redact tokens, passwords, and connection URI credentials.
   - Security-sensitive actions (login, setup, project register/install/remove, DB changes, backups, restores, deployments, settings) are written to `audit_logs`.
