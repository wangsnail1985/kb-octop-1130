"""Instance-wide knowledge capability and model-option endpoints (admin only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from kb.api.routers.knowledge_bases.schemas import FeatureBody
from kb.api.routers.knowledge_bases.support import (
    capability_payload,
    map_knowledge_error,
)
from kb.auth.deps import AdminDep, IdentityDep, ServicesDep
from kb.knowledge.graph.graph_extract import graph_models, set_graph_settings
from kb.knowledge.ingest.jobs import reindex_all_documents
from kb.knowledge.ingest.ocr import (
    ensure_ocr_deps_async,
    get_ocr_capability,
    set_ocr_settings,
    validate_ocr_settings,
)
from kb.knowledge.retrieval.gate import get_capability, set_feature_enabled
from kb.knowledge.retrieval.page_index import set_pageindex_llm_settings
from kb.knowledge.retrieval.rerank import rerank_models, set_rerank_settings
from kb.providers.flags import (
    is_chat_eligible_model,
    is_embedding_model,
    is_vision_model,
)
from kb.utils.locale import resolve_request_locale

router = APIRouter()


@router.get("/capability", summary="Get knowledge-base feature capability")
async def capability(
    services: ServicesDep,
    _user: IdentityDep,
) -> dict[str, Any]:
    return capability_payload(services)


@router.get("/embedding-options", summary="List knowledge embedding backend options")
async def embedding_options(
    services: ServicesDep,
    _admin: AdminDep,
) -> dict[str, Any]:
    remote = []
    for provider in services.provider_repo.list_all():
        if not provider.enabled:
            continue
        models = [
            {"id": str(model["id"]), "name": str(model.get("name") or model["id"])}
            for model in provider.get_models()
            if str(model.get("id") or "").strip()
            and is_embedding_model(
                model,
                provider_name=provider.name,
                provider_api_key=getattr(provider, "api_key", None),
            )
        ]
        if models:
            remote.append(
                {"provider_id": str(provider.id), "provider_name": provider.name, "models": models}
            )
    # Local ONNX was removed; the key stays so the settings UI keeps its shape.
    return {"onnx": [], "remote": remote}


@router.get("/ocr-options", summary="List knowledge OCR backend options")
async def ocr_options(
    services: ServicesDep,
    _admin: AdminDep,
) -> dict[str, Any]:
    remote = []
    for provider in services.provider_repo.list_all():
        if not provider.enabled or not provider.api_key or not provider.base_url:
            continue
        models = [
            {"id": str(model["id"]), "name": str(model.get("name") or model["id"])}
            for model in provider.get_models()
            if str(model.get("id") or "").strip()
            and is_chat_eligible_model(
                model,
                provider_name=provider.name,
                provider_api_key=provider.api_key,
            )
            and is_vision_model(model)
        ]
        if models:
            remote.append(
                {"provider_id": str(provider.id), "provider_name": provider.name, "models": models}
            )
    return {"remote": remote}


@router.get("/rerank-options", summary="List providers that offer a rerank model")
async def rerank_options(
    services: ServicesDep,
    _admin: AdminDep,
) -> dict[str, Any]:
    """Enabled providers with at least one rerank model, for the knowledge settings."""
    providers = []
    for provider in services.provider_repo.list_all():
        models = rerank_models(provider) if provider.enabled else []
        if models:
            providers.append(
                {"provider_id": str(provider.id), "provider_name": provider.name, "models": models}
            )
    return {"providers": providers}


@router.get("/graph-options", summary="List chat models usable for knowledge-graph extraction")
async def graph_options(
    services: ServicesDep,
    _admin: AdminDep,
) -> dict[str, Any]:
    remote = []
    for provider in services.provider_repo.list_all():
        models = graph_models(provider)
        if models:
            remote.append(
                {"provider_id": str(provider.id), "provider_name": provider.name, "models": models}
            )
    return {"remote": remote}


@router.put("/feature", summary="Enable or disable knowledge bases")
async def put_feature(
    body: FeatureBody,
    request: Request,
    services: ServicesDep,
    _admin: AdminDep,
) -> dict[str, Any]:
    previous = get_capability(services.settings_repo.get, services.provider_repo)
    previous_ocr = get_ocr_capability(services.settings_repo.get, services.provider_repo)
    if body.ocr_enabled:
        try:
            await ensure_ocr_deps_async(backend="remote")
            validate_ocr_settings(
                enabled=True,
                backend="remote",
                model=body.ocr_model,
                provider_id=body.ocr_provider_id,
                provider_repo=services.provider_repo,
            )
        except RuntimeError as exc:
            raise map_knowledge_error(
                exc, locale=resolve_request_locale(request), services=services
            ) from exc
        except ValueError as exc:
            raise map_knowledge_error(
                exc, locale=resolve_request_locale(request), services=services
            ) from exc
    try:
        # First, so an unusable rerank choice is refused before anything is saved.
        if body.rerank_enabled is not None:
            set_rerank_settings(
                services.settings_repo.set,
                enabled=body.rerank_enabled,
                provider_id=body.rerank_provider_id,
                model=body.rerank_model,
                provider_repo=services.provider_repo,
            )
        if body.graph_enabled is not None:
            set_graph_settings(
                services.settings_repo.set,
                enabled=body.graph_enabled,
                provider_id=body.graph_provider_id,
                model=body.graph_model,
                provider_repo=services.provider_repo,
            )
        if body.pageindex_llm_provider_id is not None or body.pageindex_llm_model is not None:
            set_pageindex_llm_settings(
                services.settings_repo.set,
                provider_id=body.pageindex_llm_provider_id,
                model=body.pageindex_llm_model,
                provider_repo=services.provider_repo,
            )
        set_feature_enabled(
            services.settings_repo.get,
            services.settings_repo.set,
            enabled=body.enabled,
            backend="remote",
            model=body.model,
            provider_id=body.provider_id,
            provider_repo=services.provider_repo,
        )
        if body.ocr_enabled is not None:
            set_ocr_settings(
                services.settings_repo.set,
                enabled=body.ocr_enabled,
                backend="remote",
                model=body.ocr_model,
                provider_id=body.ocr_provider_id,
                provider_repo=services.provider_repo,
            )
    except (RuntimeError, ValueError) as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc
    capability = capability_payload(services)
    ocr_changed = any(
        previous_ocr.get(key) != capability["ocr"].get(key)
        for key in ("enabled", "backend", "model", "provider_id")
    )
    if body.enabled and (
        not previous["feature_enabled"]
        or previous["selected_model"] != capability["selected_model"]
        or previous["provider_id"] != capability["provider_id"]
        or ocr_changed
    ):
        reindex_all_documents(services, capability["selected_model"])
    return capability
