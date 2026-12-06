"""MCP Streamable-HTTP endpoint exposing knowledge retrieval to agent platforms.

Protocol handling lives in `kb.knowledge.mcp.gateway`; callers authenticate
with a service-issued API key bound to a school/department scope.
"""

from __future__ import annotations

import json
import logging
import secrets
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from kb.auth.scope import resolve_key_scope
from kb.auth.deps import ServicesDep
from kb.errors import ErrorCode, KbError
from kb.knowledge.mcp.gateway import handle_knowledge_mcp
from kb.knowledge.mcp.tools import KnowledgeToolServices

logger = logging.getLogger(__name__)

router = APIRouter()

MCP_SESSION_HEADER = "mcp-session-id"
MCP_PROTOCOL_HEADER = "mcp-protocol-version"


def _bearer_key(request: Request, *, allow_query_key: bool = True) -> str:
    authorization = request.headers.get("authorization") or ""
    if authorization.lower().startswith("bearer "):
        key = authorization[7:].strip()
        if key:
            return key
    # MCP clients commonly cannot set custom headers; allow the key as a query
    # param unless strict mode (KB_MCP_ALLOW_KEY_IN_QUERY=0) forbids it.
    if allow_query_key:
        key = str(request.query_params.get("api_key") or "").strip()
        if key:
            return key
    raise KbError(ErrorCode.AUTH_FAILED, "missing bearer api key")


def _mcp_json(
    request: Request,
    body: dict[str, Any],
    resp: dict[str, Any],
    *,
    session_id: str | None,
) -> Response:
    if not resp:
        return Response(status_code=202)
    resp = _negotiate_initialize_result(body, resp)
    headers = {"content-type": "application/json"}
    if session_id:
        headers[MCP_SESSION_HEADER] = session_id
    protocol = request.headers.get(MCP_PROTOCOL_HEADER)
    if protocol:
        headers[MCP_PROTOCOL_HEADER] = protocol
    return JSONResponse(content=resp, headers=headers)


def _negotiate_initialize_result(body: dict[str, Any], resp: dict[str, Any]) -> dict[str, Any]:
    """Echo the client's requested protocol version when supported."""
    requested = str(body.get("params", {}).get("protocolVersion") or "")
    if requested and resp.get("protocolVersion") and requested != resp["protocolVersion"]:
        resp = dict(resp)
        resp["protocolVersion"] = requested
    return resp


@router.post("/mcp/knowledge", summary="MCP endpoint: knowledge search (Streamable HTTP)")
async def knowledge_mcp_post(
    request: Request,
    services: ServicesDep,
) -> Response:
    """Search the knowledge bases bound to the caller's API key."""
    raw_key = _bearer_key(
        request, allow_query_key=services.config.allow_mcp_key_in_query
    )
    locale = "zh" if (request.headers.get("accept-language") or "").lower().startswith("zh") else "en"
    scope = resolve_key_scope(services, raw_key, locale=locale)
    try:
        body = await request.json()
    except json.JSONDecodeError as exc:
        raise KbError(ErrorCode.CONNECTOR_INVALID_CREDENTIALS, "invalid JSON body") from exc
    if not isinstance(body, dict):
        raise KbError(ErrorCode.CONNECTOR_INVALID_CREDENTIALS, "expected JSON object")

    method = str(body.get("method") or "")
    if method == "notifications/initialized":
        return Response(status_code=202)
    session_id = request.headers.get(MCP_SESSION_HEADER)
    if method == "initialize":
        session_id = secrets.token_urlsafe(16)
    catalog = _catalog(services, scope.knowledge_base_ids)
    visible_bases = [
        row
        for base_id in scope.knowledge_base_ids
        if (row := services.knowledge_repo.get_base(base_id)) is not None
    ]
    resp = await handle_knowledge_mcp(
        body,
        user_id=scope.actor_user_id,
        is_admin=False,
        knowledge_base_ids=list(scope.knowledge_base_ids),
        locale=scope.locale,
        catalog=catalog,
        services=KnowledgeToolServices(services),
        visible_bases=visible_bases,
    )
    return _mcp_json(request, body, resp, session_id=session_id)


@router.get("/mcp/knowledge", summary="MCP SSE keepalive for an open session")
async def knowledge_mcp_get(
    request: Request,
    services: ServicesDep,
) -> Response:
    """Keep a streamable-HTTP session open after initialize."""
    import asyncio

    raw_key = _bearer_key(
        request, allow_query_key=services.config.allow_mcp_key_in_query
    )
    resolve_key_scope(services, raw_key)  # auth only
    if not request.headers.get(MCP_SESSION_HEADER):
        return JSONResponse(status_code=405, content={"error": "missing mcp-session-id"})

    async def _sse_keepalive() -> Any:
        yield "event: message\ndata: \n\n"
        while True:
            await asyncio.sleep(3600)

    return StreamingResponse(
        _sse_keepalive(),
        media_type="text/event-stream",
        headers={"cache-control": "no-cache", "connection": "keep-alive"},
    )


def _catalog(services: Any, knowledge_base_ids: list[str]) -> list[dict[str, str]]:
    """Name/description rows for the tool description, scoped to the key."""
    catalog: list[dict[str, str]] = []
    for base_id in knowledge_base_ids:
        row = services.knowledge_repo.get_base(base_id)
        if row is not None:
            catalog.append({"id": row.id, "name": row.name, "description": row.description})
    return catalog
