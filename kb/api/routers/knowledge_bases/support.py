"""Shared helpers for the knowledge-base HTTP API: payloads, errors, scope rules."""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from fastapi import Request

from kb.auth.identity import Identity
from kb.auth.scope import default_scope_for_create, require_can_create
from kb.config import DEFAULT_MAX_UPLOAD_MB
from kb.db.services import Services
from kb.errors import ErrorCode, KbError
from kb.knowledge.retrieval.gate import get_capability
from kb.knowledge.graph.graph_extract import get_graph_capability
from kb.knowledge.ingest.ocr import get_ocr_capability
from kb.knowledge.retrieval.page_index import get_pageindex_llm_capability
from kb.knowledge.retrieval.rerank import get_rerank_capability
from kb.knowledge.service import (
    MAX_BASES_PER_OWNER,
    MAX_DOCS_PER_KB,
    MAX_DOCUMENT_BYTES,
    KnowledgeService,
)
from kb.knowledge.storage.files import document_path
from kb.utils.avatar import FileAvatarStore, profile_avatar_url
from kb.utils.locale import resolve_request_locale

from kb.api.routers.knowledge_bases.schemas import CreateBaseBody

logger = logging.getLogger(__name__)


def knowledge_service(services: Services) -> KnowledgeService:
    return KnowledgeService(services)


def kb_avatars(services: Services) -> FileAvatarStore:
    return FileAvatarStore(services.config.data_dir / "avatars", "kb")


def row_payload(
    row: Any,
    *,
    has_original: bool | None = None,
    services: Services | None = None,
) -> dict[str, Any]:
    """Serialize a document row, adding whether its original file is still on disk."""
    payload = asdict(row)
    payload["document_id"] = row.id
    if has_original is None:
        if getattr(row, "is_dir", False):
            has_original = False
        elif services is not None:
            checker = getattr(knowledge_service(services), "document_has_original", None)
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


def kb_avatar_api_path(kb_id: str) -> str:
    return f"/api/knowledge-bases/{kb_id}/avatar"


def _display_kb_icon_url(services: Services, row: Any) -> str:
    text = str(getattr(row, "icon_url", "") or "").strip()
    api = kb_avatar_api_path(row.id)
    if text.split("?", 1)[0] == api:
        return profile_avatar_url(kb_avatars(services), row.id, api) or api
    return text


def base_payload(services: Services, row: Any) -> dict[str, Any]:
    """Serialize a knowledge-base row, including owner and effective visibility."""
    payload = asdict(row)
    payload["knowledge_base_id"] = row.id
    payload["icon_url"] = _display_kb_icon_url(services, row)
    # Org-scope visibility replaces the group visibility of the source project.
    payload["visibility"] = row.scope
    if row.scope == "personal":
        share = row.share_scope or ("school" if row.shared else "")
        payload["visibility"] = {
            "": "self",
            "department": "department",
            "school": "school",
            "role_manager": "role_manager",
            "role_staff": "role_staff",
        }.get(share, "self")
    return {**payload, **_owner_fields(services, row.owner_user_id)}


def is_admin(user: Identity) -> bool:
    return bool(user.is_admin)


def max_upload_mb(services: Services) -> int:
    value = getattr(services.config, "max_upload_mb", None)
    if isinstance(value, int) and value > 0:
        return value
    return DEFAULT_MAX_UPLOAD_MB


def max_upload_bytes(services: Services) -> int:
    return MAX_DOCUMENT_BYTES


