"""Organization endpoints: school / department lists for the header pickers.

Sources are the login-refreshed user mirror (authoritative names) plus
knowledge-base rows (schools/departments that exist only as KB owners).
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query

from kb.auth.deps import IdentityDep, ServicesDep

router = APIRouter(prefix="/org")


def _school_name_for(services: Any, school_id: str) -> str:
    """Display name: the mirror column first, then department entries."""
    for user in services.users_repo.list_by_school(school_id):
        if user.school_name:
            return user.school_name
    for user in services.users_repo.list_by_school(school_id):
        for department in user.departments:
            if str(department.get("school_id") or "") == school_id:
                name = str(department.get("school_name") or "")
                if name:
                    return name
    return ""


@router.get("/schools", summary="List schools for the header picker")
async def schools(services: ServicesDep, identity: IdentityDep) -> list[dict[str, str]]:
    if not identity.is_admin:
        # Non-admins operate inside their own school only.
        return [
            {"school_id": identity.school_id, "name": identity.school_name}
        ] if identity.school_id else []
    ids: list[str] = []
    for user in services.users_repo.list_all():
        if user.school_id and user.school_id not in ids:
            ids.append(user.school_id)
    for base in services.knowledge_repo.list_all():
        if base.school_id and base.school_id not in ids:
            ids.append(base.school_id)
    return [{"school_id": cid, "name": _school_name_for(services, cid) or cid} for cid in ids]


@router.get("/departments", summary="List departments of one school for the header picker")
async def departments(
    services: ServicesDep,
    identity: IdentityDep,
    school_id: str = Query(default="", description="Defaults to the caller's school."),
) -> list[dict[str, str]]:
    target = school_id or identity.school_id
    if not identity.is_admin and target != identity.school_id:
        target = identity.school_id
    if not target:
        return []
    seen: dict[str, str] = {}
    for user in services.users_repo.list_by_school(target):
        for department in user.departments:
            dept_id = str(department.get("dept_id") or "")
            if dept_id and dept_id not in seen:
                seen[dept_id] = str(department.get("name") or "")
    for base in services.knowledge_repo.list_all():
        if (
            base.scope == "department"
            and base.school_id == target
            and base.department_id
            and base.department_id not in seen
        ):
            seen[base.department_id] = ""
    return [
        {"dept_id": dept_id, "name": name or dept_id} for dept_id, name in seen.items()
    ]
