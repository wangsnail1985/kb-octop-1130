"""MCP API-key management (design doc §5.4): system admin only in v1."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi import status
from pydantic import BaseModel, Field

from kb.auth.deps import IdentityDep, ServicesDep
from kb.auth.identity import Identity
from kb.errors import ErrorCode, KbError

router = APIRouter(prefix="/mcp-api-keys")


def require_system_admin(user: IdentityDep) -> Identity:
    if not user.is_admin:
        raise KbError(ErrorCode.FORBIDDEN, "system administrator role required")
    return user


AdminDep = Annotated[Identity, Depends(require_system_admin)]


class CreateKeyBody(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="Display name for the key.")
    bound_type: str = Field(
        pattern="^(system|school|department)$",
        description="Caller scope: system (all bases), school or department.",
    )
    school_id: str = Field(default="", description="School id for school/department keys.")
    department_id: str = Field(default="", description="Department id for department keys.")


class CreatedKeyResponse(BaseModel):
    key: dict[str, Any]
    secret: str = Field(description="The raw key; shown once and never stored in clear.")


@router.get("", summary="List MCP API keys")
async def list_keys(services: ServicesDep, _admin: AdminDep) -> list[dict[str, Any]]:
    return [row.to_dict() for row in services.apikey_repo.list_all()]


@router.post("", status_code=status.HTTP_201_CREATED, summary="Issue an MCP API key")
async def create_key(
    body: CreateKeyBody,
    services: ServicesDep,
    admin: AdminDep,
) -> CreatedKeyResponse:
    if body.bound_type == "school" and not body.school_id:
        raise KbError(ErrorCode.CONNECTOR_INVALID_CREDENTIALS, "school keys require school_id")
    if body.bound_type == "department" and not body.department_id:
        raise KbError(
            ErrorCode.CONNECTOR_INVALID_CREDENTIALS, "department keys require department_id"
        )
    if body.bound_type == "department" and not body.school_id:
        # A dept_id may repeat across schools, so the school is part of the key.
        raise KbError(
            ErrorCode.CONNECTOR_INVALID_CREDENTIALS,
            "department keys require school_id (department ids are scoped per school)",
        )
    row, secret = services.apikey_repo.create(
        name=body.name.strip(),
        bound_type=body.bound_type,
        school_id=body.school_id.strip(),
        department_id=body.department_id.strip(),
        created_by_sub=admin.sub,
    )
    return CreatedKeyResponse(key=row.to_dict(), secret=secret)


@router.post("/{key_id}/revoke", summary="Revoke an MCP API key")
async def revoke_key(key_id: str, services: ServicesDep, _admin: AdminDep) -> dict[str, bool]:
    return {"revoked": services.apikey_repo.revoke(key_id)}
