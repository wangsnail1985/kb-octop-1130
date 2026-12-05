"""Cross-tenant isolation when a dept_id repeats across schools.

A dept_id is supplied by the external identity system and is not guaranteed
to be globally unique, so every department match must also compare the
school. These tests pin the three code paths that used to compare only the
department id: the readable-base gate, the visible-base list, and the MCP
API-key scope.
"""

from __future__ import annotations

from typing import Any

import pytest

SHARED_DEPT = "dept01"  # same id in both schools on purpose


def _login(
    client: Any, sub: str, role: str, school_id: str, departments: list[dict] | None = None
) -> str:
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


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _dept(school_id: str) -> list[dict]:
    return [
        {
            "dept_id": SHARED_DEPT,
            "name": "教务处",
            "school_id": school_id,
            "school_name": f"{school_id}-学校",
        }
    ]


class TestSharedDeptIdAcrossSchools:
    @pytest.fixture()
    def two_schools(self, client: Any) -> dict[str, Any]:
        a_admin = _login(client, "u_sa", "dept_admin", "s_a", _dept("s_a"))
        b_admin = _login(client, "u_sb", "dept_admin", "s_b", _dept("s_b"))
        b_user = _login(client, "u_ub", "dept_user", "s_b", _dept("s_b"))
        return {"a_admin": a_admin, "b_admin": b_admin, "b_user": b_user}

    def _create(self, client: Any, token: str, name: str, scope: str, **extra: Any) -> str:
        response = client.post(
            "/api/knowledge-bases",
            json={"name": name, "scope": scope, **extra},
            headers=_headers(token),
        )
        assert response.status_code == 201, response.text
        return response.json()["knowledge_base_id"]

    def _ids(self, client: Any, token: str) -> set[str]:
        response = client.get("/api/knowledge-bases", headers=_headers(token))
        assert response.status_code == 200, response.text
        return {row["knowledge_base_id"] for row in response.json()}

    def test_department_base_not_visible_across_schools(
        self, client: Any, two_schools: dict[str, Any]
    ) -> None:
        kb = self._create(client, two_schools["a_admin"], "A校部门库", "department")
        assert kb in self._ids(client, two_schools["a_admin"])
        assert kb not in self._ids(client, two_schools["b_admin"])
        assert kb not in self._ids(client, two_schools["b_user"])

    def test_department_base_not_readable_across_schools(
        self, client: Any, two_schools: dict[str, Any]
    ) -> None:
        kb = self._create(client, two_schools["a_admin"], "A校部门库2", "department")
        response = client.get(f"/api/knowledge-bases/{kb}", headers=_headers(two_schools["b_admin"]))
        assert response.status_code in (400, 403), response.text

    def test_personal_base_shared_to_department_stays_in_school(
        self, client: Any, two_schools: dict[str, Any]
    ) -> None:
        kb = self._create(
            client, two_schools["a_admin"], "A校个人库", "personal", visibility="department"
        )
        assert kb in self._ids(client, two_schools["a_admin"])
        assert kb not in self._ids(client, two_schools["b_admin"])

    def test_department_key_requires_school(
        self, client: Any, two_schools: dict[str, Any]
    ) -> None:
        """旧式「只有 department_id」的 Key 被拒绝,避免范围无法判定。"""
        response = client.post(
            "/api/mcp-api-keys",
            json={
                "name": "legacy-dept-key",
                "bound_type": "department",
                "school_id": "",
                "department_id": SHARED_DEPT,
            },
            headers=_headers(two_schools["a_admin"]),
        )
        # 只有系统管理员能签发;用系统管理员身份再验一次状态码
        from kb.db.services import get_services

        services = get_services()
        admin_token = _login(client, "u_sys2", "system_admin", "")
        response = client.post(
            "/api/mcp-api-keys",
            json={
                "name": "legacy-dept-key",
                "bound_type": "department",
                "school_id": "",
                "department_id": SHARED_DEPT,
            },
            headers=_headers(admin_token),
        )
        assert response.status_code == 400, response.text
        assert services.apikey_repo.list_all() == []

    def test_department_key_scoped_to_its_school(
        self, client: Any, two_schools: dict[str, Any]
    ) -> None:
        from kb.auth.scope import resolve_key_scope
        from kb.db.services import get_services

        a_kb = self._create(client, two_schools["a_admin"], "A校部门库3", "department")
        b_kb = self._create(client, two_schools["b_admin"], "B校部门库3", "department")
        admin_token = _login(client, "u_sys3", "system_admin", "")
        created = client.post(
            "/api/mcp-api-keys",
            json={
                "name": "a-dept-key",
                "bound_type": "department",
                "school_id": "s_a",
                "department_id": SHARED_DEPT,
            },
            headers=_headers(admin_token),
        )
        assert created.status_code == 201, created.text
        secret = created.json()["secret"]
        scope = resolve_key_scope(get_services(), secret)
        assert a_kb in scope.knowledge_base_ids
        assert b_kb not in scope.knowledge_base_ids
