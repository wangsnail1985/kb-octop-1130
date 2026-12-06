"""Knowledge base metadata — bases and document rows."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from kb.db.pool import DatabasePool
from kb.db.repos._base import DbRow, bool_int, map_rows, now_ts, partial_updates
from kb.knowledge.storage.relpath import (
    ancestor_dirs,
    normalize_kb_path,
    path_basename,
    path_is_direct_child,
    path_parent,
)
from kb.utils.ulid import new_short_id, new_ulid

_DIR_CONTENT_TYPE = "application/x-directory"

# Roles that see every department base inside their own school (read-only).
_SCHOOL_LEVEL_ROLES = frozenset({"system_admin", "school_admin"})
# Roles targeted by the personal-base ``role_manager`` share tier.
_MANAGER_ROLES = frozenset({"school_admin", "dept_admin"})


def _in_list(count: int) -> str:
    """``?, ?, ?`` placeholder list for an ``IN`` clause."""
    return ", ".join("?" for _ in range(count))


def department_ids_from_json(raw: object) -> list[str]:
    """Department ids from a mirror row's ``departments_json`` (deduped, ordered)."""
    try:
        items = json.loads(str(raw or "[]"))
    except (TypeError, ValueError):
        return []
    if not isinstance(items, list):
        return []
    seen: dict[str, None] = {}
    for item in items:
        if isinstance(item, dict):
            dept_id = str(item.get("dept_id") or "").strip()
            if dept_id:
                seen.setdefault(dept_id, None)
    return list(seen)


@dataclass(frozen=True)
class KnowledgeBaseRow:
    id: str
    pk: int
    owner_user_id: int
    name: str
    description: str
    default_open: bool
    shared: bool
    icon_name: str
    icon_url: str
    embedding_model: str
    embedding_dim: int
    doc_count: int
    max_documents: int
    created_at: int
    updated_at: int
    retrieval_mode: str = "basic"
    scope: str = "personal"
    school_id: str = ""
    department_id: str = ""
    share_scope: str = ""

    @classmethod
    def from_row(cls, r: DbRow) -> KnowledgeBaseRow:
        keys = frozenset(r.keys()) if hasattr(r, "keys") else frozenset()
        max_doc = int(r["max_documents"]) if "max_documents" in keys else 100
        icon_url = str(r["icon_url"] or "") if "icon_url" in keys else ""
        mode = str(r["retrieval_mode"] or "basic") if "retrieval_mode" in keys else "basic"
        scope = str(r["scope"] or "personal") if "scope" in keys else "personal"
        school_id = str(r["school_id"] or "") if "school_id" in keys else ""
        department_id = str(r["department_id"] or "") if "department_id" in keys else ""
        share_scope = str(r["share_scope"] or "") if "share_scope" in keys else ""
        return cls(
            id=str(r["knowledge_base_id"]),
            pk=int(r["id"]),
            owner_user_id=r["owner_user_id"],
            name=r["name"],
            description=r["description"],
            default_open=bool(r["default_open"]),
            shared=bool(r["shared"]),
            icon_name=str(r["icon_name"] or ""),
            icon_url=icon_url,
            embedding_model=r["embedding_model"],
            embedding_dim=r["embedding_dim"],
            doc_count=r["doc_count"],
            max_documents=max_doc,
            created_at=r["created_at"],
            updated_at=r["updated_at"],
            retrieval_mode=mode if mode in {"basic", "advanced"} else "basic",
            scope=scope if scope in {"personal", "school", "department"} else "personal",
            school_id=school_id,
            department_id=department_id,
            share_scope=share_scope,
        )


