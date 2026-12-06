"""Bulk-import helpers: batched indexing and transient-failure retries."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "embedding failed",
                request=httpx.Request("POST", "http://x"),
                response=None,
            )


def test_embedding_retries_a_dropped_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """A transient transport error is retried instead of failing the import."""
    from kb.knowledge.retrieval import embed as embed_module

    calls: list[int] = []

    class _Client:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_Client":
            return self

        def __exit__(self, *_exc: Any) -> None:
            return None

        def post(self, *_args: Any, **_kwargs: Any) -> _FakeResponse:
            calls.append(1)
            if len(calls) < 3:
                raise httpx.ConnectError("connection reset by peer")
            return _FakeResponse(200, {"data": [{"index": 0, "embedding": [0.1, 0.2]}]})

    # The shared fixture replaces the module-level symbol; reach the real one
    # through the private helper so the retry path is actually exercised.
    real_embed = embed_module._embed_with_retry
    monkeypatch.setattr(embed_module.httpx, "Client", _Client)
    monkeypatch.setattr(embed_module.time, "sleep", lambda _s: None)

    class _Provider:
        api_key = "sk-test"
        name = "fake"
        base_url = "https://embed.test/v1"

    class _ProviderRepo:
        @staticmethod
        def get(_provider_id: str) -> _Provider:
            return _Provider()

    class _Settings:
        @staticmethod
        def get(key: str) -> str:
            return {
                "knowledge_embedding_model": "fake-emb",
                "knowledge_embedding_provider_id": "p1",
            }.get(key, "")

    class _Services:
        settings_repo = _Settings()
        provider_repo = _ProviderRepo()

    data = real_embed(
        _Client(), "https://embed.test/v1/embeddings", {}, {"model": "fake-emb", "input": ["x"]}
    )
    assert data == {"data": [{"index": 0, "embedding": [0.1, 0.2]}]}
    assert len(calls) == 3


def test_embedding_gives_up_after_the_retry_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """A persistent failure still surfaces instead of looping forever."""
    from kb.knowledge.retrieval import embed as embed_module

    calls: list[int] = []

    class _Client:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_Client":
            return self

        def __exit__(self, *_exc: Any) -> None:
            return None

        def post(self, *_args: Any, **_kwargs: Any) -> _FakeResponse:
            calls.append(1)
            raise httpx.ConnectError("connection reset by peer")

    monkeypatch.setattr(embed_module.httpx, "Client", _Client)
    monkeypatch.setattr(embed_module.time, "sleep", lambda _s: None)

    real_embed = embed_module._embed_with_retry

    with pytest.raises(httpx.ConnectError):
        real_embed(
            _Client(), "https://embed.test/v1/embeddings", {}, {"model": "fake-emb", "input": ["x"]}
        )
    assert len(calls) == embed_module._EMBED_RETRY_ATTEMPTS


def test_batch_index_embeds_every_document_in_one_call(
    client: Any, actors: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The batch path embeds all documents' chunks with a single provider call."""
    from kb.db.services import get_services
    from kb.knowledge.retrieval import embed as embed_module
    from kb.knowledge.ingest import jobs as jobs_module
    from kb.knowledge.ingest.jobs import index_documents_batch

    services = get_services()
    provider = services.provider_repo.upsert(
        name="batch-probe",
        base_url="https://embed.test/v1",
        api_key="sk-batch",
        models=[{"id": "fake-embedding", "name": "fake", "enabled": True, "embedding": True}],
    )
    services.settings_repo.set("knowledge_embedding_provider_id", provider.id)
    services.settings_repo.set("knowledge_embedding_model", "fake-embedding")

    requests: list[list[str]] = []

    def fake_embed(_services: Any, texts: list[str]) -> list[list[float]]:
        requests.append(list(texts))
        return [[0.1, 0.2] for _ in texts]

    monkeypatch.setattr(embed_module, "embed_knowledge_texts", fake_embed)
    monkeypatch.setattr(jobs_module, "embed_knowledge_texts", fake_embed)

    # Create the base through the API so the owner is a real user.
    response = client.post(
        "/api/knowledge-bases",
        json={
            "name": "batch-index-probe",
            "scope": "department",
            "department_id": "d_a1",
            "school_id": "c_a",
        },
        headers={"Authorization": f"Bearer {actors.sysadmin}"},
    )
    assert response.status_code == 201, response.text
    kb_id = response.json()["knowledge_base_id"]

    from kb.knowledge.service import KnowledgeService

    service = KnowledgeService(services)
    owner = services.users_repo.get_by_sub("u_sys")
    doc_ids = []
    for index in range(3):
        document = service.upload_document(
            kb_id,
            actor_user_id=owner.id,
            filename=f"batch-{index}.md",
            content_type="text/markdown",
            content=f"# 文档 {index}\n\n这是第 {index} 个测试段落，内容用于验证批量索引。\n".encode(),
        )
        doc_ids.append(document.id)

    indexed = index_documents_batch(services, kb_id, doc_ids)

    assert indexed == 3
    # One embedding request covered the chunks of all three documents.
    assert len(requests) == 1
    assert len(requests[0]) == 3
    states = {
        document.filename: document.status
        for document in services.knowledge_repo.list_documents(kb_id)
        if not document.is_dir
    }
    assert set(states.values()) == {"ready"}
