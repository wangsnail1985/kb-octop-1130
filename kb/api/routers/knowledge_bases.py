"""HTTP API for org-scoped knowledge bases (personal / company / department)."""

from __future__ import annotations

import logging
from contextlib import suppress
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from kb.api.common.content_disposition import content_disposition
from kb.api.common.upload_limit import read_upload_capped
from kb.auth.deps import AdminDep, IdentityDep, LocaleDep, ServicesDep
from kb.auth.identity import Identity
from kb.auth.scope import default_scope_for_create, require_can_create
from kb.config import DEFAULT_MAX_UPLOAD_MB, upload_mb_to_bytes
from kb.db.services import Services
from kb.errors import ErrorCode, OctopError
from kb.knowledge.files import document_path
from kb.knowledge.gate import (
    assert_knowledge_usable,
    get_capability,
    set_feature_enabled,
)
from kb.knowledge.graph import enqueue_base_graph
from kb.knowledge.graph_extract import (
    get_graph_capability,
    graph_models,
    set_graph_settings,
)
from kb.knowledge.jobs import enqueue_index_document, reindex_all_documents
from kb.knowledge.ocr import (
    ensure_ocr_deps_async,
    get_ocr_capability,
    set_ocr_settings,
    validate_ocr_settings,
)
from kb.knowledge.page_index import (
    get_pageindex_llm_capability,
    set_pageindex_llm_settings,
)
from kb.knowledge.rerank import (
    get_rerank_capability,
    rerank_models,
    set_rerank_settings,
)
from kb.knowledge.service import (
    MAX_BASES_PER_OWNER,
    MAX_DOCS_PER_KB,
    MAX_DOCUMENT_BYTES,
    KnowledgeService,
)
from kb.providers.flags import (
    is_chat_eligible_model,
    is_embedding_model,
    is_vision_model,
)
from kb.utils.avatar import (
    FileAvatarStore,
    avatar_response,
    delete_profile_avatar,
    profile_avatar_url,
    write_profile_avatar,
)
from kb.utils.locale import resolve_request_locale

router = APIRouter(prefix="/knowledge-bases")
logger = logging.getLogger(__name__)


def _kb_avatars(services: Services) -> FileAvatarStore:
    return FileAvatarStore(services.config.data_dir / "avatars", "kb")


_TEXT_DOC_MAX_LENGTH = upload_mb_to_bytes(DEFAULT_MAX_UPLOAD_MB)


class FeatureBody(BaseModel):
    enabled: bool = Field(description="Whether to enable the instance-wide knowledge-base feature.")
    model: str | None = Field(
        default=None,
        description="Remote embedding model ID; required when enabling.",
    )
    backend: str | None = Field(default=None, pattern="^(remote)$")
    provider_id: str | None = None
    ocr_enabled: bool | None = Field(
        default=None,
        description="Whether OCR is enabled for images and scanned PDFs.",
    )
    ocr_backend: str | None = Field(default=None, pattern="^(remote)$")
    ocr_model: str | None = None
    ocr_provider_id: str | None = None
    rerank_enabled: bool | None = Field(
        default=None,
        description="Whether retrieved chunks are reordered by a rerank model.",
    )
    rerank_provider_id: str | None = None
    rerank_model: str | None = None
    graph_enabled: bool | None = Field(
        default=None,
        description=(
            "Whether knowledge graphs can be built and used in retrieval. "
            "Enabling requires `graph_provider_id` and `graph_model`."
        ),
    )
    graph_provider_id: str | None = Field(
        default=None, description="Provider whose chat model extracts entities and relations."
    )
    graph_model: str | None = Field(default=None, description="Chat model ID used for extraction.")
    pageindex_llm_provider_id: str | None = Field(
        default=None,
        description=(
            "Provider of the small chat model used by advanced retrieval "
            "(tree node picking, graph entity linking)."
        ),
    )
    pageindex_llm_model: str | None = Field(
        default=None, description="Small chat model ID for advanced retrieval."
    )


class GraphStats(BaseModel):
    built: bool = Field(description="Whether a graph was built for this knowledge base.")
    entities: int
    relations: int
    documents_total: int = Field(description="Indexed documents in the knowledge base.")
    documents_ready: int = Field(description="Documents whose passages are in the graph.")
    documents_partial: int = Field(
        description="Ready documents where some passages could not be extracted."
    )
    documents_pending: int = Field(description="Documents queued or being extracted.")
    documents_failed: int


class GraphNode(BaseModel):
    id: str = Field(description="Normalized entity name; pass it as `name` to the entity route.")
    name: str
    type: str
    mentions: int = Field(description="Number of passages that mention the entity.")
    degree: int = Field(description="Number of returned edges touching the entity.")


class GraphEdge(BaseModel):
    source: str
    target: str
    labels: list[str] = Field(description="Up to three relation names between the two entities.")
    weight: float


class GraphResponse(BaseModel):
    stats: GraphStats
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class GraphEntityRef(BaseModel):
    id: str
    name: str


class GraphEntity(BaseModel):
    id: str
    name: str
    type: str
    description: str
    mentions: int


class GraphEntityRelation(BaseModel):
    source: GraphEntityRef
    target: GraphEntityRef
    label: str
    description: str
    weight: float


class GraphPassage(BaseModel):
    doc_id: str
    filename: str
    path: str
    ordinal: int
    text: str


class GraphEntityResponse(BaseModel):
    entity: GraphEntity
    relations: list[GraphEntityRelation]
    passages: list[GraphPassage]


class GraphBuildResponse(BaseModel):
    enqueued: int = Field(description="Documents queued for extraction.")


class CreateBaseBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    default_open: bool = False
    shared: bool = False
    visibility: Literal["self", "department", "company", "role_manager", "role_staff"] | None = Field(
        default=None,
        description="Personal-base audience: 本部门 / 所有人 / 管理层 / 普通员工 (personal scope only).",
    )
    scope: Literal["personal", "company", "department"] | None = Field(
        default=None,
        description=(
            "Knowledge-base scope. Defaults follow the creator's role: "
            "company_admin → company, dept_admin → department, others → personal."
        ),
    )
    company_id: str | None = Field(default=None, description="Company scope target (admin only).")
    department_id: str | None = Field(
        default=None, description="Department scope target (admin only)."
    )
    icon_name: str = Field(default="", max_length=64)
    icon_url: str = Field(default="", max_length=2048)
    max_documents: int | None = Field(
        default=None,
        ge=0,
        le=10_000,
        description="Per-base document limit. 0 = unlimited, default 100.",
    )
    retrieval_mode: Literal["basic", "advanced"] = Field(
        default="basic",
        description=(
            "Retrieval cost level: 'basic' runs vector + exact-term + keyword "
            "tree search with zero query-time LLM; 'advanced' additionally uses "
            "the configured small model for tree node picking and graph entity "
            "linking."
        ),
    )


class CreateFolderBody(BaseModel):
    path: str = Field(min_length=1, max_length=500, description="Relative folder path.")


class CreateTextDocumentBody(BaseModel):
    name: str = Field(
        min_length=1, max_length=200, description="File name without or with extension."
    )
    format: str = Field(pattern="^(md|txt)$", description="Text format: md or txt.")
    content: str = Field(default="", max_length=_TEXT_DOC_MAX_LENGTH)
    path: str | None = Field(
        default=None,
        max_length=500,
        description="Optional parent folder path (without filename).",
    )


class UpdateTextDocumentBody(BaseModel):
    content: str = Field(max_length=_TEXT_DOC_MAX_LENGTH)


class UpdateBaseBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    default_open: bool | None = None
    shared: bool | None = None
    visibility: Literal["self", "department", "company", "role_manager", "role_staff"] | None = Field(
        default=None,
        description="Personal-base audience; see CreateBaseBody.visibility.",
    )
    icon_name: str | None = Field(default=None, max_length=64)
    icon_url: str | None = Field(default=None, max_length=2048)
    max_documents: int | None = Field(
        default=None,
        ge=0,
        le=10_000,
        description="Per-base document limit. 0 = unlimited.",
    )
    retrieval_mode: Literal["basic", "advanced"] | None = Field(
        default=None,
        description="Retrieval cost level; see CreateBaseBody.retrieval_mode.",
    )


class RenameDocumentBody(BaseModel):
    new_name: str = Field(min_length=1, max_length=255, description="New document or folder name.")


class MoveDocumentBody(BaseModel):
    target_folder: str = Field(
        default="",
        max_length=1024,
        description="Path of the destination folder; empty for the root.",
    )
    target_kb_id: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "Knowledge base to move into; omit for the same base. The caller must be able "
            "to write to both."
        ),
    )


def _knowledge_service(services: Services) -> KnowledgeService:
    return KnowledgeService(services)


def _row_payload(
    row: Any,
    *,
    has_original: bool | None = None,
    services: Services | None = None,
) -> dict[str, Any]:
    payload = asdict(row)
    payload["document_id"] = row.id
    if has_original is None:
        if getattr(row, "is_dir", False):
            has_original = False
        elif services is not None:
            checker = getattr(_knowledge_service(services), "document_has_original", None)
            if callable(checker):
                has_original = checker(row)
            else:
                has_original = document_path(row.kb_id, row.id, row.filename).is_file()
        else:
            has_original = document_path(row.kb_id, row.id, row.filename).is_file()
    payload["has_original"] = bool(has_original)
    return payload


def _owner_fields(services: Services, owner_user_id: int) -> dict[str, str | None]:
    owner = services.users_repo.get(int(owner_user_id))
    if owner is None:
        return {"owner_username": None, "owner_display_name": None}
    return {
        "owner_username": owner.sub,
        "owner_display_name": owner.name or owner.sub,
    }


def _kb_avatar_api_path(kb_id: str) -> str:
    return f"/api/knowledge-bases/{kb_id}/avatar"


def _display_kb_icon_url(services: Services, row: Any) -> str:
    text = str(getattr(row, "icon_url", "") or "").strip()
    api = _kb_avatar_api_path(row.id)
    if text.split("?", 1)[0] == api:
        return profile_avatar_url(_kb_avatars(services), row.id, api) or api
    return text


def _base_payload(services: Services, row: Any) -> dict[str, Any]:
    payload = asdict(row)
    payload["knowledge_base_id"] = row.id
    payload["icon_url"] = _display_kb_icon_url(services, row)
    # Org-scope visibility replaces the group visibility of the source project.
    payload["visibility"] = row.scope
    if row.scope == "personal":
        share = row.share_scope or ("company" if row.shared else "")
        payload["visibility"] = {
            "": "self",
            "department": "department",
            "company": "company",
            "role_manager": "role_manager",
            "role_staff": "role_staff",
        }.get(share, "self")
    return {**payload, **_owner_fields(services, row.owner_user_id)}


def _is_admin(user: Identity) -> bool:
    return bool(user.is_admin)


def _max_upload_mb(services: Services) -> int:
    value = getattr(services.config, "max_upload_mb", None)
    if isinstance(value, int) and value > 0:
        return value
    return DEFAULT_MAX_UPLOAD_MB


def _max_upload_bytes(services: Services) -> int:
    return MAX_DOCUMENT_BYTES


def _map_knowledge_error(
    exc: Exception, *, locale: str, services: Services | None = None
) -> OctopError:
    if isinstance(exc, OctopError):
        return exc
    if isinstance(exc, (LookupError, FileNotFoundError)):
        return OctopError.localized(ErrorCode.KNOWLEDGE_NOT_FOUND, locale)
    if isinstance(exc, PermissionError):
        return OctopError.localized(ErrorCode.KNOWLEDGE_FORBIDDEN, locale)
    text = str(exc).lower()
    if "knowledge graph" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_GRAPH_NOT_READY, locale)
    if isinstance(exc, RuntimeError):
        if "disabled" in text:
            return OctopError.localized(ErrorCode.KNOWLEDGE_FEATURE_DISABLED, locale)
        if "restart the server" in text:
            return OctopError.localized(ErrorCode.KNOWLEDGE_PREREQUISITES_RESTART_REQUIRED, locale)
        if any(
            kw in text
            for kw in (
                "prerequisite",
                "embedding",
                "ocr",
                "install",
                "component",
                "provider",
            )
        ):
            return OctopError.localized(ErrorCode.KNOWLEDGE_PREREQUISITES_FAILED, locale)
    if "at most 100" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_DOC_LIMIT, locale)
    if "document size exceeds" in text:
        max_mb = _max_upload_mb(services) if services is not None else DEFAULT_MAX_UPLOAD_MB
        return OctopError.localized(
            ErrorCode.KNOWLEDGE_DOC_TOO_LARGE,
            locale,
            details={"max_mb": max_mb},
            max_mb=max_mb,
        )
    if "at most" in text and "knowledge bases" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_BASE_LIMIT, locale)
    if "unsupported knowledge document content type" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_UNSUPPORTED_TYPE, locale)
    if "knowledge rerank" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_RERANK_NOT_READY, locale)
    if "knowledge ocr" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_PREREQUISITES_FAILED, locale)
    if "unique constraint" in text or "duplicate key" in text or "already exists" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_NAME_TAKEN, locale)
    if "invalid knowledge document name" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_NAME_INVALID, locale)
    if "prerequisite" in text or "embedding model" in text or "embedding_model" in text:
        return OctopError.localized(ErrorCode.KNOWLEDGE_PREREQUISITES_FAILED, locale)
    logger.exception("unhandled error in knowledge base router: %s", exc)
    return OctopError.localized(
        ErrorCode.INTERNAL_ERROR,
        locale,
        details={"cause": str(exc)},
    )


def _require_usable(services: Services, request: Request) -> None:
    try:
        assert_knowledge_usable(services.settings_repo.get, services.provider_repo)
    except (RuntimeError, ValueError) as exc:
        raise _map_knowledge_error(exc, locale=resolve_request_locale(request), services=services) from exc


def _capability_payload(services: Services) -> dict[str, Any]:
    payload = get_capability(services.settings_repo.get, services.provider_repo)
    payload["ocr"] = get_ocr_capability(services.settings_repo.get, services.provider_repo)
    payload["rerank"] = get_rerank_capability(services.settings_repo.get, services.provider_repo)
    payload["graph"] = get_graph_capability(services.settings_repo.get, services.provider_repo)
    payload["pageindex_llm"] = get_pageindex_llm_capability(
        services.settings_repo.get, services.provider_repo
    )
    payload["limits"] = {
        "max_bases_per_owner": MAX_BASES_PER_OWNER,
        "max_docs_per_kb": MAX_DOCS_PER_KB,
        "max_document_bytes": _max_upload_bytes(services),
    }
    return payload


VISIBILITY_TO_SHARE: dict[str, tuple[bool, str]] = {
    "self": (False, ""),
    "department": (False, "department"),
    "company": (True, "company"),
    "role_manager": (True, "role_manager"),
    "role_staff": (True, "role_staff"),
}


def _resolve_create_scope(services: Services, user: Identity, body: CreateBaseBody) -> tuple[str, str, str]:
    """Pick (scope, company_id, department_id) honoring role rules and body hints."""
    scope = body.scope or default_scope_for_create(user)[0]
    require_can_create(user, scope)
    company_id = (body.company_id or "").strip()
    department_id = (body.department_id or "").strip()
    if scope == "company":
        company_id = company_id or (user.company_id if not user.is_admin else company_id)
        if not user.is_admin and company_id != user.company_id:
            raise OctopError(ErrorCode.FORBIDDEN, "company admins create bases in their own company")
        if not company_id:
            raise OctopError(ErrorCode.KNOWLEDGE_NAME_INVALID, "company scope requires company_id")
    elif scope == "department":
        department_id = department_id or (user.department_ids[0] if user.department_ids else "")
        if not user.is_admin and department_id not in user.department_ids:
            raise OctopError(
                ErrorCode.FORBIDDEN, "department admins create bases in their own department"
            )
        if not department_id:
            raise OctopError(
                ErrorCode.KNOWLEDGE_NAME_INVALID, "department scope requires department_id"
            )
        company_id = company_id or user.company_id
    else:
        company_id = company_id or user.company_id
        department_id = department_id or (user.department_ids[0] if user.department_ids else "")
    return scope, company_id, department_id


@router.get("/capability", summary="Get knowledge-base feature capability")
async def capability(

    services: ServicesDep,
    _user: IdentityDep,) -> dict[str, Any]:
    return _capability_payload(services)


