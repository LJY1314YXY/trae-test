"""DeepSeek API 客户端。

职责：调 API → 分类异常 → 返回 Pydantic 校验过的结构。
API Key **绝对不会**出现在响应、日志、异常里。
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from ..config import Settings, settings
from ..schemas import (
    ChallengeAIDiagnosisOutput,
    ChallengeOutput,
    EvidenceEvaluationAIOutput,
    EvidenceEvaluationInput,
)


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

    def _chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int,
        thinking_disabled: bool = False,
    ) -> dict[str, Any]:
        """发一次 chat completion，返回完整 JSON body。

        统一在此处理：
        - 未配置 API Key → 抛 AINotConfiguredError
        - httpx 超时/网络/HTTP 非 2xx → 映射到对应 AIServiceError 子类

        thinking_disabled:
          True  → 在 payload 顶层加 {"thinking": {"type": "disabled"}}，
                  禁止 deepseek-flash 等支持思考模式的模型先写思维链再写 content，
                  避免 reasoning_content 先耗尽 max_tokens 导致 JSON 截断。
                  仅由 Phase B Challenge AI 诊断调用方传 True；
                  Phase A 的 analyze_project / evaluate_evidence 以及连接测试均走默认 False，
                  不改变其现有行为。
        """
        if not self.cfg.is_deepseek_configured():
            raise AINotConfiguredError()

        url = f"{self.cfg.deepseek_base_url.rstrip('/')}/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.cfg.deepseek_api_key}"}

        payload: dict[str, Any] = {
            "model": self.cfg.deepseek_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        if thinking_disabled:
            payload["thinking"] = {"type": "disabled"}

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

    # ---------- Evidence Evaluation（Phase 1 Step 2.1）----------

    def evaluate_evidence(
        self, input_data: EvidenceEvaluationInput
    ) -> EvidenceEvaluationAIOutput:
        """给定一条假设 + 一条证据，返回 AI 对其关联方向的结构化分析。

        流程与 analyze_project() 完全相同（同一套 _chat + JSON 提取 + Pydantic 校验），
        只是 Prompt 独立、Schema 独立。
        max_tokens=800 —— evaluation JSON 远小于 challenge output。

        **不写入 DB** —— 由调用方（Step 2.2 CRUD）决定如何持久化。
        """
        messages = _build_evaluation_prompt(input_data)
        body = self._chat(messages, max_tokens=800, thinking_disabled=True)

        # --- Step A: choices ---
        try:
            choices = body["choices"]
        except (KeyError, TypeError):
            raise AIResponseParseError("API 返回体缺少 choices 字段")
        if not isinstance(choices, list) or not choices:
            raise AIResponseParseError("API 返回体 choices 为空")

        choice = choices[0]

        # --- Step B: finish_reason ---
        try:
            finish_reason = choice.get("finish_reason")
        except (AttributeError, TypeError):
            finish_reason = None

        if finish_reason == "length":
            raise AIResponseParseError(
                "模型输出被截断（达到 max_tokens=800 上限）。"
                "请在 Prompt 中让模型生成更简洁的评价"
            )
        if finish_reason == "content_filter":
            raise AIResponseParseError(
                "模型输出因内容安全策略被截断（content_filter）"
            )

        # --- Step C: message.content ---
        try:
            message = choice["message"]
            content = message["content"]
        except (KeyError, TypeError):
            raise AIResponseParseError("API 返回体缺少 message.content")

        if content is None:
            raise AIResponseParseError("API 返回 content 为 null")

        if not isinstance(content, str):
            parsed_direct: Any = content
        else:
            content = content.strip()
            if not content:
                raise AIResponseParseError("模型返回空字符串")

            # --- Step D: JSON 提取 ---
            try:
                cleaned = _extract_json_object(content)
                parsed_direct = json.loads(cleaned)
            except ValueError as exc:
                raise AIResponseParseError(f"JSON 提取失败：{exc}") from exc
            except json.JSONDecodeError as exc:
                raise AIResponseParseError("提取到的 JSON 不是有效 JSON") from exc

        parsed: Any = parsed_direct
        if not isinstance(parsed, dict):
            raise AIResponseParseError("模型输出顶层不是 object")

        # --- Step E: EvidenceEvaluationAIOutput 校验 ---
        try:
            return EvidenceEvaluationAIOutput.model_validate(parsed)
        except ValidationError as exc:
            first_err = exc.errors()[0] if exc.errors() else {}
            loc = ".".join(str(x) for x in first_err.get("loc", ())) or "unknown"
            raise AIResponseParseError(f"结构校验失败：字段 {loc}") from exc

    # ---------- Prompt Hash helper ----------

    @staticmethod
    def compute_prompt_hash(messages: list[dict[str, Any]]) -> str:
        """对 messages 列表做稳定 hash，用于 current_ai_prompt_hash 去重。

        返回 16 位小写 hex（SHA-256 前 8 字节）。
        同一 Prompt 文本 → 同一 hash；任一 token 改动 → hash 变动。
        """
        blob = json.dumps(messages, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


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


def _build_evaluation_prompt(
    data: EvidenceEvaluationInput,
) -> list[dict[str, Any]]:
    """evaluate_evidence() 的固定 Prompt。

    核心设计原则：
      - 严格区分 Evidence 核验状态（verification_status）与 AI 评价方向（direction）
        * verification_status 是上游（用户/第三方）对证据本身可靠性的判断
        * direction 是 AI 对"证据内容 vs 假设内容"的关系判断
        * **严禁** 把 status=verified 等同 support，或把 status=not_passed 等同 contradict
      - neutral 表示证据与假设**没有实质关联**
      - uncertain 表示证据**相关但方向无法可靠判断**（信息不足、相互矛盾等）
      - confidence 是 AI 对"自己 direction 判断的把握程度"，**不是**假设成立概率
      - reasoning 中必须区分：事实（来自证据原文）、AI 解释、AI 推测
      - 证据材料不足时，不得强行 support / contradict，必须选 uncertain 或 neutral
    """

    system_prompt = """你是一名严谨的证据-假设关联分析专家。
