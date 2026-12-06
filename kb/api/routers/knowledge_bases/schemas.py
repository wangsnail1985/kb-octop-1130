"""Request/response models for the knowledge-base HTTP API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from kb.config import DEFAULT_MAX_UPLOAD_MB, upload_mb_to_bytes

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
    visibility: Literal["self", "department", "school", "role_manager", "role_staff"] | None = Field(
        default=None,
        description="Personal-base audience: 本部门 / 所有人 / 管理层 / 普通员工 (personal scope only).",
    )
    scope: Literal["personal", "school", "department"] | None = Field(
        default=None,
        description=(
            "Knowledge-base scope. Defaults follow the creator's role: "
            "school_admin → school, dept_admin → department, others → personal."
        ),
    )
    school_id: str | None = Field(default=None, description="School scope target (admin only).")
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
    visibility: Literal["self", "department", "school", "role_manager", "role_staff"] | None = Field(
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