def map_knowledge_error(
    exc: Exception, *, locale: str, services: Services | None = None
) -> KbError:
    """Translate a domain exception into a localized API error."""
    if isinstance(exc, KbError):
        return exc
    if isinstance(exc, (LookupError, FileNotFoundError)):
        return KbError.localized(ErrorCode.KNOWLEDGE_NOT_FOUND, locale)
    if isinstance(exc, PermissionError):
        return KbError.localized(ErrorCode.KNOWLEDGE_FORBIDDEN, locale)
    text = str(exc).lower()
    if "knowledge graph" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_GRAPH_NOT_READY, locale)
    if isinstance(exc, RuntimeError):
        if "disabled" in text:
            return KbError.localized(ErrorCode.KNOWLEDGE_FEATURE_DISABLED, locale)
        if "restart the server" in text:
            return KbError.localized(ErrorCode.KNOWLEDGE_PREREQUISITES_RESTART_REQUIRED, locale)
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
            return KbError.localized(ErrorCode.KNOWLEDGE_PREREQUISITES_FAILED, locale)
    if "at most 100" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_DOC_LIMIT, locale)
    if "document size exceeds" in text:
        max_mb = max_upload_mb(services) if services is not None else DEFAULT_MAX_UPLOAD_MB
        return KbError.localized(
            ErrorCode.KNOWLEDGE_DOC_TOO_LARGE,
            locale,
            details={"max_mb": max_mb},
            max_mb=max_mb,
        )
    if "at most" in text and "knowledge bases" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_BASE_LIMIT, locale)
    if "unsupported knowledge document content type" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_UNSUPPORTED_TYPE, locale)
    if "knowledge rerank" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_RERANK_NOT_READY, locale)
    if "knowledge ocr" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_PREREQUISITES_FAILED, locale)
    if "unique constraint" in text or "duplicate key" in text or "already exists" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_NAME_TAKEN, locale)
    if "invalid knowledge document name" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_NAME_INVALID, locale)
    if "prerequisite" in text or "embedding model" in text or "embedding_model" in text:
        return KbError.localized(ErrorCode.KNOWLEDGE_PREREQUISITES_FAILED, locale)
    logger.exception("unhandled error in knowledge base router: %s", exc)
    return KbError.localized(
        ErrorCode.INTERNAL_ERROR,
        locale,
        details={"cause": str(exc)},
    )


def require_usable(services: Services, request: Request) -> None:
    """Fail fast when the knowledge feature is off or the embedding model is missing."""
    from kb.knowledge.retrieval.gate import assert_knowledge_usable

    try:
        assert_knowledge_usable(services.settings_repo.get, services.provider_repo)
    except (RuntimeError, ValueError) as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


def capability_payload(services: Services) -> dict[str, Any]:
    """Aggregate every optional capability plus the instance limits."""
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
        "max_document_bytes": max_upload_bytes(services),
    }
    return payload


VISIBILITY_TO_SHARE: dict[str, tuple[bool, str]] = {
    "self": (False, ""),
    "department": (False, "department"),
    "school": (True, "school"),
    "role_manager": (True, "role_manager"),
    "role_staff": (True, "role_staff"),
}


def resolve_create_scope(
    services: Services, user: Identity, body: CreateBaseBody
) -> tuple[str, str, str]:
    """Pick (scope, school_id, department_id) honoring role rules and body hints."""
    scope = body.scope or default_scope_for_create(user)[0]
    require_can_create(user, scope)
    school_id = (body.school_id or "").strip()
    department_id = (body.department_id or "").strip()
    if scope == "school":
        school_id = school_id or (user.school_id if not user.is_admin else school_id)
        if not user.is_admin and school_id != user.school_id:
            raise KbError(ErrorCode.FORBIDDEN, "school admins create bases in their own school")
        if not school_id:
            raise KbError(ErrorCode.KNOWLEDGE_NAME_INVALID, "school scope requires school_id")
    elif scope == "department":
        department_id = department_id or (user.department_ids[0] if user.department_ids else "")
        if not user.is_admin and department_id not in user.department_ids:
            raise KbError(
                ErrorCode.FORBIDDEN, "department admins create bases in their own department"
            )
        if not department_id:
            raise KbError(
                ErrorCode.KNOWLEDGE_NAME_INVALID, "department scope requires department_id"
            )
        school_id = school_id or user.school_id
    else:
        school_id = school_id or user.school_id
        department_id = department_id or (user.department_ids[0] if user.department_ids else "")
    return scope, school_id, department_id
