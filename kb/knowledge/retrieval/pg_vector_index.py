"""pgvector chunk index for one knowledge base.

``CREATE EXTENSION vector`` is an operator step (see
``deploy/docker/postgres/init-vector.sql`` and ADR 002). This module only creates
``public.knowledge_chunks`` once the ``vector`` type exists.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from kb.config import DatabaseConfig
from kb.db.file_store import KNOWLEDGE_CHUNKS, adopt_legacy_content_tables
from kb.knowledge.retrieval.vector_index import Hit

_TABLE = f"public.{KNOWLEDGE_CHUNKS}"


def _vector_literal(values: Sequence[float]) -> str:
    return "[" + ",".join(format(float(value), ".8g") for value in values) + "]"


class PgVectorKnowledgeIndex:
    """Cosine search over ``public.knowledge_chunks`` for one knowledge base."""

    def __init__(self, kb_id: str, database: DatabaseConfig) -> None:
        self._kb_id = kb_id
        self._database = database
        self._conninfo = database.postgresql_conninfo()
        self._ensure_schema()

    def _connect(self) -> Any:
        import psycopg

        return psycopg.connect(self._conninfo)

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            present = conn.execute("SELECT 1 FROM pg_type WHERE typname = 'vector'").fetchone()
            if present is None:
                raise RuntimeError(
                    "pgvector is not installed on this PostgreSQL. "
                    "Run CREATE EXTENSION vector (deploy/docker/postgres/init-vector.sql) "
                    "before using knowledge search with database.driver=postgresql."
                )
            adopt_legacy_content_tables(self._database)
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {_TABLE} (
                    kb_id TEXT NOT NULL,
                    chunk_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    ordinal INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    embedding vector NOT NULL,
                    meta_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                    page INTEGER,
                    anchor TEXT,
                    PRIMARY KEY (kb_id, chunk_id)
                )
                """
            )
            self._ensure_anchor_columns(conn)
            conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_doc
                ON {_TABLE} (kb_id, doc_id)
                """
            )
            conn.commit()

    @staticmethod
    def _ensure_anchor_columns(conn: Any) -> None:
        """Add the anchor columns to tables written before they existed."""
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = %s AND column_name IN ('page', 'anchor')",
            (KNOWLEDGE_CHUNKS,),
        ).fetchall()
        columns = {str(row[0]) for row in rows}
        if "page" not in columns:
            conn.execute(f"ALTER TABLE {_TABLE} ADD COLUMN page INTEGER")
        if "anchor" not in columns:
            conn.execute(f"ALTER TABLE {_TABLE} ADD COLUMN anchor TEXT")

    def replace_doc_chunks(
        self,
        doc_id: str,
        texts: Sequence[str],
        embeddings: Sequence[Sequence[float]],
        *,
        metadata: Sequence[dict[str, object]] | None = None,
        pages: Sequence[int | None] | None = None,
        anchors: Sequence[str | None] | None = None,
    ) -> None:
        if len(texts) != len(embeddings):
            raise ValueError("texts and embeddings must have the same length")
        if metadata is not None and len(metadata) != len(texts):
            raise ValueError("metadata and texts must have the same length")
        if pages is not None and len(pages) != len(texts):
            raise ValueError("pages and texts must have the same length")
        if anchors is not None and len(anchors) != len(texts):
            raise ValueError("anchors and texts must have the same length")
        from psycopg.types.json import Jsonb

        rows: list[tuple[object, ...]] = []
        for ordinal, (text, embedding) in enumerate(zip(texts, embeddings, strict=True)):
            vector = [float(value) for value in embedding]
            if not vector:
                raise ValueError("embedding cannot be empty")
            meta = metadata[ordinal] if metadata is not None else {}
            page = pages[ordinal] if pages is not None else None
            anchor = anchors[ordinal] if anchors is not None else None
            rows.append(
                (
                    self._kb_id,
                    f"{doc_id}:{ordinal}",
                    doc_id,
                    ordinal,
                    text,
                    _vector_literal(vector),
                    Jsonb(meta),
                    int(page) if page is not None else None,
                    anchor,
                )
            )
        with self._connect() as conn:
            conn.execute(
                f"DELETE FROM {_TABLE} WHERE kb_id = %s AND doc_id = %s",
                (self._kb_id, doc_id),
            )
            if rows:
                with conn.cursor() as cur:
                    cur.executemany(
                        f"""
                        INSERT INTO {_TABLE}
                            (kb_id, chunk_id, doc_id, ordinal, text, embedding, meta_json,
                             page, anchor)
                        VALUES (%s, %s, %s, %s, %s, %s::vector, %s, %s, %s)
                        """,
                        rows,
                    )
            conn.commit()

    def list_doc_chunks(self, doc_id: str) -> list[tuple[int, str]]:
        """Return stored slices for one document, in ordinal order."""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT ordinal, text FROM {_TABLE}
                WHERE kb_id = %s AND doc_id = %s
                ORDER BY ordinal
                """,
                (self._kb_id, doc_id),
            ).fetchall()
        return [(int(ordinal), str(text)) for ordinal, text in rows]

    def read_doc_chunks(
        self, doc_id: str
    ) -> list[tuple[str, list[float], dict[str, object], int | None, str | None]]:
        """Return one document's chunks as ``(text, embedding, metadata, page, anchor)``."""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT text, embedding::text, meta_json, page, anchor FROM {_TABLE}
                WHERE kb_id = %s AND doc_id = %s
                ORDER BY ordinal
                """,
                (self._kb_id, doc_id),
            ).fetchall()
        chunks: list[tuple[str, list[float], dict[str, object], int | None, str | None]] = []
        for text, embedding, meta_json, page, anchor in rows:
            decoded = json.loads(meta_json) if isinstance(meta_json, str) else meta_json
            chunks.append(
                (
                    str(text),
                    [float(value) for value in json.loads(embedding)],
                    decoded if isinstance(decoded, dict) else {},
                    int(page) if page is not None else None,
                    str(anchor) if anchor is not None else None,
                )
            )
        return chunks

    def delete_doc(self, doc_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                f"DELETE FROM {_TABLE} WHERE kb_id = %s AND doc_id = %s",
                (self._kb_id, doc_id),
            )
            conn.commit()

    def lexicon_search(self, query: str, k: int) -> list[Hit]:
        """Exact-term path: ILIKE pre-filter on text/anchor, coverage scoring."""
        from kb.knowledge.retrieval.lexicon import like_patterns, rank_rows, terms

        term_list = terms(query)
        if k <= 0 or not term_list:
            return []
        patterns = like_patterns(term_list)
        clause = " OR ".join(
            "text ILIKE %s ESCAPE '\\' OR anchor ILIKE %s ESCAPE '\\'" for _ in patterns
        )
        params: list[str] = [pattern for pattern in patterns for _ in (0, 1)]
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT chunk_id, doc_id, ordinal, text, page, anchor FROM {_TABLE} "
                f"WHERE kb_id = %s AND ({clause})",
                (self._kb_id, *params),
            ).fetchall()
        return rank_rows(
            [(str(row[0]), str(row[1]), int(row[2]), str(row[3]), row[4], row[5]) for row in rows],
            term_list,
            k=k,
        )

    def delete_kb(self) -> None:
        with self._connect() as conn:
            conn.execute(
                f"DELETE FROM {_TABLE} WHERE kb_id = %s",
                (self._kb_id,),
            )
            conn.commit()

    def search(self, query_vec: Sequence[float], k: int) -> list[Hit]:
        if k <= 0:
            return []
        query = [float(value) for value in query_vec]
        if not query:
            raise ValueError("query vector cannot be empty")
        if all(value == 0 for value in query):
            raise ValueError("query vector cannot be zero")
        literal = _vector_literal(query)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT chunk_id, doc_id, ordinal, text, meta_json, page, anchor,
                       1 - (embedding <=> %s::vector) AS score
                FROM {_TABLE}
                WHERE kb_id = %s
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (literal, self._kb_id, literal, k),
            ).fetchall()
        hits: list[Hit] = []
        for chunk_id, doc_id, ordinal, text, meta_json, page, anchor, score in rows:
            decoded = meta_json
            if isinstance(decoded, str):
                decoded = json.loads(decoded)
            hits.append(
                Hit(
                    chunk_id=str(chunk_id),
                    doc_id=str(doc_id),
                    ordinal=int(ordinal),
                    text=str(text),
                    score=float(score),
                    metadata=decoded if isinstance(decoded, dict) else {},
                    page=int(page) if page is not None else None,
                    anchor=str(anchor) if anchor is not None else None,
                )
            )
        return hits
