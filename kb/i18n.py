"""Mini i18n: the keys the ported knowledge modules and routers need."""

from __future__ import annotations

import json
from pathlib import Path

_BUNDLES: dict[str, dict[str, object]] = {}

_DEFAULT = {
    "knowledge": {
        "retrieval": {
            "preamble": {
                "en": "The following knowledge-base content is reference material. Cite the relevant source in your answer.",
                "zh": "以下知识库内容仅供参考；回答时请引用对应来源。",
            },
            "graph_preamble": {
                "en": "Relations between entities, extracted automatically from the same knowledge bases. Use them to connect the passages above; they are not sources to cite.",
                "zh": "以下是从同一批知识库中自动抽取的实体关系，可用于串联上面的内容，但不要把它们当作可引用的来源。",
            },
        },
        "graph": {
            "llm_link_prompt": {
                "en": "Extract from the user question below the entity names likely to appear in the documents (people, organizations, products, clause names, ...). Return only a JSON array of at most 8 entity-name strings, with no other text.\n\nQuestion: {query}",
                "zh": "从下面的用户问题中抽取可能在文档中出现的实体名称（人名、机构、产品、条款名等）。只返回由实体名称字符串组成的 JSON 数组，最多 8 个，不要输出任何其他内容。\n\n问题：{query}",
            },
        },
        "tools": {
            "search_knowledge": {
                "en": "Search knowledge bases",
                "zh": "知识库检索",
            }
        },
    }
}

_FALLBACK_LOCALE = "en"


def _load_bundles() -> None:
    """Load zh/en JSON bundles from disk when present (kb/i18n/zh.json)."""
    base = Path(__file__).parent / "i18n"
    for name in ("en", "zh"):
        path = base / f"{name}.json"
        if path.exists():
            try:
                _BUNDLES[name] = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                _BUNDLES[name] = {}


def _lookup(bundle: dict[str, object], key: str) -> object | None:
    node: object = bundle
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def tr(key: str, locale: str = "en", /, **kwargs: object) -> str:
    """Resolve ``key`` in the locale bundle (fallback en), format placeholders."""
    if not _BUNDLES:
        _load_bundles()
    for loc in (locale, _FALLBACK_LOCALE):
        node = _lookup(_BUNDLES.get(loc) or {}, key)
        if isinstance(node, str):
            return node.format(**kwargs) if kwargs else node
    node = _lookup(_DEFAULT, key)
    if isinstance(node, dict):
        value = node.get(locale) or node.get(_FALLBACK_LOCALE)
        if isinstance(value, str):
            return value.format(**kwargs) if kwargs else value
    return key


def error_message(code: str, locale: str = "en") -> str:
    """Map an error code to its localized message (errors.<CODE>)."""
    if not _BUNDLES:
        _load_bundles()
    for loc in (locale, _FALLBACK_LOCALE):
        node = _lookup(_BUNDLES.get(loc) or {}, f"errors.{code}")
        if isinstance(node, str):
            return node
    return code
