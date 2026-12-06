"""Shared fixtures: isolated service instance + TestClient with dev-login helper."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, AsyncIterator, Iterator

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def kb_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolated data dir + fresh services + app per test."""
    from kb.config import AppConfig, DatabaseConfig
    from kb.db.services import set_services

    data_dir = tmp_path / "data"
    config = AppConfig(
        data_dir=data_dir,
        database=DatabaseConfig(sqlite_path=str(data_dir / "kb.db")),
        # Deterministic fake embeddings carry no real similarity signal, so
        # the production cosine floors would reject every hit. Both floors
        # have their own dedicated tests.
        retrieval_min_similarity=0.0,
        retrieval_min_hit_similarity=0.0,
    )
    from kb.app import create_app

    app = create_app(config)
    return app


def _login(client: Any, sub: str, role: str, school_id: str, departments: list[dict] | None = None) -> str:
    response = client.post(
        "/api/auth/dev-login",
        json={
            "sub": sub,
            "name": sub,
            "role": role,
            "school_id": school_id,
            "departments": departments or [],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


@pytest.fixture()
def client(kb_env: Any) -> Iterator[Any]:
    from fastapi.testclient import TestClient

    with TestClient(kb_env) as c:
        yield c


class Actors:
    """Pre-built role identities for the matrix tests."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.sysadmin = _login(client, "u_sys", "system_admin", "")
        self.co_admin_a = _login(client, "u_co_a", "school_admin", "c_a")
        self.dept_admin_a1 = _login(
            client,
            "u_dept_a1",
            "dept_admin",
            "c_a",
            [{"dept_id": "d_a1", "name": "A1部", "school_id": "c_a", "school_name": "A学校"}],
        )
        self.dept_user_a1 = _login(
            client,
            "u_user_a1",
            "dept_user",
            "c_a",
            [{"dept_id": "d_a1", "name": "A1部", "school_id": "c_a", "school_name": "A学校"}],
        )
        self.dept_admin_a2 = _login(
            client,
            "u_dept_a2",
            "dept_admin",
            "c_a",
            [{"dept_id": "d_a2", "name": "A2部", "school_id": "c_a", "school_name": "A学校"}],
        )
        self.co_admin_b = _login(client, "u_co_b", "school_admin", "c_b")

    def headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def actors(client: Any) -> Actors:
    return Actors(client)


@pytest.fixture()
def fake_embedding(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deterministic in-process embeddings so retrieval needs no network."""
    import hashlib

    from kb.knowledge.retrieval import embed as embed_module

    def fake_embed(services: Any, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vector = [byte / 255.0 for byte in digest[:32]]
            vectors.append(vector)
        return vectors

    monkeypatch.setattr(embed_module, "embed_knowledge_texts", fake_embed)
    # jobs/retrieve bind the symbol at import time; patch their bindings too.
    from kb.knowledge.ingest import jobs as jobs_module
    from kb.knowledge.retrieval import retrieve as retrieve_module

    monkeypatch.setattr(retrieve_module, "embed_knowledge_texts", fake_embed)
    monkeypatch.setattr(jobs_module, "embed_knowledge_texts", fake_embed)


@pytest.fixture(autouse=True)
def kb_feature_enabled(client: Any, fake_embedding: None) -> None:
    """Register a fake provider and enable the KB feature for every test."""
    from kb.db.services import get_services

    services = get_services()
    provider = services.provider_repo.upsert(
        name="fake",
        base_url="http://fake.local/v1",
        api_key="sk-fake",
        models=[
            {"id": "fake-embedding", "name": "FAKE Embed", "enabled": True, "embedding": True},
            {"id": "fake-vision", "name": "FAKE Vision", "enabled": True, "input": ["text", "image"]},
            {"id": "fake-chat", "name": "FAKE Chat", "enabled": True, "input": ["text"]},
        ],
    )
    services.settings_repo.set("knowledge_bases_enabled", "true")
    services.settings_repo.set("knowledge_embedding_backend", "remote")
    services.settings_repo.set("knowledge_embedding_model", "fake-embedding")
    services.settings_repo.set("knowledge_embedding_provider_id", provider.id)
