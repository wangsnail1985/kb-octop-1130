"""Embed knowledge texts through the configured remote provider (ONNX removed)."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from kb.providers.client import ensure_opencode_session_header
from kb.providers.client import provider_headers

logger = logging.getLogger(__name__)

# Remote OpenAI-compatible embedding APIs cap the number of inputs per request.
_KNOWLEDGE_EMBEDDING_BATCH_LIMIT = 20

# A busy gateway sometimes drops a connection mid-request. Retrying the same
# batch is safe (embedding is idempotent) and keeps a bulk import from dying
# on one transient reset.
_EMBED_RETRY_ATTEMPTS = 4
_EMBED_RETRY_BACKOFF_SEC = 1.5


def embed_knowledge_texts(services: Any, texts: list[str]) -> list[list[float]]:
    """Embed texts through the selected knowledge embedding provider."""
    settings = services.settings_repo
    model = (settings.get("knowledge_embedding_model") or "").strip()
    if not model:
        raise RuntimeError("knowledge embedding model is not configured")

    provider_id = (settings.get("knowledge_embedding_provider_id") or "").strip()
    provider = services.provider_repo.get(provider_id) if provider_id else None
    if provider is None or not provider.base_url or not provider.api_key:
        raise RuntimeError("knowledge remote embedding provider is not ready")
    headers: dict[str, str] = {"Authorization": f"Bearer {provider.api_key}"}
    extra = ensure_opencode_session_header(
        getattr(provider, "name", None),
        provider_headers(provider),
        base_url=provider.base_url,
    )
    if extra:
        headers.update(extra)
    with httpx.Client(timeout=60.0) as client:
        return _embed_remote_batched(client, provider.base_url.rstrip("/"), headers, model, texts)


def _embed_with_retry(
    client: httpx.Client,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
) -> dict[str, Any]:
    """POST an embedding request, retrying transient network failures."""
    last_error: Exception | None = None
    for attempt in range(1, _EMBED_RETRY_ATTEMPTS + 1):
        try:
            response = client.post(url, headers=headers, json=body)
            response.raise_for_status()
            return response.json()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last_error = exc
            if attempt == _EMBED_RETRY_ATTEMPTS:
                break
            delay = _EMBED_RETRY_BACKOFF_SEC * attempt
            logger.warning(
                "knowledge embedding request failed (attempt %d/%d): %s; retrying in %.1fs",
                attempt,
                _EMBED_RETRY_ATTEMPTS,
                exc,
                delay,
            )
            time.sleep(delay)
    assert last_error is not None
    raise last_error


def _embed_remote_batched(
    client: httpx.Client,
    base: str,
    headers: dict[str, str],
    model: str,
    texts: list[str],
) -> list[list[float]]:
    """Request a remote embedding API in <=batch-limit slices.

    Slices preserve input order so the merged vectors stay aligned with
    ``texts`` for :meth:`KnowledgeIndex.replace_doc_chunks`.
    """
    if not texts:
        return []
    out: list[list[float]] = []
    for start in range(0, len(texts), _KNOWLEDGE_EMBEDDING_BATCH_LIMIT):
        batch = texts[start : start + _KNOWLEDGE_EMBEDDING_BATCH_LIMIT]
        data = _embed_with_retry(
            client,
            f"{base}/embeddings",
            headers,
            {"model": model, "input": batch},
        ).get("data")
        if not isinstance(data, list):
            raise RuntimeError("knowledge embedding response has no data")
        ordered: list[list[float] | None] = [None] * len(batch)
        for item in data:
            if not isinstance(item, dict):
                raise RuntimeError("knowledge embedding response has invalid data item")
            index = item.get("index")
            if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(batch):
                raise RuntimeError("knowledge embedding response has invalid index")
            if ordered[index] is not None:
                raise RuntimeError("knowledge embedding response has duplicate index")
            embedding = item.get("embedding")
            if not isinstance(embedding, list):
                raise RuntimeError("knowledge embedding response has invalid embedding")
            ordered[index] = list(embedding)
        if any(embedding is None for embedding in ordered):
            raise RuntimeError("knowledge embedding response has missing index")
        out.extend(embedding for embedding in ordered if embedding is not None)
    if len(out) != len(texts):
        raise RuntimeError("knowledge embedding count mismatch")
    return out
