"""Knowledge-base CRUD and portrait endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Request, UploadFile, status

from kb.api.routers.knowledge_bases.schemas import CreateBaseBody, UpdateBaseBody
from kb.api.routers.knowledge_bases.support import (
    VISIBILITY_TO_SHARE,
    base_payload,
    is_admin,
    kb_avatar_api_path,
    kb_avatars,
    knowledge_service,
    map_knowledge_error,
    require_usable,
    resolve_create_scope,
)
from kb.auth.deps import IdentityDep, ServicesDep
from kb.knowledge.service import MAX_DOCS_PER_KB
from kb.utils.avatar import (
    avatar_response,
    delete_profile_avatar,
    profile_avatar_url,
    write_profile_avatar,
)
from kb.utils.locale import resolve_request_locale

router = APIRouter()


@router.get("", summary="List visible knowledge bases")
async def list_bases(
    services: ServicesDep,
    user: IdentityDep,
) -> list[dict[str, Any]]:
    return [
        base_payload(services, base)
        for base in knowledge_service(services).list_visible_bases(
            actor_user_id=user.user_id, is_admin=is_admin(user)
        )
    ]


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create a knowledge base")
async def create_base(
    body: CreateBaseBody,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> dict[str, Any]:
    locale = resolve_request_locale(request)
    try:
        require_usable(services, request)
        scope, school_id, department_id = resolve_create_scope(services, user, body)
        if body.visibility is not None and scope == "personal":
            shared_v, share_scope_v = VISIBILITY_TO_SHARE[body.visibility]
        elif scope == "personal":
            shared_v, share_scope_v = body.shared, "department" if (
                user.role in ("dept_admin", "dept_user") and user.department_ids
            ) else ""
        else:
            shared_v, share_scope_v = False, ""
        base = knowledge_service(services).create_base(
            owner_user_id=user.user_id,
            name=body.name.strip(),
            description=body.description.strip(),
            default_open=body.default_open,
            shared=shared_v,
            icon_name=body.icon_name.strip(),
            icon_url=body.icon_url.strip(),
            max_documents=body.max_documents if body.max_documents is not None else MAX_DOCS_PER_KB,
            retrieval_mode=body.retrieval_mode,
            scope=scope,
            school_id=school_id,
            department_id=department_id,
            share_scope=share_scope_v,
        )
        return base_payload(services, base)
    except Exception as exc:
        raise map_knowledge_error(exc, locale=locale, services=services) from exc


@router.get("/{kb_id}", summary="Get a visible knowledge base")
async def get_base(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> dict[str, Any]:
    try:
        return base_payload(
            services,
            knowledge_service(services).get_readable_base(
                kb_id, actor_user_id=user.user_id, is_admin=is_admin(user)
            ),
        )
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.patch("/{kb_id}", summary="Update knowledge-base settings")
async def update_base(
    kb_id: str,
    body: UpdateBaseBody,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> dict[str, Any]:
    try:
        updated = knowledge_service(services).update_base(
            kb_id,
            actor_user_id=user.user_id,
            name=body.name.strip() if body.name is not None else None,
            description=body.description.strip() if body.description is not None else None,
            default_open=body.default_open,
            icon_name=body.icon_name.strip() if body.icon_name is not None else None,
            icon_url=body.icon_url.strip() if body.icon_url is not None else None,
            max_documents=body.max_documents,
            retrieval_mode=body.retrieval_mode,
            share_scope=(
                VISIBILITY_TO_SHARE[body.visibility][1]
                if body.visibility is not None
                else None
            ),
            shared=(
                VISIBILITY_TO_SHARE[body.visibility][0]
                if body.visibility is not None
                else body.shared
            ),
            is_admin=is_admin(user),
        )
        return base_payload(services, updated)
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.delete(
    "/{kb_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a knowledge base"
)
async def delete_base(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> None:
    try:
        knowledge_service(services).delete_base(
            kb_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
        delete_profile_avatar(kb_avatars(services), kb_id)
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.post("/{kb_id}/avatar", status_code=201, summary="Upload a knowledge-base portrait")
async def upload_kb_avatar(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
    file: UploadFile = File(...),  # noqa: B008
) -> dict[str, str]:
    try:
        knowledge_service(services).require_owner(
            kb_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
        write_profile_avatar(
            kb_avatars(services),
            kb_id,
            await file.read(),
        )
        icon_url = kb_avatar_api_path(kb_id)
        updated = knowledge_service(services).update_base(
            kb_id,
            actor_user_id=user.user_id,
            icon_url=icon_url,
            is_admin=is_admin(user),
        )
        display = profile_avatar_url(kb_avatars(services), kb_id, icon_url) or icon_url
        return {"icon_url": display or updated.icon_url}
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.get("/{kb_id}/avatar", summary="Read a knowledge-base portrait")
async def get_kb_avatar(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> Any:
    try:
        knowledge_service(services).get_readable_base(
            kb_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
        return avatar_response(kb_avatars(services), kb_id)
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.delete(
    "/{kb_id}/avatar",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a knowledge-base portrait",
)
async def delete_kb_avatar(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> None:
    try:
        knowledge_service(services).require_owner(
            kb_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
        delete_profile_avatar(kb_avatars(services), kb_id)
        knowledge_service(services).update_base(
            kb_id,
            actor_user_id=user.user_id,
            icon_url="",
            is_admin=is_admin(user),
        )
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc
