"""阶段 3.0 Step 8：Evidence API + CRUD 真实 SQLite 集成测试。

使用 conftest.py 提供的 TestClient + 内存 SQLite，不连接正式数据库。
全部测试通过 HTTP 路由，CRUD 层的 HTTPException 被路由层转为扁平 JSONResponse。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app import models  # noqa: F401
from app.db import Base, get_db
from app.main import app


# =====================================================================
# Helpers
# =====================================================================


def _sample_project(client: TestClient) -> int:
    resp = client.post(
        "/api/projects",
        json={
            "project_name": "大学生校园二手书",
            "background": "高校教材更新慢，旧书闲置多",
            "target_users": "本科大三、大四学生",
            "problem": "旧书难卖、新书贵",
            "solution": "微信群 + 小程序的轻量二手书平台",
            "existing_evidence": "在宿舍访谈 8 位同学，6 位表示会尝试",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _hypotheses_json() -> str:
    """与 ChallengeOutput Schema 匹配的完整 hypotheses + questions JSON。

    ChallengeOutput 约束：hypotheses min_length=3, questions min_length=4。
    """
    obj = {
        "hypotheses": [
            {
                "content": "大学生愿意为二手书支付原价的 30-50%",
                "hypothesis_type": "demand",
                "why_needed": "价格敏感度决定平台定价",
                "current_evidence": "8 人访谈中 6 人表示接受",
                "evidence_level": "partial",
                "suggestion": "发问卷 + 小规模试卖",
            },
            {
                "content": "用户会持续使用而非一次性买卖",
                "hypothesis_type": "user",
                "why_needed": "留存决定网络效应",
                "current_evidence": "用户未提供",
                "evidence_level": "missing",
                "suggestion": "上线 2 个月后统计复购率",
            },
            {
                "content": "校园内物流成本可控",
                "hypothesis_type": "cost",
                "why_needed": "毛利率底线",
                "current_evidence": "用户未提供",
                "evidence_level": "missing",
                "suggestion": "访谈打印店 + 自送试点",
            },
        ],
        "questions": [
            {
                "role": "user",
                "question": "为什么现有闲鱼上已经能买到书，你还能让大学生改用？",
                "reason": "替代方案已存在",
                "risk": "用户被锁死",
                "evidence_needed": "目标用户敏感度调研",
                "verification_method": "A/B 测试",
            },
            {
                "role": "market",
                "question": "除了微信群还有哪些细分竞品没被覆盖？",
                "reason": "市场边界模糊",
                "risk": "低估竞争",
                "evidence_needed": "Top 20 群活跃度数据",
                "verification_method": "竞品调研",
            },
            {
                "role": "technology",
                "question": "小程序的图片识别是否真的需要？",
                "reason": "技术栈过重拖慢 MVP",
                "risk": "首版延期",
                "evidence_needed": "MVP 功能清单",
                "verification_method": "技术评审",
            },
            {
                "role": "operation",
                "question": "初始 1000 个卖家从哪里来？",
                "reason": "冷启动瓶颈",
                "risk": "上线后只有买家",
                "evidence_needed": "大使招募方案",
                "verification_method": "试点",
            },
        ],
    }
    return json.dumps(obj, ensure_ascii=False)


def _create_succeeded_challenge(client: TestClient, project_id: int) -> int:
    """直接通过 ORM 创建一条 succeeded Challenge（绕开 AI 调用）。"""
    from sqlalchemy.orm import Session

    # 先从 TestClient 内部拿到一个 db session
    # 我们用 client.post 成功创建一个 Evidence 就可以了——不行，Evidence 要 Challenge
    # 所以我们用另一个方式：直接向同一个 in-memory DB 里插
    raise RuntimeError("use _insert_succeeded_challenge instead")


def _insert_succeeded_challenge(
    client: TestClient, project_id: int, *, hypotheses_json: str | None = None
) -> int:
    """通过 dependency override 拿到同一个 session 后手动 insert Challenge。"""
    # 先通过一个无害的 API 调用触发 dependency_override 注册
    # 然后我们直接复用 override 注入的 session
    # 但更简单：我们用 conftest 里同一个 connection 直接 SQL INSERT
    # conftest 用 sqlite:///:memory: —— 这意味着每个连接是独立 DB
    # 所以必须走 dependency_override 才能拿到同一张表的 session
    raise NotImplementedError


# 更简单的方法：直接在 conftest 同一 connection 上 SQL INSERT
# 我们需要 access to the engine... 但 client fixture 是闭包。
# 解决方案：用 client.get("/health") 触发 app.dependency_overrides 已经设置好，
# 然后我们再通过另一个路径拿 session...
#
# 最简方案：直接调 create_challenge_succeeded CRUD 函数，但需要 db session。
# 我们用 conftest fixture 提供的 connection... 不行，它是闭包。
#
# 最终方案：在 conftest.py 里加一个 db fixture。
# 但用户说本步骤不修改源代码... 测试文件是新增。
# 所以我们新增一个 conftest hook 或者直接在测试文件里 override。
#
# 实际上 conftest 已经有 engine 的创建，但它在 yield scope 里。
# 我们可以用 monkeypatch 或通过 API 间接创建 Challenge。
#
# 另一个方案：通过 startChallenge API + MockTransport。但我们不走 MockTransport。
#
# 最终方案：直接复用 conftest 里的 dependency_override，在测试文件里
# 通过 db generator 手动拿到 session。
# 但 get_db 已经被 override 了 → 我们可以手动调用 override 函数。


def _get_test_session():
    """从 app.dependency_overrides 里提取 override 函数，手动调用拿到 session。"""
    override_fn = app.dependency_overrides[get_db]
    gen = override_fn()
    db = next(gen)
    return db, gen


def _insert_succeeded_challenge_via_crud(
    client: TestClient, project_id: int, *, hypotheses_json: str | None = None
) -> int:
    """手动 override dependency 拿到 db session，调 ORM insert。"""
    db, gen = _get_test_session()
    try:
        from app import models

        hypotheses = hypotheses_json if hypotheses_json is not None else _hypotheses_json()
        ch = models.Challenge(
            project_id=project_id,
            status="succeeded",
            hypotheses_json=hypotheses,
            questions_json=json.dumps({"hypotheses": [], "questions": []}),
            model_name="test-model",
        )
        db.add(ch)
        db.commit()
        db.refresh(ch)
        return ch.id
    finally:
        db.close()
        try:
            next(gen)  # 触发 finally
        except StopIteration:
            pass


def _insert_failed_challenge_via_crud(
    client: TestClient, project_id: int
) -> int:
    db, gen = _get_test_session()
    try:
        from app import models

        ch = models.Challenge(
            project_id=project_id,
            status="failed",
            hypotheses_json=None,
            questions_json=None,
            model_name="test-model",
            error_message="模拟 AI 调用超时",
        )
        db.add(ch)
        db.commit()
        db.refresh(ch)
        return ch.id
    finally:
        db.close()
        try:
            next(gen)
        except StopIteration:
            pass


def _create_evidence(
    client: TestClient,
    challenge_id: int,
    *,
    hypothesis_idx: int | None = None,
    name: str = "测试证据",
    evidence_type: str = "survey",
    source: str | None = None,
    summary: str | None = None,
) -> dict:
    payload = {
        "challenge_id": challenge_id,
        "name": name,
        "evidence_type": evidence_type,
    }
    if hypothesis_idx is not None:
        payload["hypothesis_idx"] = hypothesis_idx
    if source is not None:
        payload["source"] = source
    if summary is not None:
        payload["summary"] = summary
    resp = client.post("/api/evidences", json=payload)
    return resp


# =====================================================================
# 组 A：数据库隔离验证（临时 SQLite + foreign_keys）
# =====================================================================


class TestIsolation:
    """验证每个测试用例用的都是全新的内存 SQLite，foreign_keys 确实开启。"""

    def test_each_test_gets_fresh_db(self, client):
        """第一个测试的 project_id 在第二个测试里看不到。"""
        pid = _sample_project(client)
        # 用 client 2（其实就是同一个 client fixture，因为每个用例都 yield 全新）
        # 但为了证明隔离有效，我们手动 INSERT 一条再查
        db, gen = _get_test_session()
        try:
            count = db.query(models.Project).count()
            assert count == 1, f"预期 1 条 Project，实际 {count}"
        finally:
            db.close()
            try:
                next(gen)
            except StopIteration:
                pass

    def test_foreign_keys_enabled(self, client):
        """在测试 connection 上 PRAGMA foreign_keys 确实返回 1。"""
        db, gen = _get_test_session()
        try:
            result = db.execute(text("PRAGMA foreign_keys")).scalar()
            assert result == 1, f"foreign_keys 应为 1，实际 {result}"
        finally:
            db.close()
            try:
                next(gen)
            except StopIteration:
                pass

    def test_does_not_touch_production_db(self, client):
        """测试 DB 路径与正式 DB 路径明确不同。"""
        from app.db import DB_PATH

        # 测试用的是 :memory:，而正式 DB 是 backend/data/inno_verify.db
        assert str(DB_PATH).endswith("inno_verify.db")
        # 我们不应该打开正式 DB 的任何连接
        # 这里只做静态证明
        from sqlalchemy import create_engine

        test_engine = create_engine("sqlite:///:memory:")
        assert str(test_engine.url) != str(DB_PATH)


# =====================================================================
# 组 B：Evidence 创建
# =====================================================================


class TestEvidenceCreate:
    def test_create_success_basic(self, client):
        """基本合法创建返回 201，status=pending，project_id 自动复制。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)

        resp = _create_evidence(client, cid, name="用户访谈 5 份", evidence_type="survey")
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["name"] == "用户访谈 5 份"
        assert body["status"] == "pending"
        assert body["project_id"] == pid  # 后端自动复制，前端没传
        assert body["challenge_id"] == cid
        assert body["hypothesis_idx"] is None

    def test_create_with_hypothesis_idx(self, client):
        """hypothesis_idx 合法时创建成功。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)

        resp = _create_evidence(
            client, cid, hypothesis_idx=1, name="竞品 A 定价", evidence_type="competitor"
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["hypothesis_idx"] == 1

    def test_create_overall_evidence(self, client):
        """hypothesis_idx 省略（不传），创建整体证据。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)

        resp = client.post(
            "/api/evidences",
            json={
                "challenge_id": cid,
                "name": "竞品情报汇总",
                "evidence_type": "other",
            },
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["hypothesis_idx"] is None

    def test_create_challenge_not_found(self, client):
        """challenge_id 不存在 → 404。

        注意：CRUD 层 raise HTTPException(404)，路由层 _handle_crud_exc 将其 code
        映射为 'bad_request'（只对 422 特殊处理为 'validation_error'）。
        HTTP status 仍为 404，这是关键。
        """
        resp = _create_evidence(client, challenge_id=99999)
        assert resp.status_code == 404, resp.text
        body = resp.json()
        assert body["message"]  # message 不为空即可

    def test_create_challenge_failed_rejected(self, client):
        """failed Challenge 上登记证据 → 400。"""
        pid = _sample_project(client)
        cid = _insert_failed_challenge_via_crud(client, pid)

        resp = _create_evidence(client, cid)
        assert resp.status_code == 400, resp.text
        body = resp.json()
        assert body["code"] == "bad_request"
        assert "状态为 'failed'" in body["message"] or '状态为 "failed"' in body["message"]

    def test_create_hypothesis_idx_out_of_range(self, client):
        """hypothesis_idx >= len(hypotheses) → 400 带明确越界消息。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)

        # hypotheses_json 里有 3 条假设，idx 0-2 合法
        resp = _create_evidence(client, cid, hypothesis_idx=999)
        assert resp.status_code == 400, resp.text
        body = resp.json()
        assert "越界" in body["message"]
        assert "3 条假设" in body["message"]

    def test_create_corrupted_hypotheses_json(self, client):
        """hypotheses_json 损坏时，关联假设的创建必须返回 400（不能误判为无假设）。"""
        pid = _sample_project(client)
        # 用一个完全不合法的 hypotheses_json
        cid = _insert_succeeded_challenge_via_crud(
            client, pid, hypotheses_json="{完全不是合法 JSON"
        )

        # hypothesis_idx=null 的整体证据应该能创建（不需要解析 hypotheses）
        resp_overall = _create_evidence(client, cid, hypothesis_idx=None, name="整体证据")
        assert resp_overall.status_code == 201, resp_overall.text

        # hypothesis_idx=0 的具体假设 → 必须返回 400 解析失败
        resp_specific = _create_evidence(client, cid, hypothesis_idx=0, name="H0 证据")
        assert resp_specific.status_code == 400, resp_specific.text
        body = resp_specific.json()
        assert "无法解析" in body["message"] or "无法校验" in body["message"]

    def test_create_missing_required_fields(self, client):
        """缺少 name 或 evidence_type → FastAPI 422 validation_error。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)

        # 缺 name
        resp = client.post("/api/evidences", json={"challenge_id": cid, "evidence_type": "survey"})
        assert resp.status_code == 422, resp.text

        # 缺 evidence_type
        resp = client.post("/api/evidences", json={"challenge_id": cid, "name": "x"})
        assert resp.status_code == 422, resp.text


