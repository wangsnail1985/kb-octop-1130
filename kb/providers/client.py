"""OpenAI-compatible provider client: headers, chat model, extra parsing.

Replaces Octop's ``probe`` / ``opencode_session`` helpers for the standalone
knowledge service. Chat models are plain sync ``.invoke`` objects so the
ported knowledge modules keep their call shape.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx

from kb.providers.messages import AIMessage, HumanMessage, SystemMessage

OPENCODE_SESSION_HEADER = "x-opencode-session"
_OPENCODE_PRESET_PREFIX = "opencode"
_OPENCODE_HOST = "opencode.net"


def parse_provider_extra(row: Any) -> dict[str, Any]:
    """Return the provider ``extra_json`` object, or ``{}`` when missing / invalid."""
    raw = getattr(row, "extra_json", None)
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        extra = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return extra if isinstance(extra, dict) else {}


def provider_headers(row: Any) -> dict[str, str]:
    headers = parse_provider_extra(row).get("headers")
    return dict(headers) if isinstance(headers, dict) else {}


def is_opencode_preset(provider_name: Any) -> bool:
    name = str(provider_name or "").strip().lower()
    if not name:
        return False
    return name.startswith(_OPENCODE_PRESET_PREFIX)


def is_opencode_base_url(base_url: Any) -> bool:
    if not base_url:
        return False
    try:
        host = httpx.URL(str(base_url)).host
    except Exception:
        return False
    if not host:
        return False
    return host == _OPENCODE_HOST or host.endswith("." + _OPENCODE_HOST)


def needs_opencode_session_header(*, provider_name: Any = None, base_url: Any = None) -> bool:
    return is_opencode_preset(provider_name) or is_opencode_base_url(base_url)


def ensure_opencode_session_header(
    provider_name: Any,
    headers: dict[str, str] | None,
    *,
    base_url: Any = None,
) -> dict[str, str]:
    """Add a throwaway ``x-opencode-session`` when the provider or URL needs it."""
    out = dict(headers) if headers else {}
    if any(key.lower() == OPENCODE_SESSION_HEADER for key in out):
        return out
    if not needs_opencode_session_header(provider_name=provider_name, base_url=base_url):
        return out
    out[OPENCODE_SESSION_HEADER] = uuid.uuid4().hex
    return out


class ChatModel:
    """Sync OpenAI-compatible ``/chat/completions`` client with a langchain-style surface.

    Supports text and multimodal (image data URL) ``HumanMessage`` content so
    the OCR vision path keeps working.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        headers: dict[str, str] | None = None,
        timeout: float = 120.0,
        temperature: float | None = None,
    ) -> None:
        self._base_url = (base_url or "").rstrip("/")
        self._api_key = api_key
        self._model = model
        self._headers = headers or {}
        self._timeout = timeout
        self._temperature = temperature

    def _serialize(self, message: Any) -> dict[str, Any]:
        content = getattr(message, "content", "")
        if isinstance(content, str):
            return {"role": "user", "content": content}
        parts: list[dict[str, Any]] = []
        for item in content:
            if isinstance(item, str):
                parts.append({"type": "text", "text": item})
            elif isinstance(item, dict):
                if item.get("type") == "text":
                    parts.append({"type": "text", "text": str(item.get("text") or "")})
                elif item.get("type") == "image_url":
                    parts.append({"type": "image_url", "image_url": item.get("image_url")})
        return {"role": "user", "content": parts or ""}

    def invoke(self, messages: list[Any]) -> AIMessage:
        payload_messages = [self._serialize(m) for m in messages]
        body: dict[str, Any] = {"model": self._model, "messages": payload_messages}
        if self._temperature is not None:
            body["temperature"] = self._temperature
        headers = {"Authorization": f"Bearer {self._api_key}", **self._headers}
        with httpx.Client(timeout=self._timeout) as client:
            response = client.post(f"{self._base_url}/chat/completions", headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise RuntimeError("chat completion response has no choices")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            content = "" if content is None else str(content)
        return AIMessage(content=content)


def build_chat_model(
    row: Any,
    *,
    model_id: str | None = None,
    api_mode: str | None = None,
    api_fallback: str | None = None,
) -> ChatModel:
    """Construct a chat model from a provider row (OpenAI-compatible only)."""
    _ = api_mode, api_fallback
    base_url = (getattr(row, "base_url", None) or "https://api.openai.com/v1").rstrip("/")
    model = model_id or ""
    if not model:
        raise RuntimeError("provider chat model id is required")
    headers = dict(provider_headers(row))
    extra = ensure_opencode_session_header(
        getattr(row, "name", None),
        headers,
        base_url=base_url,
    )
    if extra:
        headers.update(extra)
    api_key = getattr(row, "api_key", None) or ""
    return ChatModel(base_url=base_url, api_key=api_key, model=model, headers=headers)