给定一条**创业假设**和一条**证据材料**，请判断该证据与该假设之间的关联方向。

## 核心概念区分（必须理解后再分析）

1. **证据核验状态（verification_status）≠ 评价方向（direction）**
   - verification_status 描述证据本身的可靠性（pending / in_progress / verified / not_passed），这是**上游（用户或第三方）对证据质量的独立判断**。
   - direction 描述证据**内容**与假设**内容**的关系。即使一条证据被标记为 verified（核验通过），它的内容也可能与假设无关（neutral）或方向相反（contradict）。
   - **严禁** 看到 verification_status=verified 就自动选 support；看到 verification_status=not_passed 就自动选 contradict。

2. **四个方向的精确语义**
   - support：证据的内容**直接或间接**支持假设所主张的方向。
   - contradict：证据的内容**直接或间接**与假设主张的方向相反。
   - neutral：证据和假设**没有实质关联**（证据讨论的是完全不同的主题）。
   - uncertain：证据**与假设相关**，但信息不足、互相矛盾、或无法可靠判断方向。

3. **confidence 是什么**
   - confidence 表示**你对自己 direction 判断的把握程度**（0–1）。
   - 它**不是**假设本身成立的概率，也不是证据的可靠性评分。
   - 选 neutral 时 confidence 可以较高（因为"确实无关"很明确）；
     选 uncertain 时 confidence 通常较低（因为"确实拿不准"）。

4. **reasoning 的分层要求**
   - 请在 reasoning 中**明确区分**三类内容：
     (a)【事实】：证据原文直接表述的信息。
     (b)【解释】：你基于事实做出的合理解读或归因。
     (c)【推测】：你的推测性判断（必须标注"推测"）。
   - 不得编造调查结果、样本数量、数据或来源。

