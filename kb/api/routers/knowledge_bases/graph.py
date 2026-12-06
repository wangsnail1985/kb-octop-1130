"""Entity-graph endpoints: view, inspect a single entity, build and clear."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request, status

from kb.api.routers.knowledge_bases.schemas import (
    GraphBuildResponse,
    GraphEntityResponse,
    GraphResponse,
)
from kb.api.routers.knowledge_bases.support import (
    is_admin,
    knowledge_service,
    map_knowledge_error,
    require_usable,
)
from kb.auth.deps import IdentityDep, ServicesDep
from kb.knowledge.graph.graph import enqueue_base_graph
from kb.utils.locale import resolve_request_locale

router = APIRouter()


@router.get(
    "/{kb_id}/graph",
    response_model=GraphResponse,
    summary="Get a knowledge base's entity graph",
    description=(
        "Returns build statistics plus the most-mentioned entities and the relations "
        "between them. `stats.built` is false until the graph is built once."
    ),
)
async def get_graph(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
    limit: int = Query(default=80, ge=1, le=300, description="Maximum entities to return."),
    q: str = Query(
        default="", max_length=80, description="Only entities whose name contains this."
    ),
) -> dict[str, Any]:
    try:
        return knowledge_service(services).get_graph(
            kb_id, actor_user_id=user.user_id, is_admin=is_admin(user), limit=limit, search=q
        )
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.get(
    "/{kb_id}/graph/entity",
    response_model=GraphEntityResponse,
    summary="Get one graph entity with its relations and source passages",
)
async def get_graph_entity(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
    name: str = Query(min_length=1, max_length=200, description="Entity name or node id."),
) -> dict[str, Any]:
    try:
        return knowledge_service(services).get_graph_entity(
            kb_id, name, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.post(
    "/{kb_id}/graph/build",
    response_model=GraphBuildResponse,
    summary="Build or rebuild a knowledge base's entity graph",
    description=(
        "Queues entity and relation extraction for every indexed document, using the "
        "chat model chosen in knowledge settings. Extraction runs in the background and "
        "sends each passage to that model. Once built, documents indexed later are "
        "added automatically."
    ),
)
async def build_graph(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> dict[str, int]:
    try:
        require_usable(services, request)
        doc_ids = knowledge_service(services).graph_build_targets(
            kb_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
        return {"enqueued": enqueue_base_graph(services, kb_id, doc_ids)}
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.delete(
    "/{kb_id}/graph",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a knowledge base's entity graph",
    description="Documents and their vector index are untouched; later uploads are not extracted.",
)
async def delete_graph(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> None:
    try:
        knowledge_service(services).clear_graph(
            kb_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc
