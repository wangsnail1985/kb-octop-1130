"""HTTP API for org-scoped knowledge bases (personal / school / department).

Split by concern so each file stays small enough to read in one pass:

- ``capability`` — instance-wide capability and model-option endpoints (admin)
- ``bases``      — knowledge-base CRUD and portraits
- ``documents``  — upload, browse, edit, move, reindex
- ``graph``      — entity-graph view, build and clear
- ``schemas``    — request/response models
- ``support``    — shared payload builders, error mapping and scope rules
"""

from fastapi import APIRouter

from kb.api.routers.knowledge_bases import bases, capability, documents, graph

_PREFIX = "/knowledge-bases"

router = APIRouter()
# The prefix is applied at include time: FastAPI rejects an empty route path
# when the included router carries no prefix of its own.
# Capability routes come first so they win over the ``/{kb_id}`` catch-all.
router.include_router(capability.router, prefix=_PREFIX)
router.include_router(bases.router, prefix=_PREFIX)
router.include_router(documents.router, prefix=_PREFIX)
router.include_router(graph.router, prefix=_PREFIX)

__all__ = ["router"]
