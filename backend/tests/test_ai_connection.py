"""DeepSeek 连接测试接口 + 安全语义测试。

所有对外 HTTP 调用全部用 unittest.mock 或 httpx.MockTransport 拦截，
不会消耗用户的 DeepSeek 余额。
"""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest


# ---------- 测试帮助 ----------


def _mock_ok() -> dict:
    """一个最小化的成功响应体。"""
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "deepseek-chat",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "pong"}}],
        "usage": {
            "prompt_tokens": 24,
            "completion_tokens": 4,
            "total_tokens": 28,
        },
    }


def _mock_http_transport(status: int, body: dict | None = None) -> httpx.MockTransport:
    """返回一个 httpx.MockTransport，捕获 post 并模拟指定状态码 + JSON body。"""

    def _handler(request: httpx.Request) -> httpx.Response:
        # 安全断言：确保 Authorization header 里的值不是空的（即配置了 key 才会走这里）
        auth = request.headers.get("Authorization", "")
        assert auth.startswith("Bearer ") and auth != "Bearer ", (
            "Authorization header 缺失或为空"
        )
        return httpx.Response(status, json=body or {})

    return httpx.MockTransport(_handler)


def _patch_httpx_client(transport: httpx.MockTransport):
    """返回一个 context manager，把 httpx.Client 全局替换成用 transport 的版本。

    需要 patch 的路径是 DeepSeekClient 所在的模块里 httpx 绑定的名字：
        deepseek_client.py 里有 `import httpx`，所以 patch target 是
        `app.services.deepseek_client.httpx.Client`
    """
    return patch(
        "app.services.deepseek_client.httpx.Client",
        return_value=httpx.Client(transport=transport),
    )


# ===================================================================
# 组 A：未配置 API Key 的处理（不需要 mock，真实路径）
# ===================================================================


class TestNotConfigured:
    """未配置 API Key 时的行为。"""

    def test_returns_400(self, client):
        # 保证此时 settings.deepseek_api_key 为空（测试环境不会 .env.example 注入）
        from app import config as cfg_mod

        with patch.object(cfg_mod.settings, "deepseek_api_key", ""):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 400
        data = resp.json()
        assert data["status"] == "error"
        assert data["code"] == "not_configured"
        assert "API Key 未配置" in data["message"]

    def test_no_key_in_response(self, client):
        """关键安全测试：响应里绝对不能出现任何 API Key 样式的字符串。"""
        from app import config as cfg_mod

        with patch.object(cfg_mod.settings, "deepseek_api_key", ""):
            resp = client.post("/api/ai/connection-test")
        body = resp.text
        assert "sk-" not in body.lower()
        assert "deepseek_api_key" not in body.lower()
        assert "your_" not in body.lower()


# ===================================================================
# 组 B：配置读取 & 默认值
# ===================================================================


class TestConfigLoading:
    """pydantic-settings 的加载与默认值。"""

    def test_defaults(self):
        from app.config import Settings

        s = Settings(
            _env_file=None,
            deepseek_api_key="",  # 清空 env_file 加载，只看默认值
        )
        assert s.deepseek_base_url == "https://api.deepseek.com"
        assert s.deepseek_model == "deepseek-flash"
        assert s.deepseek_timeout == 30.0

    def test_is_configured_false_when_empty(self):
        from app.config import Settings

        s = Settings(_env_file=None, deepseek_api_key="")
        assert s.is_deepseek_configured() is False

    def test_is_configured_false_on_placeholder(self):
        from app.config import Settings

        # 用户复制了 .env.example 但没改 key 的典型情况
        s = Settings(_env_file=None, deepseek_api_key="YOUR_DEEPSEEK_API_KEY_HERE")
        assert s.is_deepseek_configured() is False

    def test_is_configured_true(self):
        from app.config import Settings

        s = Settings(_env_file=None, deepseek_api_key="sk-xxxxxxxxxxxxxxxx")
        assert s.is_deepseek_configured() is True

    def test_repr_does_not_leak_key(self):
        from app.config import Settings

        s = Settings(_env_file=None, deepseek_api_key="sk-xxxxxxxxxxxxxxxx")
        r = repr(s)
        assert "sk-xxxx" not in r
        assert "***" in r


# ===================================================================
# 组 C：配置了 Key 的真实 HTTP 调用（用 httpx.MockTransport 拦截）
# ===================================================================


