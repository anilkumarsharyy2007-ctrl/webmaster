# Database Documentation

## Database Isolation

WEBMASTER maintains strict separation between:
1. **Internal Metadata Database**: `<WEBMASTER_HOME>\data\webmaster.db`
   - Tables: `projects`, `managed_databases`, `processes`, `backups`, `deployments`, `activity_logs`, `audit_logs`, `users`, `sessions`, `settings`.
   - Managed via Prisma (`backend/prisma/schema.prisma`) and SQLite WAL mode.
   - Protected by `_assert_not_internal_db()` so users cannot accidentally register, overwrite, or delete WEBMASTER's internal database as a website DB.
2. **Managed Website Databases**: `<WEBMASTER_HOME>\databases\<name>.db` (or user-specified existing `.db` paths).

## Supported Operations

- **Create**: `wm database create <name> --project <project>` creates an isolated SQLite database with a `_wm_migrations` tracking table.
- **Register**: `wm database register <name> --file <path>` registers an existing SQLite database without modifying its schema or rows.
- **Test**: `wm database test <name>` checks connection health, SQLite version, file size, and table count.
- **Inspect**: `wm database inspect <name>` lists all tables, columns, primary keys, and row counts.
- **Integrity Check**: `wm database integrity <name>` runs `PRAGMA integrity_check`.
- **Migrations**: `wm database migrate <name> <file.sql>` executes SQL scripts atomically and records each applied migration in `_wm_migrations`.
- **Backup**: Uses `sqlite3.Connection.backup()` for consistent online snapshots without corrupting active writes.

## Future Adapters

`DatabaseAdapter` in `webmaster_core/database_manager.py` includes extensible adapter classes for `mysql` and `postgresql`.
