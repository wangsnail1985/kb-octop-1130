"""Rerank transport: OpenAI-style route first, Bailian native route as fallback."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from kb.knowledge.retrieval import rerank as rerank_module


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "rerank failed", request=httpx.Request("POST", "http://x"), response=None
            )


class _FakeClient:
    """Records requests and replays canned responses per URL."""

    calls: list[tuple[str, dict[str, Any]]] = []
    routes: dict[str, _FakeResponse] = {}

    def __init__(self, **_kwargs: Any) -> None:
        pass

    def __enter__(self) -> "_FakeClient":
        return self

    def __exit__(self, *_exc: Any) -> None:
        return None

    def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> _FakeResponse:
        _FakeClient.calls.append((url, json))
        return _FakeClient.routes.get(url, _FakeResponse(404, {}))


@pytest.fixture(autouse=True)
def _reset_cache() -> Any:
    rerank_module._RERANK_SHAPE_CACHE.clear()
    _FakeClient.calls = []
    _FakeClient.routes = {}
    yield
    rerank_module._RERANK_SHAPE_CACHE.clear()


def _services(provider_id: str, base_url: str) -> Any:
    class _Settings:
        @staticmethod
        def get(key: str) -> str:
            return {
                "knowledge_rerank_enabled": "true",
                "knowledge_rerank_provider_id": provider_id,
                "knowledge_rerank_model": "qwen3.7-text-rerank",
            }.get(key, "")

    class _Provider:
        api_key = "sk-test"
        name = "qwen"
        enabled = True

        def __init__(self) -> None:
            self.base_url = base_url

        def get_models(self) -> list[dict[str, Any]]:
            return [{"id": "qwen3.7-text-rerank", "name": "qwen3.7-text-rerank"}]

    class _ProviderRepo:
        @staticmethod
        def get(_provider_id: str) -> _Provider:
            return _Provider()

    class _Services:
        settings_repo = _Settings()
        provider_repo = _ProviderRepo()

    return _Services()


def test_openai_style_route_is_used_when_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rerank_module.httpx, "Client", _FakeClient)
    base = "https://gw.test/v1"
    _FakeClient.routes[f"{base}/rerank"] = _FakeResponse(
        200, {"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]}
    )

    scores = rerank_module.rerank_scores(_services("p1", base), "q", ["a", "b"])

    assert scores == [0.1, 0.9]
    assert [url for url, _ in _FakeClient.calls] == [f"{base}/rerank"]
    assert _FakeClient.calls[0][1]["query"] == "q"


def test_native_route_is_used_when_openai_style_answers_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rerank_module.httpx, "Client", _FakeClient)
    base = "https://gw.test/compatible-mode/v1"
    native = "https://gw.test/api/v1/services/rerank/text-rerank/text-rerank"
    _FakeClient.routes[native] = _FakeResponse(
        200, {"output": {"results": [{"index": 0, "relevance_score": 0.7}]}}
    )

    scores = rerank_module.rerank_scores(_services("p1", base), "q", ["a", "b"])

    # The unscored text ranks below the scored one.
    assert scores is not None
    assert scores[0] == 0.7
    assert scores[1] == float("-inf")
    assert [url for url, _ in _FakeClient.calls] == [f"{base}/rerank", native]
    # The native route uses the nested Bailian body.
    assert _FakeClient.calls[1][1]["input"]["query"] == "q"
    assert _FakeClient.calls[1][1]["input"]["documents"] == ["a", "b"]


def test_working_shape_is_cached_per_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rerank_module.httpx, "Client", _FakeClient)
    base = "https://gw.test/v1"
    native = "https://gw.test/api/v1/services/rerank/text-rerank/text-rerank"
    _FakeClient.routes[native] = _FakeResponse(
        200, {"output": {"results": [{"index": 0, "relevance_score": 0.5}]}}
    )

    rerank_module.rerank_scores(_services("p1", base), "q", ["a"])
    _FakeClient.calls.clear()
    rerank_module.rerank_scores(_services("p1", base), "q", ["a"])

    # The second call skips the 404 probe on the OpenAI-style route.
    assert [url for url, _ in _FakeClient.calls] == [native]


def test_both_routes_failing_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rerank_module.httpx, "Client", _FakeClient)
    base = "https://gw.test/v1"

    with pytest.raises(httpx.HTTPStatusError):
        rerank_module.rerank_scores(_services("p1", base), "q", ["a"])


def test_dropped_connection_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transient transport error is retried instead of failing the query."""
    monkeypatch.setattr(rerank_module.time, "sleep", lambda _s: None)
    base = "https://gw.test/v1"
    attempts: list[int] = []

    class _FlakyClient(_FakeClient):
        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> _FakeResponse:
            attempts.append(1)
            if len(attempts) < 3:
                raise httpx.ConnectError("connection reset by peer")
            return _FakeResponse(
                200, {"results": [{"index": 0, "relevance_score": 0.8}]}
            )

    monkeypatch.setattr(rerank_module.httpx, "Client", _FlakyClient)

    scores = rerank_module.rerank_scores(_services("p1", base), "q", ["a"])

    assert scores == [0.8]
    assert len(attempts) == 3
