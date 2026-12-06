"""Capability gate for the knowledge-base feature (remote embedding only).

Local ONNX was removed in the standalone service: readiness is solely
"feature enabled + remote provider serves the selected embedding model".
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from kb.providers.flags import is_embedding_model
from kb.knowledge.retrieval.params import get_advanced_settings

logger = logging.getLogger(__name__)

_FEATURE_ENABLED_KEY = "knowledge_bases_enabled"
_EMBEDDING_BACKEND_KEY = "knowledge_embedding_backend"
_EMBEDDING_MODEL_KEY = "knowledge_embedding_model"
_EMBEDDING_PROVIDER_ID_KEY = "knowledge_embedding_provider_id"

SettingsGet = Callable[[str], str | None]
SettingsSet = Callable[[str, str], None]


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


def _provider_for_settings(provider_repo: Any, provider_id: str) -> Any | None:
    if provider_repo is None or not provider_id:
        return None
    try:
        return provider_repo.get(provider_id)
    except (TypeError, ValueError):
        return None


def _remote_ready(provider: Any | None, model: str) -> bool:
    return bool(
        provider
        and provider.api_key
        and provider.base_url
        and any(
            str(candidate.get("id") or "").strip() == model
            and is_embedding_model(
                candidate,
                provider_name=provider.name,
                provider_api_key=getattr(provider, "api_key", None),
            )
            for candidate in provider.models()
        )
    )


def get_capability(settings_get: SettingsGet, provider_repo: Any = None) -> dict[str, Any]:
    """Return feature state and its embedding readiness checks."""
    selected_model = (settings_get(_EMBEDDING_MODEL_KEY) or "").strip()
    provider_id = (settings_get(_EMBEDDING_PROVIDER_ID_KEY) or "").strip()
    provider = _provider_for_settings(provider_repo, provider_id)
    provider_ready = _remote_ready(provider, selected_model)
    feature_enabled = _as_bool(settings_get(_FEATURE_ENABLED_KEY))
    return {
        "feature_enabled": feature_enabled,
        "selected_model": selected_model,
        "backend": "remote",
        "provider_id": provider_id,
        "prerequisites_ok": provider_ready,
        "usable": feature_enabled and provider_ready,
        "checks": {
            "model_selected": bool(selected_model),
            "model_downloaded": True,
            "deps_available": True,
            "provider_ready": provider_ready,
        },
        **get_advanced_settings(settings_get),
    }


def warn_if_local_embedding_deps_missing(
    settings_get: SettingsGet,
    provider_repo: Any = None,
) -> None:
    """No local embedding runtime in this service; kept for caller compatibility."""
    return None


def set_feature_enabled(
    settings_get: SettingsGet,
    settings_set: SettingsSet,
    *,
    enabled: bool,
    backend: str | None = None,
    model: str | None,
    provider_id: str | None = None,
    provider_repo: Any = None,
) -> None:
    """Enable only after the remote provider readiness check passes."""
    _ = backend
    if not enabled:
        settings_set(_FEATURE_ENABLED_KEY, "false")
        if model is not None:
            settings_set(_EMBEDDING_MODEL_KEY, model.strip())
        if provider_id is not None:
            settings_set(_EMBEDDING_PROVIDER_ID_KEY, provider_id.strip())
        return
    selected_model = (model or "").strip()
    if not selected_model:
        raise ValueError("enabling knowledge bases requires an embedding model")
    selected_provider_id = (provider_id or "").strip()
    if not _remote_ready(_provider_for_settings(provider_repo, selected_provider_id), selected_model):
        raise ValueError("knowledge remote embedding provider is not ready")
    settings_set(_EMBEDDING_BACKEND_KEY, "remote")
    settings_set(_EMBEDDING_MODEL_KEY, selected_model)
    settings_set(_EMBEDDING_PROVIDER_ID_KEY, selected_provider_id)
    settings_set(_FEATURE_ENABLED_KEY, "true")


def assert_knowledge_usable(settings_get: SettingsGet, provider_repo: Any = None) -> None:
    """Raise a distinguishable runtime error when the capability cannot be used."""
    capability = get_capability(settings_get, provider_repo)
    if not capability["feature_enabled"]:
        raise RuntimeError("knowledge feature is disabled")
    if not capability["prerequisites_ok"]:
        raise RuntimeError("knowledge embedding prerequisites are not satisfied")
