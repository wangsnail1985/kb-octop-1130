"""Role-matrix tests: who can create which scope, who sees which base (§4.2)."""

from __future__ import annotations

from typing import Any

import pytest


def create_base(client: Any, token: str, name: str, scope: str | None = None, **extra: Any) -> Any:
    body: dict[str, Any] = {"name": name}
    if scope:
        body["scope"] = scope
    body.update(extra)
    return client.post(
        "/api/knowledge-bases",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
    )


def list_base_ids(client: Any, token: str) -> list[str]:
    response = client.get(
        "/api/knowledge-bases", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200, response.text
    return [base["knowledge_base_id"] for base in response.json()]


class TestCreatePermissions:
    def test_company_admin_creates_company_scope_by_default(self, client: Any, actors: Any) -> None:
        response = create_base(client, actors.co_admin_a, "公司公共库")
        assert response.status_code == 201, response.text
        assert response.json()["scope"] == "company"
        assert response.json()["company_id"] == "c_a"

    def test_dept_admin_creates_department_scope_by_default(self, client: Any, actors: Any) -> None:
        response = create_base(client, actors.dept_admin_a1, "部门库")
        assert response.status_code == 201, response.text
        assert response.json()["scope"] == "department"
        assert response.json()["department_id"] == "d_a1"

    def test_dept_user_cannot_create_any(self, client: Any, actors: Any) -> None:
        """部门用户不建库:纯只读消费者,任何 scope 都拒绝。"""
        for scope in (None, "personal", "company", "department"):
            body: dict[str, Any] = {"name": f"越权建库-{scope or 'default'}"}
            if scope:
                body["scope"] = scope
            response = client.post(
                "/api/knowledge-bases",
                json=body,
                headers={"Authorization": f"Bearer {actors.dept_user_a1}"},
            )
            assert response.status_code == 403, (scope, response.text)

    def test_company_admin_cannot_create_department(self, client: Any, actors: Any) -> None:
        response = create_base(client, actors.co_admin_a, "越权部门库", scope="department")
        assert response.status_code == 403

    def test_dept_admin_of_other_department_rejected(self, client: Any, actors: Any) -> None:
        response = create_base(
            client, actors.dept_admin_a1, "别部门库", scope="department", department_id="d_a2"
        )
        assert response.status_code == 403

    def test_duplicate_name_rejected(self, client: Any, actors: Any) -> None:
        first = create_base(client, actors.co_admin_a, "同名库")
        assert first.status_code == 201
        second = create_base(client, actors.co_admin_a, "同名库")
        assert second.status_code == 400


class TestVisibilityMatrix:
    @pytest.fixture()
    def seeded(self, client: Any, actors: Any) -> dict[str, str]:
        company_a = create_base(client, actors.co_admin_a, "A公司公共库").json()
        dept_a1 = create_base(client, actors.dept_admin_a1, "A1部门库").json()
        # 共享个人库由 dept_admin 创建,检验"部门角色看不到他人共享的个人库"
        personal = create_base(client, actors.dept_admin_a1, "甲的个人库", scope="personal", shared=True).json()
        return {"company": company_a["knowledge_base_id"],
                "dept": dept_a1["knowledge_base_id"],
                "personal": personal["knowledge_base_id"]}

    def test_dept_user_sees_company_and_own_dept_and_shared_personal(
        self, client: Any, actors: Any, seeded: dict[str, str]
    ) -> None:
        visible = set(list_base_ids(client, actors.dept_user_a1))
        # 部门用户:公共库 + 本部门库 + 他人共享个人库按其可见范围
        # (fixture 的个人库未显式指定 visibility → 部门角色默认「本部门」,A1 部门可见)
        assert visible == {seeded["company"], seeded["dept"], seeded["personal"]}

    def test_dept_user_of_other_dept_excluded(
        self, client: Any, actors: Any, seeded: dict[str, str]
    ) -> None:
        # A2 部门管理员看得到公司公共库,看不到 A1 部门库
        visible = set(list_base_ids(client, actors.dept_admin_a2))
        # 部门管理员只见:公共库 + 本部门库(不含他人共享的个人库)
        assert visible == {seeded["company"]}

    def test_other_company_admin_sees_only_their_own(
        self, client: Any, actors: Any, seeded: dict[str, str]
    ) -> None:
        assert list_base_ids(client, actors.co_admin_b) == []

    def test_system_admin_sees_everything(
        self, client: Any, actors: Any, seeded: dict[str, str]
    ) -> None:
        visible = set(list_base_ids(client, actors.sysadmin))
        assert set(seeded.values()) <= visible

    def test_company_admin_lists_company_and_dept_bases(
        self, client: Any, actors: Any, seeded: dict[str, str]
    ) -> None:
        visible = set(list_base_ids(client, actors.co_admin_a))
        assert seeded["company"] in visible
        assert seeded["dept"] in visible

    def test_company_admin_writes_company_base(
        self, client: Any, actors: Any, seeded: dict[str, str]
    ) -> None:
        response = client.patch(
            f"/api/knowledge-bases/{seeded['company']}",
            json={"description": "公司管理员可改"},
            headers={"Authorization": f"Bearer {actors.co_admin_a}"},
        )
        assert response.status_code == 200, response.text

    def test_dept_user_cannot_write_company_base(
        self, client: Any, actors: Any, seeded: dict[str, str]
    ) -> None:
        response = client.patch(
            f"/api/knowledge-bases/{seeded['company']}",
            json={"description": "越权"},
            headers={"Authorization": f"Bearer {actors.dept_user_a1}"},
        )
        assert response.status_code == 400  # mapped KNOWLEDGE_FORBIDDEN

    def test_dept_admin_reads_other_dept_company_base(
        self, client: Any, actors: Any, seeded: dict[str, str]
    ) -> None:
        response = client.get(
            f"/api/knowledge-bases/{seeded['dept']}",
            headers={"Authorization": f"Bearer {actors.dept_admin_a2}"},
        )
        assert response.status_code == 400


class TestAdminEndpoints:
    def test_apikey_page_is_system_admin_only(self, client: Any, actors: Any) -> None:
        assert (
            client.get("/api/mcp-api-keys", headers={"Authorization": f"Bearer {actors.sysadmin}"}).status_code
            == 200
        )
        assert (
            client.get("/api/mcp-api-keys", headers={"Authorization": f"Bearer {actors.co_admin_a}"}).status_code
            == 403
        )

    def test_feature_endpoint_is_system_admin_only(self, client: Any, actors: Any) -> None:
        response = client.put(
            "/api/knowledge-bases/feature",
            json={"enabled": False},
            headers={"Authorization": f"Bearer {actors.co_admin_a}"},
        )
        assert response.status_code == 403


class TestPersonalShareScope:
    """个人库可见范围:本部门 / 所有人(公司)/ 管理层 / 普通员工。"""

    def _mk(self, client: Any, actors: Any, visibility: str) -> str:
        response = client.post(
            "/api/knowledge-bases",
            json={"name": f"lib-{visibility}", "scope": "personal", "visibility": visibility},
            headers={"Authorization": f"Bearer {actors.dept_admin_a1}"},
        )
        assert response.status_code == 201, response.text
        return response.json()["knowledge_base_id"]

    def _sees(self, client: Any, token: str, kb_id: str) -> bool:
        return kb_id in set(list_base_ids(client, token))

    def test_department_audience(self, client: Any, actors: Any) -> None:
        kb = self._mk(client, actors, "department")
        assert self._sees(client, actors.dept_user_a1, kb)      # 同部门
        assert not self._sees(client, actors.dept_admin_a2, kb)  # 其他部门
        assert self._sees(client, actors.co_admin_a, kb)         # 公司管理员(管理视图)

    def test_company_audience(self, client: Any, actors: Any) -> None:
        kb = self._mk(client, actors, "company")
        assert self._sees(client, actors.dept_user_a1, kb)
        assert self._sees(client, actors.dept_admin_a2, kb)
        assert not self._sees(client, actors.co_admin_b, kb)     # 别的公司

    def test_role_manager_audience(self, client: Any, actors: Any) -> None:
        kb = self._mk(client, actors, "role_manager")
        assert self._sees(client, actors.dept_admin_a2, kb)      # 管理层(其他部门)
        assert not self._sees(client, actors.dept_user_a1, kb)   # 普通员工不可见

    def test_role_staff_audience(self, client: Any, actors: Any) -> None:
        kb = self._mk(client, actors, "role_staff")
        assert self._sees(client, actors.dept_user_a1, kb)       # 普通员工
        assert not self._sees(client, actors.dept_admin_a2, kb)  # 管理层不可见
