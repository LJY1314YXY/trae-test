"""项目 CRUD 端到端测试。"""

from __future__ import annotations

import pytest


# ---------- 构造请求体 ----------

def _sample() -> dict:
    return {
        "project_name": "银发版飞书",
        "background": "人口老龄化加速，但当前协同工具界面复杂。",
        "target_users": "60+ 岁退休技术骨干",
        "problem": "长辈想参与家族项目协作却学不会飞书/企业微信。",
        "solution": "字大、按钮大、对话优先的极简协作 App。",
        "alternatives": "目前只有微信、子女代劳。",
        "business_model": "基础免费，增值服务按月订阅。",
        "existing_evidence": "在社区做了 5 份访谈，4/5 表示感兴趣。",
    }


def _create(client, **overrides):
    payload = _sample() | overrides
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---------- 创建 ----------


def test_create_success(client):
    data = _create(client)
    assert data["id"] >= 1
    assert data["project_name"] == "银发版飞书"
    assert data["alternatives"] == "目前只有微信、子女代劳。"
    assert "created_at" in data
    assert "updated_at" in data


def test_create_required_fields_minimal(client):
    """只填必填字段，选填字段应当被规范化为空字符串而不是缺失。"""
    resp = client.post(
        "/api/projects",
        json={
            "project_name": "A",
            "background": "B",
            "target_users": "C",
            "problem": "D",
            "solution": "E",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["alternatives"] == ""
    assert data["business_model"] == ""
    assert data["existing_evidence"] == ""


@pytest.mark.parametrize(
    "field",
    ["project_name", "background", "target_users", "problem", "solution"],
)
def test_create_missing_required_field(client, field):
    payload = _sample()
    payload.pop(field)
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "field",
    ["project_name", "background", "target_users", "problem", "solution"],
)
def test_create_blank_required_field(client, field):
    payload = _sample()
    payload[field] = "   \n   "
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 422


def test_create_name_too_long(client):
    payload = _sample()
    payload["project_name"] = "x" * 201
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 422


def test_create_optional_field_too_long_gets_truncated(client):
    """超长选填字段应被规范化阶段裁剪（20000 上限），而不是直接拒绝。"""
    payload = _sample()
    payload["alternatives"] = "x" * 30_000
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 201
    assert len(resp.json()["alternatives"]) == 20_000


def test_create_required_field_too_long_rejected(client):
    """必填字段超长应被 Pydantic max_length 拒绝。"""
    payload = _sample()
    payload["background"] = "x" * 30_000
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 422


# ---------- 列表 ----------


def test_list_empty(client):
    resp = client.get("/api/projects")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_ordered_by_update_desc(client):
    _create(client, project_name="A")
    _create(client, project_name="B")
    items = client.get("/api/projects").json()
    names = [i["project_name"] for i in items]
    assert names == ["B", "A"]


# ---------- 详情 ----------


def test_get_detail(client):
    created = _create(client)
    resp = client.get(f"/api/projects/{created['id']}")
    assert resp.status_code == 200
    assert resp.json() == created


def test_get_not_found(client):
    resp = client.get("/api/projects/9999")
    assert resp.status_code == 404
    assert "不存在" in resp.json()["detail"]


# ---------- 更新 ----------


def test_update_partial(client):
    created = _create(client)
    new_name = "银发版飞书 · 2.0"
    resp = client.put(
        f"/api/projects/{created['id']}", json={"project_name": new_name}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["project_name"] == new_name
    assert data["background"] == created["background"]
    assert data["updated_at"] != created["updated_at"]


def test_update_blank_name_rejected(client):
    created = _create(client)
    resp = client.put(
        f"/api/projects/{created['id']}", json={"project_name": "   "}
    )
    assert resp.status_code in (400, 422)


def test_update_not_found(client):
    resp = client.put("/api/projects/9999", json={"project_name": "x"})
    assert resp.status_code == 404


def test_update_can_clear_optional_field(client):
    created = _create(client, alternatives="有")
    resp = client.put(
        f"/api/projects/{created['id']}", json={"alternatives": ""}
    )
    assert resp.status_code == 200
    assert resp.json()["alternatives"] == ""


# ---------- 删除 ----------


def test_delete_success(client):
    created = _create(client)
    resp = client.delete(f"/api/projects/{created['id']}")
    assert resp.status_code == 204
    resp = client.get(f"/api/projects/{created['id']}")
    assert resp.status_code == 404


def test_delete_not_found(client):
    resp = client.delete("/api/projects/9999")
    assert resp.status_code == 404


# ---------- 异常请求 ----------


def test_invalid_json(client):
    resp = client.post(
        "/api/projects",
        content="not json",
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 422


def test_wrong_method(client):
    resp = client.delete("/api/projects")
    assert resp.status_code >= 400


def test_invalid_id_type(client):
    resp = client.get("/api/projects/abc")
    assert resp.status_code == 422


def test_health_preserved(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["service"] == "inno-verify"
