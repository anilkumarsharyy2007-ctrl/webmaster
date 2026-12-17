"""Local SQLite database manager with extensible adapter architecture (MySQL/PostgreSQL ready)."""

from __future__ import annotations

import shutil
import sqlite3
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from webmaster_core.config import load_config
from webmaster_core.db import get_connection, get_db_path, new_id, record_activity, record_audit
from webmaster_core.models import ManagedDatabaseRecord, utc_now_iso
from webmaster_core.registry import get_project, update_project_fields
from webmaster_core.security import SecurityError, validate_safe_name


class DatabaseAdapter(ABC):
    """Extensible database engine adapter."""

    engine: str = "base"

    @abstractmethod
    def test_connection(self, record: ManagedDatabaseRecord) -> dict[str, Any]:
        """Verify database reachability."""

    @abstractmethod
    def inspect_tables(self, record: ManagedDatabaseRecord) -> list[dict[str, Any]]:
        """Return table names, column info, and row counts."""

    @abstractmethod
    def integrity_check(self, record: ManagedDatabaseRecord) -> dict[str, Any]:
        """Run database integrity verification."""


class SqliteDatabaseAdapter(DatabaseAdapter):
    """SQLite database adapter using Python's built-in sqlite3 online backup & pragma API."""

    engine = "sqlite"

    def _connect(self, file_path: Path) -> sqlite3.Connection:
        if not file_path.exists():
            raise FileNotFoundError(f"SQLite database file not found: {file_path}")
        conn = sqlite3.connect(file_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def test_connection(self, record: ManagedDatabaseRecord) -> dict[str, Any]:
        if not record.file_path:
            return {"ok": False, "error": "Missing file_path for SQLite database."}
        db_file = Path(record.file_path)
        try:
            conn = self._connect(db_file)
            try:
                ver = conn.execute("SELECT sqlite_version()").fetchone()[0]
                tables = conn.execute(
                    "SELECT count(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchone()[0]
            finally:
                conn.close()
            return {
                "ok": True,
                "engine": "sqlite",
                "sqlite_version": ver,
                "size_bytes": db_file.stat().st_size,
                "table_count": int(tables),
            }
        except Exception as exc:
            return {"ok": False, "engine": "sqlite", "error": str(exc)}

    def inspect_tables(self, record: ManagedDatabaseRecord) -> list[dict[str, Any]]:
        assert record.file_path is not None
        db_file = Path(record.file_path)
        result: list[dict[str, Any]] = []
        conn = self._connect(db_file)
        try:
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            for t in tables:
                tname = t["name"]
                safe_ident = '"' + tname.replace('"', '""') + '"'
                cols = [
                    {
                        "name": c["name"],
                        "type": c["type"],
                        "notnull": bool(c["notnull"]),
                        "pk": bool(c["pk"]),
                    }
                    for c in conn.execute(f"PRAGMA table_info({safe_ident})").fetchall()
                ]
                count = conn.execute(f"SELECT COUNT(*) FROM {safe_ident}").fetchone()[0]
                result.append({"table": tname, "row_count": int(count), "columns": cols})
        finally:
            conn.close()
        return result

    def integrity_check(self, record: ManagedDatabaseRecord) -> dict[str, Any]:
        assert record.file_path is not None
        db_file = Path(record.file_path)
        conn = self._connect(db_file)
        try:
            rows = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
        finally:
            conn.close()
        ok = rows == ["ok"]
        return {"ok": ok, "messages": rows}


class MySqlDatabaseAdapter(DatabaseAdapter):
    """Future-ready MySQL adapter (requires pymysql/mysql-connector when configured)."""

    engine = "mysql"

    def test_connection(self, record: ManagedDatabaseRecord) -> dict[str, Any]:
        return {
            "ok": False,
            "engine": "mysql",
            "error": "MySQL adapter ready for driver configuration (install pymysql and provide connection_uri).",
        }

    def inspect_tables(self, record: ManagedDatabaseRecord) -> list[dict[str, Any]]:
        raise NotImplementedError("MySQL table inspection requires an active MySQL driver and credentials.")

    def integrity_check(self, record: ManagedDatabaseRecord) -> dict[str, Any]:
        raise NotImplementedError("MySQL integrity check requires an active MySQL driver and credentials.")


class PostgresqlDatabaseAdapter(DatabaseAdapter):
    """Future-ready PostgreSQL adapter (requires psycopg when configured)."""

    engine = "postgresql"

    def test_connection(self, record: ManagedDatabaseRecord) -> dict[str, Any]:
        return {
            "ok": False,
            "engine": "postgresql",
            "error": "PostgreSQL adapter ready for driver configuration (install psycopg and provide connection_uri).",
        }

    def inspect_tables(self, record: ManagedDatabaseRecord) -> list[dict[str, Any]]:
        raise NotImplementedError("PostgreSQL table inspection requires an active PostgreSQL driver and credentials.")

    def integrity_check(self, record: ManagedDatabaseRecord) -> dict[str, Any]:
        raise NotImplementedError("PostgreSQL integrity check requires an active PostgreSQL driver and credentials.")


_DB_ADAPTERS: dict[str, DatabaseAdapter] = {
    "sqlite": SqliteDatabaseAdapter(),
    "mysql": MySqlDatabaseAdapter(),
    "postgresql": PostgresqlDatabaseAdapter(),
}


def get_db_adapter(engine: str) -> DatabaseAdapter:
    adapter = _DB_ADAPTERS.get(engine.lower())
    if not adapter:
        raise ValueError(f"Unsupported database engine: {engine}")
    return adapter


def _assert_not_internal_db(target_path: Path, home_dir: Path | None = None) -> None:
    internal = get_db_path(home_dir).resolve()
    if target_path.resolve() == internal:
        raise SecurityError(
            "Operation blocked: cannot register or overwrite WEBMASTER's internal metadata database."
        )


def list_databases(home_dir: Path | None = None) -> list[ManagedDatabaseRecord]:
    with get_connection(home_dir) as conn:
        rows = conn.execute("SELECT * FROM managed_databases ORDER BY created_at DESC").fetchall()
        records = [ManagedDatabaseRecord(**dict(r)) for r in rows]
    for rec in records:
        if rec.engine == "sqlite" and rec.file_path:
            p = Path(rec.file_path)
            if p.exists():
                rec.size_bytes = p.stat().st_size
    return records


def get_database(identifier: str, home_dir: Path | None = None) -> ManagedDatabaseRecord:
    cleaned = identifier.strip()
    with get_connection(home_dir) as conn:
        row = conn.execute(
            "SELECT * FROM managed_databases WHERE id = ? OR lower(name) = lower(?)",
            (cleaned, cleaned),
        ).fetchone()
    if not row:
        raise KeyError(f"Database not found: '{identifier}'")
    return ManagedDatabaseRecord(**dict(row))


def create_sqlite_database(
    name: str,
    project_identifier: str | None = None,
    overwrite: bool = False,
    confirmed: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> ManagedDatabaseRecord:
    """Create a new isolated SQLite database file and register it."""
    safe_name = validate_safe_name(name, "database name")
    cfg = load_config(home_dir)
    db_dir = Path(cfg.managed_dbs_dir)
    db_dir.mkdir(parents=True, exist_ok=True)
    db_file = (db_dir / f"{safe_name}.db").resolve()
    _assert_not_internal_db(db_file, home_dir)

    if db_file.exists():
        if not (overwrite and confirmed):
            raise FileExistsError(
                f"Database file '{db_file}' already exists. Explicit confirmation is required to overwrite."
            )

    project_id: str | None = None
    if project_identifier:
        proj = get_project(project_identifier, home_dir)
        project_id = proj.id

    conn = sqlite3.connect(db_file)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS _wm_migrations (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                applied_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()

    return register_database(
        name=safe_name,
        engine="sqlite",
        file_path=db_file,
        project_id=project_id,
        actor=actor,
        home_dir=home_dir,
    )


def register_database(
    name: str,
    engine: str = "sqlite",
    file_path: Path | str | None = None,
    connection_uri: str | None = None,
    project_id: str | None = None,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> ManagedDatabaseRecord:
    """Register an existing or newly created database."""
    safe_name = validate_safe_name(name, "database name")
    eng = engine.lower()
    if eng not in _DB_ADAPTERS:
        raise ValueError(f"Unsupported engine '{engine}'.")

    resolved_path: str | None = None
    if eng == "sqlite":
        if not file_path:
            raise ValueError("SQLite database registration requires `file_path`.")
        p = Path(file_path).expanduser().resolve()
        _assert_not_internal_db(p, home_dir)
        if not p.exists():
            raise FileNotFoundError(f"SQLite file does not exist: {p}")
        resolved_path = str(p)

    db_id = new_id("db")
    now = utc_now_iso()
    record = ManagedDatabaseRecord(
        id=db_id,
        name=safe_name,
        engine=eng,  # type: ignore[arg-type]
        file_path=resolved_path,
        connection_uri=connection_uri,
        project_id=project_id,
        created_at=now,
        updated_at=now,
    )
    adapter = get_db_adapter(eng)
    test_res = adapter.test_connection(record)
    record.status = "healthy" if test_res.get("ok") else "unverified"
    record.size_bytes = int(test_res.get("size_bytes", 0))
    record.table_count = int(test_res.get("table_count", 0))
    record.last_checked_at = now

    with get_connection(home_dir) as conn:
        existing = conn.execute(
            "SELECT id FROM managed_databases WHERE lower(name) = lower(?)",
            (safe_name,),
        ).fetchone()
        if existing:
            raise ValueError(f"Database name '{safe_name}' is already registered.")
        conn.execute(
            """
            INSERT INTO managed_databases (
                id, name, engine, file_path, connection_uri, project_id,
                size_bytes, table_count, status, last_checked_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.id,
                record.name,
                record.engine,
                record.file_path,
                record.connection_uri,
                record.project_id,
                record.size_bytes,
                record.table_count,
                record.status,
                record.last_checked_at,
                record.created_at,
                record.updated_at,
            ),
        )

    if project_id:
        update_project_fields(project_id, home_dir=home_dir, database_id=record.id)

    record_activity(
        "success",
        "database",
        "register",
        f"Registered {eng} database '{safe_name}'",
        project_id=project_id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "database.register",
        "database",
        target_id=record.id,
        details={"name": safe_name, "engine": eng},
        home_dir=home_dir,
    )
    return record


def test_database_connection(identifier: str, home_dir: Path | None = None) -> dict[str, Any]:
    rec = get_database(identifier, home_dir)
    adapter = get_db_adapter(rec.engine)
    res = adapter.test_connection(rec)
    now = utc_now_iso()
    status = "healthy" if res.get("ok") else "error"
    with get_connection(home_dir) as conn:
        conn.execute(
            """
            UPDATE managed_databases
            SET status = ?, size_bytes = ?, table_count = ?, last_checked_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                status,
                int(res.get("size_bytes", rec.size_bytes)),
                int(res.get("table_count", rec.table_count)),
                now,
                now,
                rec.id,
            ),
        )
    return {"database": rec.name, "id": rec.id, **res}


def inspect_database_tables(identifier: str, home_dir: Path | None = None) -> dict[str, Any]:
    rec = get_database(identifier, home_dir)
    adapter = get_db_adapter(rec.engine)
    tables = adapter.inspect_tables(rec)
    return {"database": rec.name, "id": rec.id, "engine": rec.engine, "tables": tables}


def check_database_integrity(identifier: str, home_dir: Path | None = None) -> dict[str, Any]:
    rec = get_database(identifier, home_dir)
    adapter = get_db_adapter(rec.engine)
    res = adapter.integrity_check(rec)
    return {"database": rec.name, "id": rec.id, **res}


def apply_sqlite_migration(
    identifier: str,
    migration_name: str,
    sql_script: str,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Apply a SQL migration script inside an atomic transaction and record it in _wm_migrations."""
    rec = get_database(identifier, home_dir)
    if rec.engine != "sqlite" or not rec.file_path:
        raise ValueError("SQL migrations are currently supported for SQLite databases.")
    safe_mig = validate_safe_name(migration_name, "migration name")
    db_file = Path(rec.file_path)

    conn = sqlite3.connect(db_file, timeout=10.0)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS _wm_migrations (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                applied_at TEXT NOT NULL
            )
            """
        )
        already = conn.execute(
            "SELECT applied_at FROM _wm_migrations WHERE name = ?",
            (safe_mig,),
        ).fetchone()
        if already:
            return {"applied": False, "reason": f"Migration '{safe_mig}' already applied at {already[0]}."}

        conn.executescript(sql_script)
        conn.execute(
            "INSERT INTO _wm_migrations (id, name, applied_at) VALUES (?, ?, ?)",
            (new_id("mig"), safe_mig, utc_now_iso()),
        )
        conn.commit()
    finally:
        conn.close()

    test_database_connection(rec.id, home_dir)
    record_activity(
        "success",
        "database",
        "migrate",
        f"Applied migration '{safe_mig}' to database '{rec.name}'",
        project_id=rec.project_id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "database.migrate",
        "database",
        target_id=rec.id,
        details={"migration": safe_mig},
        home_dir=home_dir,
    )
    return {"applied": True, "database": rec.name, "migration": safe_mig}


def backup_sqlite_database_file(
    identifier: str,
    destination_file: Path,
    home_dir: Path | None = None,
) -> Path:
    """Create a consistent online snapshot of a SQLite database using sqlite3.Connection.backup."""
    rec = get_database(identifier, home_dir)
    if rec.engine != "sqlite" or not rec.file_path:
        raise ValueError("Direct file snapshot is only supported for SQLite databases.")
    src_path = Path(rec.file_path)
    destination_file.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(src_path, timeout=10.0)
    dst_conn = sqlite3.connect(destination_file)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return destination_file


def delete_database(
    identifier: str,
    delete_file: bool = False,
    confirmed: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Remove a managed database registration; deletes disk file ONLY with explicit confirmation."""
    if not confirmed:
        raise PermissionError("Explicit confirmation is required before deleting or unregistering a database.")
    rec = get_database(identifier, home_dir)
    if rec.file_path:
        _assert_not_internal_db(Path(rec.file_path), home_dir)

    with get_connection(home_dir) as conn:
        conn.execute("UPDATE projects SET database_id = NULL WHERE database_id = ?", (rec.id,))
        conn.execute("DELETE FROM managed_databases WHERE id = ?", (rec.id,))

    deleted_disk = False
    if delete_file and rec.file_path:
        p = Path(rec.file_path)
        if p.exists():
            p.unlink()
            deleted_disk = True

    record_activity(
        "warning",
        "database",
        "delete",
        f"Removed database '{rec.name}' (deleted_file={deleted_disk})",
        project_id=rec.project_id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "database.delete",
        "database",
        target_id=rec.id,
        details={"name": rec.name, "deleted_file": deleted_disk},
        home_dir=home_dir,
    )
    return {"deleted": True, "id": rec.id, "name": rec.name, "deleted_file": deleted_disk}
