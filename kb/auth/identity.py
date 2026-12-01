"""Identity types for the standalone knowledge service.

``Identity`` is derived from either an external OIDC token or a dev-mode
login, then persisted as a session JWT. ``UserRow`` (mirror) carries the
org fields used for scope decisions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ROLES = ("system_admin", "company_admin", "dept_admin", "dept_user")


@dataclass(frozen=True)
class Identity:
    sub: str
    name: str
    role: str
    company_id: str = ""
    company_name: str = ""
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
            "company_id": self.company_id,
            "company_name": self.company_name,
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
                "company_id": str(item.get("company_id") or ""),
                "company_name": str(item.get("company_name") or ""),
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
    company_id = str(claims.get("company_id") or "").strip()
    if not company_id and departments:
        company_id = departments[0].get("company_id", "")
    company_name = str(claims.get("company_name") or "")
    if not company_name and departments:
        company_name = departments[0].get("company_name", "")
    return Identity(
        sub=sub,
        name=str(claims.get("name") or sub),
        role=role,
        company_id=company_id,
        company_name=company_name,
        departments=departments,
    )