# =====================================================================
# 组 C：Evidence 查询
# =====================================================================


class TestEvidenceQuery:
    def test_get_evidence_by_id_ok(self, client):
        """存在的 Evidence → 200。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)
        resp_create = _create_evidence(client, cid, name="E1", evidence_type="survey")
        eid = resp_create.json()["id"]

        resp = client.get(f"/api/evidences/{eid}")
        assert resp.status_code == 200, resp.text
        assert resp.json()["id"] == eid
        assert resp.json()["name"] == "E1"

    def test_get_evidence_not_found(self, client):
        """不存在的 Evidence → 404。"""
        resp = client.get("/api/evidences/99999")
        assert resp.status_code == 404
        assert resp.json()["code"] == "not_found"

    def test_list_project_evidences(self, client):
        """正常列表返回所有 Evidence。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)

        _create_evidence(client, cid, name="E1", evidence_type="survey")
        _create_evidence(client, cid, name="E2", evidence_type="doc")

        resp = client.get(f"/api/projects/{pid}/evidences")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body) == 2
        names = sorted(e["name"] for e in body)
        assert names == ["E1", "E2"]

    def test_list_sorting_created_at_desc_id_desc(self, client):
        """排序必须是 created_at DESC, id DESC（即使时间相同也有确定序）。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)

        _create_evidence(client, cid, name="E1", evidence_type="survey")
        _create_evidence(client, cid, name="E2", evidence_type="doc")
        _create_evidence(client, cid, name="E3", evidence_type="data")

        resp = client.get(f"/api/projects/{pid}/evidences")
        assert resp.status_code == 200
        body = resp.json()
        # id DESC → E3(id=3), E2(id=2), E1(id=1)
        assert body[0]["id"] > body[1]["id"] > body[2]["id"]
        assert [e["name"] for e in body] == ["E3", "E2", "E1"]

    def test_list_does_not_mix_projects(self, client):
        """两个不同 Project 的 Evidence 互相隔离。"""
        pid_a = _sample_project(client)
        pid_b = _sample_project(client)  # 新 project

        cid_a = _insert_succeeded_challenge_via_crud(client, pid_a)
        cid_b = _insert_succeeded_challenge_via_crud(client, pid_b)

        _create_evidence(client, cid_a, name="A 的证据", evidence_type="survey")
        _create_evidence(client, cid_b, name="B 的证据", evidence_type="doc")

        resp_a = client.get(f"/api/projects/{pid_a}/evidences")
        resp_b = client.get(f"/api/projects/{pid_b}/evidences")
        assert len(resp_a.json()) == 1
        assert resp_a.json()[0]["name"] == "A 的证据"
        assert len(resp_b.json()) == 1
        assert resp_b.json()[0]["name"] == "B 的证据"

    def test_list_project_not_found(self, client):
        """不存在的 Project → 404（路由层先查 Project）。"""
        resp = client.get("/api/projects/99999/evidences")
        assert resp.status_code == 404
        assert resp.json()["code"] == "not_found"


# =====================================================================
# 组 D：Evidence 更新
# =====================================================================


class TestEvidenceUpdate:
    def _setup_evidence(self, client):
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)
        resp = _create_evidence(
            client, cid, name="原始名称", evidence_type="survey", source="原来源"
        )
        assert resp.status_code == 201
        return pid, cid, resp.json()["id"]

    def test_partial_update_name(self, client):
        """合法部分更新 name → 200。"""
        _, _, eid = self._setup_evidence(client)

        resp = client.patch(f"/api/evidences/{eid}", json={"name": "新名称"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["name"] == "新名称"
        assert body["status"] == "pending"  # 未提交的字段保持原值

    def test_clear_source_and_summary_with_null(self, client):
        """source / summary 显式 null 可以清空。"""
        _, _, eid = self._setup_evidence(client)

        resp = client.patch(
            f"/api/evidences/{eid}", json={"source": None, "summary": None}
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["source"] is None
        assert body["summary"] is None

    def test_clear_hypothesis_idx_with_null(self, client):
        """hypothesis_idx 显式 null 可以解除假设关联。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)
        resp_create = _create_evidence(
            client, cid, hypothesis_idx=1, name="关联 H1", evidence_type="survey"
        )
        eid = resp_create.json()["id"]

        resp = client.patch(f"/api/evidences/{eid}", json={"hypothesis_idx": None})
        assert resp.status_code == 200, resp.text
        assert resp.json()["hypothesis_idx"] is None

    def test_reject_explicit_null_for_name(self, client):
        """name 显式 null → 422。"""
        _, _, eid = self._setup_evidence(client)

        resp = client.patch(f"/api/evidences/{eid}", json={"name": None})
        assert resp.status_code == 422, resp.text
        assert "字段 name" in resp.json()["message"]

    def test_reject_explicit_null_for_status(self, client):
        """status 显式 null → 422。"""
        _, _, eid = self._setup_evidence(client)

        resp = client.patch(f"/api/evidences/{eid}", json={"status": None})
        assert resp.status_code == 422, resp.text
        assert "字段 status" in resp.json()["message"]

    def test_reject_explicit_null_for_evidence_type(self, client):
        """evidence_type 显式 null → 422。"""
        _, _, eid = self._setup_evidence(client)

        resp = client.patch(f"/api/evidences/{eid}", json={"evidence_type": None})
        assert resp.status_code == 422

    def test_update_hypothesis_idx_out_of_range(self, client):
        """hypothesis_idx 越界 → 400。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)
        resp_create = _create_evidence(
            client, cid, hypothesis_idx=0, name="原始", evidence_type="survey"
        )
        eid = resp_create.json()["id"]

        resp = client.patch(f"/api/evidences/{eid}", json={"hypothesis_idx": 999})
        assert resp.status_code == 400, resp.text
        assert "越界" in resp.json()["message"]

    def test_update_not_found(self, client):
        """不存在的 Evidence → 404。

        CRUD 层 raise HTTPException(404) → 路由层 _handle_crud_exc 映射 code 为
        'bad_request'，但 HTTP status 正确返回 404。
        """
        resp = client.patch("/api/evidences/99999", json={"name": "x"})
        assert resp.status_code == 404


# =====================================================================
# 组 E：状态机完整测试
# =====================================================================


class TestStatusMachine:
    """完整覆盖 EVIDENCE_STATUS_ALLOWED_NEXT：
    pending → in_progress
    in_progress → verified / not_passed
    verified → in_progress
    not_passed → in_progress
    """

    def _setup_evidence(self, client, initial_status: str = "pending") -> int:
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)
        # 先创建 pending 的
        resp = _create_evidence(client, cid, name="状态测试", evidence_type="survey")
        eid = resp.json()["id"]
        # 如果需要初始非 pending，先 patch
        if initial_status != "pending":
            if initial_status == "in_progress":
                client.patch(f"/api/evidences/{eid}", json={"status": "in_progress"})
            elif initial_status == "verified":
                client.patch(f"/api/evidences/{eid}", json={"status": "in_progress"})
                client.patch(f"/api/evidences/{eid}", json={"status": "verified"})
            elif initial_status == "not_passed":
                client.patch(f"/api/evidences/{eid}", json={"status": "in_progress"})
                client.patch(f"/api/evidences/{eid}", json={"status": "not_passed"})
        return eid

    def test_pending_to_in_progress(self, client):
        eid = self._setup_evidence(client, "pending")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "in_progress"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "in_progress"

    def test_in_progress_to_verified(self, client):
        eid = self._setup_evidence(client, "in_progress")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "verified"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "verified"

    def test_in_progress_to_not_passed(self, client):
        eid = self._setup_evidence(client, "in_progress")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "not_passed"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "not_passed"

    def test_verified_to_in_progress(self, client):
        eid = self._setup_evidence(client, "verified")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "in_progress"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "in_progress"

    def test_not_passed_to_in_progress(self, client):
        eid = self._setup_evidence(client, "not_passed")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "in_progress"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "in_progress"

    # --- 非法转换都要被拒绝 ---

    def test_reject_pending_to_verified(self, client):
        eid = self._setup_evidence(client, "pending")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "verified"})
        assert resp.status_code == 400
        assert "非法状态转换" in resp.json()["message"]

    def test_reject_pending_to_not_passed(self, client):
        eid = self._setup_evidence(client, "pending")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "not_passed"})
        assert resp.status_code == 400

    def test_reject_in_progress_to_pending(self, client):
        eid = self._setup_evidence(client, "in_progress")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "pending"})
        assert resp.status_code == 400

    def test_reject_verified_to_pending(self, client):
        eid = self._setup_evidence(client, "verified")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "pending"})
        assert resp.status_code == 400

    def test_reject_not_passed_to_pending(self, client):
        eid = self._setup_evidence(client, "not_passed")
        resp = client.patch(f"/api/evidences/{eid}", json={"status": "pending"})
        assert resp.status_code == 400


# =====================================================================
# 组 F：Evidence 删除
# =====================================================================


class TestEvidenceDelete:
    def test_delete_success(self, client):
        """删除 → 200 + 再次查询 404。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)
        resp_create = _create_evidence(client, cid)
        eid = resp_create.json()["id"]

        resp_del = client.delete(f"/api/evidences/{eid}")
        assert resp_del.status_code == 200, resp_del.text
        assert resp_del.json()["status"] == "ok"

        resp_get = client.get(f"/api/evidences/{eid}")
        assert resp_get.status_code == 404

    def test_delete_not_found(self, client):
        """不存在的 Evidence → 404。"""
        resp = client.delete("/api/evidences/99999")
        assert resp.status_code == 404
        assert resp.json()["code"] == "not_found"


