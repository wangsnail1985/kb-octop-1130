"""The vector cosine floor turns an unanswerable query into no context.

Uses a stub index so the behaviour is observable without a model: hits below
``AppConfig.retrieval_min_similarity`` are dropped, and when nothing clears
the floor the retrieval returns an empty string (the "reject" outcome).
"""

from __future__ import annotations

from typing import Any

import pytest

from kb.config import AppConfig, DatabaseConfig
from kb.knowledge.retrieval.vector_index import Hit


class _StubIndex:
    def __init__(self, hits: list[Hit]) -> None:
        self._hits = hits

    def search(self, _vector: Any, k: int) -> list[Hit]:
        return self._hits[:k]

    def lexicon_search(self, _query: str, k: int) -> list[Hit]:
        return []


class _StubPageIndex:
    def search_keyword(self, _query: str, _k: int) -> list[Any]:
        return []

    def search_llm(self, *_args: Any, **_kwargs: Any) -> None:
        return None


class _StubRepo:
    def __init__(self, base: Any, document: Any) -> None:
        self._base = base
        self._document = document

    def list_visible(self, _user_id: int) -> list[Any]:
        return [self._base]

    def list_documents(self, _kb_id: str) -> list[Any]:
        return [self._document]


class _Row:
    def __init__(self, **kwargs: Any) -> None:
        self.__dict__.update(kwargs)


def _services(hits: list[Hit], min_similarity: float, min_hit: float = 0.0) -> Any:
    base = _Row(id="K1", name="教务库", school_id="s_a", department_id="d1")
    document = _Row(id="D1", filename="制度.md", path="制度.md", status="ready", is_dir=False)
    services = _Row(
        settings_repo=_Row(get=lambda _key: None),
        provider_repo=None,
        knowledge_repo=_StubRepo(base, document),
        config=AppConfig(
            database=DatabaseConfig(sqlite_path=":memory:"),
            retrieval_min_similarity=min_similarity,
            retrieval_min_hit_similarity=min_hit,
        ),
    )
    return services


def _hit(score: float) -> Hit:
    return Hit(
        chunk_id="D1:0",
        doc_id="D1",
        ordinal=0,
        text="制度正文内容，用于验证阈值。",
        score=score,
        metadata={},
        anchor="§1 第一节",
    )


@pytest.fixture()
def patched(monkeypatch: pytest.MonkeyPatch):
    from kb.knowledge.retrieval import retrieve as retrieve_module

    def install(hits: list[Hit], min_similarity: float, min_hit: float = 0.0) -> Any:
        services = _services(hits, min_similarity, min_hit)
        monkeypatch.setattr(retrieve_module, "embed_knowledge_texts", lambda _s, _t: [[1.0]])
        monkeypatch.setattr(
            retrieve_module, "open_knowledge_index", lambda _s, _kb: _StubIndex(hits)
        )
        monkeypatch.setattr(
            retrieve_module, "open_page_index", lambda _s, _kb: _StubPageIndex()
        )
        monkeypatch.setattr(retrieve_module, "graph_enabled", lambda _s: False)
        monkeypatch.setattr(retrieve_module, "assert_knowledge_usable", lambda *_a, **_k: None)
        monkeypatch.setattr(
            retrieve_module,
            "get_rerank_capability",
            lambda *_a, **_k: {"usable": False},
        )
        return services

    return install


