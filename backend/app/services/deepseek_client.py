"""DeepSeek API 客户端。

职责：调 API → 分类异常 → 返回 Pydantic 校验过的结构。
API Key **绝对不会**出现在响应、日志、异常里。
"""

from __future__ import annotations

import json
import time
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from ..config import Settings, settings
from ..schemas import ChallengeOutput


# =====================================================================
# 响应结构（连接测试用）
# =====================================================================


class ConnectionTestResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "error"]
    message: str
    provider: str = "deepseek"
    model: str
    latency_ms: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


# =====================================================================
# 安全异常层级
# =====================================================================


class AIServiceError(Exception):
    """AI 服务层统一错误基类。"""

    def __init__(
        self, message: str, *, code: str = "unknown", http_status: int = 502
    ):
        self.message = message
        self.code = code
        self.http_status = http_status
        super().__init__(message)


class AINotConfiguredError(AIServiceError):
    def __init__(self):
        super().__init__(
            "API Key 未配置。请复制 backend/.env.example 为 backend/.env 后填入密钥。",
            code="not_configured",
            http_status=400,
        )


class AIHttpError(AIServiceError):
    """HTTP 非 2xx。

    构造时**可选**传入上游错误摘要（最多 200 字符），
    用于定位"模型名非法 / 参数冲突 / 余额不足"等具体原因。
    摘要会自动走安全脱敏（剔除 sk-/api_key/authorization 等关键词）。
    """

    def __init__(self, status_code: int, upstream_detail: str = ""):
        if status_code in (401, 403):
            msg, code = "API Key 无效或已失效", "auth_failed"
        elif status_code == 429:
            msg, code = "API 调用频率已达限制，请稍后重试", "rate_limited"
        elif status_code >= 500:
            msg, code = f"上游服务暂时不可用（HTTP {status_code}）", "upstream_error"
        else:
            msg, code = f"上游 API 返回异常（HTTP {status_code}）", "bad_gateway"

        if upstream_detail:
            cleaned = _redact_upstream_detail(upstream_detail)
            if cleaned:
                msg = f"{msg}。上游提示：{cleaned[:200]}"

        super().__init__(msg, code=code, http_status=502 if status_code >= 500 else status_code)


# ---------- 安全脱敏 ----------

_SENSITIVE_TOKENS = ("sk-", "api_key", "authorization", "bearer", "password", "traceback")


def _redact_upstream_detail(text: str) -> str:
    """上游错误体的安全脱敏。

    输入：DeepSeek 返回的 error.message / 截断后的 resp.text
    输出：敏感关键词（sk-/api_key/authorization/bearer/password/traceback）
          全小写替换成 [REDACTED]，其余原样保留。
          最多返回 200 字符（由调用方再次截断）。
    """
    if not text:
        return ""
    lowered = text.lower()
    out = text
    for tok in _SENSITIVE_TOKENS:
        idx = lowered.find(tok)
        while idx != -1:
            out = out[:idx] + "[REDACTED]" + out[idx + len(tok):]
            lowered = out.lower()
            idx = lowered.find(tok, idx + len("[REDACTED]"))
    return out.strip()


def _extract_upstream_error_detail(resp: "httpx.Response") -> str:
    """从上游 HTTP 非 2xx 响应中安全提取一个简短错误摘要。

    优先级：
      1. JSON body 的 error.message    ← 最有信息量
      2. JSON body 本身                ← 如 {"detail":"..."}
      3. 截断后的 resp.text            ← JSON 解析失败时的兜底
      4. 空字符串                      ← 真的没什么可提取
    所有路径最终都会被 AIHttpError.__init__ 再次走 redact + 200 字符截断。
    本函数不访问 resp.text 之外的任何内容（不打印/不记录 headers/request）。
    """
    try:
        body = resp.json()
    except Exception:
        # JSON 解析失败：用截断后的原始文本
        text = getattr(resp, "text", "") or ""
        return text[:200]

    if isinstance(body, dict):
        # 空 dict → 没什么可提取
        if not body:
            return ""
        err = body.get("error")
        if isinstance(err, dict):
            msg = err.get("message", "")
            code = err.get("code", "") or err.get("type", "")
            parts = [p for p in (msg, code) if p]
            return " / ".join(str(p) for p in parts)[:200]
        if isinstance(err, str) and err:
            return err[:200]
        detail = body.get("detail", "")
        if isinstance(detail, str) and detail:
            return detail[:200]
        # 其他有结构的 dict → 序列化但去掉空壳
        filtered = {k: v for k, v in body.items() if v not in (None, "", [], {})}
        if not filtered:
            return ""
        try:
            return json.dumps(filtered, ensure_ascii=False)[:200]
        except Exception:
            return ""

    # body 不是 dict（比如数组）
    try:
        return json.dumps(body, ensure_ascii=False)[:200]
    except Exception:
        return ""


