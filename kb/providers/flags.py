"""Flags on provider ``models_json`` entries (ported from Octop, minus local ONNX)."""

from __future__ import annotations

from typing import Any

_EMBEDDING_NAME_HINTS = (
    "embed",
    "bge-",
    "e5-",
    "gte-",
)
_RERANK_NAME_HINTS = ("rerank",)


def is_rerank_model(model: dict[str, Any]) -> bool:
    if str(model.get("task") or "").strip().lower() == "rerank":
        return True
    model_id = str(model.get("id") or "").strip().lower()
    return any(hint in model_id for hint in _RERANK_NAME_HINTS)


def is_embedding_model(
    model: dict[str, Any],
    *,
    provider_name: str | None = None,
    provider_api_key: str | None = None,
) -> bool:
    _ = provider_name, provider_api_key
    if model.get("embedding") is True:
        return True
    task = str(model.get("task") or "").strip().lower()
    if task == "embedding":
        return True
    if is_rerank_model(model):
        return False
    model_id = str(model.get("id") or "").strip().lower()
    if model_id and any(hint in model_id for hint in _EMBEDDING_NAME_HINTS):
        return True
    return False


def is_vision_model(model: dict[str, Any]) -> bool:
    model_id = str(model.get("id") or "").strip().lower()
    raw_input = model.get("input")
    if isinstance(raw_input, list) and any(
        str(modality).strip().lower() == "image" for modality in raw_input
    ):
        return True
    return any(
        hint in model_id
        for hint in (
            "-vl",
            "vision",
            "-image",
            "ocr",
            "gpt-4o",
            "gpt-4.1",
            "claude-3",
            "gemini",
        )
    )


def is_chat_eligible_model(
    model: dict[str, Any],
    *,
    provider_name: str | None = None,
    provider_api_key: str | None = None,
) -> bool:
    if not model.get("enabled", True):
        return False
    if is_embedding_model(model, provider_name=provider_name, provider_api_key=provider_api_key):
        return False
    if is_rerank_model(model):
        return False
    return bool(str(model.get("id") or "").strip())