class TestSimilarityFloor:
    def test_unanswerable_query_returns_empty(self, patched: Any) -> None:
        from kb.knowledge.retrieval.retrieve import _retrieve_context_sync

        services = patched([_hit(0.42), _hit(0.38)], 0.58)
        text = _retrieve_context_sync(
            services,
            user_id=1,
            is_admin=False,
            query="体育馆开放时间",
            knowledge_base_ids=["K1"],
            knowledge_base_modes=None,
            k=8,
            char_budget=6000,
            locale="zh",
            visible_bases=None,
        )
        assert text == ""

    def test_hit_above_floor_is_returned(self, patched: Any) -> None:
        from kb.knowledge.retrieval.retrieve import _retrieve_context_sync

        services = patched([_hit(0.81)], 0.58)
        text = _retrieve_context_sync(
            services,
            user_id=1,
            is_admin=False,
            query="制度正文",
            knowledge_base_ids=["K1"],
            knowledge_base_modes=None,
            k=8,
            char_budget=6000,
            locale="zh",
            visible_bases=None,
        )
        assert text
        assert "制度正文内容" in text
        assert "<!--octop-kb-citations:" in text

    def test_floor_zero_keeps_weak_hits(self, patched: Any) -> None:
        from kb.knowledge.retrieval.retrieve import _retrieve_context_sync

        services = patched([_hit(0.10)], 0.0)
        text = _retrieve_context_sync(
            services,
            user_id=1,
            is_admin=False,
            query="任何问题",
            knowledge_base_ids=["K1"],
            knowledge_base_modes=None,
            k=8,
            char_budget=6000,
            locale="zh",
            visible_bases=None,
        )
        assert "制度正文内容" in text

    def test_second_topic_survives_soft_floor(self, patched: Any) -> None:
        """A multi-topic question keeps the weaker second-topic hit."""
        from kb.knowledge.retrieval.retrieve import _retrieve_context_sync

        first = _hit(0.72)
        second = Hit(
            chunk_id="D2:0",
            doc_id="D2",
            ordinal=0,
            text="实验室安全检查每学期两次。",
            score=0.50,
            metadata={},
            anchor="§5 检查与考核",
        )
        services = patched([first, second], 0.58, 0.45)
        services.knowledge_repo.list_documents = lambda _kb: [
            services.knowledge_repo._document,
            _Row(id="D2", filename="实验室.md", path="实验室.md", status="ready", is_dir=False),
        ]
        text = _retrieve_context_sync(
            services,
            user_id=1,
            is_admin=False,
            query="住宿费和实验室安全检查",
            knowledge_base_ids=["K1"],
            knowledge_base_modes=None,
            k=8,
            char_budget=6000,
            locale="zh",
            visible_bases=None,
        )
        assert "制度正文内容" in text
        assert "实验室安全检查" in text

    def test_weak_hit_dropped_when_base_covers(self, patched: Any) -> None:
        """Once the base clears the gate, hits under the soft floor still go."""
        from kb.knowledge.retrieval.retrieve import _retrieve_context_sync

        weak = Hit(
            chunk_id="D2:0", doc_id="D2", ordinal=0,
            text="完全无关的段落。", score=0.20, metadata={}, anchor="§9",
        )
        services = patched([_hit(0.80), weak], 0.58, 0.45)
        services.knowledge_repo.list_documents = lambda _kb: [
            services.knowledge_repo._document,
            _Row(id="D2", filename="其他.md", path="其他.md", status="ready", is_dir=False),
        ]
        text = _retrieve_context_sync(
            services,
            user_id=1,
            is_admin=False,
            query="制度正文",
            knowledge_base_ids=["K1"],
            knowledge_base_modes=None,
            k=8,
            char_budget=6000,
            locale="zh",
            visible_bases=None,
        )
        assert "制度正文内容" in text
        assert "完全无关的段落" not in text

    def test_config_parses_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from kb.config import load_config

        monkeypatch.setenv("KB_RETRIEVAL_MIN_SIMILARITY", "0.63")
        monkeypatch.setattr("kb.model_config.load_env_file", lambda: None)
        assert load_config().retrieval_min_similarity == pytest.approx(0.63)

    def test_config_falls_back_on_bad_value(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from kb.config import load_config

        monkeypatch.setenv("KB_RETRIEVAL_MIN_SIMILARITY", "not-a-number")
        monkeypatch.setattr("kb.model_config.load_env_file", lambda: None)
        assert load_config().retrieval_min_similarity == pytest.approx(0.58)