class TestConnectionWithKey:
    """配置了 API Key 后的各类响应。

    每个测试先 patch settings.is_deepseek_configured() 返回 True，
    再 patch httpx.Client 用 MockTransport 拦截网络请求。
    """

    def test_success(self, client):
        from app import config as cfg_mod

        transport = _mock_http_transport(200, _mock_ok())
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test-1"), patch.object(
            cfg_mod.settings, "deepseek_model", "deepseek-chat"
        ), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["provider"] == "deepseek"
        assert data["model"] == "deepseek-chat"
        assert data["prompt_tokens"] == 24
        assert data["completion_tokens"] == 4
        assert data["total_tokens"] == 28
        assert isinstance(data["latency_ms"], (int, float)) and data["latency_ms"] >= 0

    def test_success_no_key_in_response(self, client):
        """成功路径也不能把 API Key 回显到响应。"""
        from app import config as cfg_mod

        transport = _mock_http_transport(200, _mock_ok())
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test-2"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        body = resp.text.lower()
        assert "sk-test" not in body
        assert "deepseek_api_key" not in body

    def test_auth_failure_401(self, client):
        from app import config as cfg_mod

        transport = _mock_http_transport(401, {"error": {"message": "Invalid API key"}})
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-bad"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 401
        data = resp.json()
        assert data["status"] == "error"
        assert data["code"] == "auth_failed"
        assert "API Key" in data["message"] or "无效" in data["message"]

    def test_rate_limit_429(self, client):
        from app import config as cfg_mod

        transport = _mock_http_transport(429)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code in (429, 502)
        data = resp.json()
        assert data["code"] == "rate_limited"

    def test_upstream_500(self, client):
        from app import config as cfg_mod

        transport = _mock_http_transport(500)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 502
        data = resp.json()
        assert data["status"] == "error"
        assert data["code"] == "upstream_error"

    def test_timeout(self, client):
        """httpx.TimeoutException → 504 + code=timeout。"""
        from app import config as cfg_mod

        def _boom_timeout(request: httpx.Request) -> httpx.Response:
            raise httpx.TimeoutException("too slow")

        transport = httpx.MockTransport(_boom_timeout)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 504
        data = resp.json()
        assert data["code"] == "timeout"
        # 错误消息里也不能包含 traceback 或内部细节
        assert "too slow" not in resp.text.lower()

    def test_network_error(self, client):
        """httpx.ConnectError → 502 + code=network。"""
        from app import config as cfg_mod

        def _boom_conn(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("dns not found")

        transport = httpx.MockTransport(_boom_conn)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 502
        data = resp.json()
        assert data["code"] == "network"
        # 错误消息里不能回显内部 DNS 细节
        assert "dns" not in resp.text.lower()


# ===================================================================
# 组 D：阶段 1 接口不被破坏（回归冒烟）
# ===================================================================


class TestStage1Unchanged:
    """引入 AI 模块后，阶段 1 项目 CRUD 必须仍然正常。"""

    def test_project_list_works(self, client):
        resp = client.get("/api/projects")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_health_unchanged(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["service"] == "inno-verify"

    def test_health_has_updated_version(self, client):
        resp = client.get("/health")
        assert resp.json()["version"] == "0.2.2"


# ===================================================================
# 组 E：AIHttpError 上游错误体提取（安全摘要 + 脱敏）
# ===================================================================


class TestUpstreamErrorDetail:
    """HTTP 非 2xx 时，必须把上游返回的 error.message 取进响应，方便定位。"""

    def test_http_400_extracts_upstream_error_message(self, client):
        """400 + DeepSeek 风格 error.message → 出现在 message 里。"""
        from app import config as cfg_mod

        body = {
            "error": {
                "message": "invalid model name: deepseek-flash does not support thinking mode with response_format json_object",
                "type": "invalid_request_error",
                "code": "invalid_model",
            }
        }
        transport = _mock_http_transport(400, body)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 400
        data = resp.json()
        assert data["code"] == "bad_gateway"
        # 上游 error.message 被拼进 message
        assert "上游提示" in data["message"]
        assert "invalid model name" in data["message"]
        assert "deepseek-flash" in data["message"]
        # 上游 code 也一并提取（message / code 用 " / " 连接）
        assert "invalid_model" in data["message"]

    def test_http_400_error_body_json_error_code(self, client):
        """error.message 里只带 code 也能显示。"""
        from app import config as cfg_mod

        body = {"error": {"message": "", "code": "model_not_found"}}
        transport = _mock_http_transport(400, body)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 400
        assert "model_not_found" in resp.json()["message"]

    def test_http_400_error_string_style(self, client):
        """有些上游返回 {"error": "纯字符串"}。"""
        from app import config as cfg_mod

        body = {"error": "余额不足请充值"}
        transport = _mock_http_transport(400, body)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 400
        assert "余额不足请充值" in resp.json()["message"]

    def test_http_400_fastapi_detail_style(self, client):
        """有些端点返回 {"detail": "..."}。"""
        from app import config as cfg_mod

        body = {"detail": "max_tokens 超过模型支持的上限"}
        transport = _mock_http_transport(400, body)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 400
        assert "max_tokens" in resp.json()["message"]

    def test_http_400_non_json_body_fallback_to_text(self, client):
        """resp.json() 失败时用 resp.text 截断。"""
        from app import config as cfg_mod

        def _bad_text(request: httpx.Request) -> httpx.Response:
            return httpx.Response(400, content=b"Not a JSON at all -- HTML 500 page fragment", headers={"content-type": "text/html"})

        transport = httpx.MockTransport(_bad_text)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 400
        assert "上游提示" in resp.json()["message"]
        assert "Not a JSON" in resp.json()["message"]

    def test_http_400_redact_sensitive_tokens_in_upstream(self, client):
        """上游错误体里故意含 sk- / api_key / authorization 等 → 必须脱敏。"""
        from app import config as cfg_mod

        body = {
            "error": {
                "message": "Invalid API key sk-00000000000000000000000000000000, please check authorization header",
                "code": "auth_failed",
            }
        }
        transport = _mock_http_transport(400, body)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        msg = resp.json()["message"]
        # sk- 必须被替换
        assert "sk-0" not in msg
        assert "sk-" not in msg
        assert "[REDACTED]" in msg
        # authorization 必须被替换
        assert "authorization" not in msg.lower()
        # 但其余有效信息仍保留
        assert "Invalid API key" in msg

    def test_http_400_empty_body_no_upstream_suffix(self, client):
        """上游返回空 JSON {} → message 里没有"上游提示"后缀。"""
        from app import config as cfg_mod

        transport = _mock_http_transport(400, {})
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        data = resp.json()
        assert resp.status_code == 400
        assert "上游提示" not in data["message"]

    def test_existing_401_test_still_has_upstream(self, client):
        """修改前 test_auth_failure_401 已断言 'API Key' 在 message 里，
        现在应该**额外**能看到上游 message 'Invalid API key'。"""
        from app import config as cfg_mod

        transport = _mock_http_transport(401, {"error": {"message": "Invalid API key"}})
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-bad"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        assert resp.status_code == 401
        data = resp.json()
        assert "API Key" in data["message"] or "无效" in data["message"]
        assert "Invalid API key" in data["message"]
        assert "上游提示" in data["message"]

    def test_upstream_detail_truncated_to_200(self, client):
        """超长 message 被截断。"""
        from app import config as cfg_mod

        long_msg = "x" * 500
        body = {"error": {"message": long_msg}}
        transport = _mock_http_transport(400, body)
        with patch.object(cfg_mod.settings, "deepseek_api_key", "sk-test"), _patch_httpx_client(transport):
            resp = client.post("/api/ai/connection-test")
        msg = resp.json()["message"]
        # 完整 message（带前缀）不应超过 ~260 字符
        assert len(msg) < 300


# ===================================================================
# 组 F：_extract_json_object — LLM 输出 JSON 提取能力
# ===================================================================


class TestExtractJsonObject:
    """纯函数单元测试，直接 import 不需要 MockTransport。"""

    @staticmethod
    def _f(text: str) -> str:
        from app.services.deepseek_client import _extract_json_object

        return _extract_json_object(text)

    # --- 成功路径 ---

    def test_pure_json_passthrough(self):
        plain = '{"hypotheses":[{"content":"x"}]}'
        assert self._f(plain) == plain

    def test_markdown_json_fence(self):
        fenced = "```json\n{\"hypotheses\":[{\"content\":\"x\"}]}\n```"
        result = self._f(fenced)
        assert '"hypotheses"' in result
        assert result.endswith("}")

    def test_markdown_plain_fence(self):
        fenced = "```\n{\"hypotheses\":[{\"content\":\"x\"}]}\n```"
        result = self._f(fenced)
        assert '"hypotheses"' in result

    def test_explanatory_text_before_json(self):
        """AI 前置介绍段落 + 核心 JSON。"""
        raw = (
            "好的，我已经分析了您的创业方案。"
            "以下是对假设的拆解和反向质询：\n\n"
            "{\"hypotheses\":[{\"content\":\"x\"}],\"questions\":[]}"
        )
        result = self._f(raw)
        assert result.startswith("{")
        assert result.endswith("}")
        import json

        parsed = json.loads(result)
        assert "hypotheses" in parsed

    def test_explanatory_text_after_json(self):
        raw = (
            "{\"hypotheses\":[{\"content\":\"x\"}],\"questions\":[]}"
            "\n\n希望这个分析对您有帮助！"
        )
        result = self._f(raw)
        assert result.startswith("{")
        assert result.endswith("}")
        import json

        parsed = json.loads(result)
        assert "hypotheses" in parsed

    def test_json_string_value_contains_braces(self):
        """字符串内包含花括号 —— 扫描器不能误判。"""
        raw = (
            '{\n'
            '  "hypotheses": [{\n'
            '    "content": "使用 React {version} 框架",\n'
            '    "hypothesis_type": "technology"\n'
            '  }]\n'
            '}'
        )
        result = self._f(raw)
        import json

        parsed = json.loads(result)
        assert len(parsed["hypotheses"]) == 1
        # 字符串里的 {version} 完整保留
        assert "{version}" in parsed["hypotheses"][0]["content"]

    def test_json_nested_objects(self):
        """嵌套对象 + 嵌套数组 —— 深度计数器必须正确。"""
        raw = (
            '{\n'
            '  "hypotheses": [\n'
            '    {\n'
            '      "content": "nested",\n'
            '      "hypothesis_type": "demand",\n'
            '      "meta": {"tags": ["a", "b"], "score": {"min": 0}}\n'
            '    }\n'
            '  ]\n'
            '}'
        )
        result = self._f(raw)
        import json

        parsed = json.loads(result)
        assert parsed["hypotheses"][0]["meta"]["tags"][1] == "b"
        assert parsed["hypotheses"][0]["meta"]["score"]["min"] == 0

    def test_json_escaped_quotes_in_string(self):
        """字符串里有转义引号 —— 扫描器必须跳过。"""
        raw = (
            '{"hypotheses":[{"content":"她说 \\"这是 JSON\\"",'
            '"hypothesis_type":"user"}]}'
        )
        result = self._f(raw)
        import json

        parsed = json.loads(result)
        assert parsed["hypotheses"][0]["content"] == '她说 "这是 JSON"'

    def test_json_escaped_backslash(self):
        raw = '{"hypotheses":[{"content":"C:\\\\Users\\\\Y","hypothesis_type":"cost"}]}'
        result = self._f(raw)
        import json

        parsed = json.loads(result)
        assert parsed["hypotheses"][0]["content"] == "C:\\Users\\Y"

    def test_top_level_array(self):
        """虽然 ChallengeOutput 要求顶层 object，但提取器本身应该支持数组。"""
        raw = "[{\"name\":\"a\"},{\"name\":\"b\"}]"
        assert self._f(raw) == raw

    def test_array_wrapped_with_text(self):
        raw = "Here are the results:\n[{\"name\":\"a\"}]"
        result = self._f(raw)
        import json

        assert json.loads(result) == [{"name": "a"}]

    # --- 失败路径 ---

    def test_no_json_at_all_raises(self):
        import pytest

        with pytest.raises(ValueError):
            self._f("抱歉，我是文本模型，不会生成 JSON")

    def test_empty_string_raises(self):
        import pytest

        with pytest.raises(ValueError):
            self._f("")

    def test_whitespace_only_raises(self):
        import pytest

        with pytest.raises(ValueError):
            self._f("   \n\t  ")

    def test_dangling_open_brace_raises(self):
        """只有 { 没有匹配 } —— 扫描器找不到闭合。"""
        import pytest

        with pytest.raises(ValueError):
            self._f("{\n  \"hypotheses\": [{")

    def test_truncated_json_raises(self):
        """截断的 JSON —— 提取出来是无效 JSON，json.loads 会失败。"""
        import pytest

        with pytest.raises(ValueError):
            self._f('{"hypotheses":[{"content":"x","hypothesis_type":"demand"')

    def test_pseudo_json_with_unquoted_key_raises(self):
        """LLM 有时会输出 key 不带引号的伪 JSON。"""
        import pytest

        with pytest.raises(ValueError):
            self._f('{hypotheses: [{content: "x"}]}')

    def test_single_brace_in_text_only_raises(self):
        """文本里有单独一个 { 但不是 JSON —— 扫描器会找到它，
        但找不到匹配的 }，或者提取出来的子串不是有效 JSON。"""
        import pytest

        with pytest.raises(ValueError):
            self._f("Hello {world} is not JSON at all")
