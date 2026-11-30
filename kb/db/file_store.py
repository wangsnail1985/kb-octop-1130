"""PostgreSQL tables for knowledge document/chunk bytes.

Control-plane metadata lives in ``public`` (``knowledge_bases``,
``knowledge_documents``). Content tables are created on first open, not by
numbered migrations. ``CREATE EXTENSION vector`` stays an operator step.
SQLite deployments never use this module: document bytes live on disk under
the data directory instead.

Older Octop builds kept ``octop_knowledge`` / ``octop_skill_packages``
schemas; those tables are folded into ``public`` on first open.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from kb.config import DatabaseConfig

KNOWLEDGE_FILES = "knowledge_files"
KNOWLEDGE_CHUNKS = "knowledge_chunks"
SKILL_PACKAGE_FILES = "skill_package_files"

_LEGACY_TABLES = (
    ("octop_knowledge", "files", KNOWLEDGE_FILES),
    ("octop_knowledge", "chunks", KNOWLEDGE_CHUNKS),
    ("octop_skill_packages", "files", SKILL_PACKAGE_FILES),
)
_LEGACY_SCHEMAS = ("octop_knowledge", "octop_skill_packages")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass
class FileItem:
    """One upload/download result (harness-compatible attribute surface)."""

    path: str = ""
    content: bytes | None = None
    error: str | None = None


class PgFileBackend:
    """Minimal path-keyed byte store in one PostgreSQL table.

    Replaces ``octop_harness.backends.postgres.PostgresBackend`` for the
    standalone service; the used surface is ``upload_files`` /
    ``download_files`` / ``delete_object`` / ``delete_prefix``.
    """

    def __init__(
        self,
        conninfo: str,
        *,
        schema: str,
        table: str,
    ) -> None:
        import psycopg

        if _IDENT.fullmatch(schema) is None or _IDENT.fullmatch(table) is None:
            raise ValueError(f"unsafe SQL identifier: {schema}.{table}")
        self._conninfo = conninfo
        self._qualified = f"{schema}.{table}"
        with psycopg.connect(conninfo, autocommit=True) as conn:
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {self._qualified} ("
                "path TEXT PRIMARY KEY, content BYTEA NOT NULL)"
            )

    def _connect(self):
        import psycopg

        return psycopg.connect(self._conninfo, autocommit=True)

    def upload_files(self, items: list[tuple[str, bytes]]) -> list[FileItem]:
        results: list[FileItem] = []
        with self._connect() as conn:
            for key, data in items:
                try:
                    conn.execute(
                        f"INSERT INTO {self._qualified} (path, content) VALUES (%s, %s) "
                        "ON CONFLICT (path) DO UPDATE SET content = EXCLUDED.content",
                        (key, psycopg.Binary(data)),
                    )
                    results.append(FileItem(path=key))
                except Exception as exc:  # noqa: BLE001 - surfaced per item
                    results.append(FileItem(path=key, error=str(exc)))
        return results

    def download_files(self, keys: list[str]) -> list[FileItem]:
        results: list[FileItem] = []
        with self._connect() as conn:
            for key in keys:
                row = conn.execute(
                    f"SELECT content FROM {self._qualified} WHERE path = %s", (key,)
                ).fetchone()
                if row is None or row[0] is None:
                    results.append(FileItem(path=key, error="not found"))
                else:
                    results.append(FileItem(path=key, content=bytes(row[0])))
        return results

    def delete_object(self, path: str) -> None:
        with self._connect() as conn:
            conn.execute(f"DELETE FROM {self._qualified} WHERE path = %s", (path,))

    def delete_prefix(self, path: str) -> int:
        prefix = path.rstrip("/")
        like = f"{prefix}/%" if prefix else "%"
        with self._connect() as conn:
            cur = conn.execute(f"DELETE FROM {self._qualified} WHERE path LIKE %s", (like,))
            return int(cur.rowcount or 0)


def open_postgres_files(
    database: DatabaseConfig,
    *,
    schema: str,
    table: str,
) -> PgFileBackend:
    """Return a file backend bound to ``schema.table`` on ``database``."""
    adopt_legacy_content_tables(database)
    return PgFileBackend(database.postgresql_conninfo(), schema=schema, table=table)


def adopt_legacy_content_tables(database: DatabaseConfig) -> None:
    """Move pre-unification content tables into ``public`` when they exist."""
    if not database.is_postgresql:
        return
    import psycopg

    with psycopg.connect(database.postgresql_conninfo(), autocommit=True) as conn:
        for schema, old_name, new_name in _LEGACY_TABLES:
            if _relation_exists(conn, "public", new_name):
                continue
            if not _relation_exists(conn, schema, old_name):
                continue
            conn.execute(
                f"ALTER TABLE {_q(schema)}.{_q(old_name)} SET SCHEMA public"
            )
            if old_name != new_name:
                conn.execute(f"ALTER TABLE public.{_q(old_name)} RENAME TO {_q(new_name)}")
        for schema in _LEGACY_SCHEMAS:
            exists = conn.execute(
                "SELECT 1 FROM pg_namespace WHERE nspname = %s",
                (schema,),
            ).fetchone()
            if exists is None:
                continue
            left = conn.execute(
                """
                SELECT 1
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = %s AND c.relkind = 'r'
                """,
                (schema,),
            ).fetchone()
            if left is None:
                conn.execute(f"DROP SCHEMA {_q(schema)}")


def _relation_exists(conn: Any, schema: str, name: str) -> bool:
    row = conn.execute("SELECT to_regclass(%s)", (f"{schema}.{name}",)).fetchone()
    return row is not None and row[0] is not None


def _q(name: str) -> str:
    if _IDENT.fullmatch(name) is None:
        raise ValueError(f"unsafe SQL identifier: {name}")
    return name
