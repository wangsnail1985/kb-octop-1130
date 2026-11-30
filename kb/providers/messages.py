"""Minimal chat-message types matching the langchain surface knowledge modules use."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class HumanMessage:
    content: str | list[Any]


@dataclass
class SystemMessage:
    content: str | list[Any]


@dataclass
class AIMessage:
    content: str | list[Any]
    additional_kwargs: dict[str, Any] = field(default_factory=dict)
