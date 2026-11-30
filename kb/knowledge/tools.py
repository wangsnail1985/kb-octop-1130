"""Slim knowledge tool services + tool description (agent integration removed).

Only the pieces the MCP gateway needs survive from Octop's ``tools.py``:
``KnowledgeToolServices`` (repos/config surface) and
``format_search_knowledge_description`` (LLM-facing tool copy).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

_MAX_CATALOG_DESC_CHARS = 160

_SEARCH_DESC_BASE = (
    "Search the knowledge bases listed below for relevant passages. "
    "Use this tool when the user's question overlaps any of those topics. "
    "Write `query` as a focused search string (key terms, names, synonyms), "
    "not a chat reply. Do not invent citations; only use returned passages."
)

_SEARCH_DESC_NONE = "No knowledge bases are attached this turn."


def _clip_catalog_text(text: str, limit: int = _MAX_CATALOG_DESC_CHARS) -> str:
    stripped = text.strip()
    if len(stripped) <= limit:
        return stripped
    return stripped[: limit - 3].rstrip() + "..."


def format_search_knowledge_description(
    catalog: Sequence[Mapping[str, str]] | None,
) -> str:
    """Build the LLM-facing tool description, including attached KB titles/descriptions."""
    entries: list[str] = []
    for item in catalog or ():
        name = _clip_catalog_text(str(item.get("name") or item.get("id") or ""), 80)
        if not name:
            continue
        description = _clip_catalog_text(str(item.get("description") or ""))
        if description:
            entries.append(f"- {name}: {description}")
        else:
            entries.append(f"- {name}")
    if not entries:
        return _SEARCH_DESC_NONE
    listed = "\n".join(entries)
    return f"{_SEARCH_DESC_BASE}\nAvailable knowledge bases:\n{listed}"


class KnowledgeToolServices:
    """Live repos and config for ``search_knowledge``.

    Indexing selects pgvector from ``services.config``. Retrieval has to read
    the same config, including after settings changes.
    """

    def __init__(self, services: Any) -> None:
        self._services = services

    @property
    def config(self) -> Any:
        return getattr(self._services, "config", None)

    @property
    def knowledge_repo(self) -> Any:
        return self._services.knowledge_repo

    @property
    def settings_repo(self) -> Any:
        return self._services.settings_repo

    @property
    def provider_repo(self) -> Any:
        return getattr(self._services, "provider_repo", None)
