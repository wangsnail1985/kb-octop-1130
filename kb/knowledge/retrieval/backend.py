"""Choose knowledge file and vector storage from the control-plane driver."""

from __future__ import annotations

from typing import Any, cast

from kb.config import DatabaseConfig
from kb.knowledge.retrieval.vector_index import KnowledgeIndex
from kb.knowledge.retrieval.page_index import PageIndexStore, PgPageIndex, SqlitePageIndex
from kb.knowledge.retrieval.pg_vector_index import PgVectorKnowledgeIndex


def postgres_database(source: Any) -> DatabaseConfig | None:
    """Return the PostgreSQL config when *source* is a PG control plane.

    *source* may be a config, a services object, or a server handle.
    SQLite (and missing config) returns ``None`` so callers keep local files.
    """
    config = getattr(source, "config", None)
    if config is None:
        services = getattr(source, "services", None)
        config = getattr(services, "config", None) if services is not None else None
    if config is None:
        config = getattr(source, "_config", None)
    database = getattr(config, "database", None) if config is not None else None
    if database is None and getattr(source, "is_postgresql", False):
        database = source
    if database is None or not getattr(database, "is_postgresql", False):
        return None
    return cast(DatabaseConfig, database)


def open_knowledge_index(services: Any, kb_id: str) -> KnowledgeIndex | PgVectorKnowledgeIndex:
    """SQLite sidecar index, or pgvector when the control plane is PostgreSQL."""
    database = postgres_database(services)
    if database is None:
        return KnowledgeIndex(kb_id)
    return PgVectorKnowledgeIndex(kb_id, database)


def open_page_index(services: Any, kb_id: str) -> PageIndexStore:
    """Page-index tree in the sidecar, or the PG table on PostgreSQL."""
    database = postgres_database(services)
    if database is None:
        return SqlitePageIndex(kb_id)
    return PgPageIndex(kb_id, database)