@router.get("/embedding-options", summary="List knowledge embedding backend options")
async def embedding_options(

    services: ServicesDep,
    _admin: AdminDep,) -> dict[str, Any]:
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
    _admin: AdminDep,) -> dict[str, Any]:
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
    _admin: AdminDep,) -> dict[str, Any]:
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
    _admin: AdminDep,) -> dict[str, Any]:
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
    _admin: AdminDep,) -> dict[str, Any]:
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
            raise _map_knowledge_error(
                exc, locale=resolve_request_locale(request), services=services
            ) from exc
        except ValueError as exc:
            raise _map_knowledge_error(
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
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc
    capability = _capability_payload(services)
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


@router.get("", summary="List visible knowledge bases")
async def list_bases(

    services: ServicesDep,
    user: IdentityDep,) -> list[dict[str, Any]]:
    return [
        _base_payload(services, base)
        for base in _knowledge_service(services).list_visible_bases(
            actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
    ]


@router.post("", status_code=status.HTTP_201_CREATED, summary="Create a knowledge base")
async def create_base(
    body: CreateBaseBody,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    locale = resolve_request_locale(request)
    try:
        _require_usable(services, request)
        scope, company_id, department_id = _resolve_create_scope(services, user, body)
        if body.visibility is not None and scope == "personal":
            shared_v, share_scope_v = VISIBILITY_TO_SHARE[body.visibility]
        elif scope == "personal":
            shared_v, share_scope_v = body.shared, "department" if (
                user.role in ("dept_admin", "dept_user") and user.department_ids
            ) else ""
        else:
            shared_v, share_scope_v = False, ""
        base = _knowledge_service(services).create_base(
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
            company_id=company_id,
            department_id=department_id,
            share_scope=share_scope_v,
        )
        return _base_payload(services, base)
    except Exception as exc:
        raise _map_knowledge_error(exc, locale=locale, services=services) from exc


@router.get("/default-open", summary="List current user's default-open knowledge-base IDs")
async def default_open_bases(

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, list[str]]:
    bases = _knowledge_service(services).list_visible_bases(
        actor_user_id=user.user_id, is_admin=_is_admin(user)
    )
    return {
        "knowledge_base_ids": [
            base.id
            for base in bases
            if base.default_open and int(base.owner_user_id) == int(user.user_id)
        ]
    }


@router.get("/{kb_id}", summary="Get a visible knowledge base")
async def get_base(
    kb_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    try:
        return _base_payload(
            services,
            _knowledge_service(services).get_readable_base(
                kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
            ),
        )
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.patch("/{kb_id}", summary="Update knowledge-base settings")
async def update_base(
    kb_id: str,
    body: UpdateBaseBody,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    try:
        updated = _knowledge_service(services).update_base(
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
            is_admin=_is_admin(user),
        )
        return _base_payload(services, updated)
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.delete(
    "/{kb_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a knowledge base"
)
async def delete_base(
    kb_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> None:
    try:
        _knowledge_service(services).delete_base(
            kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
        delete_profile_avatar(_kb_avatars(services), kb_id)
    except Exception as exc:
        raise _map_knowledge_error(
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
        _knowledge_service(services).require_owner(
            kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
        write_profile_avatar(
            _kb_avatars(services),
            kb_id,
            await file.read(),
        )
        icon_url = _kb_avatar_api_path(kb_id)
        updated = _knowledge_service(services).update_base(
            kb_id,
            actor_user_id=user.user_id,
            icon_url=icon_url,
            is_admin=_is_admin(user),
        )
        display = profile_avatar_url(_kb_avatars(services), kb_id, icon_url) or icon_url
        return {"icon_url": display or updated.icon_url}
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.get("/{kb_id}/avatar", summary="Read a knowledge-base portrait")
async def get_kb_avatar(
    kb_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> Any:
    try:
        _knowledge_service(services).get_readable_base(
            kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
        return avatar_response(_kb_avatars(services), kb_id)
    except Exception as exc:
        raise _map_knowledge_error(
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
    user: IdentityDep,) -> None:
    try:
        _knowledge_service(services).require_owner(
            kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
        delete_profile_avatar(_kb_avatars(services), kb_id)
        _knowledge_service(services).update_base(
            kb_id,
            actor_user_id=user.user_id,
            icon_url="",
            is_admin=_is_admin(user),
        )
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.get("/{kb_id}/documents", summary="List knowledge-base documents")
async def list_documents(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
    prefix: str | None = Query(
        default=None,
        description="When set, only immediate children of this relative folder path.",
    ),
) -> list[dict[str, Any]]:
    try:
        return [
            _row_payload(document, services=services)
            for document in _knowledge_service(services).list_documents(
                kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user), prefix=prefix
            )
        ]
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.post(
    "/{kb_id}/folders",
    status_code=status.HTTP_201_CREATED,
    summary="Create a knowledge-base folder",
)
async def create_folder(
    kb_id: str,
    body: CreateFolderBody,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    try:
        folder = _knowledge_service(services).create_folder(
            kb_id, actor_user_id=user.user_id, path=body.path, is_admin=_is_admin(user)
        )
        return _row_payload(folder, services=services)
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.post(
    "/{kb_id}/documents/text",
    status_code=status.HTTP_201_CREATED,
    summary="Create a markdown or plain-text knowledge document",
)
async def create_text_document(
    kb_id: str,
    body: CreateTextDocumentBody,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    locale = resolve_request_locale(request)
    try:
        _require_usable(services, request)
        document = _knowledge_service(services).create_text_document(
            kb_id,
            actor_user_id=user.user_id,
            name=body.name,
            format=body.format,
            content=body.content,
            is_admin=_is_admin(user),
            path=body.path,
        )
        enqueue_index_document(services, kb_id, document.id)
        return _row_payload(document, services=services)
    except Exception as exc:
        raise _map_knowledge_error(exc, locale=locale, services=services) from exc


@router.post(
    "/{kb_id}/documents", status_code=status.HTTP_201_CREATED, summary="Upload a knowledge document"
)
async def upload_document(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
    upload: UploadFile = File(
        ...,
        description="A supported text, PDF, DOC/WPS, DOCX, or PPTX document.",
    ),
    path: str | None = Form(
        default=None,
        description="Optional relative path including filename (for nested folders).",
    ),
) -> dict[str, Any]:
    locale = resolve_request_locale(request)
    try:
        _require_usable(services, request)
        content = await read_upload_capped(
            upload,
            max_bytes=_max_upload_bytes(services),
            code=ErrorCode.KNOWLEDGE_DOC_TOO_LARGE,
        )
        document = _knowledge_service(services).upload_document(
            kb_id,
            actor_user_id=user.user_id,
            filename=upload.filename or "",
            content_type=upload.content_type or "",
            content=content,
            is_admin=_is_admin(user),
            path=path or upload.filename or "",
        )
        enqueue_index_document(services, kb_id, document.id)
        return _row_payload(document, services=services)
    except Exception as exc:
        raise _map_knowledge_error(exc, locale=locale, services=services) from exc


@router.get(
    "/{kb_id}/documents/{doc_id}/chunks",
    summary="List indexed slices for one document",
)
async def list_document_chunks(
    kb_id: str,
    doc_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    try:
        return _knowledge_service(services).list_document_chunks(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.get(
    "/{kb_id}/documents/{doc_id}/preview",
    summary="Preview extracted document text",
)
async def preview_document(
    kb_id: str,
    doc_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    try:
        return _knowledge_service(services).preview_document(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.get(
    "/{kb_id}/documents/{doc_id}/file",
    summary="Download or inline-open the original uploaded document",
    response_class=FileResponse,
)
async def download_document_file(
    kb_id: str,
    doc_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
    disposition: str = Query(
        "attachment",
        pattern="^(attachment|inline)$",
        description="Content-Disposition type: attachment (download) or inline (preview).",
    ),
) -> FileResponse:
    try:
        path, filename, content_type = _knowledge_service(services).resolve_document_file(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc
    return FileResponse(
        path=path,
        media_type=content_type or "application/octet-stream",
        headers={"Content-Disposition": content_disposition(filename, disposition=disposition)},
    )


@router.get(
    "/{kb_id}/documents/{doc_id}/content",
    summary="Read raw editable text for a markdown or plain-text document",
)
async def get_text_document(
    kb_id: str,
    doc_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    try:
        return _knowledge_service(services).read_text_document(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.put(
    "/{kb_id}/documents/{doc_id}/content",
    summary="Update markdown or plain-text document content and reindex",
)
async def update_text_document(
    kb_id: str,
    doc_id: str,
    body: UpdateTextDocumentBody,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    locale = resolve_request_locale(request)
    try:
        _require_usable(services, request)
        document = _knowledge_service(services).update_text_document(
            kb_id,
            doc_id,
            actor_user_id=user.user_id,
            content=body.content,
            is_admin=_is_admin(user),
        )
        enqueue_index_document(services, kb_id, doc_id)
        return _row_payload(document, services=services)
    except Exception as exc:
        raise _map_knowledge_error(exc, locale=locale, services=services) from exc


@router.post(
    "/{kb_id}/documents/{doc_id}/rename",
    summary="Rename a document or folder",
)
async def rename_document(
    kb_id: str,
    doc_id: str,
    body: RenameDocumentBody,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    try:
        document = _knowledge_service(services).rename_document(
            kb_id,
            doc_id,
            actor_user_id=user.user_id,
            new_name=body.new_name.strip(),
            is_admin=_is_admin(user),
        )
        return _row_payload(document, services=services)
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.post(
    "/{kb_id}/documents/{doc_id}/move",
    summary="Move a document or folder into another folder or knowledge base",
)
async def move_document(
    kb_id: str,
    doc_id: str,
    body: MoveDocumentBody,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    """Move a file or folder; a folder takes its contents along.

    Within one base nothing is reindexed. Into another base, originals and chunks
    move along; files without reusable chunks are indexed again in the target.
    """
    try:
        service = _knowledge_service(services)
        document = service.move_document(
            kb_id,
            doc_id,
            actor_user_id=user.user_id,
            target_folder=body.target_folder,
            is_admin=_is_admin(user),
            target_kb_id=body.target_kb_id,
        )
        if document.kb_id != kb_id:
            for pending_id in service.pending_file_ids(document):
                enqueue_index_document(services, document.kb_id, pending_id)
        return _row_payload(document, services=services)
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.delete(
    "/{kb_id}/documents/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a document",
)
async def delete_document(
    kb_id: str,
    doc_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> None:
    try:
        _knowledge_service(services).delete_document(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.post(
    "/{kb_id}/documents/{doc_id}/reindex",
    summary="Rebuild the index for one knowledge document",
)
async def reindex_document(
    kb_id: str,
    doc_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, Any]:
    try:
        _require_usable(services, request)
        document = _knowledge_service(services).reindex_document(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
        enqueue_index_document(services, kb_id, doc_id)
        return _row_payload(document, services=services)
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.post("/{kb_id}/reindex", summary="Reindex all documents in a knowledge base")
async def reindex_base(
    kb_id: str,
    request: Request,

    services: ServicesDep,
    user: IdentityDep,) -> dict[str, int]:
    try:
        _require_usable(services, request)
        service = _knowledge_service(services)
        service.get_writable_base(kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user))
        documents = [
            document
            for document in service.list_documents(
                kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
            )
            if not document.is_dir
        ]
        for document in documents:
            service.reindex_document(
                kb_id, document.id, actor_user_id=user.user_id, is_admin=_is_admin(user)
            )
            enqueue_index_document(services, kb_id, document.id)
        return {"enqueued": len(documents)}
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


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
        return _knowledge_service(services).get_graph(
            kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user), limit=limit, search=q
        )
    except Exception as exc:
        raise _map_knowledge_error(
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
        return _knowledge_service(services).get_graph_entity(
            kb_id, name, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
    except Exception as exc:
        raise _map_knowledge_error(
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
    user: IdentityDep,) -> dict[str, int]:
    try:
        _require_usable(services, request)
        doc_ids = _knowledge_service(services).graph_build_targets(
            kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
        return {"enqueued": enqueue_base_graph(services, kb_id, doc_ids)}
    except Exception as exc:
        raise _map_knowledge_error(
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
    user: IdentityDep,) -> None:
    try:
        _knowledge_service(services).clear_graph(
            kb_id, actor_user_id=user.user_id, is_admin=_is_admin(user)
        )
    except Exception as exc:
        raise _map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc
