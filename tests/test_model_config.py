"""Tests for env-driven model configuration (kb/model_config.py) and auth user id."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from kb.config import AppConfig, DatabaseConfig
from kb.db.services import build_services
from kb.knowledge.retrieval.gate import get_capability
from kb.knowledge.graph.graph_extract import get_graph_capability
from kb.knowledge.ingest.ocr import get_ocr_capability
from kb.knowledge.retrieval.page_index import get_pageindex_llm_capability
from kb.knowledge.retrieval.rerank import get_rerank_capability
from kb.model_config import load_env_file, parse_env_text


def test_parse_env_text_handles_quotes_exports_and_comments() -> None:
    parsed = parse_env_text(
        """
        # leading comment
        KB_MODEL_PROVIDER=qwen
        export KB_MODEL_BASE_URL="https://example.com/v1"
        KB_MODEL_API_KEY='sk-test-123'
        KB_EMBEDDING_MODEL=text-embedding-v3 # trailing comment
        """
    )
    assert parsed == {
        "KB_MODEL_PROVIDER": "qwen",
        "KB_MODEL_BASE_URL": "https://example.com/v1",
        "KB_MODEL_API_KEY": "sk-test-123",
        "KB_EMBEDDING_MODEL": "text-embedding-v3",
    }


def test_load_env_file_does_not_override_existing_env(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("KB_TEST_A=from_file\nKB_TEST_B=from_file\n", encoding="utf-8")
    monkeypatch.setenv("KB_TEST_A", "from_process")
    monkeypatch.delenv("KB_TEST_B", raising=False)

    loaded = load_env_file(env_file)
    assert loaded == env_file
    assert __import__("os").environ["KB_TEST_A"] == "from_process"
    assert __import__("os").environ["KB_TEST_B"] == "from_file"


def test_env_model_config_enables_all_capabilities_without_persisting_keys(
    tmp_path: Path, monkeypatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "KB_MODEL_PROVIDER=qwen",
                "KB_MODEL_BASE_URL=https://models.example.test/v1",
                "KB_MODEL_API_KEY=sk-secret-main",
                "KB_EMBEDDING_MODEL=custom-emb-v1",
                "KB_OCR_MODEL=custom-ocr-v1",
                "KB_RERANK_MODEL=custom-rerank-v1",
                "KB_RERANK_BASE_URL=https://rerank.example.test/v1",
                "KB_RERANK_API_KEY=sk-secret-rerank",
                "KB_GRAPH_MODEL=custom-chat-v1",
                "KB_PAGEINDEX_LLM_MODEL=custom-chat-v1",
            ]
        ),
        encoding="utf-8",
    )
    for key in (
        "KB_MODEL_PROVIDER",
        "KB_MODEL_BASE_URL",
        "KB_MODEL_API_KEY",
        "KB_EMBEDDING_MODEL",
        "KB_OCR_MODEL",
        "KB_OCR_BASE_URL",
        "KB_OCR_API_KEY",
        "KB_RERANK_MODEL",
        "KB_RERANK_BASE_URL",
        "KB_RERANK_API_KEY",
        "KB_GRAPH_MODEL",
        "KB_GRAPH_BASE_URL",
        "KB_GRAPH_API_KEY",
        "KB_PAGEINDEX_LLM_MODEL",
        "KB_PAGEINDEX_LLM_BASE_URL",
        "KB_PAGEINDEX_LLM_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("KB_ENV_FILE", str(env_file))

    data_dir = tmp_path / "env_only_data"
    db_path = data_dir / "kb.db"
    services = build_services(
        AppConfig(data_dir=data_dir, database=DatabaseConfig(sqlite_path=str(db_path)))
    )

    # All five capabilities are usable with string provider_ids.
    emb = get_capability(services.settings_repo.get, services.provider_repo)
    ocr = get_ocr_capability(services.settings_repo.get, services.provider_repo)
    rerank = get_rerank_capability(services.settings_repo.get, services.provider_repo)
    graph = get_graph_capability(services.settings_repo.get, services.provider_repo)
    pageindex = get_pageindex_llm_capability(services.settings_repo.get, services.provider_repo)

    assert emb["usable"] is True
    assert emb["selected_model"] == "custom-emb-v1"
    assert ocr["usable"] is True
    assert ocr["model"] == "custom-ocr-v1"
    assert rerank["usable"] is True
    assert rerank["model"] == "custom-rerank-v1"
    assert rerank["provider_id"] != emb["provider_id"]
    assert graph["usable"] is True
    assert graph["model"] == "custom-chat-v1"
    assert pageindex["usable"] is True
    assert pageindex["model"] == "custom-chat-v1"

    # Keys are resolved dynamically at runtime...
    main_provider = services.provider_repo.get(emb["provider_id"])
    rerank_provider = services.provider_repo.get(rerank["provider_id"])
    assert main_provider is not None and main_provider.api_key == "sk-secret-main"
    assert rerank_provider is not None and rerank_provider.api_key == "sk-secret-rerank"

    # ...and never persisted in SQLite.
    raw_conn = sqlite3.connect(db_path)
    stored_keys = [row[0] for row in raw_conn.execute("SELECT api_key FROM model_providers")]
    raw_conn.close()
    assert stored_keys and all(k == "" for k in stored_keys)


def test_auth_me_exposes_numeric_id_matching_owner_user_id(client: TestClient) -> None:
    login = client.post(
        "/api/auth/dev-login",
        json={
            "sub": "test002",
            "name": "test002",
            "role": "school_admin",
            "school_id": "school_demo",
            "school_name": "演示学校",
            "departments": [],
        },
    )
    assert login.status_code == 200
    token = login.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    payload = me.json()
    assert isinstance(payload["id"], int) and payload["id"] > 0
    assert payload["id"] == payload["user_id"]

    created = client.post(
        "/api/knowledge-bases",
        headers=headers,
        json={"name": "test002-kb", "scope": "personal", "visibility": "self"},
    )
    assert created.status_code == 201
    assert created.json()["owner_user_id"] == payload["id"]
