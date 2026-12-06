"""FastAPI application factory for the standalone knowledge service."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from kb.api.routers import apikeys, auth, knowledge_bases, mcp, org, settings
from kb.auth.deps import http_error_handler
from kb.config import AppConfig, load_config
from kb.db.services import build_services, set_services
from kb.errors import ErrorCode, KbError
from kb.i18n import error_message

logger = logging.getLogger(__name__)

_FRONTEND_DIST = Path(__file__).resolve().parent.parent / "dashboard" / "dist"


def create_app(config: AppConfig | None = None) -> FastAPI:
    config = config or load_config()
    services = build_services(config)
    set_services(services)

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        from kb.knowledge.ingest.jobs import resume_pending_index_jobs

        resume_pending_index_jobs(services)
        logger.info("school-kb ready on %s:%s", config.host, config.port)
        yield

    app = FastAPI(
        title="school-kb",
        description="Standalone multi-tenant knowledge-base service.",
        version="0.1.0",
        lifespan=_lifespan,
    )
    http_error_handler(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth.router, prefix="/api")
    app.include_router(org.router, prefix="/api")
    app.include_router(apikeys.router, prefix="/api")
    app.include_router(settings.router, prefix="/api")
    app.include_router(knowledge_bases.router, prefix="/api")
    app.include_router(mcp.router)  # /mcp/knowledge stays outside /api for MCP clients

    @app.get("/api/health", summary="Health probe")
    async def health() -> dict[str, object]:
        return {
            "ok": True,
            "service": "school-kb",
            "db": True,
            "users_loaded": len(services.users_repo.list_all()),
            "timezone": config.default_timezone,
        }

    _mount_frontend(app)
    return app


def _mount_frontend(app: FastAPI) -> None:
    """Serve the built SPA; API routes keep priority."""
    if not _FRONTEND_DIST.is_dir():
        return

    app.mount("/assets", StaticFiles(directory=_FRONTEND_DIST / "assets"), name="assets")

    dist_root = _FRONTEND_DIST.resolve()
    index_html = _FRONTEND_DIST / "index.html"

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(index_html)

    @app.get("/knowledge-bases", include_in_schema=False)
    async def knowledge_page() -> FileResponse:
        return FileResponse(index_html)

    @app.get("/login", include_in_schema=False)
    async def login_page() -> FileResponse:
        return FileResponse(index_html)

    @app.get("/{asset_path:path}", include_in_schema=False)
    async def static_or_spa(asset_path: str) -> FileResponse:
        """Root-level build assets (logos, favicon, mascot) then SPA fallback."""
        if not asset_path:
            return FileResponse(index_html)
        candidate = (_FRONTEND_DIST / asset_path).resolve()
        if candidate.is_file() and candidate.is_relative_to(dist_root):
            return FileResponse(candidate)
        return FileResponse(index_html)