@dataclass(frozen=True)
class KnowledgeDocumentRow:
    id: str
    pk: int
    kb_id: str
    path: str
    filename: str
    is_dir: bool
    content_type: str
    byte_size: int
    content_hash: str
    status: str
    error_message: str
    chunk_count: int
    created_at: int
    updated_at: int

    @classmethod
    def from_row(cls, r: DbRow) -> KnowledgeDocumentRow:
        return cls(
            id=str(r["document_id"]),
            pk=int(r["id"]),
            kb_id=r["kb_id"],
            path=str(r["path"]),
            filename=str(r["filename"] or path_basename(str(r["path"]))),
            is_dir=bool(int(r["is_dir"])),
            content_type=r["content_type"],
            byte_size=r["byte_size"],
            content_hash=r["content_hash"],
            status=r["status"],
            error_message=r["error_message"],
            chunk_count=r["chunk_count"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )


class KnowledgeRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def _allocate_base_id(self) -> str:
        for _ in range(16):
            kb_id = new_short_id()
            if self.get_base(kb_id) is None:
                return kb_id
        raise RuntimeError("failed to allocate unique knowledge base id")

    def create_base(
        self,
        *,
        owner_user_id: int,
        name: str,
        description: str = "",
        default_open: bool = False,
        shared: bool = False,
        icon_name: str = "",
        icon_url: str = "",
        embedding_model: str = "",
        embedding_dim: int = 0,
        max_documents: int | None = None,
        scope: str = "personal",
        school_id: str = "",
        department_id: str = "",
        share_scope: str = "",
    ) -> KnowledgeBaseRow:
        kb_id = self._allocate_base_id()
        ts = now_ts()
        with self._db.transaction() as conn:
            if max_documents is None:
                # Rely on the column DEFAULT (100) for max_documents.
                conn.execute(
                    "INSERT INTO knowledge_bases("
                    "knowledge_base_id, owner_user_id, scope, school_id, department_id, share_scope, "
                    "name, description, default_open, shared, "
                    "icon_name, icon_url, embedding_model, embedding_dim, doc_count, "
                    "created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                    (
                        kb_id,
                        owner_user_id,
                        scope,
                        school_id,
                        department_id,
                        share_scope,
                        name,
                        description,
                        bool_int(default_open),
                        bool_int(shared),
                        icon_name,
                        icon_url,
                        embedding_model,
                        embedding_dim,
                        ts,
                        ts,
                    ),
                )
            else:
                conn.execute(
                    "INSERT INTO knowledge_bases("
                    "knowledge_base_id, owner_user_id, scope, school_id, department_id, share_scope, "
                    "name, description, default_open, shared, "
                    "icon_name, icon_url, embedding_model, embedding_dim, doc_count, max_documents, "
                    "created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)",
                    (
                        kb_id,
                        owner_user_id,
                        scope,
                        school_id,
                        department_id,
                        share_scope,
                        name,
                        description,
                        bool_int(default_open),
                        bool_int(shared),
                        icon_name,
                        icon_url,
                        embedding_model,
                        embedding_dim,
                        max_documents,
                        ts,
                        ts,
                    ),
                )
        row = self.get_base(kb_id)
        if row is None:
            raise RuntimeError(f"knowledge base insert failed: {kb_id}")
        return row

    def list_visible(self, user_id: int) -> list[KnowledgeBaseRow]:
        """Bases a non-admin user can see under the org-scope model.

        Own bases always; school bases for same-school users; department
        bases for members of that department; personal bases by their
        share_scope audience (department / school / role_manager / role_staff;
        legacy shared=1 rows stay visible to school-level admins).

        The caller's org facts are read once from the mirror row so the
        department filters compile to plain ``IN`` lists — the same SQL runs
        on SQLite and PostgreSQL with no dialect-specific JSON functions.
        """
        with self._db.connect() as conn:
            user = conn.execute(
                "SELECT role, school_id, departments_json FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if user is None:
            return []
        role = str(user["role"] or "dept_user")
        school_id = str(user["school_id"] or "")
        dept_ids = department_ids_from_json(user["departments_json"])
        school_level = role in _SCHOOL_LEVEL_ROLES
        manager_level = role in _MANAGER_ROLES
        staff_level = role == "dept_user"

        clauses: list[str] = ["kb.owner_user_id = ?"]
        params: list[object] = [user_id]

        # School-wide bases: readable inside the same school.
        clauses.append("(kb.scope = 'school' AND kb.school_id <> '' AND kb.school_id = ?)")
        params.append(school_id)

        # Department bases: members of that department; school-level roles get
        # read access to every department base of their own school. The
        # ``school_id`` guard keeps a dept_id that repeats across schools from
        # leaking another tenant's bases.
        dept_parts: list[str] = []
        if dept_ids:
            dept_parts.append(
                "(kb.department_id <> '' AND kb.school_id <> '' AND kb.school_id = ? "
                f"AND kb.department_id IN ({_in_list(len(dept_ids))}))"
            )
            params.append(school_id)
            params.extend(dept_ids)
        if school_level:
            dept_parts.append("(kb.school_id = ?)")
            params.append(school_id)
        if dept_parts:
            clauses.append("(kb.scope = 'department' AND (" + " OR ".join(dept_parts) + "))")

        # Personal bases: explicit members plus the share_scope audiences.
        personal_parts: list[str] = [
            "(EXISTS (SELECT 1 FROM knowledge_base_members m "
            "WHERE m.kb_id = kb.knowledge_base_id AND m.user_id = ?))"
        ]
        params.append(user_id)
        if dept_ids:
            personal_parts.append(
                "(kb.share_scope = 'department' AND kb.department_id <> '' "
                "AND kb.school_id <> '' AND kb.school_id = ? "
                f"AND kb.department_id IN ({_in_list(len(dept_ids))}))"
            )
            params.append(school_id)
            params.extend(dept_ids)
        personal_parts.append(
            "(kb.share_scope = 'school' AND kb.school_id <> '' AND kb.school_id = ?)"
        )
        params.append(school_id)
        if manager_level:
            personal_parts.append("(kb.share_scope = 'role_manager' AND kb.school_id = ?)")
            params.append(school_id)
        if staff_level:
            personal_parts.append("(kb.share_scope = 'role_staff' AND kb.school_id = ?)")
            params.append(school_id)
        if school_level:
            # Legacy shared=1 rows and any explicitly shared base stay visible
            # to school-level admins of the owning school.
            personal_parts.append(
                "(kb.share_scope = '' AND kb.shared = 1 AND kb.school_id = ?)"
            )
            params.append(school_id)
            personal_parts.append(
                "(kb.school_id = ? AND (kb.share_scope <> '' OR kb.shared = 1))"
            )
            params.append(school_id)
        clauses.append("(kb.scope = 'personal' AND (" + " OR ".join(personal_parts) + "))")

        sql = (
            "SELECT kb.* FROM knowledge_bases kb WHERE "
            + " OR ".join(clauses)
            + " ORDER BY kb.name"
        )
        with self._db.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return map_rows(rows, KnowledgeBaseRow)

    def list_all(self) -> list[KnowledgeBaseRow]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM knowledge_bases ORDER BY name").fetchall()
        return map_rows(rows, KnowledgeBaseRow)

    def list_school_ids(self) -> list[str]:
        """Distinct school ids owning at least one base (picker fallback source)."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT school_id FROM knowledge_bases "
                "WHERE school_id <> '' ORDER BY school_id"
            ).fetchall()
        return [str(r["school_id"]) for r in rows]

    def list_department_ids(self, school_id: str) -> list[str]:
        """Department ids that own a department base inside one school."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT department_id FROM knowledge_bases "
                "WHERE scope = 'department' AND school_id = ? AND department_id <> '' "
                "ORDER BY department_id",
                (school_id,),
            ).fetchall()
        return [str(r["department_id"]) for r in rows]

    def count_bases_for_owner(self, owner_user_id: int) -> int:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM knowledge_bases WHERE owner_user_id = ?",
                (owner_user_id,),
            ).fetchone()
        return int(row["c"]) if row else 0

    def is_member(self, kb_id: str, user_id: int) -> bool:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM knowledge_base_members WHERE kb_id = ? AND user_id = ?",
                (kb_id, user_id),
            ).fetchone()
        return row is not None

    def add_member(self, kb_id: str, user_id: int, role: str = "viewer") -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO knowledge_base_members(kb_id, user_id, role, created_at) "
                "VALUES (?, ?, ?, ?)",
                (kb_id, user_id, role, now_ts()),
            )

    def get_base(self, kb_id: str) -> KnowledgeBaseRow | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM knowledge_bases WHERE knowledge_base_id = ?",
                (kb_id,),
            ).fetchone()
        return KnowledgeBaseRow.from_row(r) if r else None

    def update_base(
        self,
        kb_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        default_open: bool | None = None,
        shared: bool | None = None,
        icon_name: str | None = None,
        icon_url: str | None = None,
        embedding_model: str | None = None,
        embedding_dim: int | None = None,
        doc_count: int | None = None,
        max_documents: int | None = None,
        retrieval_mode: str | None = None,
        share_scope: str | None = None,
    ) -> None:
        fields, params = partial_updates(
            [
                ("name", name),
                ("description", description),
                ("default_open", bool_int(default_open) if default_open is not None else None),
                ("shared", bool_int(shared) if shared is not None else None),
                ("icon_name", icon_name),
                ("icon_url", icon_url),
                ("embedding_model", embedding_model),
                ("embedding_dim", embedding_dim),
                ("doc_count", doc_count),
                ("max_documents", max_documents),
                ("retrieval_mode", retrieval_mode),
                ("share_scope", share_scope),
            ]
        )
        if not fields:
            return
        fields.append("updated_at = ?")
        params.append(now_ts())
        params.append(kb_id)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE knowledge_bases SET {', '.join(fields)} WHERE knowledge_base_id = ?",
                params,
            )

    def delete_base(self, kb_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM knowledge_bases WHERE knowledge_base_id = ?", (kb_id,))

    def _get_document_by_path(
        self, conn: object, kb_id: str, path: str
    ) -> KnowledgeDocumentRow | None:
        r = conn.execute(  # type: ignore[attr-defined]
            "SELECT * FROM knowledge_documents WHERE kb_id = ? AND path = ?",
            (kb_id, path),
        ).fetchone()
        return KnowledgeDocumentRow.from_row(r) if r else None

    def ensure_folder(self, kb_id: str, path: str) -> KnowledgeDocumentRow:
        rel = normalize_kb_path(path)
        if not rel:
            raise ValueError("invalid knowledge folder path")
        ts = now_ts()
        with self._db.transaction() as conn:
            for folder in ancestor_dirs(rel) + [rel]:
                existing = self._get_document_by_path(conn, kb_id, folder)
                if existing is not None:
                    if not existing.is_dir:
                        raise ValueError(f"path exists and is not a folder: {folder}")
                    continue
                conn.execute(
                    "INSERT INTO knowledge_documents("
                    "document_id, kb_id, path, filename, is_dir, content_type, byte_size, "
                    "content_hash, status, error_message, chunk_count, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, 1, ?, 0, '', 'ready', '', 0, ?, ?)",
                    (new_ulid(), kb_id, folder, path_basename(folder), _DIR_CONTENT_TYPE, ts, ts),
                )
        row = self.get_document_by_path(kb_id, rel)
        if row is None:
            raise RuntimeError(f"knowledge folder insert failed: {rel}")
        return row

    def create_document(
        self,
        *,
        kb_id: str,
        filename: str,
        content_type: str,
        byte_size: int,
        content_hash: str = "",
        status: str = "pending",
        max_documents: int | None = None,
        path: str | None = None,
    ) -> KnowledgeDocumentRow:
        rel = normalize_kb_path(path or filename)
        if not rel:
            raise ValueError("invalid knowledge document path")
        name = path_basename(rel)
        for folder in ancestor_dirs(rel):
            self.ensure_folder(kb_id, folder)
        doc_id = new_ulid()
        ts = now_ts()
        # Treat both None (caller did not specify) and 0 (per-base "unlimited"
        # sentinel) as unbounded. Otherwise 0 would be enforced literally as
        # "at most 0 documents" and reject every create.
        enforce_limit = max_documents is not None and max_documents > 0
        with self._db.transaction() as conn:
            if enforce_limit:
                cursor = conn.execute(
                    "UPDATE knowledge_bases SET doc_count = doc_count + 1, updated_at = ? "
                    "WHERE knowledge_base_id = ? AND doc_count < ?",
                    (ts, kb_id, max_documents),
                )
                if cursor.rowcount != 1:
                    raise ValueError(f"knowledge bases support at most {max_documents} documents")
            conn.execute(
                "INSERT INTO knowledge_documents("
                "document_id, kb_id, path, filename, is_dir, content_type, byte_size, "
                "content_hash, status, error_message, chunk_count, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, '', 0, ?, ?)",
                (doc_id, kb_id, rel, name, content_type, byte_size, content_hash, status, ts, ts),
            )
            if not enforce_limit:
                conn.execute(
                    "UPDATE knowledge_bases SET doc_count = doc_count + 1, updated_at = ? "
                    "WHERE knowledge_base_id = ?",
                    (ts, kb_id),
                )
        row = self.get_document(doc_id)
        if row is None:
            raise RuntimeError(f"knowledge document insert failed: {doc_id}")
        return row

    def list_documents(self, kb_id: str) -> list[KnowledgeDocumentRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM knowledge_documents WHERE kb_id = ? ORDER BY is_dir DESC, path",
                (kb_id,),
            ).fetchall()
        return map_rows(rows, KnowledgeDocumentRow)

    def list_children(self, kb_id: str, prefix: str = "") -> list[KnowledgeDocumentRow]:
        parent = normalize_kb_path(prefix)
        return [row for row in self.list_documents(kb_id) if path_is_direct_child(row.path, parent)]

    def get_document(self, doc_id: str) -> KnowledgeDocumentRow | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM knowledge_documents WHERE document_id = ?",
                (doc_id,),
            ).fetchone()
        return KnowledgeDocumentRow.from_row(r) if r else None

    def get_document_by_path(self, kb_id: str, path: str) -> KnowledgeDocumentRow | None:
        rel = normalize_kb_path(path)
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM knowledge_documents WHERE kb_id = ? AND path = ?",
                (kb_id, rel),
            ).fetchone()
        return KnowledgeDocumentRow.from_row(r) if r else None

    def update_document(
        self,
        doc_id: str,
        *,
        filename: str | None = None,
        content_type: str | None = None,
        byte_size: int | None = None,
        content_hash: str | None = None,
        status: str | None = None,
        error_message: str | None = None,
        chunk_count: int | None = None,
        path: str | None = None,
    ) -> None:
        fields, params = partial_updates(
            [
                ("filename", filename),
                ("path", normalize_kb_path(path) if path is not None else None),
                ("content_type", content_type),
                ("byte_size", byte_size),
                ("content_hash", content_hash),
                ("status", status),
                ("error_message", error_message),
                ("chunk_count", chunk_count),
            ]
        )
        if not fields:
            return
        fields.append("updated_at = ?")
        params.append(now_ts())
        params.append(doc_id)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE knowledge_documents SET {', '.join(fields)} WHERE document_id = ?",
                params,
            )

    def delete_document(self, doc_id: str) -> list[KnowledgeDocumentRow]:
        """Delete a file or a folder (and its descendants). Return removed rows."""
        ts = now_ts()
        document = self.get_document(doc_id)
        if document is None:
            return []
        with self._db.transaction() as conn:
            if document.is_dir:
                # Match descendants by a case-sensitive prefix, not ``path LIKE '<dir>/%'``:
                # ``_`` and ``%`` in a folder name are LIKE wildcards (deleting ``a_b`` also
                # matched ``axb/...``), and SQLite's LIKE is case-insensitive while PostgreSQL's
                # is not (deleting ``Docs`` also matched ``docs/...``). ``substr`` has the same
                # meaning on both backends.
                prefix = f"{document.path}/"
                rows = conn.execute(
                    "SELECT * FROM knowledge_documents WHERE kb_id = ? AND "
                    "(path = ? OR substr(path, 1, ?) = ?)",
                    (document.kb_id, document.path, len(prefix), prefix),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM knowledge_documents WHERE document_id = ?",
                    (doc_id,),
                ).fetchall()
            removed = map_rows(rows, KnowledgeDocumentRow)
            file_count = sum(1 for row in removed if not row.is_dir)
            ids = [row.id for row in removed]
            if ids:
                placeholders = ", ".join("?" * len(ids))
                conn.execute(
                    f"DELETE FROM knowledge_documents WHERE document_id IN ({placeholders})",
                    ids,
                )
            if file_count:
                conn.execute(
                    "UPDATE knowledge_bases SET doc_count = CASE "
                    "WHEN doc_count > ? THEN doc_count - ? ELSE 0 END, "
                    "updated_at = ? WHERE knowledge_base_id = ?",
                    (file_count, file_count, ts, document.kb_id),
                )
        return removed

    def count_documents(self, kb_id: str) -> int:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM knowledge_documents WHERE kb_id = ? AND is_dir = 0",
                (kb_id,),
            ).fetchone()
        return int(row["n"]) if row else 0

    def reindex_all_documents(self, embedding_model: str) -> list[KnowledgeDocumentRow]:
        """Reset all document work after changing the shared embedding model."""
        ts = now_ts()
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE knowledge_bases SET embedding_model = ?, embedding_dim = 0, updated_at = ?",
                (embedding_model, ts),
            )
            conn.execute(
                "UPDATE knowledge_documents "
                "SET status = 'pending', error_message = '', chunk_count = 0, updated_at = ? "
                "WHERE is_dir = 0",
                (ts,),
            )
            rows = conn.execute(
                "SELECT * FROM knowledge_documents WHERE status = 'pending' AND is_dir = 0 "
                "ORDER BY kb_id, document_id"
            ).fetchall()
        return map_rows(rows, KnowledgeDocumentRow)

    def rename_document(
        self, kb_id: str, doc_id: str, new_name: str
    ) -> KnowledgeDocumentRow | None:
        """Rename a document (file or folder), rewriting descendant paths for folders."""
        document = self.get_document(doc_id)
        if document is None or document.kb_id != kb_id:
            return None
        parent = path_parent(document.path)
        return self._relocate_document(document, normalize_kb_path(f"{parent}/{new_name}"))

    def move_document(
        self, kb_id: str, doc_id: str, target_folder: str
    ) -> KnowledgeDocumentRow | None:
        """Move a document (file or folder) under ``target_folder`` (``""`` = root).

        Chunks and original files are keyed by document id, so only paths change.
        """
        document = self.get_document(doc_id)
        if document is None or document.kb_id != kb_id:
            return None
        return self._relocate_document(
            document, normalize_kb_path(f"{target_folder}/{path_basename(document.path)}")
        )

    def list_subtree(self, document: KnowledgeDocumentRow) -> list[KnowledgeDocumentRow]:
        """The document itself plus, for a folder, everything below it."""
        if not document.is_dir:
            return [document]
        prefix = f"{document.path}/"
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM knowledge_documents WHERE kb_id = ? AND "
                "(path = ? OR substr(path, 1, ?) = ?) ORDER BY is_dir DESC, path",
                (document.kb_id, document.path, len(prefix), prefix),
            ).fetchall()
        return map_rows(rows, KnowledgeDocumentRow)

    def move_to_base(
        self,
        document: KnowledgeDocumentRow,
        *,
        target_kb_id: str,
        target_folder: str,
        max_documents: int,
        reindex_ids: Sequence[str] = (),
    ) -> KnowledgeDocumentRow | None:
        """Move a document (and a folder's subtree) into ``target_folder`` of another base.

        Document counts move with the files. ``max_documents`` > 0 caps the target;
        exceeding it raises ``ValueError`` and changes nothing. Files in
        ``reindex_ids`` go back to ``pending`` for the target to index again.
        """
        subtree = self.list_subtree(document)
        file_count = sum(1 for row in subtree if not row.is_dir)
        new_path = normalize_kb_path(f"{target_folder}/{path_basename(document.path)}")
        ts = now_ts()
        with self._db.transaction() as conn:
            if file_count:
                if max_documents > 0:
                    cursor = conn.execute(
                        "UPDATE knowledge_bases SET doc_count = doc_count + ?, updated_at = ? "
                        "WHERE knowledge_base_id = ? AND doc_count + ? <= ?",
                        (file_count, ts, target_kb_id, file_count, max_documents),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError(
                            f"knowledge bases support at most {max_documents} documents"
                        )
                else:
                    conn.execute(
                        "UPDATE knowledge_bases SET doc_count = doc_count + ?, updated_at = ? "
                        "WHERE knowledge_base_id = ?",
                        (file_count, ts, target_kb_id),
                    )
                conn.execute(
                    "UPDATE knowledge_bases SET doc_count = CASE "
                    "WHEN doc_count > ? THEN doc_count - ? ELSE 0 END, "
                    "updated_at = ? WHERE knowledge_base_id = ?",
                    (file_count, file_count, ts, document.kb_id),
                )
            if document.is_dir:
                prefix = f"{document.path}/"
                conn.execute(
                    "UPDATE knowledge_documents SET "
                    "kb_id = ?, path = ? || substr(path, ?), updated_at = ? "
                    "WHERE kb_id = ? AND substr(path, 1, ?) = ?",
                    (
                        target_kb_id,
                        new_path,
                        len(document.path) + 1,
                        ts,
                        document.kb_id,
                        len(prefix),
                        prefix,
                    ),
                )
            conn.execute(
                "UPDATE knowledge_documents SET "
                "kb_id = ?, filename = ?, path = ?, updated_at = ? "
                "WHERE document_id = ?",
                (target_kb_id, path_basename(new_path), new_path, ts, document.id),
            )
            for doc_id in reindex_ids:
                conn.execute(
                    "UPDATE knowledge_documents SET "
                    "status = 'pending', error_message = '', chunk_count = 0, updated_at = ? "
                    "WHERE document_id = ?",
                    (ts, doc_id),
                )
        return self.get_document(document.id)

    def _relocate_document(
        self, document: KnowledgeDocumentRow, new_path: str
    ) -> KnowledgeDocumentRow | None:
        """Give a document a new path, carrying a folder's descendants along."""
        ts = now_ts()
        with self._db.transaction() as conn:
            if document.is_dir:
                # Rewrite the folder's own prefix once across all descendants.
                prefix = f"{document.path}/"
                conn.execute(
                    "UPDATE knowledge_documents SET "
                    "path = ? || substr(path, ?), updated_at = ? "
                    "WHERE kb_id = ? AND substr(path, 1, ?) = ?",
                    (new_path, len(document.path) + 1, ts, document.kb_id, len(prefix), prefix),
                )
            conn.execute(
                "UPDATE knowledge_documents SET "
                "filename = ?, path = ?, updated_at = ? "
                "WHERE document_id = ?",
                (path_basename(new_path), new_path, ts, document.id),
            )
        return self.get_document(document.id)

    def resume_pending_documents(self) -> list[KnowledgeDocumentRow]:
        """Return pending work after resetting jobs interrupted while processing."""
        ts = now_ts()
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE knowledge_documents "
                "SET status = 'pending', error_message = '', updated_at = ? "
                "WHERE status = 'processing' AND is_dir = 0",
                (ts,),
            )
            rows = conn.execute(
                "SELECT * FROM knowledge_documents WHERE status = 'pending' AND is_dir = 0 "
                "ORDER BY kb_id, document_id"
            ).fetchall()
        return map_rows(rows, KnowledgeDocumentRow)
