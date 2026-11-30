"""Instance settings: model providers, server timezone, mode info."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from kb.auth.deps import IdentityDep, ServicesDep
from kb.config import load_config

router = APIRouter(prefix="/settings")


class ProviderBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=1, description="OpenAI-compatible base URL.")
    api_key: str = Field(min_length=1)
    models: list[dict[str, Any]] = Field(
        default_factory=list,
        description='Catalog entries: {"id", "name", optional flags like "embedding"/"input"}.',
    )


@router.get("/timezone", summary="Server timezone for datetime display")
async def timezone() -> dict[str, str]:
    return {"timezone": load_config().default_timezone}


@router.get("/mode", summary="Auth and deployment mode info")
async def mode(_user: IdentityDep) -> dict[str, Any]:
    config = load_config()
    return {
        "oidc": config.oidc.enabled,
        "timezone": config.default_timezone,
        "service": "kb-octop-1130",
    }


@router.get("/providers", summary="List configured model providers")
async def list_providers(services: ServicesDep, _admin: IdentityDep) -> list[dict[str, Any]]:
    out = []
    for provider in services.provider_repo.list_all():
        out.append(
            {
                "id": provider.id,
                "name": provider.name,
                "base_url": provider.base_url,
                "models": provider.models(),
                "has_api_key": bool(provider.api_key),
            }
        )
    return out


@router.put("/providers", summary="Create or replace a model provider (by name)")
async def put_provider(
    body: ProviderBody,
    services: ServicesDep,
    _admin: IdentityDep,
) -> dict[str, Any]:
    row = services.provider_repo.upsert(
        name=body.name.strip(),
        base_url=body.base_url.strip(),
        api_key=body.api_key.strip(),
        models=body.models,
    )
    return {
        "id": row.id,
        "name": row.name,
        "base_url": row.base_url,
        "models": row.models(),
        "has_api_key": True,
    }
