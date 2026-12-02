"""Platform repos: identity mirror, MCP API keys, model providers."""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from typing import Any

from kb.db.pool import DatabasePool
from kb.db.repos._base import DbRow, map_rows, now_ts
from kb.utils.ulid import new_short_id

# ---------------------------------------------------------------------------
# Identity mirror (design doc §6: no user management, refreshed at login)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UserRow:
    id: int
    sub: str
    name: str
    role: str
    school_id: str
    school_name: str
    departments: tuple[dict[str, str], ...]
    created_at: int
    updated_at: int

    @property
    def is_admin(self) -> bool:
        return self.role == "system_admin"

    @property
    def department_ids(self) -> list[str]:
        return [str(d.get("dept_id") or "") for d in self.departments if d.get("dept_id")]

    @classmethod
    def from_row(cls, r: DbRow) -> UserRow:
        raw = r["departments_json"] if "departments_json" in frozenset(r.keys()) else "[]"
        try:
            departments = json.loads(str(raw or "[]"))
        except json.JSONDecodeError:
            departments = []
        return cls(
            id=int(r["id"]),
            sub=str(r["sub"]),
            name=str(r["name"] or ""),
            role=str(r["role"] or "dept_user"),
            school_id=str(r["school_id"] or ""),
            school_name=str(r["school_name"] or "") if "school_name" in frozenset(r.keys()) else "",
            departments=tuple(d for d in departments if isinstance(d, dict)),
            created_at=int(r["created_at"]),
            updated_at=int(r["updated_at"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "sub": self.sub,
            "name": self.name,
            "role": self.role,
            "school_id": self.school_id,
            "school_name": self.school_name,
            "departments": list(self.departments),
            "is_admin": self.is_admin,
        }


class UserRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def upsert_from_claims(
        self,
        *,
        sub: str,
        name: str,
        role: str,
        school_id: str,
        departments: list[dict[str, str]],
        school_name: str = "",
    ) -> UserRow:
        """Create or refresh the mirror row for one external identity."""
        ts = now_ts()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO users(sub, name, role, school_id, school_name, departments_json, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(sub) DO UPDATE SET "
                "name = excluded.name, role = excluded.role, "
                "school_id = excluded.school_id, school_name = excluded.school_name, "
                "departments_json = excluded.departments_json, updated_at = excluded.updated_at",
                (sub, name, role, school_id, school_name, json.dumps(departments or []), ts, ts),
            )
        row = self.get_by_sub(sub)
        if row is None:
            raise RuntimeError(f"user mirror upsert failed: {sub}")
        return row

    def get_by_sub(self, sub: str) -> UserRow | None:
        with self._db.connect() as conn:
            r = conn.execute("SELECT * FROM users WHERE sub = ?", (sub,)).fetchone()
        return UserRow.from_row(r) if r else None

    def get(self, user_id: int) -> UserRow | None:
        with self._db.connect() as conn:
            r = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return UserRow.from_row(r) if r else None

    def list_all(self) -> list[UserRow]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
        return map_rows(rows, UserRow)

    def list_by_school(self, school_id: str) -> list[UserRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM users WHERE school_id = ? ORDER BY id", (school_id,)
            ).fetchall()
        return map_rows(rows, UserRow)

    def list_org_facts(self) -> list[dict[str, str]]:
        """School/name/departments only — for org pickers without hydrating rows."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT school_id, school_name, departments_json FROM users ORDER BY id"
            ).fetchall()
        return [
            {
                "school_id": str(r["school_id"] or ""),
                "school_name": str(r["school_name"] or ""),
                "departments_json": str(r["departments_json"] or "[]"),
            }
            for r in rows
        ]

    def list_org_facts_by_school(self, school_id: str) -> list[dict[str, str]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT school_id, school_name, departments_json FROM users "
                "WHERE school_id = ? ORDER BY id",
                (school_id,),
            ).fetchall()
        return [
            {
                "school_id": str(r["school_id"] or ""),
                "school_name": str(r["school_name"] or ""),
                "departments_json": str(r["departments_json"] or "[]"),
            }
            for r in rows
        ]


# ---------------------------------------------------------------------------
# MCP API keys (design doc §5.3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ApiKeyRow:
    id: str
    pk: int
    name: str
    key_hash: str
    key_prefix: str
    bound_type: str
    school_id: str
    department_id: str
    created_by_sub: str
    created_at: int
    last_used_at: int | None
    revoked_at: int | None

    @property
    def active(self) -> bool:
        return self.revoked_at is None

    @classmethod
    def from_row(cls, r: DbRow) -> ApiKeyRow:
        return cls(
            id=str(r["key_id"]),
            pk=int(r["id"]),
            name=str(r["name"] or ""),
            key_hash=str(r["key_hash"]),
            key_prefix=str(r["key_prefix"] or ""),
            bound_type=str(r["bound_type"] or "system"),
            school_id=str(r["school_id"] or ""),
            department_id=str(r["department_id"] or ""),
            created_by_sub=str(r["created_by_sub"] or ""),
            created_at=int(r["created_at"]),
            last_used_at=int(r["last_used_at"]) if r["last_used_at"] is not None else None,
            revoked_at=int(r["revoked_at"]) if r["revoked_at"] is not None else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "keyPrefix": self.key_prefix,
            "boundType": self.bound_type,
            "schoolId": self.school_id,
            "departmentId": self.department_id,
            "createdBy": self.created_by_sub,
            "createdAt": self.created_at,
            "lastUsedAt": self.last_used_at,
            "revokedAt": self.revoked_at,
            "active": self.active,
        }


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


class ApiKeyRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def create(
        self,
        *,
        name: str,
        bound_type: str,
        school_id: str = "",
        department_id: str = "",
        created_by_sub: str = "",
    ) -> tuple[ApiKeyRow, str]:
        """Issue one key; return (row, raw secret). The raw secret is shown once."""
        raw = "ok_" + secrets.token_urlsafe(24)
        key_id = new_short_id()
        prefix = raw[:7] + "…" + raw[-4:]
        ts = now_ts()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO mcp_api_keys("
                "key_id, name, key_hash, key_prefix, bound_type, school_id, department_id, "
                "created_by_sub, created_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key_id,
                    name,
                    hash_api_key(raw),
                    prefix,
                    bound_type,
                    school_id,
                    department_id,
                    created_by_sub,
                    ts,
                ),
            )
        row = self.get(key_id)
        if row is None:
            raise RuntimeError(f"api key insert failed: {key_id}")
        return row, raw

    def get(self, key_id: str) -> ApiKeyRow | None:
        with self._db.connect() as conn:
            r = conn.execute("SELECT * FROM mcp_api_keys WHERE key_id = ?", (key_id,)).fetchone()
        return ApiKeyRow.from_row(r) if r else None

    def find_by_raw_key(self, raw_key: str) -> ApiKeyRow | None:
        digest = hash_api_key(raw_key)
        with self._db.connect() as conn:
            r = conn.execute("SELECT * FROM mcp_api_keys WHERE key_hash = ?", (digest,)).fetchone()
        return ApiKeyRow.from_row(r) if r else None

    def touch(self, key_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE mcp_api_keys SET last_used_at = ? WHERE key_id = ?",
                (now_ts(), key_id),
            )

    def revoke(self, key_id: str) -> bool:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE mcp_api_keys SET revoked_at = ? WHERE key_id = ? AND revoked_at IS NULL",
                (now_ts(), key_id),
            )
            return cursor.rowcount > 0

    def list_all(self) -> list[ApiKeyRow]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM mcp_api_keys ORDER BY id DESC").fetchall()
        return map_rows(rows, ApiKeyRow)


# ---------------------------------------------------------------------------
# Model providers (OpenAI-compatible; design doc §7.3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProviderRow:
    id: str
    pk: int
    name: str
    kind: str
    base_url: str
    api_key: str
    models_json: str
    extra_json: str
    created_at: int
    updated_at: int

    @property
    def enabled(self) -> bool:
        """Always usable: readiness is base_url + api_key + matching model."""
        return bool(self.base_url and self.api_key)

    def models(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.models_json or "[]")
        except json.JSONDecodeError:
            return []
        return [m for m in data if isinstance(m, dict)]

    def get_models(self) -> list[dict[str, Any]]:
        return self.models()

    @classmethod
    def from_row(cls, r: DbRow) -> ProviderRow:
        return cls(
            id=str(r["provider_id"]),
            pk=int(r["id"]),
            name=str(r["name"] or ""),
            kind=str(r["kind"] or "openai"),
            base_url=str(r["base_url"] or ""),
            api_key=str(r["api_key"] or ""),
            models_json=str(r["models_json"] or "[]"),
            extra_json=str(r["extra_json"] or "{}"),
            created_at=int(r["created_at"]),
            updated_at=int(r["updated_at"]),
        )


class ProviderRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def upsert(
        self,
        *,
        name: str,
        base_url: str,
        api_key: str,
        models: list[dict[str, Any]] | None = None,
        extra: dict[str, Any] | None = None,
        kind: str = "openai",
    ) -> ProviderRow:
        """Create or replace the provider with this name (single-tenant registry)."""
        ts = now_ts()
        with self._db.transaction() as conn:
            existing = conn.execute(
                "SELECT provider_id FROM model_providers WHERE name = ?", (name,)
            ).fetchone()
            if existing is not None:
                conn.execute(
                    "UPDATE model_providers SET kind = ?, base_url = ?, api_key = ?, "
                    "models_json = ?, extra_json = ?, updated_at = ? WHERE provider_id = ?",
                    (
                        kind,
                        base_url,
                        api_key,
                        json.dumps(models or []),
                        json.dumps(extra or {}),
                        ts,
                        str(existing["provider_id"]),
                    ),
                )
                provider_id = str(existing["provider_id"])
            else:
                provider_id = new_short_id()
                conn.execute(
                    "INSERT INTO model_providers("
                    "provider_id, name, kind, base_url, api_key, models_json, extra_json, "
                    "created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        provider_id,
                        name,
                        kind,
                        base_url,
                        api_key,
                        json.dumps(models or []),
                        json.dumps(extra or {}),
                        ts,
                        ts,
                    ),
                )
        row = self.get(provider_id)
        if row is None:
            raise RuntimeError(f"provider upsert failed: {name}")
        return row

    @staticmethod
    def _hydrate(row: ProviderRow) -> ProviderRow:
        from dataclasses import replace
        from kb.model_config import resolve_provider_api_key

        resolved_key = resolve_provider_api_key(row)
        if resolved_key == row.api_key:
            return row
        return replace(row, api_key=resolved_key)

    def get(self, provider_id: str) -> ProviderRow | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM model_providers WHERE provider_id = ?", (provider_id,)
            ).fetchone()
        return self._hydrate(ProviderRow.from_row(r)) if r else None

    def list_all(self) -> list[ProviderRow]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM model_providers ORDER BY id").fetchall()
        return [self._hydrate(row) for row in map_rows(rows, ProviderRow)]

    def delete(self, provider_id: str) -> bool:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM model_providers WHERE provider_id = ?", (provider_id,)
            )
            return cursor.rowcount > 0