5. **证据不足时的行为**
   - 证据摘要为空或信息量极少时：
     * 如果证据与假设主题完全不同 → neutral
     * 如果证据与假设主题相关但内容不足以判断方向 → uncertain
   - **不得**为了看起来"专业"而强行给出 support / contradict。"""

    schema_hint = json.dumps(
        {
            "direction": "support|contradict|neutral|uncertain",
            "confidence": "0.0–1.0 的浮点数",
            "reasoning": "string — 分层说明事实/解释/推测",
            "key_points": ["string — 证据中支撑你判断的具体信息点"],
            "limitations": ["string — 证据本身的局限性（样本量小、来源单一等）"],
            "alternative_explanations": ["string — 对证据内容可能的其他解释方向；无法判断时填 []"],
            "suggested_followups": ["string — 建议进一步核查的问题；无需时填 []"],
        },
        ensure_ascii=False,
        indent=2,
    )

    hypothesis_section = (
        f"假设内容：{data.hypothesis_content.strip()}\n"
        f"假设类型：{data.hypothesis_type or '（未提供）'}"
    )

    evidence_lines = [
        f"证据类型：{data.evidence_type or '（未提供）'}",
        f"证据来源：{data.source or '（未提供）'}",
        f"证据核验状态：{data.verification_status or '（未提供）'}",
        f"证据摘要：{data.evidence_summary.strip() if data.evidence_summary else '（未提供）'}",
    ]
    evidence_section = "\n".join(evidence_lines)

    user_prompt = (
        "请分析以下假设与证据的关联方向，并严格按给定 JSON 结构输出。\n\n"
        "===== 假设 =====\n" + hypothesis_section + "\n\n"
        "===== 证据 =====\n" + evidence_section + "\n\n"
        "===== 输出要求 =====\n"
        "- direction 必须是 support / contradict / neutral / uncertain 四选一\n"
        "- confidence 必须是 0.0 到 1.0 之间的浮点数\n"
        "- **特别提醒**：证据核验状态 ≠ 评价方向。"
        "verification_status 只描述证据本身可靠性，"
        "direction 描述证据内容 vs 假设内容的方向关系。两者独立判断。\n"
        "- 如果证据与假设主题无关 → neutral；"
        "如果证据相关但信息不足 → uncertain；**不得强行 support 或 contradict**\n"
        "- 输出必须是**合法 JSON**，不要 Markdown、不要解释性文字\n\n"
        "输出结构参考：\n" + schema_hint
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


# =====================================================================
# S3 Phase B：AI 辅助诊断 Prompt + 主调用
# =====================================================================


def _build_diagnosis_prompt(input_dict: dict[str, Any]) -> list[dict[str, Any]]:
    """Phase B 诊断专用 Prompt（独立于 Phase A Prompt）。

    严格遵守产品决策：D2/D3/D6 + X1-X4 + C1/C2/C3。
    """

    system_prompt = """你是一名严谨的创业假设诊断专家。请对给定 Challenge 的假设、证据和评价做三项诊断：证据缺口、证据矛盾、下一步建议。

核心约束（必须遵守）：

【关于 AI 建议与正式评价的区分】
- ai_suggested 桶里的 Evaluation 是 AI 建议，用户**尚未确认**。这些 AI 建议可以用于判断"缺口类型 = ai_suggested_only"和"建议类型 = confirm_ai_suggestion"，但**绝对不能当作正式评价方向**来判断矛盾。
- user_confirmed 桶里的 Evaluation 是用户正式评价，**只有这桶才能用于方向冲突和内容矛盾判断**。

【整体 Evidence 语义（关键！）】
- evidences_by_hypothesis 里的 "overall" key 代表 Challenge **全局证据**，不属于任何具体 Hypothesis。
- 整体 Evidence 不归属于 H0、H1、H2... 任何一条假设。**绝对不能把它用于支持或反驳某条具体假设**。
- AI 可以识别整体 Evidence 自身的缺口（例如整体证据尚未验证完），但这些缺口属于顶层 overall_gaps，不要混入 gaps 数组。
- 不要根据 Evidence 的 verified 状态直接推断其内容具有真实证明力。

