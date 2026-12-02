"""Organization endpoints: school / department lists for the header pickers.

Sources are the login-refreshed user mirror (authoritative names) plus
knowledge-base rows (schools/departments that exist only as KB owners).
Only the columns the pickers need are read, and each request aggregates in
Python: at campus scale this stays cheaper and dialect-neutral compared with
JSON-array SQL, and the mirrors are already in memory-sized ranges.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query

from kb.auth.deps import IdentityDep, ServicesDep

router = APIRouter(prefix="/org")


def _departments(fact: dict[str, str]) -> list[dict[str, Any]]:
    try:
        items = json.loads(fact["departments_json"])
    except (TypeError, ValueError):
        return []
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _school_name_from_facts(facts: list[dict[str, str]], school_id: str) -> str:
    """Display name: the mirror column first, then department entries."""
    for fact in facts:
        if fact["school_id"] == school_id and fact["school_name"]:
            return fact["school_name"]
    for fact in facts:
        for department in _departments(fact):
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
    facts = services.users_repo.list_org_facts()
    ids: list[str] = []
    for fact in facts:
        if fact["school_id"] and fact["school_id"] not in ids:
            ids.append(fact["school_id"])
    for school_id in services.knowledge_repo.list_school_ids():
        if school_id not in ids:
            ids.append(school_id)
    return [
        {"school_id": sid, "name": _school_name_from_facts(facts, sid) or sid}
        for sid in ids
    ]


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
    for fact in services.users_repo.list_org_facts_by_school(target):
        for department in _departments(fact):
            dept_id = str(department.get("dept_id") or "")
            if dept_id and dept_id not in seen:
                seen[dept_id] = str(department.get("name") or "")
    for dept_id in services.knowledge_repo.list_department_ids(target):
        if dept_id and dept_id not in seen:
            seen[dept_id] = ""
    return [
        {"dept_id": dept_id, "name": name or dept_id} for dept_id, name in seen.items()
    ]
