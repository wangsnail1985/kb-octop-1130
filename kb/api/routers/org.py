"""Organization endpoints: company / department lists for the header pickers.

Sources are the login-refreshed user mirror (authoritative names) plus
knowledge-base rows (companies/departments that exist only as KB owners).
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query

from kb.auth.deps import IdentityDep, ServicesDep

router = APIRouter(prefix="/org")


def _company_name_for(services: Any, company_id: str) -> str:
    """Display name: the mirror column first, then department entries."""
    for user in services.users_repo.list_by_company(company_id):
        if user.company_name:
            return user.company_name
    for user in services.users_repo.list_by_company(company_id):
        for department in user.departments:
            if str(department.get("company_id") or "") == company_id:
                name = str(department.get("company_name") or "")
                if name:
                    return name
    return ""


@router.get("/companies", summary="List companies for the header picker")
async def companies(services: ServicesDep, identity: IdentityDep) -> list[dict[str, str]]:
    if not identity.is_admin:
        # Non-admins operate inside their own company only.
        return [
            {"company_id": identity.company_id, "name": identity.company_name}
        ] if identity.company_id else []
    ids: list[str] = []
    for user in services.users_repo.list_all():
        if user.company_id and user.company_id not in ids:
            ids.append(user.company_id)
    for base in services.knowledge_repo.list_all():
        if base.company_id and base.company_id not in ids:
            ids.append(base.company_id)
    return [{"company_id": cid, "name": _company_name_for(services, cid) or cid} for cid in ids]


@router.get("/departments", summary="List departments of one company for the header picker")
async def departments(
    services: ServicesDep,
    identity: IdentityDep,
    company_id: str = Query(default="", description="Defaults to the caller's company."),
) -> list[dict[str, str]]:
    target = company_id or identity.company_id
    if not identity.is_admin and target != identity.company_id:
        target = identity.company_id
    if not target:
        return []
    seen: dict[str, str] = {}
    for user in services.users_repo.list_by_company(target):
        for department in user.departments:
            dept_id = str(department.get("dept_id") or "")
            if dept_id and dept_id not in seen:
                seen[dept_id] = str(department.get("name") or "")
    for base in services.knowledge_repo.list_all():
        if (
            base.scope == "department"
            and base.company_id == target
            and base.department_id
            and base.department_id not in seen
        ):
            seen[base.department_id] = ""
    return [
        {"dept_id": dept_id, "name": name or dept_id} for dept_id, name in seen.items()
    ]