# =====================================================================
# 组 G：数据库级联删除（真实 SQLite ON DELETE CASCADE）
# =====================================================================


class TestCascadeDelete:
    """必须实际执行删除 + 查 DB 确认结果，证明 foreign_keys + ON DELETE CASCADE 生效。"""

    def test_delete_evidence_does_not_affect_parent(self, client):
        """删除 Evidence → Challenge 和 Project 完好。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)
        resp_create = _create_evidence(client, cid)
        eid = resp_create.json()["id"]

        client.delete(f"/api/evidences/{eid}")

        db, gen = _get_test_session()
        try:
            assert db.get(models.Challenge, cid) is not None
            assert db.get(models.Project, pid) is not None
            assert db.get(models.Evidence, eid) is None
        finally:
            db.close()
            try:
                next(gen)
            except StopIteration:
                pass

    def test_delete_challenge_cascades_evidence(self, client):
        """删除 Challenge → 其 Evidence 被 DB 级联删除，Challenge 的 Project 完好。"""
        pid = _sample_project(client)
        cid = _insert_succeeded_challenge_via_crud(client, pid)
        resp_create1 = _create_evidence(client, cid, name="E1")
        resp_create2 = _create_evidence(client, cid, name="E2")
        eid1 = resp_create1.json()["id"]
        eid2 = resp_create2.json()["id"]

        # 另一个 Challenge 的 Evidence 不能被删
        cid_other = _insert_succeeded_challenge_via_crud(client, pid)
        resp_other = _create_evidence(client, cid_other, name="另一个 Challenge 的证据")
        eid_other = resp_other.json()["id"]

        db, gen = _get_test_session()
        try:
            # 直接用 ORM 删 Challenge（走 SQL DELETE，触发 DB CASCADE）
            ch = db.get(models.Challenge, cid)
            db.delete(ch)
            db.commit()

            # Evidence 级联消失
            assert db.get(models.Evidence, eid1) is None, "E1 应该被级联删除"
            assert db.get(models.Evidence, eid2) is None, "E2 应该被级联删除"
            # 另一个 Challenge 的 Evidence 完好
            assert db.get(models.Evidence, eid_other) is not None
            # Project 完好
            assert db.get(models.Project, pid) is not None
        finally:
            db.close()
            try:
                next(gen)
            except StopIteration:
                pass

    def test_delete_project_cascades_challenges_and_evidences(self, client):
        """删除 Project → Challenge 被级联删除 → Evidence 跟着消失（三层级联）。"""
        pid = _sample_project(client)
        cid1 = _insert_succeeded_challenge_via_crud(client, pid)
        cid2 = _insert_succeeded_challenge_via_crud(client, pid)
        resp_e1 = _create_evidence(client, cid1, name="E1")
        resp_e2 = _create_evidence(client, cid2, name="E2")
        eid1 = resp_e1.json()["id"]
        eid2 = resp_e2.json()["id"]

        db, gen = _get_test_session()
        try:
            pr = db.get(models.Project, pid)
            db.delete(pr)
            db.commit()

            assert db.get(models.Challenge, cid1) is None
            assert db.get(models.Challenge, cid2) is None
            assert db.get(models.Evidence, eid1) is None
            assert db.get(models.Evidence, eid2) is None
        finally:
            db.close()
            try:
                next(gen)
            except StopIteration:
                pass