# ---------- LLM 输出 JSON 提取 ----------


def _extract_json_object(text: str) -> str:
    """从 LLM 原始输出中**安全地**提取完整 JSON 对象/数组。

    处理：
      - 纯 JSON → 原样返回
      - Markdown 代码块 ```json ... ``` / ``` ... ``` → 剥去包裹
      - 前后夹带解释性文本 → 正确识别第一个完整根对象的起止位置
      - 字符串内部包含花括号（如 "content": "Hello {world}"）→ 不误伤
      - JSON 转义字符（\\, \\", \n, \t 等）→ 正确跳过
      - 嵌套对象、数组 → 基于深度计数器正确匹配

    返回：
      - 可以直接喂给 json.loads() 的干净字符串

    失败：
      - 任何无法提取完整 JSON 对象的情况都会 raise ValueError，
        由 analyze_project() 的 try/except 统一捕获成 AIResponseParseError。
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty model output")

    s = text.strip()

    # 1. 如果是纯 JSON（以 { 或 [ 开头），直接尝试 json.loads
    #    —— 快路径，绝大多数情况命中
    if s[0] in "{[":
        try:
            json.loads(s)
            return s
        except Exception:
            pass

    # 2. 剥离 Markdown 代码块
    #    LLM 常返回：
    #      ```json
    #      {...}
    #      ```
    #    或
    #      ```
    #      {...}
    #      ```
    if s.startswith("```"):
        lines = s.splitlines()
        if lines:
            lines = lines[1:]  # 去掉第一行（```json 或 ```）
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
        if s and s[0] in "{[":
            try:
                json.loads(s)
                return s
            except Exception:
                pass

    # 3. 字符级扫描器：找到**第一个完整的根 JSON 对象或数组**
    #
    #    关键设计：维护"是否在字符串内"状态，
    #    只有当 { / } / [ / ] 不在字符串里且未被转义时才计入深度。
    start = _find_first_root_open(s)
    if start is None:
        raise ValueError("no JSON object found in model output")

    end = _match_root_close(s, start)
    if end is None:
        raise ValueError("model output has unbalanced braces")

    candidate = s[start : end + 1]

    try:
        json.loads(candidate)
    except json.JSONDecodeError:
        # 验证一下是不是整个输出其实就是这个 candidate 但被我们截断错了
        raise ValueError("extracted substring is not valid JSON")

    return candidate


def _find_first_root_open(s: str) -> int | None:
    """找到 s 里**第一个不在字符串内的** { 或 [。"""
    i = 0
    n = len(s)
    in_string = False
    while i < n:
        c = s[i]
        if in_string:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_string = False
            i += 1
            continue
        else:
            if c == '"':
                in_string = True
                i += 1
                continue
            if c in "{[":
                return i
            i += 1
    return None


def _match_root_close(s: str, open_idx: int) -> int | None:
    """给定根 { 或 [ 的位置，找到其对应的闭合位置。

    正确处理：
      - 字符串内的花括号/方括号（不计深度）
      - 转义字符（不计入字符串状态切换）
      - 嵌套对象和数组
    """
    root_char = s[open_idx]
    close_char = "}" if root_char == "{" else "]"

    depth = 0
    in_string = False
    i = open_idx
    n = len(s)
    while i < n:
        c = s[i]
        if in_string:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                in_string = False
            i += 1
            continue

        # 不在字符串内
        if c == '"':
            in_string = True
            i += 1
            continue

        if c == root_char:
            depth += 1
        elif c == close_char:
            depth -= 1
            if depth == 0:
                return i

        i += 1

    return None  # 未找到匹配


class AITimeoutError(AIServiceError):
    def __init__(self):
        super().__init__(
            "请求超时，请检查网络或稍后重试", code="timeout", http_status=504
        )


class AINetworkError(AIServiceError):
    def __init__(self):
        super().__init__(
            "网络无法访问 DeepSeek API，请检查网络连接或稍后重试",
            code="network",
            http_status=502,
        )


class AIResponseParseError(AIServiceError):
    """模型返回了东西但无法解析为预期 JSON 结构。"""

    def __init__(self, reason: str):
        # 只给简要原因，不回显原始模型输出（可能很长，也可能含意外内容）
        brief = (reason or "返回内容无法解析").strip().splitlines()[0][:200]
        super().__init__(
            f"AI 返回内容无法解析为预期结构（{brief}）",
            code="invalid_response",
            http_status=502,
        )


# =====================================================================
# Client
# =====================================================================


class DeepSeekClient:
    """薄封装：调 API → 安全分类异常 → 返回 Pydantic 校验过的结构。"""

    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or settings

    # ---------- 通用 HTTP 调 ----------

    def _chat(self, messages: list[dict[str, Any]], *, max_tokens: int) -> dict[str, Any]:
        """发一次 chat completion，返回完整 JSON body。

        统一在此处理：
        - 未配置 API Key → 抛 AINotConfiguredError
        - httpx 超时/网络/HTTP 非 2xx → 映射到对应 AIServiceError 子类
        """
        if not self.cfg.is_deepseek_configured():
            raise AINotConfiguredError()

        url = f"{self.cfg.deepseek_base_url.rstrip('/')}/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.cfg.deepseek_api_key}"}

        payload = {
            "model": self.cfg.deepseek_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }

        try:
            with httpx.Client(timeout=self.cfg.deepseek_timeout) as client:
                resp = client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise AITimeoutError() from exc
        except httpx.RequestError as exc:
            raise AINetworkError() from exc

        if resp.status_code >= 400:
            upstream = _extract_upstream_error_detail(resp)
            raise AIHttpError(resp.status_code, upstream_detail=upstream)

        try:
            return resp.json()
        except ValueError as exc:
            raise AIResponseParseError("API 返回不是有效 JSON") from exc

    # ---------- 连接测试 ----------

    def test_connection(self) -> ConnectionTestResult:
        import time

        messages = [
            {"role": "system", "content": "You are a connectivity checker. Reply with a single json object only."},
            {"role": "user", "content": "Reply with json: {\"ok\": true}"},
        ]
        started = time.perf_counter()
        body = self._chat(messages, max_tokens=16)
        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        usage = body.get("usage") or {}
        return ConnectionTestResult(
            status="ok",
            message="连接 DeepSeek API 成功",
            provider="deepseek",
            model=self.cfg.deepseek_model,
            latency_ms=latency_ms,
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            total_tokens=usage.get("total_tokens"),
        )

    # ---------- Challenge 生成（阶段 2.2）----------

    def analyze_project(self, project: dict[str, str]) -> ChallengeOutput:
        """给定一个完整的 Project dict，返回经过 Pydantic 校验的 ChallengeOutput。

        流程：
          1. build_analysis_prompt(project) → system + user messages
          2. 调 _chat() 拿到原始 body
          3. 检查 choices[0].finish_reason — length / content_filter 特殊处理
          4. 抽取 choices[0].message.content（检查空值）
          5. _extract_json_object + json.loads
          6. ChallengeOutput.model_validate() — 失败 → AIResponseParseError

        任何异常都直接抛出（不 try/except 吞掉），
        由路由层决定是创建 succeeded 记录还是 failed 记录。
        """
        messages = _build_analysis_prompt(project)
        # max_tokens=4000：经验值，足够容纳完整 ChallengeOutput JSON
        # （3-12 条 hypotheses × 6 字段 + 4-12 条 questions × 6 字段，
        #  每条假设/质询约 200-300 字符）
        # 官方上限 deepseek-flash = 384K tokens，合法范围 1~393216。
        # 非思考模式默认 8K，我们保守提升到 4000。
        body = self._chat(messages, max_tokens=4000)

        # --- Step A: 检查 choices 结构 ---
        try:
            choices = body["choices"]
        except (KeyError, TypeError):
            raise AIResponseParseError("API 返回体缺少 choices 字段")
        if not isinstance(choices, list) or not choices:
            raise AIResponseParseError("API 返回体 choices 为空")

        choice = choices[0]

        # --- Step B: 检查 finish_reason —— 提前暴露截断/过滤 ---
        try:
            finish_reason = choice.get("finish_reason")
        except (AttributeError, TypeError):
            finish_reason = None

        if finish_reason == "length":
            raise AIResponseParseError(
                "模型输出被截断（达到 max_tokens=4000 上限）。"
                "请在 Prompt 中让模型生成更简洁的假设/质询，或增大 max_tokens"
            )
        if finish_reason == "content_filter":
            raise AIResponseParseError(
                "模型输出因内容安全策略被截断（content_filter）。"
                "请调整方案描述避免敏感词汇"
            )

        # --- Step C: 抽取 message.content ---
        try:
            message = choice["message"]
            content = message["content"]
        except (KeyError, TypeError):
            raise AIResponseParseError("API 返回体缺少 message.content")

        if content is None:
            raise AIResponseParseError("API 返回 content 为 null（JSON Mode 下不应出现）")

        if not isinstance(content, str):
            # 极少数情况下 content 可能已经是 dict/list —— 直接用
            parsed_direct: Any = content
        else:
            content = content.strip()
            if not content:
                raise AIResponseParseError("模型返回空字符串（没有生成任何内容）")

            # --- Step D: 提取 JSON + 解析 ---
            try:
                cleaned = _extract_json_object(content)
                parsed_direct = json.loads(cleaned)
            except ValueError as exc:
                # _extract_json_object 自己的错误消息里已经带了原因（如 unbalanced braces / empty model output）
                raise AIResponseParseError(f"JSON 提取失败：{exc}") from exc
            except json.JSONDecodeError as exc:
                raise AIResponseParseError("提取到的 JSON 不是有效 JSON") from exc

        parsed: Any = parsed_direct

        if not isinstance(parsed, dict):
            raise AIResponseParseError("模型输出顶层不是 object")

        # --- Step E: 严格 Schema 校验 ---
        try:
            return ChallengeOutput.model_validate(parsed)
        except ValidationError as exc:
            first_err = exc.errors()[0] if exc.errors() else {}
            loc = ".".join(str(x) for x in first_err.get("loc", ())) or "unknown"
            raise AIResponseParseError(f"结构校验失败：字段 {loc}") from exc


# =====================================================================
# Prompt 构建（独立函数，方便单元测试）
# =====================================================================


def _build_analysis_prompt(project: dict[str, str]) -> list[dict[str, Any]]:
    """固定写死的 Prompt，包含完整 JSON schema。

    project dict 应包含：project_name / background / target_users / problem /
    solution / alternatives / business_model / existing_evidence。
    """

    system_prompt = """你是一名严谨的创业方案评审者。
请对用户提供的创业方案做两件事：
1) 从方案文本中，以六个维度（demand / user / market / technology / cost / operation）拆解出关键假设。
2) 从四个视角（用户需求 / 市场竞争 / 技术实现 / 运营成本）对方案提出反向质询。

必须遵守：
- 输出必须是**合法 JSON**，不要 Markdown、不要解释性文字、不要代码块包裹。
- 每个 hypothesis 的 hypothesis_type 必须在给定的六种里选一个。
- 每个 hypothesis 的 evidence_level 必须是 sufficient / partial / missing 之一。
- 每个 question 的 role 必须在 user / market / technology / operation 四种里选一个。
- hypotheses 数组 3–12 条；questions 数组 4–12 条。**建议 hypotheses 4–6 条、questions 4 条，覆盖四个视角各一条**。
- **每个 hypothesis / question 的字段请简洁具体**：单行内容 50–120 字符，避免长篇论述或重复。
- 区分：用户明确提供的信息、基于文本的合理推断、尚未验证的假设。
- 不要编造市场规模、用户反馈、竞品数据等事实。
- 不要为了凑数量而生成空洞重复的假设/质询。"""

    schema_hint = json.dumps(
        {
            "hypotheses": [
                {
                    "content": "string — 假设内容",
                    "hypothesis_type": "demand|user|market|technology|cost|operation",
                    "why_needed": "string — 为什么需要验证这个假设",
                    "current_evidence": "string — 当前已有证据；若用户未提供则填 '用户未提供'",
                    "evidence_level": "sufficient|partial|missing",
                    "suggestion": "string — 建议验证方式",
                }
            ],
            "questions": [
                {
                    "role": "user|market|technology|operation",
                    "question": "string — 质询问题",
                    "reason": "string — 提出质疑的原因",
                    "risk": "string — 潜在风险",
                    "evidence_needed": "string — 需要补充的证据",
                    "verification_method": "string — 建议验证方法",
                }
            ],
        },
        ensure_ascii=False,
        indent=2,
    )

    user_prompt = (
        "请分析以下创业方案，并严格按给定的 JSON 结构输出。\n\n"
        f"项目名称：{project.get('project_name', '').strip()}\n\n"
        f"项目背景：{project.get('background', '').strip()}\n\n"
        f"目标用户：{project.get('target_users', '').strip()}\n\n"
        f"需要解决的问题：{project.get('problem', '').strip()}\n\n"
        f"核心解决方案：{project.get('solution', '').strip()}\n\n"
        f"现有替代方案：{project.get('alternatives', '').strip() or '（未填写）'}\n\n"
        f"商业模式或运营方式：{project.get('business_model', '').strip() or '（未填写）'}\n\n"
        f"当前已有的调研或证据：{project.get('existing_evidence', '').strip() or '（未填写）'}\n\n"
        "输出结构参考：\n" + schema_hint
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
