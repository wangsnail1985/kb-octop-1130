"""Scope resolution: identity → visible knowledge bases (design doc §4.2).

Single exit point shared by the HTTP router and the MCP gateway.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kb.auth.identity import Identity
from kb.errors import ErrorCode, KbError

# Roles allowed to create each scope of knowledge base.
# 部门用户(dept_user)不建库:纯只读消费者(§角色视图需求)。
CREATE_ALLOWED: dict[str, set[str]] = {
    "personal": {"system_admin", "school_admin", "dept_admin"},
    "school": {"system_admin", "school_admin"},
    "department": {"system_admin", "dept_admin"},
}


def can_create(identity: Identity, scope: str) -> bool:
    if identity.is_admin:
        return True
    return identity.role in CREATE_ALLOWED.get(scope, set())


def require_can_create(identity: Identity, scope: str) -> None:
    if not can_create(identity, scope):
        raise KbError(ErrorCode.FORBIDDEN, "role cannot create this scope of knowledge base")


@dataclass(frozen=True)
class KeyScope:
    """Resolved API-key caller: org identity + the KB ids it may search."""

    key_id: str
    bound_type: str
    is_admin: bool
    knowledge_base_ids: list[str]
    actor_user_id: int = 0
    locale: str = "zh"


def resolve_key_scope(services: Any, raw_key: str, locale: str = "zh") -> KeyScope:
    """Authenticate an MCP caller by API key and resolve its visible KB set.

    Binding shapes (design doc §5.3):
    - ``system``: search every base;
    - ``school``: that school's school-scope (public) bases;
    - ``department``: the bound department's bases + that school's public bases.
    """
    row = services.apikey_repo.find_by_raw_key(raw_key)
    if row is None or not row.active:
        raise KbError(ErrorCode.AUTH_FAILED, "api key is invalid or revoked")
    services.apikey_repo.touch(row.id)
    if row.bound_type == "system":
        base_rows = services.knowledge_repo.list_all()
    else:
        all_rows = services.knowledge_repo.list_all()
        base_rows = [
            base
            for base in all_rows
            if (base.scope == "school" and base.school_id == row.school_id)
            or (
                base.scope == "department"
                and bool(row.school_id)
                and base.school_id == row.school_id
                and bool(row.department_id)
                and base.department_id == row.department_id
            )
        ]
    return KeyScope(
        key_id=row.id,
        bound_type=row.bound_type,
        is_admin=False,
        knowledge_base_ids=[base.id for base in base_rows],
        locale=locale,
    )


def default_scope_for_create(identity: Identity) -> tuple[str, str, str]:
    """The (scope, school_id, department_id) implied by a creator's role."""
    if identity.role == "school_admin" and identity.school_id:
        return ("school", identity.school_id, "")
    if identity.role == "dept_admin" and identity.department_ids:
        return ("department", identity.school_id, identity.department_ids[0])
    return ("personal", identity.school_id, "")