【矛盾识别规则（三类矛盾）】
- direction_conflict（方向冲突候选）：同一条 Hypothesis 下存在至少 1 条 support 且 1 条 contradict 的 user_confirmed Evaluation。这是"硬冲突"。
- reasoning_conflict（内容矛盾候选）：同一条 Hypothesis 下两条 user_confirmed Evaluation 的 user_reasoning 存在语义冲突（方向可以相同或相反），例如一条说"60岁以上用户是核心"，另一条说"目标用户是18-30岁"。
- source_conflict（来源矛盾候选）：同一条 Hypothesis 下两条 user_confirmed Evaluation 方向相同或相反，但 Evidence 来源可信度显著不同（例如"5份深度访谈" vs "单页竞品描述"）。

每条矛盾必须在 ai_judgment 字段明确判断：这是"真矛盾"还是"适用范围不同 / 样本不同 / 时间不同"。

【缺口类型（硬规则 + AI 综合判断）】
- no_evidence：该 Hypothesis 完全没有关联 Evidence
- evidence_not_started / evidence_in_progress / evidence_not_passed / evidence_unverified：Evidence 四种状态分别分析
- no_formal_evaluation：Evidence 已核验但无 user_confirmed Evaluation
- ai_suggested_only：只有 ai_suggested Evaluation，没有 user_confirmed
- pending_evaluation：只有 linked Evaluation（Evidence 已关联但无评价）
- single_evidence：只有 1 条 Evidence 支持，缺少交叉验证（AI 判断）
- quality_insufficient：AI 判断证据质量不足（summary 过短、source 可信度低等）

【建议生成规则】
- 建议必须**低成本、可执行**，禁止"做全国调研""上市后看数据"等泛化建议
- 每条建议必须追溯来源：related_gap_idx / related_contradiction_idx / related_evidence_ids
- 建议就是建议，**绝对不能**自动创建 Evaluation、修改 Hypothesis 状态、修改任何正式业务数据

【输出紧凑性（重要！max_tokens 预算有限）】
- gaps：每条 Hypothesis 最多 3 条 gap；reason ≤ 30 字
- contradictions：同 Hypothesis 最多 2 条；ai_judgment ≤ 50 字
- suggestions：总数 ≤ 6 条；description ≤ 80 字；每条必须有明确 related_* 追溯
- 不要输出任何"过渡性文字"、不要 JSON 里加 comment 字段、不要冗余 reason 重复 hypothesis_content

【输出字段契约（必须严格遵守！Schema extra=forbid，少一个字段整条都不过）】

gaps 数组：每条 object 必须包含以下字段（7 个）——
  gap_type: str               # 10 种 Literal 之一：no_evidence / evidence_not_started / evidence_in_progress / evidence_not_passed / evidence_unverified / no_formal_evaluation / ai_suggested_only / pending_evaluation / single_evidence / quality_insufficient
  hypothesis_idx: int         # 对应 hypotheses 数组里的 idx（整数，0-based）
  hypothesis_content: str      # 该假设的完整文本内容（必须填写，不要省略！hypothesis_idx 已可追溯但此字段为必填）
  severity: str               # Literal: high / medium / low
  reason: str                 # 简短原因（可空）
  related_evidence_ids: int[] # 相关证据 ID 列表（可空数组）
  related_evaluation_ids: int[] # 相关评价 ID 列表（可空数组）

contradictions 数组：每条 object 必须包含以下字段（12 个）——
  contradiction_type: str     # Literal: direction_conflict / reasoning_conflict / source_conflict
  hypothesis_idx: int
  hypothesis_content: str     # 该假设完整文本（必须填写）
  evidence_a_id: int
  evidence_a_title: str | null
  evidence_a_direction: str | null   # Literal: support / contradict / neutral / uncertain
  evidence_a_reasoning: str | null
  evidence_b_id: int
  evidence_b_title: str | null
  evidence_b_direction: str | null
  evidence_b_reasoning: str | null
  ai_judgment: str            # 简短判断（可空）

suggestions 数组：每条 object 必须包含以下字段（10 个）——
  priority: str               # Literal: high / medium / low
  suggestion_type: str        # Literal: add_evidence / cross_validate / confirm_ai_suggestion / check_evidence_quality / address_gap / address_contradiction / other
  target_hypothesis_idx: int
  target_hypothesis_content: str   # 目标假设完整文本（必须填写！）
  related_gap_idx: int | null
  related_contradiction_idx: int | null
  related_evidence_ids: int[]
  related_evaluation_ids: int[]
  description: str            # 建议具体内容
  ai_judgment: str            # 简短说明（可空，但建议填写）

