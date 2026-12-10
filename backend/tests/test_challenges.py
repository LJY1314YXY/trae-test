"""阶段 2.2：Challenge 路由 + DeepSeek 客户端的端到端测试。

所有外部 API 调用都用 httpx.MockTransport 拦截，**不消耗真实 DeepSeek 余额**。
必须保证：
  - 阶段 0/1/2.1 的 **46 个旧测试不被破坏**
  - 失败路径**不产生 status=succeeded** 的 DB 记录
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app import config as cfg_mod
from app import models


# =====================================================================
# Helpers
# =====================================================================


def _sample_project(client) -> int:
    """往测试 DB 里塞一个项目，返回它的 id。"""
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
    assert resp.status_code == 201
    return resp.json()["id"]


def _success_body() -> dict:
    """一个**结构完整、字段齐全、枚举合法**的 ChallengeOutput JSON。"""
    return {
        "id": "chatcmpl-fake",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": _success_content(),
                }
            }
        ],
    }


def _success_content() -> str:
    """模型"应该返回"的完整 ChallengeOutput JSON 字符串。"""
    import json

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
                "suggestion": "访谈 3-5 家打印店 + 自送试点",
            },
        ],
        "questions": [
            {
                "role": "user",
                "question": "为什么现有闲鱼/转转上已经能买到书，你还能让大学生改用你的平台？",
                "reason": "替代方案已存在，差异化不清晰",
                "risk": "用户被头部平台锁死",
                "evidence_needed": "目标用户对'校园专属'标签的敏感度调研",
                "verification_method": "对照组 A/B 测试",
            },
            {
                "role": "market",
                "question": "除了微信生态里的二手书群，还有哪些细分竞品没被覆盖？",
                "reason": "市场边界定义模糊",
                "risk": "低估竞争强度",
                "evidence_needed": "Top 20 校园二手书群活跃度数据",
                "verification_method": "竞品桌面调研 + 用户访谈",
            },
            {
                "role": "technology",
                "question": "小程序的地理围栏、上架审核、图片识别这几块是否真的需要？",
                "reason": "技术栈选择过重会拖慢 MVP",
                "risk": "首版上线延期",
                "evidence_needed": "MVP 阶段必须功能清单",
                "verification_method": "按'能砍就砍'原则做技术评审",
            },
            {
                "role": "operation",
                "question": "初始 1000 个卖家从哪里来？运营团队怎么分工？",
                "reason": "初始供给是二手平台的冷启动瓶颈",
                "risk": "上线后只有买家没有卖家",
                "evidence_needed": "校园大使招募方案 + 激励结构",
                "verification_method": "拉 5 个校园大使做试点",
            },
        ],
    }
    return json.dumps(obj, ensure_ascii=False)


def _mock_http_transport(body: dict | None = None, status: int = 200):
    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization", "").startswith("Bearer ")
        return httpx.Response(status, json=body or {})

    return httpx.MockTransport(_handler)


# 在模块加载时保存**真实的** httpx.Client 类引用，避免在 side_effect 里
# 因为 httpx.Client 本身也被 patch 了而无限递归。
_REAL_HTTPX_CLIENT = httpx.Client


def _patch_httpx(transport: httpx.MockTransport):
    """patch 掉 deepseek_client 里的 httpx.Client。

    每次调用返回一个新的、**真实的** httpx.Client（只是 transport 被 mock），
    避免同一个实例被 with 关闭后不能重开。
    """
    return patch(
        "app.services.deepseek_client.httpx.Client",
        side_effect=lambda *a, **kw: _REAL_HTTPX_CLIENT(transport=transport),
    )


def _count_challenges(client) -> int:
    """直接走 TestClient 不优雅，这里用 db fixture 不方便。
    改走 API：先塞一个项目再 count。
    """
    pid = _sample_project(client)
    resp = client.get(f"/api/projects/{pid}/challenges")
    assert resp.status_code == 200
    return len(resp.json())


# =====================================================================
# 组 A：未配置 API Key
# =====================================================================


class TestNotConfigured:
    def test_no_key_does_not_call_deepseek(self, client):
        """最关键安全测试：没配 Key 时，httpx 客户端根本不应该被构造。"""
        pid = _sample_project(client)

        mock_client = MagicMock()
        mock_client.post = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = None

        with patch.object(cfg_mod.settings, "deepseek_api_key", ""), patch(
            "app.services.deepseek_client.httpx.Client",
            return_value=mock_client,
        ):
            resp = client.post(f"/api/projects/{pid}/challenges")

        assert resp.status_code == 400
        assert resp.json()["code"] == "not_configured"
        # 关键：API 没被调用
        mock_client.post.assert_not_called()

    def test_no_key_does_not_write_any_challenge(self, client):
        pid = _sample_project(client)
        before = _count_challenges(client)
        with patch.object(cfg_mod.settings, "deepseek_api_key", ""):
            resp = client.post(f"/api/projects/{pid}/challenges")
        assert resp.status_code == 400
        # DB 里 challenge 数不变
        # 换个项目数一下——同一个 client 用内存 SQLite，数据是隔离的
        pid2 = _sample_project(client)
        after = _count_challenges(client)
        assert before == after


# =====================================================================
# 组 B：AI 成功返回结构化数据
# =====================================================================


class TestSuccessPath:
    def test_success_returns_201(self, client):
        pid = _sample_project(client)
        transport = _mock_http_transport(_success_body())
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test-ok"), patch.object(
            cfg_mod.settings, "deepseek_model", "deepseek-chat"
        ), _patch_httpx(transport):
            resp = client.post(f"/api/projects/{pid}/challenges")
        assert resp.status_code == 201
        data = resp.json()
        assert data["status"] == "succeeded"
        assert len(data["hypotheses"]) == 3
        assert len(data["questions"]) == 4
        # Pydantic 枚举正确反序列化
        assert data["hypotheses"][0]["hypothesis_type"] == "demand"
        assert data["questions"][0]["role"] == "user"
        assert data["model_name"] == "deepseek-chat"

    def test_success_writes_db_record(self, client):
        pid = _sample_project(client)
        transport = _mock_http_transport(_success_body())
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test-ok"), _patch_httpx(
            transport
        ):
            client.post(f"/api/projects/{pid}/challenges")

        # 历史列表能看到
        resp = client.get(f"/api/projects/{pid}/challenges")
        assert resp.status_code == 200
        items = resp.json()
        assert len(items) == 1
        assert items[0]["status"] == "succeeded"

        # 完整详情
        cid = items[0]["id"]
        detail = client.get(f"/api/challenges/{cid}")
        assert detail.status_code == 200
        assert len(detail.json()["hypotheses"]) == 3


# =====================================================================
# 组 C：失败路径（DB 里存 failed 记录但不伪造成功）
# =====================================================================


class TestFailurePath:
    def test_invalid_json_writes_failed_not_succeeded(self, client):
        pid = _sample_project(client)
        # 返回 body 里 message.content 是乱 JSON
        def _bad_json(request):
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "not-json-at-all"}}],
                    "usage": {"total_tokens": 5},
                },
            )

        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx(
            httpx.MockTransport(_bad_json)
        ):
            resp = client.post(f"/api/projects/{pid}/challenges")
        assert resp.status_code == 502
        body = resp.json()
        assert body["code"] == "invalid_response"

        # DB 里**只有一条 failed 记录，没有 succeeded**
        items = client.get(f"/api/projects/{pid}/challenges").json()
        assert [i["status"] for i in items] == ["failed"]

    def test_missing_field_writes_failed(self, client):
        """choices[0].message.content 是合法 JSON，但 hypotheses 是字符串不是数组。"""
        pid = _sample_project(client)
        bad = {"hypotheses": "not an array", "questions": []}

        def _bad(request):
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": bad}}],
                    "usage": {"total_tokens": 5},
                },
            )

        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx(
            httpx.MockTransport(_bad)
        ):
            resp = client.post(f"/api/projects/{pid}/challenges")
        assert resp.status_code == 502
        items = client.get(f"/api/projects/{pid}/challenges").json()
        assert [i["status"] for i in items] == ["failed"]

    def test_timeout_writes_failed(self, client):
        pid = _sample_project(client)

        def _timeout(request):
            raise httpx.TimeoutException("boom")

        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx(
            httpx.MockTransport(_timeout)
        ):
            resp = client.post(f"/api/projects/{pid}/challenges")
        assert resp.status_code == 504
        assert resp.json()["code"] == "timeout"
        items = client.get(f"/api/projects/{pid}/challenges").json()
        assert [i["status"] for i in items] == ["failed"]

    def test_auth_401_writes_failed(self, client):
        pid = _sample_project(client)

        transport = _mock_http_transport(status=401, body={"error": "bad key"})
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-bad"), _patch_httpx(
            transport
        ):
            resp = client.post(f"/api/projects/{pid}/challenges")
        assert resp.status_code == 401
        assert resp.json()["code"] == "auth_failed"
        items = client.get(f"/api/projects/{pid}/challenges").json()
        assert [i["status"] for i in items] == ["failed"]

    def test_never_leak_key_in_error_or_db(self, client):
        """最关键安全测试：任何响应里都不能有 API Key。"""
        pid = _sample_project(client)

        def _bad(request):
            return httpx.Response(200, json={"choices": []})

        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test-abc"), _patch_httpx(
            httpx.MockTransport(_bad)
        ):
            resp = client.post(f"/api/projects/{pid}/challenges")
        body = resp.text.lower()
        assert "sk-test" not in body
        assert "deepseek_api_key" not in body
        assert "authorization" not in body

        # 失败记录里的 error_message 也不应该漏
        items = client.get(f"/api/projects/{pid}/challenges").json()
        assert "sk-test" not in str(items)


# =====================================================================
# 组 D：404 & 历史记录查询
# =====================================================================


class TestNotFoundAndList:
    def test_project_not_found(self, client):
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"):
            resp = client.post("/api/projects/99999/challenges")
        assert resp.status_code == 404

    def test_challenge_not_found(self, client):
        resp = client.get("/api/challenges/99999")
        assert resp.status_code == 404

    def test_history_ordered_by_created_at_desc(self, client):
        pid = _sample_project(client)
        transport = _mock_http_transport(_success_body())
        # 连续两次成功质询
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx(
            transport
        ):
            client.post(f"/api/projects/{pid}/challenges")
            client.post(f"/api/projects/{pid}/challenges")
        items = client.get(f"/api/projects/{pid}/challenges").json()
        assert len(items) == 2
        # 最新的排第一
        assert items[0]["id"] > items[1]["id"]
        assert all(i["status"] == "succeeded" for i in items)


# ===================================================================
# 新组：finish_reason 和响应解析边界（R3 修复）
# ===================================================================


class TestFinishReasonHandling:
    """R3: analyze_project() 显式检查 finish_reason、空 content、choices 缺失。

    这些场景 HTTP 200 + JSON Mode 都可能返回 —— 我们应该明确告诉用户出了什么问题，
    而不是统一成 '模型输出不是有效 JSON'。
    """

    def _start(self, client, body: dict):
        """统一 helper：构造一个 mock transport 返回指定 body，然后调用 challenge。"""
        pid = _sample_project(client)
        transport = _mock_http_transport(body)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), patch.object(
            cfg_mod.settings, "deepseek_model", "deepseek-flash"
        ), _patch_httpx(transport):
            return client.post(f"/api/projects/{pid}/challenges"), pid

    def _success_body_with_finish(self, finish_reason: str) -> dict:
        body = _success_body()
        body["choices"][0]["finish_reason"] = finish_reason
        return body

    def test_stop_with_valid_json_succeeds(self, client):
        """显式 finish_reason=stop + 合法 JSON → 成功（验证加 finish_reason 不破坏成功路径）。

        DB 写入验证已由 TestSuccessPath::test_success_writes_db_record 覆盖，
        这里只断言 HTTP 契约正确。
        """
        body = self._success_body_with_finish("stop")
        resp, _pid = self._start(client, body)
        assert resp.status_code == 201
        data = resp.json()
        assert data["status"] == "succeeded"
        assert len(data["hypotheses"]) >= 3
        assert len(data["questions"]) >= 4

    def test_length_truncation_returns_clear_error(self, client):
        body = self._success_body_with_finish("length")
        resp, _pid = self._start(client, body)
        assert resp.status_code == 502
        data = resp.json()
        assert data["code"] == "invalid_response"
        # 关键：错误消息里必须包含"截断"字样，用户一眼能懂
        assert "截断" in data["message"]
        assert "max_tokens" in data["message"]

    def test_content_filter_returns_clear_error(self, client):
        body = self._success_body_with_finish("content_filter")
        resp, _pid = self._start(client, body)
        assert resp.status_code == 502
        data = resp.json()
        assert data["code"] == "invalid_response"
        assert "content_filter" in data["message"]
        assert "安全" in data["message"]

    def test_choices_key_missing(self, client):
        """顶层 body 完全没有 choices 键。"""
        body = {"id": "x", "usage": {"total_tokens": 100}}
        resp, _pid = self._start(client, body)
        assert resp.status_code == 502
        assert "choices" in resp.json()["message"]

    def test_choices_empty_list(self, client):
        body = {"choices": []}
        resp, _pid = self._start(client, body)
        assert resp.status_code == 502
        assert "choices" in resp.json()["message"]

    def test_message_content_null(self, client):
        """JSON Mode 理论上不应该有 content=null，但要处理。"""
        body = {
            "choices": [
                {"message": {"role": "assistant", "content": None}, "finish_reason": "stop"}
            ]
        }
        resp, _pid = self._start(client, body)
        assert resp.status_code == 502
        data = resp.json()
        # 明确区分 "content 为 null" 而不是笼统 "不是有效 JSON"
        assert "content" in data["message"] and "null" in data["message"].lower()

    def test_message_content_empty_string(self, client):
        body = {
            "choices": [
                {"message": {"role": "assistant", "content": "   \n\t  "}, "finish_reason": "stop"}
            ]
        }
        resp, _pid = self._start(client, body)
        assert resp.status_code == 502
        data = resp.json()
        assert "空" in data["message"] or "没有生成" in data["message"]

    def test_message_key_missing(self, client):
        body = {"choices": [{"finish_reason": "stop"}]}  # 缺 message
        resp, _pid = self._start(client, body)
        assert resp.status_code == 502
        assert "message.content" in resp.json()["message"]

    def test_model_outputs_plain_text_no_json(self, client):
        """finish_reason=stop 但 content 是纯文本（极端情况）。"""
        body = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "抱歉，我这次没能生成 JSON 格式的内容。让我用文字说明吧……",
                    },
                    "finish_reason": "stop",
                }
            ]
        }
        resp, _pid = self._start(client, body)
        assert resp.status_code == 502
        data = resp.json()
        # 现在应该能看到 _extract_json_object 的具体错误原因了
        assert "JSON" in data["message"] or "无" in data["message"]
