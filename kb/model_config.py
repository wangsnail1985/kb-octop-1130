"""Env-driven model configuration module for kb-octop-1130.

All model endpoints, model IDs, and API keys are configured via ``.env`` or
process environment variables. Secrets stay in the environment and are never
persisted into the database: ``model_providers`` only stores ``extra_json``
pointing to the env var name (``api_key_env``), and ``ProviderRepo`` resolves
the live key at read time through :func:`resolve_provider_api_key`.

Environment variables
---------------------
Core (required to auto-enable the knowledge-base feature):
  - ``KB_MODEL_PROVIDER``      Provider display name (default: ``env``)
  - ``KB_MODEL_BASE_URL``      OpenAI-compatible base URL
  - ``KB_MODEL_API_KEY``       API key (kept in env / ``.env``, never saved in DB)
  - ``KB_EMBEDDING_MODEL``     Remote embedding model ID

Optional capabilities (inherit ``KB_MODEL_BASE_URL`` / ``KB_MODEL_API_KEY``
unless overridden with ``KB_<ROLE>_BASE_URL`` / ``KB_<ROLE>_API_KEY``):
  - ``KB_OCR_MODEL``           Vision model ID for OCR on images & scanned PDFs
  - ``KB_RERANK_MODEL``        Rerank model ID
  - ``KB_GRAPH_MODEL``         Chat model ID for knowledge-graph extraction
  - ``KB_PAGEINDEX_LLM_MODEL`` Small chat model ID for advanced retrieval

Optional dotenv path override:
  - ``KB_ENV_FILE``            Custom ``.env`` path; set to ``""`` to disable.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_DEFAULT_PROVIDER_NAME = "env"


def default_env_path() -> Path:
    """Default ``.env`` path at the repository root."""
    return Path(__file__).resolve().parent.parent / ".env"


def resolve_env_file() -> Path | None:
    """Resolve the active ``.env`` file path, or ``None`` when disabled.

    During pytest runs, the repository ``.env`` is ignored automatically unless
    ``KB_ENV_FILE`` is set explicitly, keeping tests isolated from local dev
    credentials.
    """
    explicit = os.environ.get("KB_ENV_FILE")
    if explicit is not None:
        cleaned = explicit.strip()
        return Path(cleaned).expanduser() if cleaned else None
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return default_env_path()


def _unquote_env_value(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        quote = value[0]
        inner = value[1:-1]
        if quote == '"':
            return (
                inner.replace("\\n", "\n")
                .replace("\\r", "\r")
                .replace("\\t", "\t")
                .replace('\\"', '"')
                .replace("\\\\", "\\")
            )
        return inner
    # Strip trailing inline comments preceded by whitespace on unquoted values.
    for idx, ch in enumerate(value):
        if ch == "#" and idx > 0 and value[idx - 1].isspace():
            return value[:idx].rstrip()
    return value


def parse_env_text(text: str) -> dict[str, str]:
    """Parse ``KEY=VALUE`` entries from dotenv text."""
    parsed: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export ") and len(line) > 7:
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, raw_val = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        parsed[key] = _unquote_env_value(raw_val)
    return parsed


def load_env_file(path: Path | str | None = None, *, override: bool = False) -> Path | None:
    """Load variables from ``.env`` into ``os.environ`` without clobbering existing values."""
    target = Path(path).expanduser() if path is not None else resolve_env_file()
    if target is None or not target.is_file():
        return None
    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("failed to read env file %s: %s", target, exc)
        return None
    for key, value in parse_env_text(content).items():
        if override or key not in os.environ:
            os.environ[key] = value
    return target


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class ModelEndpointConfig:
    """Resolved OpenAI-compatible endpoint + model for one KB capability."""

    provider_name: str
    base_url: str
    api_key_env: str
    api_key: str
    model: str


@dataclass(frozen=True)
class EnvModelConfig:
    """All model capabilities declared in ``.env`` / process environment."""

    embedding: ModelEndpointConfig | None = None
    ocr: ModelEndpointConfig | None = None
    rerank: ModelEndpointConfig | None = None
    graph: ModelEndpointConfig | None = None
    pageindex_llm: ModelEndpointConfig | None = None

    @property
    def configured(self) -> bool:
        return self.embedding is not None


def _resolve_role_endpoint(
    role: str,
    *,
    model_var: str,
    base_url_var: str,
    api_key_var: str,
    default_provider_name: str,
    default_base_url: str,
    default_api_key_env: str,
    default_api_key: str,
) -> ModelEndpointConfig | None:
    model = _env(model_var)
    if not model:
        return None
    custom_url = _env(base_url_var)
    custom_key = _env(api_key_var)
    base_url = custom_url or default_base_url
    api_key_env = api_key_var if custom_key else default_api_key_env
    api_key = custom_key or default_api_key
    if not base_url or not api_key:
        logger.warning(
            "skipping env model role=%s (%s=%s): missing base_url or api_key",
            role,
            model_var,
            model,
        )
        return None
    same_as_default = base_url == default_base_url and api_key_env == default_api_key_env
    provider_name = default_provider_name if same_as_default else f"{default_provider_name}-{role}"
    return ModelEndpointConfig(
        provider_name=provider_name,
        base_url=base_url,
        api_key_env=api_key_env,
        api_key=api_key,
        model=model,
    )


def load_env_model_config() -> EnvModelConfig:
    """Build :class:`EnvModelConfig` from current environment variables."""
    provider_name = _env("KB_MODEL_PROVIDER", _DEFAULT_PROVIDER_NAME) or _DEFAULT_PROVIDER_NAME
    base_url = _env("KB_MODEL_BASE_URL")
    api_key_env = "KB_MODEL_API_KEY"
    api_key = _env(api_key_env)
    embedding_model = _env("KB_EMBEDDING_MODEL")

    embedding = (
        ModelEndpointConfig(
            provider_name=provider_name,
            base_url=base_url,
            api_key_env=api_key_env,
            api_key=api_key,
            model=embedding_model,
        )
        if (base_url and api_key and embedding_model)
        else None
    )

    shared = {
        "default_provider_name": provider_name,
        "default_base_url": base_url,
        "default_api_key_env": api_key_env,
        "default_api_key": api_key,
    }
    return EnvModelConfig(
        embedding=embedding,
        ocr=_resolve_role_endpoint(
            "ocr",
            model_var="KB_OCR_MODEL",
            base_url_var="KB_OCR_BASE_URL",
            api_key_var="KB_OCR_API_KEY",
            **shared,
        ),
        rerank=_resolve_role_endpoint(
            "rerank",
            model_var="KB_RERANK_MODEL",
            base_url_var="KB_RERANK_BASE_URL",
            api_key_var="KB_RERANK_API_KEY",
            **shared,
        ),
        graph=_resolve_role_endpoint(
            "graph",
            model_var="KB_GRAPH_MODEL",
            base_url_var="KB_GRAPH_BASE_URL",
            api_key_var="KB_GRAPH_API_KEY",
            **shared,
        ),
        pageindex_llm=_resolve_role_endpoint(
            "pageindex",
            model_var="KB_PAGEINDEX_LLM_MODEL",
            base_url_var="KB_PAGEINDEX_LLM_BASE_URL",
            api_key_var="KB_PAGEINDEX_LLM_API_KEY",
            **shared,
        ),
    )


def _model_entry_for_role(role: str, model_id: str) -> dict[str, Any]:
    if role == "embedding":
        return {"id": model_id, "name": model_id, "embedding": True, "task": "embedding"}
    if role == "ocr":
        return {"id": model_id, "name": model_id, "input": ["text", "image"]}
    if role == "rerank":
        return {"id": model_id, "name": model_id, "task": "rerank"}
    return {"id": model_id, "name": model_id, "input": ["text"]}


def _merge_model_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for entry in entries:
        model_id = str(entry["id"])
        existing = merged.get(model_id)
        if existing is None:
            merged[model_id] = dict(entry)
            continue
        for key, value in entry.items():
            if key == "input" and isinstance(existing.get("input"), list) and isinstance(value, list):
                combined = list(existing["input"])
                for item in value:
                    if item not in combined:
                        combined.append(item)
                existing["input"] = combined
            elif key not in existing or key in ("embedding", "task"):
                existing[key] = value
    return list(merged.values())


def resolve_provider_api_key(row: Any) -> str:
    """Resolve the effective API key for a ``ProviderRow``.

    Prefers the environment variable referenced in ``extra_json["api_key_env"]``
    so secrets live only in ``.env`` / process env; falls back to the stored
    ``row.api_key`` for legacy databases and unit tests.
    """
    raw_extra = getattr(row, "extra_json", "") or ""
    if raw_extra:
        try:
            extra = json.loads(raw_extra)
        except json.JSONDecodeError:
            extra = {}
        if isinstance(extra, dict):
            env_var = str(extra.get("api_key_env") or "").strip()
            if env_var:
                resolved = os.environ.get(env_var, "").strip()
                if resolved:
                    return resolved
    return str(getattr(row, "api_key", "") or "")


def apply_env_model_config(services: Any) -> bool:
    """Sync env-configured models into ``provider_repo`` and ``settings_repo``.

    Returns ``True`` when env model config is active and applied. API keys are
    never written to SQLite: the provider row stores ``api_key=""`` and points
    ``extra_json["api_key_env"]`` at the environment variable name.
    """
    load_env_file()
    cfg = load_env_model_config()
    if not cfg.configured or cfg.embedding is None:
        return False

    role_endpoints: list[tuple[str, ModelEndpointConfig]] = [("embedding", cfg.embedding)]
    for role, endpoint in (
        ("ocr", cfg.ocr),
        ("rerank", cfg.rerank),
        ("graph", cfg.graph),
        ("pageindex_llm", cfg.pageindex_llm),
    ):
        if endpoint is not None:
            role_endpoints.append((role, endpoint))

    # Group roles that share the same (base_url, api_key_env) under one provider row.
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for role, endpoint in role_endpoints:
        group_key = (endpoint.base_url, endpoint.api_key_env)
        bucket = grouped.setdefault(
            group_key,
            {
                "name": endpoint.provider_name,
                "base_url": endpoint.base_url,
                "api_key_env": endpoint.api_key_env,
                "models": [],
            },
        )
        bucket["models"].append(_model_entry_for_role(role, endpoint.model))

    provider_ids: dict[tuple[str, str], str] = {}
    for group_key, bucket in grouped.items():
        row = services.provider_repo.upsert(
            name=bucket["name"],
            base_url=bucket["base_url"],
            api_key="",  # Never persist env secrets into the database.
            models=_merge_model_entries(bucket["models"]),
            extra={"env_managed": True, "api_key_env": bucket["api_key_env"]},
        )
        provider_ids[group_key] = row.id

    settings = services.settings_repo
    emb_pid = provider_ids[(cfg.embedding.base_url, cfg.embedding.api_key_env)]
    settings.set("knowledge_bases_enabled", "true")
    settings.set("knowledge_embedding_backend", "remote")
    settings.set("knowledge_embedding_provider_id", emb_pid)
    settings.set("knowledge_embedding_model", cfg.embedding.model)

    if cfg.ocr is not None:
        ocr_pid = provider_ids[(cfg.ocr.base_url, cfg.ocr.api_key_env)]
        settings.set("knowledge_ocr_enabled", "true")
        settings.set("knowledge_ocr_backend", "remote")
        settings.set("knowledge_ocr_provider_id", ocr_pid)
        settings.set("knowledge_ocr_model", cfg.ocr.model)
    else:
        settings.set("knowledge_ocr_enabled", "false")

    if cfg.rerank is not None:
        rerank_pid = provider_ids[(cfg.rerank.base_url, cfg.rerank.api_key_env)]
        settings.set("knowledge_rerank_enabled", "true")
        settings.set("knowledge_rerank_provider_id", rerank_pid)
        settings.set("knowledge_rerank_model", cfg.rerank.model)
    else:
        settings.set("knowledge_rerank_enabled", "false")

    if cfg.graph is not None:
        graph_pid = provider_ids[(cfg.graph.base_url, cfg.graph.api_key_env)]
        settings.set("knowledge_graph_enabled", "true")
        settings.set("knowledge_graph_provider_id", graph_pid)
        settings.set("knowledge_graph_model", cfg.graph.model)
    else:
        settings.set("knowledge_graph_enabled", "false")

    if cfg.pageindex_llm is not None:
        pi_pid = provider_ids[(cfg.pageindex_llm.base_url, cfg.pageindex_llm.api_key_env)]
        settings.set("knowledge_pageindex_llm_provider_id", pi_pid)
        settings.set("knowledge_pageindex_llm_model", cfg.pageindex_llm.model)
    else:
        settings.set("knowledge_pageindex_llm_provider_id", "")
        settings.set("knowledge_pageindex_llm_model", "")

    logger.info(
        "applied env model config: provider=%s embedding=%s ocr=%s rerank=%s graph=%s pageindex=%s",
        cfg.embedding.provider_name,
        cfg.embedding.model,
        cfg.ocr.model if cfg.ocr else "-",
        cfg.rerank.model if cfg.rerank else "-",
        cfg.graph.model if cfg.graph else "-",
        cfg.pageindex_llm.model if cfg.pageindex_llm else "-",
    )
    return True
