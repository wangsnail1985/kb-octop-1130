"""Document and folder endpoints: upload, browse, edit, move, reindex."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, Query, Request, UploadFile, status
from fastapi.responses import FileResponse

from kb.api.common.content_disposition import content_disposition
from kb.api.common.upload_limit import read_upload_capped
from kb.api.routers.knowledge_bases.schemas import (
    CreateFolderBody,
    CreateTextDocumentBody,
    MoveDocumentBody,
    RenameDocumentBody,
    UpdateTextDocumentBody,
)
from kb.api.routers.knowledge_bases.support import (
    is_admin,
    knowledge_service,
    map_knowledge_error,
    max_upload_bytes,
    require_usable,
    row_payload,
)
from kb.auth.deps import IdentityDep, ServicesDep
from kb.errors import ErrorCode
from kb.knowledge.ingest.jobs import enqueue_index_document
from kb.utils.locale import resolve_request_locale

router = APIRouter()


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
            row_payload(document, services=services)
            for document in knowledge_service(services).list_documents(
                kb_id, actor_user_id=user.user_id, is_admin=is_admin(user), prefix=prefix
            )
        ]
    except Exception as exc:
        raise map_knowledge_error(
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
    user: IdentityDep,
) -> dict[str, Any]:
    try:
        folder = knowledge_service(services).create_folder(
            kb_id, actor_user_id=user.user_id, path=body.path, is_admin=is_admin(user)
        )
        return row_payload(folder, services=services)
    except Exception as exc:
        raise map_knowledge_error(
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
    user: IdentityDep,
) -> dict[str, Any]:
    locale = resolve_request_locale(request)
    try:
        require_usable(services, request)
        document = knowledge_service(services).create_text_document(
            kb_id,
            actor_user_id=user.user_id,
            name=body.name,
            format=body.format,
            content=body.content,
            is_admin=is_admin(user),
            path=body.path,
        )
        enqueue_index_document(services, kb_id, document.id)
        return row_payload(document, services=services)
    except Exception as exc:
        raise map_knowledge_error(exc, locale=locale, services=services) from exc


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
        require_usable(services, request)
        content = await read_upload_capped(
            upload,
            max_bytes=max_upload_bytes(services),
            code=ErrorCode.KNOWLEDGE_DOC_TOO_LARGE,
        )
        document = knowledge_service(services).upload_document(
            kb_id,
            actor_user_id=user.user_id,
            filename=upload.filename or "",
            content_type=upload.content_type or "",
            content=content,
            is_admin=is_admin(user),
            path=path or upload.filename or "",
        )
        enqueue_index_document(services, kb_id, document.id)
        return row_payload(document, services=services)
    except Exception as exc:
        raise map_knowledge_error(exc, locale=locale, services=services) from exc


@router.get(
    "/{kb_id}/documents/{doc_id}/chunks",
    summary="List indexed slices for one document",
)
async def list_document_chunks(
    kb_id: str,
    doc_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> dict[str, Any]:
    try:
        return knowledge_service(services).list_document_chunks(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
    except Exception as exc:
        raise map_knowledge_error(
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
    user: IdentityDep,
) -> dict[str, Any]:
    try:
        return knowledge_service(services).preview_document(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
    except Exception as exc:
        raise map_knowledge_error(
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
        path, filename, content_type = knowledge_service(services).resolve_document_file(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
    except Exception as exc:
        raise map_knowledge_error(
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
    user: IdentityDep,
) -> dict[str, Any]:
    try:
        return knowledge_service(services).read_text_document(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
    except Exception as exc:
        raise map_knowledge_error(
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
    user: IdentityDep,
) -> dict[str, Any]:
    locale = resolve_request_locale(request)
    try:
        require_usable(services, request)
        document = knowledge_service(services).update_text_document(
            kb_id,
            doc_id,
            actor_user_id=user.user_id,
            content=body.content,
            is_admin=is_admin(user),
        )
        enqueue_index_document(services, kb_id, doc_id)
        return row_payload(document, services=services)
    except Exception as exc:
        raise map_knowledge_error(exc, locale=locale, services=services) from exc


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
    user: IdentityDep,
) -> dict[str, Any]:
    try:
        document = knowledge_service(services).rename_document(
            kb_id,
            doc_id,
            actor_user_id=user.user_id,
            new_name=body.new_name.strip(),
            is_admin=is_admin(user),
        )
        return row_payload(document, services=services)
    except Exception as exc:
        raise map_knowledge_error(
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
    user: IdentityDep,
) -> dict[str, Any]:
    """Move a file or folder; a folder takes its contents along.

    Within one base nothing is reindexed. Into another base, originals and chunks
    move along; files without reusable chunks are indexed again in the target.
    """
    try:
        service = knowledge_service(services)
        document = service.move_document(
            kb_id,
            doc_id,
            actor_user_id=user.user_id,
            target_folder=body.target_folder,
            is_admin=is_admin(user),
            target_kb_id=body.target_kb_id,
        )
        if document.kb_id != kb_id:
            for pending_id in service.pending_file_ids(document):
                enqueue_index_document(services, document.kb_id, pending_id)
        return row_payload(document, services=services)
    except Exception as exc:
        raise map_knowledge_error(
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
    user: IdentityDep,
) -> None:
    try:
        knowledge_service(services).delete_document(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
    except Exception as exc:
        raise map_knowledge_error(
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
    user: IdentityDep,
) -> dict[str, Any]:
    try:
        require_usable(services, request)
        document = knowledge_service(services).reindex_document(
            kb_id, doc_id, actor_user_id=user.user_id, is_admin=is_admin(user)
        )
        enqueue_index_document(services, kb_id, doc_id)
        return row_payload(document, services=services)
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc


@router.post("/{kb_id}/reindex", summary="Reindex all documents in a knowledge base")
async def reindex_base(
    kb_id: str,
    request: Request,
    services: ServicesDep,
    user: IdentityDep,
) -> dict[str, int]:
    try:
        require_usable(services, request)
        service = knowledge_service(services)
        service.get_writable_base(kb_id, actor_user_id=user.user_id, is_admin=is_admin(user))
        documents = [
            document
            for document in service.list_documents(
                kb_id, actor_user_id=user.user_id, is_admin=is_admin(user)
            )
            if not document.is_dir
        ]
        for document in documents:
            service.reindex_document(
                kb_id, document.id, actor_user_id=user.user_id, is_admin=is_admin(user)
            )
            enqueue_index_document(services, kb_id, document.id)
        return {"enqueued": len(documents)}
    except Exception as exc:
        raise map_knowledge_error(
            exc, locale=resolve_request_locale(request), services=services
        ) from exc
