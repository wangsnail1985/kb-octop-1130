"""Optional second-stage ranking of retrieved knowledge chunks.

Vector search is recall-oriented: it brings back passages that look like the
question. A reranker reads the question together with each passage and scores
how well the passage answers it, so retrieval fetches a wider candidate set and
keeps the reranker's top ``k``.

The model is a ``/rerank`` endpoint of a configured provider (the Jina / Cohere
request shape, which SiliconFlow, vLLM, Xinference and TEI also serve).

Alibaba Bailian / DashScope gateways do not serve that path: they expose
reranking on a native route with a nested body, though they answer with the
same ``results[].relevance_score`` payload. The native route is tried after
the OpenAI-style one answers 404, and the working shape is remembered per
base URL so the probe happens once per provider.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from kb.providers.flags import is_rerank_model
from kb.providers.client import ensure_opencode_session_header
from kb.providers.client import provider_headers

logger = logging.getLogger(__name__)

_ENABLED_KEY = "knowledge_rerank_enabled"
_PROVIDER_ID_KEY = "knowledge_rerank_provider_id"
_MODEL_KEY = "knowledge_rerank_model"

# How many vector hits the reranker gets to choose from, relative to ``k``.
_CANDIDATE_MULTIPLIER = 4
_MIN_CANDIDATES = 20
_MAX_CANDIDATES = 50
_TIMEOUT_SEC = 30.0

# The gateway sometimes drops a connection mid-request; retrying is safe
# (reranking is deterministic for the same input).
_RERANK_RETRY_ATTEMPTS = 3
_RERANK_RETRY_BACKOFF_SEC = 1.5

# Bailian / DashScope native rerank route, relative to the gateway origin.
_NATIVE_RERANK_PATH = "/api/v1/services/rerank/text-rerank/text-rerank"

# base URL -> "openai" | "native", so a gateway is probed only once.
_RERANK_SHAPE_CACHE: dict[str, str] = {}


def _as_bool(value: str | None) -> bool:
    if value is None:
        return False
    try:
        decoded: Any = json.loads(value)
    except json.JSONDecodeError:
        decoded = value
    if isinstance(decoded, bool):
        return decoded
    return str(decoded).strip().lower() == "true"


def rerank_models(provider: Any) -> list[dict[str, str]]:
    """Rerank models a provider offers, as ``{id, name}``."""
    return [
        {"id": str(model["id"]), "name": str(model.get("name") or model["id"])}
        for model in provider.get_models()
        if str(model.get("id") or "").strip() and is_rerank_model(model)
    ]


def _provider(provider_repo: Any, provider_id: str) -> Any | None:
    if provider_repo is None or not provider_id:
        return None
    try:
        return provider_repo.get(provider_id)
    except (TypeError, ValueError):
        return None


def _ready(provider: Any | None, model: str) -> bool:
    return bool(
        provider
        and provider.enabled
        and provider.api_key
        and provider.base_url
        and any(candidate["id"] == model for candidate in rerank_models(provider))
    )


def get_rerank_capability(settings_get: Any, provider_repo: Any = None) -> dict[str, Any]:
    """Stored rerank choice and whether it can be used right now."""
    provider_id = (settings_get(_PROVIDER_ID_KEY) or "").strip()
    model = (settings_get(_MODEL_KEY) or "").strip()
    enabled = _as_bool(settings_get(_ENABLED_KEY))
    ready = _ready(_provider(provider_repo, provider_id), model)
    return {
        "enabled": enabled,
        "provider_id": provider_id,
        "model": model,
        "ready": ready,
        "usable": enabled and ready,
    }


def set_rerank_settings(
    settings_set: Any,
    *,
    enabled: bool,
    provider_id: str | None,
    model: str | None,
    provider_repo: Any,
) -> None:
    """Persist the rerank choice; enabling requires a provider that serves the model."""
    provider_id = (provider_id or "").strip()
    model = (model or "").strip()
    if enabled and not _ready(_provider(provider_repo, provider_id), model):
        raise ValueError("knowledge rerank model is not available on the selected provider")
    settings_set(_ENABLED_KEY, "true" if enabled else "false")
    if provider_id or model or not enabled:
        settings_set(_PROVIDER_ID_KEY, provider_id)
        settings_set(_MODEL_KEY, model)


def candidate_count(k: int) -> int:
    """Vector hits to fetch so the reranker has something to choose from."""
    return max(k, min(max(k * _CANDIDATE_MULTIPLIER, _MIN_CANDIDATES), _MAX_CANDIDATES))


def _native_rerank_url(base_url: str) -> str | None:
    """Bailian / DashScope native rerank URL for a gateway ``base_url``."""
    parsed = urlsplit(base_url)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}{_NATIVE_RERANK_PATH}"


def _post_with_retry(
    client: httpx.Client,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
) -> httpx.Response:
    """POST a rerank request, retrying transient network failures.

    A busy gateway occasionally drops the connection; reranking is a
    best-effort second stage, so a retry beats losing the whole query.
    """
    last_error: Exception | None = None
    for attempt in range(1, _RERANK_RETRY_ATTEMPTS + 1):
        try:
            response = client.post(url, headers=headers, json=body)
        except httpx.TransportError as exc:
            last_error = exc
            if attempt == _RERANK_RETRY_ATTEMPTS:
                break
            delay = _RERANK_RETRY_BACKOFF_SEC * attempt
            logger.warning(
                "knowledge rerank request failed (attempt %d/%d): %s; retrying in %.1fs",
                attempt,
                _RERANK_RETRY_ATTEMPTS,
                exc,
                delay,
            )
            time.sleep(delay)
            continue
        # A 404 is a routing answer, not a transient failure: let the caller
        # switch to the other request shape.
        if response.status_code < 500:
            return response
        last_error = response
        if attempt == _RERANK_RETRY_ATTEMPTS:
            break
        delay = _RERANK_RETRY_BACKOFF_SEC * attempt
        logger.warning(
            "knowledge rerank request failed with %d (attempt %d/%d); retrying in %.1fs",
            response.status_code,
            attempt,
            _RERANK_RETRY_ATTEMPTS,
            delay,
        )
        time.sleep(delay)
    assert last_error is not None
    raise last_error


def _rerank_request(
    shape: str, url: str, model: str, query: str, texts: list[str]
) -> tuple[str, dict[str, Any]]:
    """URL and body for one rerank request shape."""
    if shape == "native":
        return url, {
            "model": model,
            "input": {"query": query, "documents": texts},
            "parameters": {"return_documents": False, "top_n": len(texts)},
        }
    return url, {
        "model": model,
        "query": query,
        "documents": texts,
        "top_n": len(texts),
    }


def rerank_scores(services: Any, query: str, texts: list[str]) -> list[float] | None:
    """Relevance score per text, aligned with ``texts``; None when reranking is off.

    Raises when the provider call fails, so the caller can fall back to the
    vector order and say why.
    """
    capability = get_rerank_capability(services.settings_repo.get, services.provider_repo)
    if not capability["usable"] or not texts:
        return None
    provider = _provider(services.provider_repo, capability["provider_id"])
    if provider is None:
        return None
    headers: dict[str, str] = {"Authorization": f"Bearer {provider.api_key}"}
    extra = ensure_opencode_session_header(
        getattr(provider, "name", None),
        provider_headers(provider),
        base_url=provider.base_url,
    )
    if extra:
        headers.update(extra)
    base_url = provider.base_url.rstrip("/")
    model = capability["model"]
    cached = _RERANK_SHAPE_CACHE.get(base_url)
    shapes = [cached] if cached else ["openai", "native"]
    last_error: Exception | None = None
    with httpx.Client(timeout=_TIMEOUT_SEC) as client:
        for shape in shapes:
            url = f"{base_url}/rerank" if shape == "openai" else _native_rerank_url(base_url)
            if not url:
                continue
            request_url, body = _rerank_request(shape, url, model, query, texts)
            response = _post_with_retry(client, request_url, headers, body)
            if response.status_code == 404 and shape == "openai":
                # This gateway does not serve the OpenAI-style route; try the native one.
                last_error = response
                continue
            response.raise_for_status()
            _RERANK_SHAPE_CACHE[base_url] = shape
            return _parse_scores(response.json(), len(texts))
    if last_error is not None:
        last_error.raise_for_status()
    return None


def _parse_scores(payload: Any, count: int) -> list[float]:
    """Read ``results[].{index, relevance_score}`` (also ``output.results`` and ``score``)."""
    results = payload
    if isinstance(payload, dict):
        output = payload.get("output")
        results = payload.get("results") or (
            output.get("results") if isinstance(output, dict) else None
        )
    if not isinstance(results, list):
        raise RuntimeError("knowledge rerank response has no results")
    # Texts a provider leaves out (it may ignore ``top_n``) rank below every scored one.
    scores = [float("-inf")] * count
    for item in results:
        if not isinstance(item, dict):
            raise RuntimeError("knowledge rerank response has an invalid result")
        index = item.get("index")
        score = item.get("relevance_score", item.get("score"))
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < count:
            raise RuntimeError("knowledge rerank response has an invalid index")
        if not isinstance(score, (int, float)) or isinstance(score, bool):
            raise RuntimeError("knowledge rerank response has an invalid score")
        scores[index] = float(score)
    return scores