顶层结构（必须）：
{
  "gaps": [ /* EvidenceGapItem */ ],
  "contradictions": [ /* EvidenceContradictionItem */ ],
  "suggestions": [ /* ActionSuggestionItem */ ]
}

【绝对禁止】输出 schema 里没定义的额外字段（extra=forbid），例如 content、text、title、comment、metadata、reasoning_detail 等。字段名必须与上述完全一致。

【general 约束】
- 输出必须是**合法 JSON**，不要 Markdown、不要解释性文字、不要代码块包裹
- withdrawn Hypothesis 和软删除 Evidence 已从输入中排除，不要再基于缺失数据判断
- 任何判断必须追溯 hypothesis_idx + evidence_id + evaluation_id（如有）
- contradictions 和 suggestions 可以是空数组（没有矛盾就 contradictions=[]）
- 方向冲突只看 user_confirmed 桶，ai_suggested 桶不参与矛盾判断
- 不要修改 Challenge / Hypothesis / Evidence / Evaluation 的任何数据"""

    # 用户 Prompt：直接 dump 输入 JSON
    user_prompt = (
        "请分析以下 Challenge 诊断输入，按三项能力输出：\n"
        "1) gaps — 证据缺口\n"
        "2) contradictions — 证据矛盾（只从 user_confirmed 桶找）\n"
        "3) suggestions — 下一步建议\n\n"
        "输入数据如下：\n"
        + json.dumps(input_dict, ensure_ascii=False, indent=2)
        + "\n\n请严格按以上 system prompt 规则输出合法 JSON。"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


class DeepSeekDiagnosisClient:
    """Phase B 诊断专用客户端（独立于 analyze_project / evaluate_evidence）。

    复用 DeepSeekClient 的 _chat 机制 + 5 个异常类 + finish_reason 检查模式。
    """

    def __init__(self, client: "DeepSeekClient") -> None:
        self._client = client

    def analyze_challenge_diagnosis(
        self,
        input_dict: dict[str, Any],
        hash_val: str,
    ) -> ChallengeAIDiagnosisOutput:
        """调 DeepSeek 生成完整诊断（三项能力合并一次调用）。

        Args:
            input_dict: 已组装好的规范化 AI 输入
            hash_val:   调用方已计算的 input_snapshot_hash

        Returns:
            ChallengeAIDiagnosisOutput（gaps / contradictions / suggestions 全字段）

        Raises:
            AINotConfiguredError / AIHttpError / AINetworkError / AITimeoutError / AIResponseParseError
            （全部由 _chat 抛出，调用方统一降级到 quick 硬规则层）
        """
        from datetime import datetime, timezone

        from ..services.deepseek_client import (
            AINotConfiguredError,
            AIResponseParseError,
            _extract_json_object,
        )

        # ---- Step A: 配置检查 ----
        if not settings.is_deepseek_configured():
            raise AINotConfiguredError()

        # ---- Step B: Prompt ----
        messages = _build_diagnosis_prompt(input_dict)

        # ---- Step C: _chat —— 复用 DeepSeekClient 现有错误体系 ----
        # Phase B 三项诊断（gaps + contradictions + suggestions）一次调用，
        # D7 预算演变：2000 → 3000 → 4000（2026-12-12 产品负责人授权上调至 4000，
        #   实测 deepseek-flash 在关闭思考模式后仅需 ~1,780 completion tokens，
        #   稳定收敛；开启思考模式时 67% 截断）。
        # thinking_disabled=True: 仅 Phase B 诊断显式关闭思考模式——思考模式下
        #   reasoning_content 先写且长度不稳定，会先耗尽 max_tokens 导致 JSON 截断。
        #   Phase A（analyze_project / evaluate_evidence）和连接测试不传该参数，
        #   保持默认思考模式不受影响。
        body = self._client._chat(messages, max_tokens=4000, thinking_disabled=True)

        # ---- Step D: choices 结构 + finish_reason 检查 ----
        try:
            choices = body["choices"]
            choice = choices[0]
        except (KeyError, TypeError, IndexError):
            raise AIResponseParseError("API 返回体缺少有效的 choices 字段")

        try:
            finish_reason = choice.get("finish_reason")
        except (AttributeError, TypeError):
            finish_reason = None

        if finish_reason == "length":
            raise AIResponseParseError(
                "AI 输出被截断（达到 max_tokens=4000 上限），finish_reason=length"
            )
        if finish_reason == "content_filter":
            raise AIResponseParseError(
                "AI 输出因内容安全策略被过滤，finish_reason=content_filter"
            )

        # ---- Step E: 抽取 message.content ----
        try:
            message = choice["message"]
            content = message["content"]
        except (KeyError, TypeError):
            raise AIResponseParseError("API 返回体缺少 message.content")

        # ---- Step E: JSON 提取 ----
        try:
            cleaned = _extract_json_object(content)
            parsed = json.loads(cleaned)
        except ValueError as exc:
            raise AIResponseParseError(f"JSON 提取失败：{exc}") from exc
        except json.JSONDecodeError as exc:
            raise AIResponseParseError("提取到的 JSON 不是有效 JSON") from exc

        if not isinstance(parsed, dict):
            raise AIResponseParseError("模型输出顶层不是 object")

        # ---- Step F: Schema 校验（逐条 + 自动回填 hypothesis_content 容错）----
        import logging
        _diag_logger = logging.getLogger("phase_b_diagnosis")

        from app.schemas import (
            ChallengeAIDiagnosisOutput,
            EvidenceGapItem,
            EvidenceContradictionItem,
            ActionSuggestionItem,
        )

        challenge_id = input_dict["challenge_snapshot"]["challenge_id"]
        active_count = input_dict["challenge_snapshot"]["active_hypotheses"]

        # hypothesis_idx → hypothesis_content 映射（用于自动回填）
        _hyp_by_idx: dict[int, str] = {}
        for h in input_dict.get("hypotheses", []):
            idx_val = h.get("idx")
            content_val = h.get("hypothesis_content")
            if isinstance(idx_val, int) and isinstance(content_val, str):
                _hyp_by_idx[idx_val] = content_val

        def _try_build(items: list[Any], schema_class: type, *,
                       idx_field: str, content_field: str) -> tuple[list[Any], int, int, str | None]:
            """逐条 try Pydantic 校验。自动回填 hypothesis_content（缺失时从 _hyp_by_idx 查）。

            Returns:
                (valid_list, valid_count, invalid_count, first_error_summary_or_None)
            """
            valid: list[Any] = []
            invalid = 0
            first_err: str | None = None
            for i, raw in enumerate(items or []):
                if not isinstance(raw, dict):
                    invalid += 1
                    if first_err is None:
                        first_err = f"条目 {i} 不是 object（type={type(raw).__name__}）"
                    continue
                # 自动回填 hypothesis_content / target_hypothesis_content（仅当缺失时）
                if idx_field in raw and content_field not in raw:
                    idx = raw.get(idx_field)
                    if isinstance(idx, int) and idx in _hyp_by_idx:
                        raw = {**raw, content_field: _hyp_by_idx[idx]}
                try:
                    obj = schema_class(**raw)
                    valid.append(obj)
                except ValidationError as exc:
                    invalid += 1
                    if first_err is None:
                        loc = ".".join(str(x) for x in exc.errors()[0].get("loc", ())) or "unknown"
                        first_err = f"条目 {i}: {loc}"
            return valid, len(valid), invalid, first_err

        raw_gaps = parsed.get("gaps", [])
        raw_cons = parsed.get("contradictions", [])
        raw_sugs = parsed.get("suggestions", [])

        gaps, g_ok, g_bad, g_err = _try_build(raw_gaps, EvidenceGapItem,
                                              idx_field="hypothesis_idx",
                                              content_field="hypothesis_content")
        cons, c_ok, c_bad, c_err = _try_build(raw_cons, EvidenceContradictionItem,
                                              idx_field="hypothesis_idx",
                                              content_field="hypothesis_content")
        sugs, s_ok, s_bad, s_err = _try_build(raw_sugs, ActionSuggestionItem,
                                              idx_field="target_hypothesis_idx",
                                              content_field="target_hypothesis_content")

        # ---- Step F.5: contradictions 重复条目去重 ----
        # 关闭思考模式后，deepseek-flash 偶发把同一对 Evidence 以相同
        # contradiction_type 输出两次（实验 3/3 稳定复现：
        #   direction_conflict × 2，PROBE-v4-A vs PROBE-v4-B）。
        # 签名 = (contradiction_type, hypothesis_idx, sorted([evidence_a_id, evidence_b_id]))
        # —— 唯一标识一个矛盾；A/B 和 B/A 视为同一证据对。
        # 只去重完全相同的；不同类型、不同 idx、不同证据对不去重。
        _seen_cons: set[tuple[object, ...]] = set()
        _deduped_cons: list[EvidenceContradictionItem] = []
        _deduped = 0
        for c in cons:
            sig = (
                c.contradiction_type,
                c.hypothesis_idx,
                *sorted((c.evidence_a_id, c.evidence_b_id)),
            )
            if sig in _seen_cons:
                _deduped += 1
                continue
            _seen_cons.add(sig)
            _deduped_cons.append(c)
        if _deduped > 0:
            _diag_logger.info(
                "Phase B contradictions 去重：%d → %d（保留首次出现）",
                len(cons), len(_deduped_cons),
            )
        cons = _deduped_cons

        # 记录容错日志（受控后端日志，不打原始内容）
        for name, ok, bad, err in [("gaps", g_ok, g_bad, g_err),
                                    ("contradictions", c_ok, c_bad, c_err),
                                    ("suggestions", s_ok, s_bad, s_err)]:
            if bad > 0:
                _diag_logger.warning(
                    "Phase B AI %s: %d valid / %d invalid (%s)", name, ok, bad, err
                )

        # 区分场景：
        #  —— 所有类别全部无效 → 整体失败（不是"暂无矛盾"伪装）
        total_raw = len(raw_gaps) + len(raw_cons) + len(raw_sugs)
        total_invalid = g_bad + c_bad + s_bad
        if total_raw > 0 and total_invalid == total_raw:
            raise AIResponseParseError(
                f"AI 输出所有条目均结构无效（gaps={g_ok}/{len(raw_gaps)}, "
                f"contradictions={c_ok}/{len(raw_cons)}, "
                f"suggestions={s_ok}/{len(raw_sugs)}）"
            )

        try:
            output = ChallengeAIDiagnosisOutput(
                challenge_id=challenge_id,
                active_hypotheses_count=active_count,
                input_snapshot_hash=hash_val,
                ai_generated_at=datetime.now(timezone.utc),
                model_name=settings.deepseek_model,
                gaps=[g.model_dump(mode="json") for g in gaps],
                contradictions=[c.model_dump(mode="json") for c in cons],
                suggestions=[s.model_dump(mode="json") for s in sugs],
            )
        except ValidationError as exc:
            first_err = exc.errors()[0] if exc.errors() else {}
            loc = ".".join(str(x) for x in first_err.get("loc", ())) or "unknown"
            raise AIResponseParseError(f"顶层结构校验失败：字段 {loc}") from exc

        return output


# =====================================================================
# S4 AI 审查草案 V1 — 薄方法（通用 HTTP 层，不依赖 S4 Schema）
# =====================================================================


def analyze_assessment_draft(
    client: DeepSeekClient,
    messages: list[dict[str, Any]],
    *,
    max_tokens: int = 2500,
) -> dict[str, Any]:
    """薄方法：调 _chat → 提取 JSON → 返回 dict。

    S4 AI draft 专属；crud.py 的 Prompt 函数和 Router 层的 Pydantic 校验
    在调用方完成（本层只负责 HTTP + JSON 提取，避免 S4 Schema 循环 import）。
    """
    body = client._chat(messages, max_tokens=max_tokens, thinking_disabled=True)
    content = (body.get("choices") or [{}])[0].get("message", {}).get("content", "")
    raw_json = _extract_json_object(content)  # ValueError → 上层转换为 AIResponseParseError
    return json.loads(raw_json)
