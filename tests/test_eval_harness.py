"""End-to-end check of the evaluation harness: corpus → index → citations → score.

Runs with the deterministic fake embedding used by the other tests, so the
scores themselves are meaningless; what is verified is that the corpus parses
into anchored units, retrieval emits parsable citations, and the metric layer
consumes them without error.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = ROOT / "eval" / "corpus"


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_base(client: Any, token: str, name: str) -> str:
    response = client.post(
        "/api/knowledge-bases",
        json={"name": name, "scope": "department"},
        headers=_headers(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["knowledge_base_id"]


def _upload(client: Any, token: str, kb_id: str, path: Path) -> dict[str, Any]:
    response = client.post(
        f"/api/knowledge-bases/{kb_id}/documents",
        files={"upload": (path.name, path.read_bytes(), "text/markdown")},
        headers=_headers(token),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _wait_ready(client: Any, token: str, kb_id: str, *, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        rows = client.get(
            f"/api/knowledge-bases/{kb_id}/documents", headers=_headers(token)
        ).json()
        if rows and all(row["status"] == "ready" for row in rows):
            return
        assert all(row["status"] != "failed" for row in rows), rows
        time.sleep(0.3)
    raise AssertionError("indexing did not finish")


class TestEvalHarness:
    def test_corpus_indexes_into_anchored_citations(
        self, client: Any, actors: Any, fake_embedding: None
    ) -> None:
        from kb.db.services import get_services
        from kb.knowledge.evaluation.metrics import parse_citations, score_case
        from kb.knowledge.retrieval.retrieve import retrieve_context

        document = CORPUS_DIR / "教师评优办法.md"
        kb_id = _create_base(client, actors.dept_admin_a1, "评测语料验证库")
        _upload(client, actors.dept_admin_a1, kb_id, document)
        _wait_ready(client, actors.dept_admin_a1, kb_id)

        services = get_services()
        user = services.users_repo.get_by_sub("u_dept_a1")
        assert user is not None

        import asyncio

        text = asyncio.run(
            retrieve_context(
                services,
                user_id=user.id,
                is_admin=False,
                query="优秀教师的评选条件有哪些",
                knowledge_base_ids=[kb_id],
                k=8,
                locale="zh",
            )
        )
        citations = parse_citations(text)
        assert citations, "retrieval produced no parsable citations"
        assert {row["filename"] for row in citations} == {document.name}

        # Anchors are generated from markdown headings during parsing.
        anchors = {str(row.get("anchor") or "") for row in citations}
        assert any(anchor.startswith("§") for anchor in anchors), anchors

        case = {
            "id": "e2e",
            "category": "anchor",
            "query": "优秀教师的评选条件有哪些",
            "expect": [{"filename": document.name}],
            "answers": True,
        }
        result = score_case(case, citations, k=8)
        assert result["recall"] == 1.0
        assert result["mrr"] == 1.0
        assert "passed" in result

    def test_rejection_case_scores_when_nothing_is_cited(
        self, client: Any, actors: Any, fake_embedding: None
    ) -> None:
        from kb.knowledge.evaluation.metrics import score_case

        case = {"id": "rej", "category": "reject", "query": "宿舍熄灯时间", "expect": [],
                "answers": False}
        assert score_case(case, [], k=8)["passed"] is True
