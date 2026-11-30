"""Minimal numbered-migration runner (SQLite / PostgreSQL)."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from kb.db.pool import DatabasePool, PostgresPool, SqlitePool

logger = logging.getLogger(__name__)

_MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NUM = re.compile(r"^(\d+)_.+?\.(pg\.sql|sql)$")


def _split_sql_statements(sql: str) -> list[str]:
    """Split plain DDL on semicolons (migrations never define functions/triggers)."""
    return [chunk.strip() for chunk in sql.split(";")]


def _migration_files(driver: str) -> list[tuple[int, Path]]:
    suffix = "pg.sql" if driver == "postgresql" else "sql"
    out: list[tuple[int, Path]] = []
    for path in _MIGRATIONS_DIR.iterdir():
        match = _NUM.match(path.name)
        if match and match.group(2) == suffix:
            out.append((int(match.group(1)), path))
    return sorted(out)


def _ensure_version_table(db: DatabasePool) -> None:
    with db.connect() as conn:
        if hasattr(conn, "executescript"):
            conn.executescript(
                "CREATE TABLE IF NOT EXISTS _schema_version ("
                "id INTEGER PRIMARY KEY CHECK (id = 1), version INTEGER NOT NULL);"
                "INSERT OR IGNORE INTO _schema_version (id, version) VALUES (1, 0);"
            )
            conn.commit()
        else:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS _schema_version ("
                "id INTEGER PRIMARY KEY DEFAULT 1, version INTEGER NOT NULL)"
            )


def current_version(db: DatabasePool) -> int:
    _ensure_version_table(db)
    with db.connect() as conn:
        cursor = conn.execute("SELECT version FROM _schema_version LIMIT 1")
        row = cursor.fetchone()
    return int(row["version"]) if row else 0


def run_migrations(db: DatabasePool) -> int:
    """Apply pending migrations in order; return the resulting schema version."""
    version = current_version(db)
    driver = "postgresql" if isinstance(db, PostgresPool) else "sqlite"
    for number, path in _migration_files(driver):
        if number <= version:
            continue
        sql = path.read_text(encoding="utf-8")
        logger.info("applying migration %s", path.name)
        with db.connect() as conn:
            if hasattr(conn, "executescript"):
                conn.executescript(sql)
                conn.execute(f"UPDATE _schema_version SET version = {number}")
                conn.commit()
            else:
                for statement in _split_sql_statements(sql):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute(f"UPDATE _schema_version SET version = {number}")
        version = number
    return version


def open_database(config) -> DatabasePool:
    """Open the configured SQLite or PostgreSQL pool."""
    database = config.database
    if database.is_postgresql:
        return PostgresPool(database.postgresql_conninfo())
    return SqlitePool(database.resolve_sqlite_path(config.data_dir))
