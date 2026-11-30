"""End-to-end flow: create → upload → index → search via HTTP and MCP (§9 E2E)."""

from __future__ import annotations

from typing import Any

import pytest


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def ready_service(client: Any, actors: Any, fake_embedding: None) -> dict[str, Any]:
    """Feature is already enabled by the autouse fixture; create one department KB."""
    capability = client.get(
        "/api/knowledge-bases/capability", headers=_headers(actors.sysadmin)
    ).json()
    response = client.put(
        "/api/knowledge-bases/feature",
        json={
            "enabled": True,
            "model": capability.get("selected_model"),
            "provider_id": capability.get("provider_id"),
        },
        headers=_headers(actors.sysadmin),
    )
    assert response.status_code == 200, response.text
    created = client.post(
        "/api/knowledge-bases",
        json={"name": "部门知识库", "scope": "department"},
        headers=_headers(actors.dept_admin_a1),
    )
    assert created.status_code == 201, created.text
    return {"kb_id": created.json()["knowledge_base_id"]}


def _upload(client: Any, token: str, kb_id: str, filename: str, content: str) -> Any:
    return client.post(
        f"/api/knowledge-bases/{kb_id}/documents",
        files={"upload": (filename, content.encode("utf-8"), "text/markdown")},
        headers=_headers(token),
    )


class TestDocumentFlow:
    def test_upload_and_index_and_search(
        self, client: Any, actors: Any, ready_service: dict[str, Any]
    ) -> None:
        kb_id = ready_service["kb_id"]
        upload = _upload(
            client,
            actors.dept_admin_a1,
            kb_id,
            "需求说明.md",
            "# 需求说明\n\n知识库服务必须支持公司公共库与部门库两级隔离。\n" * 12,
        )
        assert upload.status_code == 201, upload.text
        doc = upload.json()
        assert doc["status"] in {"pending", "processing", "ready"}

        # Wait for the background indexing task.
        import time

        deadline = time.time() + 15
        status_now = doc["status"]
        while status_now not in {"ready", "failed"} and time.time() < deadline:
            time.sleep(0.3)
            response = client.get(
                f"/api/knowledge-bases/{kb_id}/documents", headers=_headers(actors.dept_admin_a1)
            )
            status_now = response.json()[0]["status"]
        assert status_now == "ready", f"indexing did not finish: {status_now}"

        # Chunks exist.
        chunks = client.get(
            f"/api/knowledge-bases/{kb_id}/documents/{doc['document_id']}/chunks",
            headers=_headers(actors.dept_admin_a1),
        )
        assert chunks.status_code == 200
        assert len(chunks.json()["chunks"]) > 0

    def test_preview_and_download(
        self, client: Any, actors: Any, ready_service: dict[str, Any]
    ) -> None:
        kb_id = ready_service["kb_id"]
        upload = _upload(
            client, actors.dept_admin_a1, kb_id, "说明.md", "正文内容用于预览验证\n" * 5
        )
        assert upload.status_code == 201
        doc_id = upload.json()["document_id"]
        preview = client.get(
            f"/api/knowledge-bases/{kb_id}/documents/{doc_id}/preview",
            headers=_headers(actors.dept_admin_a1),
        )
        assert preview.status_code == 200
        assert "正文内容" in preview.json()["text"]
        file = client.get(
            f"/api/knowledge-bases/{kb_id}/documents/{doc_id}/file?disposition=attachment",
            headers=_headers(actors.dept_admin_a1),
        )
        assert file.status_code == 200
        assert "正文内容" in file.text

    def test_scope_leak_blocked_at_api(
        self, client: Any, actors: Any, ready_service: dict[str, Any]
    ) -> None:
        """另一个部门的用户不能读该部门库的文档列表。"""
        kb_id = ready_service["kb_id"]
        response = client.get(
            f"/api/knowledge-bases/{kb_id}/documents",
            headers=_headers(actors.dept_admin_a2),
        )
        assert response.status_code == 400


class TestMcpWithApiKey:
    def _issue_key(
        self, client: Any, actors: Any, bound_type: str, company_id: str = "", department_id: str = ""
    ) -> str:
        response = client.post(
            "/api/mcp-api-keys",
            json={
                "name": f"key-{bound_type}",
                "bound_type": bound_type,
                "company_id": company_id,
                "department_id": department_id,
            },
            headers=_headers(actors.sysadmin),
        )
        assert response.status_code == 201, response.text
        return response.json()["secret"]

    def test_mcp_list_and_call_scoped(
        self, client: Any, actors: Any, ready_service: dict[str, Any], fake_embedding: None
    ) -> None:
        """部门 Key 只能检索本部门;公司 Key 看得到公司公共库。"""
        import time

        kb_id = ready_service["kb_id"]
        upload = _upload(
            client, actors.dept_admin_a1, kb_id, "指南.md",
            "公司差旅标准:高铁二等座可以报销。\n" * 10,
        )
        assert upload.status_code == 201
        deadline = time.time() + 15
        while time.time() < deadline:
            docs = client.get(
                f"/api/knowledge-bases/{kb_id}/documents", headers=_headers(actors.dept_admin_a1)
            ).json()
            if docs and docs[0]["status"] in {"ready", "failed"}:
                break
            time.sleep(0.3)
        assert docs[0]["status"] == "ready"

        dept_key = self._issue_key(client, actors, "department", company_id="c_a", department_id="d_a1")
        other_key = self._issue_key(client, actors, "department", company_id="c_a", department_id="d_a2")

        # tools/list
        listing = client.post(
            "/mcp/knowledge",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Authorization": f"Bearer {dept_key}"},
        )
        assert listing.status_code == 200
        tools = listing.json()["result"]["tools"]
        assert tools[0]["name"] == "search_knowledge"

        # tools/call with a hit
        call = client.post(
            "/mcp/knowledge",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "search_knowledge", "arguments": {"query": "差旅 高铁 报销"}},
            },
            headers={"Authorization": f"Bearer {dept_key}"},
        )
        assert call.status_code == 200, call.text
        text = call.json()["result"]["content"][0]["text"]
        assert "高铁" in text

        # Another department's key must NOT see this base.
        miss = client.post(
            "/mcp/knowledge",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "search_knowledge", "arguments": {"query": "差旅 高铁 报销"}},
            },
            headers={"Authorization": f"Bearer {other_key}"},
        )
        assert miss.status_code == 200
        assert "高铁" not in miss.json()["result"]["content"][0]["text"]

    def test_revoked_key_rejected(self, client: Any, actors: Any) -> None:
        secret = self._issue_key(client, actors, "system")
        listing = client.post(
            "/mcp/knowledge",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2024-11-05", "capabilities": {}}},
            headers={"Authorization": f"Bearer {secret}"},
        )
        assert listing.status_code == 200

        keys = client.get("/api/mcp-api-keys", headers=_headers(actors.sysadmin)).json()
        key_id = keys[0]["id"]
        revoke = client.post(
            f"/api/mcp-api-keys/{key_id}/revoke", headers=_headers(actors.sysadmin)
        )
        assert revoke.status_code == 200 and revoke.json()["revoked"] is True
        after = client.post(
            "/mcp/knowledge",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            headers={"Authorization": f"Bearer {secret}"},
        )
        assert after.status_code == 401

    def test_bad_key_rejected(self, client: Any) -> None:
        response = client.post(
            "/mcp/knowledge",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Authorization": "Bearer ok_wrong"},
        )
        assert response.status_code == 401
