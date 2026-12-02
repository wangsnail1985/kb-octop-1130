"""Identity types for the standalone knowledge service.

``Identity`` is derived from either an external OIDC token or a dev-mode
login, then persisted as a session JWT. ``UserRow`` (mirror) carries the
org fields used for scope decisions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ROLES = ("system_admin", "school_admin", "dept_admin", "dept_user")


@dataclass(frozen=True)
class Identity:
    sub: str
    name: str
    role: str
    school_id: str = ""
    school_name: str = ""
    departments: tuple[dict[str, str], ...] = field(default_factory=tuple)
    user_id: int = 0  # mirror table PK, filled after upsert

    @property
    def is_admin(self) -> bool:
        return self.role == "system_admin"

    @property
    def department_ids(self) -> list[str]:
        return [str(d.get("dept_id") or "") for d in self.departments if d.get("dept_id")]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.user_id,
            "sub": self.sub,
            "name": self.name,
            "role": self.role,
            "school_id": self.school_id,
            "school_name": self.school_name,
            "departments": list(self.departments),
            "is_admin": self.is_admin,
            "user_id": self.user_id,
        }


def parse_departments(raw: Any) -> tuple[dict[str, str], ...]:
    """Accept ``[{dept_id, name, ...}]`` and keep the string fields we need."""
    if not isinstance(raw, list):
        return ()
    out: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        dept_id = str(item.get("dept_id") or item.get("id") or "").strip()
        if not dept_id:
            continue
        out.append(
            {
                "dept_id": dept_id,
                "name": str(item.get("name") or ""),
                "school_id": str(item.get("school_id") or ""),
                "school_name": str(item.get("school_name") or ""),
            }
        )
    return tuple(out)


def identity_from_claims(claims: dict[str, Any]) -> Identity:
    """Build an Identity from the external token claims (design doc §4.1)."""
    sub = str(claims.get("sub") or "").strip()
    if not sub:
        raise ValueError("token has no sub claim")
    role = str(claims.get("role") or claims.get("kb_role") or "dept_user").strip()
    if role not in ROLES:
        role = "dept_user"
    departments = parse_departments(claims.get("departments"))
    school_id = str(claims.get("school_id") or "").strip()
    if not school_id and departments:
        school_id = departments[0].get("school_id", "")
    school_name = str(claims.get("school_name") or "")
    if not school_name and departments:
        school_name = departments[0].get("school_name", "")
    return Identity(
        sub=sub,
        name=str(claims.get("name") or sub),
        role=role,
        school_id=school_id,
        school_name=school_name,
        departments=departments,
    )
