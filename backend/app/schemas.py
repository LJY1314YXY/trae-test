"""Pydantic schemas — 阶段 1 Project + 阶段 2.2 Challenge。

所有 snake_case；所有响应契约必须在 API 边界和 ORM → Response 层保持一致。
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# =====================================================================
# 阶段 1：Project（保持原样，不破坏向后兼容）
# =====================================================================

_MAX_NAME_LEN = 200
_MAX_TEXT_LEN = 20_000


def _clip_or_empty(v: str | None) -> str:
    if v is None:
        return ""
    v = v.strip()
    if len(v) > _MAX_TEXT_LEN:
        v = v[:_MAX_TEXT_LEN]
    return v


class ProjectCreate(BaseModel):
    project_name: str = Field(..., min_length=1, max_length=_MAX_NAME_LEN)
    background: str = Field(..., min_length=1, max_length=_MAX_TEXT_LEN)
    target_users: str = Field(..., min_length=1, max_length=_MAX_TEXT_LEN)
    problem: str = Field(..., min_length=1, max_length=_MAX_TEXT_LEN)
    solution: str = Field(..., min_length=1, max_length=_MAX_TEXT_LEN)
    alternatives: str | None = None
    business_model: str | None = None
    existing_evidence: str | None = None

    @field_validator(
        "project_name", "background", "target_users", "problem", "solution"
    )
    @classmethod
    def _strip_required(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("必填字段不能为空或纯空白")
        return v

    @field_validator("alternatives", "business_model", "existing_evidence")
    @classmethod
    def _normalize_optional(cls, v: str | None) -> str:
        return _clip_or_empty(v)


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    project_name: str | None = Field(default=None, min_length=1, max_length=_MAX_NAME_LEN)
    background: str | None = None
    target_users: str | None = None
    problem: str | None = None
    solution: str | None = None
    alternatives: str | None = None
    business_model: str | None = None
    existing_evidence: str | None = None

    @field_validator("project_name")
    @classmethod
    def _strip_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        stripped = v.strip()
        if not stripped:
            raise ValueError("项目名称不能为空或纯空白")
        return stripped


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_name: str
    background: str
    target_users: str
    problem: str
    solution: str
    alternatives: str
    business_model: str
    existing_evidence: str
    created_at: datetime
    updated_at: datetime


class ProjectListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_name: str
    updated_at: datetime


# =====================================================================
# 阶段 2.2：Challenge 业务语义契约（Hypothesis + Question + ChallengeOutput）
# =====================================================================


class HypothesisType(str, Enum):
    demand = "demand"
    user = "user"
    market = "market"
    technology = "technology"
    cost = "cost"
    operation = "operation"


class HypothesisEvidenceLevel(str, Enum):
    sufficient = "sufficient"
    partial = "partial"
    missing = "missing"


class Hypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(..., min_length=1, max_length=500)
    hypothesis_type: HypothesisType
    why_needed: str = Field(..., min_length=1, max_length=500)
    current_evidence: str = Field(default="", max_length=1000)
    evidence_level: HypothesisEvidenceLevel
    suggestion: str = Field(..., min_length=1, max_length=500)
    # Phase 1 Step 1 新增：稳定标识（nullable 兼容历史 Challenge 无 ID 的情况）
    hypothesis_id: str | None = Field(default=None, max_length=50)

    # --- S2 新增：生命周期字段（全部 default/None，向后兼容历史 JSON）---
    # status="active" 默认：缺少此字段的历史 Hypothesis 反序列化后自动为 active
    status: Literal["active", "withdrawn"] = "active"
    # withdrawn_* 只在 withdrawn 状态时非 None
    withdrawn_reason: str | None = Field(default=None, max_length=500)
    withdrawn_at: datetime | None = None
    withdrawn_by: Literal["user", None] = None


class QuestionRole(str, Enum):
    user = "user"           # 用户需求
    market = "market"       # 市场竞争
    technology = "technology"  # 技术实现
    operation = "operation"    # 运营成本


class ChallengeQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: QuestionRole
    question: str = Field(..., min_length=1, max_length=500)
    reason: str = Field(..., min_length=1, max_length=500)
    risk: str = Field(..., min_length=1, max_length=500)
    evidence_needed: str = Field(..., min_length=1, max_length=500)
    verification_method: str = Field(..., min_length=1, max_length=500)


class ChallengeOutput(BaseModel):
    """AI 必须返回的结构化 JSON 契约（服务层 → DB → API 三层共用）。"""

    model_config = ConfigDict(extra="forbid")

    hypotheses: list[Hypothesis] = Field(..., min_length=3, max_length=12)
    questions: list[ChallengeQuestion] = Field(..., min_length=4, max_length=12)


# =====================================================================
# 阶段 2.2：Challenge ORM ↔ API 序列化层
# =====================================================================


class ChallengeListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    status: str
    model_name: str
    created_at: datetime
    error_message: str | None = None


class ChallengeResponse(BaseModel):
    """完整的质询记录响应。

    注意：`hypotheses` / `questions` 从数据库 JSON 列读出后需要 `model_validate_json`，
    路由层负责转换，不把原始 JSON 字符串暴露给前端。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    project_name: str | None = None  # 路由层手动填充，方便前端展示
    status: str
    model_name: str
    hypotheses: list[Hypothesis]
    questions: list[ChallengeQuestion]
    created_at: datetime
    error_message: str | None = None


# 成功状态常量（供 ORM + 路由层使用）
ChallengeStatus = Literal["succeeded", "failed"]


# =====================================================================
# 阶段 3.0：Evidence（证据材料登记）Schema
# =====================================================================


class EvidenceType(str, Enum):
    """证据材料的来源类型。"""
    survey = "survey"           # 用户调研
    interview = "interview"     # 用户访谈
    competitor = "competitor"   # 竞品分析
    doc = "doc"                 # 文档 / 报告
    data = "data"               # 数据 / 指标
    other = "other"


class EvidenceStatus(str, Enum):
    """Evidence 验证状态。

    允许的有限状态转换（业务层 crud.update_evidence 执行校验）：
        pending       → in_progress
        in_progress   → verified / not_passed
        verified      → in_progress   （允许重新验证）
        not_passed    → in_progress   （允许补充证据后重新验证）
    """

    pending = "pending"
    in_progress = "in_progress"
    verified = "verified"
    not_passed = "not_passed"


# 状态转换白名单（业务层引用）
EVIDENCE_STATUS_ALLOWED_NEXT: dict[str, set[str]] = {
    EvidenceStatus.pending.value:       {EvidenceStatus.in_progress.value},
    EvidenceStatus.in_progress.value:    {EvidenceStatus.verified.value, EvidenceStatus.not_passed.value},
    EvidenceStatus.verified.value:       {EvidenceStatus.in_progress.value},
    EvidenceStatus.not_passed.value:     {EvidenceStatus.in_progress.value},
}


class EvidenceCreate(BaseModel):
    """前端创建 Evidence 的请求体。

    前端**只提交** challenge_id + hypothesis_idx + 元数据；
    project_id 由后端从 Challenge.project_id 自动复制，不从前端接收。
    """

    model_config = ConfigDict(extra="forbid")

    challenge_id: int = Field(..., gt=0, description="所属 Challenge ID，必须存在")
    hypothesis_idx: int | None = Field(
        default=None,
        ge=0,
        description="关联的 Hypothesis 下标；null 表示属于本次 Challenge 但不针对某条具体假设",
    )

    name: str = Field(..., min_length=1, max_length=200, description="证据名称")
    evidence_type: EvidenceType
    source: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=2000)


class EvidenceUpdate(BaseModel):
    """PATCH /api/evidences/{eid} 的请求体。

    使用 model_fields_set 语义：
      - 字段在请求体中 → model_fields_set 包含 → 业务层 setattr 覆盖（包括 null）
      - 字段不在请求体中 → model_fields_set 不包含 → 业务层跳过
    """

    model_config = ConfigDict(extra="forbid")

    # ===== 显式 null 允许的字段（业务层会把 null 写入 DB）=====
    source: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=2000)
    hypothesis_idx: int | None = Field(default=None)

    # ===== 显式 null 不允许的字段（业务层拒绝）=====
    # Schema 层不报错，业务层基于 model_fields_set + 值为 None 判断并返回 422
    name: str | None = Field(default=None, min_length=1, max_length=200)
    evidence_type: EvidenceType | None = Field(default=None)
    status: EvidenceStatus | None = Field(default=None)


class EvidenceResponse(BaseModel):
    """Evidence 的完整 API 响应。覆盖 ORM 的全部 11 个字段。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    challenge_id: int
    project_id: int
    hypothesis_idx: int | None
    name: str
    evidence_type: str       # ORM 存的是字符串，API 层不强制枚举返回
    source: str | None
    summary: str | None
    status: str              # ORM 存的是字符串，API 层不强制枚举返回
    created_at: datetime
    updated_at: datetime


class EvidenceListItem(BaseModel):
    """Evidence 列表项（轻量）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    challenge_id: int
    hypothesis_idx: int | None
    name: str
    evidence_type: str
    status: str
    created_at: datetime


# =====================================================================
# Phase 1：Evidence Evaluation（AI 评价）Schema
# =====================================================================


EvaluationDirection = Literal["support", "contradict", "neutral", "uncertain"]


class EvidenceEvaluationInput(BaseModel):
    """DeepSeekClient.evaluate_evidence() 的输入契约。

    字段命名**刻意对齐** Evidence / Hypothesis ORM ——
    调用方直接把 ORM 实例转 dict 就能喂进来，不需要额外适配层。
    """

    model_config = ConfigDict(extra="forbid")

    # --- Hypothesis 侧 ---
    hypothesis_content: str = Field(..., min_length=1, max_length=500)
    hypothesis_type: str | None = Field(default=None, max_length=50)

    # --- Evidence 侧 ---
    evidence_summary: str | None = Field(default=None, max_length=2000)
    evidence_type: str | None = Field(default=None, max_length=50)
    source: str | None = Field(default=None, max_length=300)

    # Evidence 核验状态（与评价方向**严格解耦** —— AI 不得把 status=verified 等同 support）
    verification_status: str | None = Field(default=None, max_length=30)


class EvidenceEvaluationAIOutput(BaseModel):
    """DeepSeek evaluate_evidence() 必须返回的结构化 JSON 契约。

    所有 list 字段在证据不足时允许为空数组。
    extra="forbid" —— 任何多余字段都是 Prompt 控制失败。
    """

    model_config = ConfigDict(extra="forbid")

    # --- 核心 4 字段（写入 current_ai_*）---
    direction: EvaluationDirection
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = Field(..., min_length=1, max_length=2000)
    key_points: list[str] = Field(default_factory=list)

    # --- 扩展 3 字段（完整结构化分析，History 保存）---
    limitations: list[str] = Field(default_factory=list)
    alternative_explanations: list[str] = Field(default_factory=list)
    suggested_followups: list[str] = Field(default_factory=list)


# =====================================================================
# EvidenceEvaluation CRUD / API Schema（Phase 1 Step 2.2）
# =====================================================================

EvaluationStatus = Literal["linked", "ai_suggested", "user_confirmed", "withdrawn"]


class EvidenceEvaluationCreate(BaseModel):
    """手动创建 Evaluation 关联，不调 AI。

    用于用户先建立关联，后续再点"AI 分析"的场景。

    hypothesis_idx 条件必填规则：
      - 请求显式提供 → 优先用请求值
      - 请求未提供 → fallback 到 Evidence.hypothesis_idx
      - 两者都没有 → 400（Evaluation 必须锚定三元组）
    """

    model_config = ConfigDict(extra="forbid")

    evidence_id: int = Field(..., gt=0)
    hypothesis_idx: int | None = Field(default=None, ge=0)
    hypothesis_id: str | None = Field(default=None, max_length=50)


class EvidenceEvaluationAIRequest(BaseModel):
    """创建并触发 AI 评价（单请求完成）。

    hypothesis_idx 条件必填规则同上。
    """

    model_config = ConfigDict(extra="forbid")

    evidence_id: int = Field(..., gt=0)
    hypothesis_idx: int | None = Field(default=None, ge=0)
    hypothesis_id: str | None = Field(default=None, max_length=50)


class EvidenceEvaluationUserConfirm(BaseModel):
    """用户确认当前 AI 建议为最终评价。

    不提交 direction / reasoning —— 直接使用 current_ai_* 作为 user_* 的起点。
    """

    model_config = ConfigDict(extra="forbid")


class EvidenceEvaluationUserEdit(BaseModel):
    """用户手动写最终评价（覆盖/绕过 AI 建议）。"""

    model_config = ConfigDict(extra="forbid")

    direction: EvaluationDirection
    reasoning: str = Field(..., min_length=1, max_length=2000)


class EvidenceEvaluationListItem(BaseModel):
    """Evaluation 列表项。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    evidence_id: int
    challenge_id: int
    hypothesis_idx: int
    hypothesis_id: str | None
    status: str
    current_ai_direction: str | None
    current_ai_confidence: float | None
    user_direction: str | None
    created_at: datetime
    updated_at: datetime


class EvidenceEvaluationHistoryItem(BaseModel):
    """单条 History 记录。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    evaluation_id: int
    action: str
    previous_status: str | None
    new_status: str | None
    previous_ai_direction: str | None
    new_ai_direction: str | None
    previous_ai_confidence: float | None
    new_ai_confidence: float | None
    previous_user_direction: str | None
    new_user_direction: str | None
    created_at: datetime


class EvidenceEvaluationResponse(BaseModel):
    """Evaluation 详情（不包含 History —— History 单独列表端点）。

    current_ai_key_points / limitations / alternative_explanations /
    suggested_followups 在 Response 里以 list 形式返回（CRUD 层从 JSON TEXT 反序列化）。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    evidence_id: int
    challenge_id: int
    hypothesis_idx: int
    hypothesis_id: str | None
    status: str

    current_ai_direction: str | None
    current_ai_confidence: float | None
    current_ai_reasoning: str | None
    current_ai_key_points: list[str] | None = None  # JSON TEXT → list
    current_ai_model: str | None
    current_ai_prompt_hash: str | None
    current_ai_generated_at: datetime | None

    user_direction: str | None
    user_reasoning: str | None
    user_confirmed_at: datetime | None

    hypothesis_content_snapshot: str
    evidence_summary_snapshot: str | None

    created_at: datetime
    updated_at: datetime


# =====================================================================
# S2：Hypothesis 生命周期管理
# =====================================================================


class HypothesisWithdrawRequest(BaseModel):
    """撤回请求体（withdrawn_reason 选填，允许 None/空字符串）。"""

    model_config = ConfigDict(extra="forbid")

    withdrawn_reason: str | None = Field(default=None, max_length=500)


class HypothesisLifecycleHistoryItem(BaseModel):
    """单条 Hypothesis 生命周期 History。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    challenge_id: int
    hypothesis_idx: int
    hypothesis_id: str | None
    action: str  # withdrawn / reactivated
    previous_status: str | None
    new_status: str | None
    by: str | None  # 当前只允许 "user"
    reason: str | None  # 撤回时的 withdrawn_reason，恢复时为 None
    created_at: datetime


# =====================================================================
# S3 Phase A：Challenge 级正式 Evaluation 汇总
# =====================================================================


class EvaluationDirectionCounts(BaseModel):
    """四方向正式评价计数。"""

    model_config = ConfigDict(extra="forbid")

    support: int = 0
    contradict: int = 0
    neutral: int = 0
    uncertain: int = 0


class EvaluationSummaryDetail(BaseModel):
    """单条正式评价明细（可追溯来源）。"""

    model_config = ConfigDict(extra="forbid")

    evaluation_id: int
    evidence_id: int
    evidence_title: str | None = None
    user_direction: str
    user_reasoning: str | None = None
    user_confirmed_at: datetime | None = None


class HypothesisEvaluationSummary(BaseModel):
    """单条 Hypothesis 的正式评价汇总。"""

    model_config = ConfigDict(extra="forbid")

    hypothesis_idx: int
    hypothesis_id: str | None = None
    hypothesis_content: str
    hypothesis_status: str = "active"
    counts: EvaluationDirectionCounts
    has_formal_evaluations: bool = False
    evaluations: list[EvaluationSummaryDetail] = Field(default_factory=list)


class ChallengeEvaluationSummary(BaseModel):
    """Challenge 级正式 Evaluation 汇总响应。"""

    model_config = ConfigDict(extra="forbid")

    challenge_id: int
    total_hypotheses: int  # Challenge 全部 Hypothesis 数（含 withdrawn）
    active_hypotheses: int  # 参与汇总的 active Hypothesis 数
    overall_counts: EvaluationDirectionCounts
    hypotheses: list[HypothesisEvaluationSummary]


# =====================================================================
# S3 Phase B：AI 辅助诊断输出 Schema
# =====================================================================


class EvidenceGapItem(BaseModel):
    """证据缺口条目。"""

    model_config = ConfigDict(extra="forbid")

    gap_type: Literal[
        "no_evidence",
        "evidence_not_started",
        "evidence_in_progress",
        "evidence_not_passed",
        "evidence_unverified",
        "no_formal_evaluation",
        "ai_suggested_only",
        "pending_evaluation",
        "single_evidence",
        "quality_insufficient",
    ]
    hypothesis_idx: int
    hypothesis_content: str
    severity: Literal["high", "medium", "low"]
    reason: str = ""
    related_evidence_ids: list[int] = Field(default_factory=list)
    related_evaluation_ids: list[int] = Field(default_factory=list)


class EvidenceContradictionItem(BaseModel):
    """证据矛盾条目。"""

    model_config = ConfigDict(extra="forbid")

    contradiction_type: Literal[
        "direction_conflict",
        "reasoning_conflict",
        "source_conflict",
    ]
    hypothesis_idx: int
    hypothesis_content: str
    evidence_a_id: int
    evidence_a_title: str | None = None
    evidence_a_direction: Literal["support", "contradict", "neutral", "uncertain"] | None = None
    evidence_a_reasoning: str | None = None
    evidence_b_id: int
    evidence_b_title: str | None = None
    evidence_b_direction: Literal["support", "contradict", "neutral", "uncertain"] | None = None
    evidence_b_reasoning: str | None = None
    ai_judgment: str = ""


class ActionSuggestionItem(BaseModel):
    """下一步行动建议条目。"""

    model_config = ConfigDict(extra="forbid")

    priority: Literal["high", "medium", "low"]
    suggestion_type: Literal[
        "add_evidence",
        "cross_validate",
        "confirm_ai_suggestion",
        "check_evidence_quality",
        "address_gap",
        "address_contradiction",
        "other",
    ]
    target_hypothesis_idx: int
    target_hypothesis_content: str
    related_gap_idx: int | None = None
    related_contradiction_idx: int | None = None
    related_evidence_ids: list[int] = Field(default_factory=list)
    related_evaluation_ids: list[int] = Field(default_factory=list)
    description: str = ""
    ai_judgment: str = ""


class ChallengeAIDiagnosisOutput(BaseModel):
    """Phase B Challenge 级 AI 诊断完整响应。

    顶层字段分两组：
      - 逐假设诊断：gaps / contradictions / suggestions（每条都带 hypothesis_idx）
      - 整体证据：overall_evidence_count / overall_gaps（整体 Evidence 独立区域，
        不属于任何具体 Hypothesis；P1 禁止用 hypothesis_idx=-1 哨兵值）
    """

    model_config = ConfigDict(extra="forbid")

    challenge_id: int
    active_hypotheses_count: int
    input_snapshot_hash: str
    ai_generated_at: datetime
    model_name: str

    # —— 逐假设诊断 ——
    gaps: list[EvidenceGapItem] = Field(default_factory=list)
    contradictions: list[EvidenceContradictionItem] = Field(default_factory=list)
    suggestions: list[ActionSuggestionItem] = Field(default_factory=list)

    # —— Challenge 整体证据（P2 决策：独立顶层字段）——
    overall_evidence_count: int = 0
    overall_gaps: list[EvidenceGapItem] = Field(default_factory=list)
    overall_evidence_summary: str | None = None  # "暂无整体证据" / "1 条已验证" 等简短文本

    degraded_to_quick: bool = False
    degradation_reason: str | None = None


# =====================================================================
# S4：HypothesisAssessment —— 正式审查档案
# =====================================================================


class HypothesisConclusion(str, Enum):
    """P4：正式审查结论四枚举值。

    中文语义：
      supported             — 支持该假设
      partially_supported   — 部分支持该假设
      not_yet_supported     — 暂不支持该假设（≠ 已被反证）
      insufficient_evidence — 证据不足，无法判断
    """

    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    NOT_YET_SUPPORTED = "not_yet_supported"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class _AssessmentCommonFields(BaseModel):
    """Assessment 创建/重新审查共享字段。

    conclusion 和 conclusion_reasoning 是必填；
    basis_status / basis_status_detail 是可选的依据状态补充字段（P4 与 conclusion 分开存储）。
    """

    model_config = ConfigDict(extra="forbid")

    conclusion: HypothesisConclusion
    conclusion_reasoning: str = Field(..., min_length=1, description="审查理由（非空）")
    basis_status: str | None = Field(default=None, max_length=100)
    basis_status_detail: str | None = None


SubmissionMode = Literal["manual", "ai_draft"]


class AssessmentCreate(_AssessmentCommonFields):
    """首次创建 Assessment（Phase 1 + AI 草案 V1 扩展）。

    submission_mode 必须显式声明：
      "manual"   → 纯手动审查，不携带 draft_hash（携带则 400）
      "ai_draft" → 使用 AI 草案，必须携带 draft_hash（不携带则 400）
    不允许默认值（无 submission_mode → FastAPI 422）。
    """

    submission_mode: SubmissionMode
    draft_hash: str | None = None


class AssessmentReJudged(_AssessmentCommonFields):
    """重新审查 Assessment（形成新版本 + 新快照，P7.2 + AI 草案 V1 扩展）。

    可选 reason 字段让前端记录"为什么要重新审查"（新增依据 / 数据变化 / 发现矛盾等）。
    submission_mode 语义同 AssessmentCreate —— 必须显式声明。
    """

    reason: str | None = None
    submission_mode: SubmissionMode
    draft_hash: str | None = None


# =====================================================================
# S4 AI 审查草案 V1 — 输出 Schema（两层校验）
# =====================================================================


class EvidenceRef(BaseModel):
    """AI 输出的 Evidence 引用。后端会校验 evidence_id 合法性。"""

    model_config = ConfigDict(extra="forbid")

    evidence_id: int
    note: str | None = None


# 宽松层：接收 AI 原始输出（允许模块缺失/为空，extra 忽略）
class _RawAIDraftOutput(BaseModel):
    """宽松层：解析 AI 原始 JSON。extra="ignore" 让我们容错处理意外字段。"""

    model_config = ConfigDict(extra="ignore")

    suggested_conclusion: str | None = None
    conclusion_reasoning_draft: str | None = None
    basis_status_suggestion: str | None = None
    basis_status_detail_draft: str | None = None

    evidence_support_analysis: str | None = None
    evidence_support_refs: list[EvidenceRef] = Field(default_factory=list)

    contradictions_and_weaknesses: str | None = None
    contradiction_refs: list[EvidenceRef] = Field(default_factory=list)

    follow_up_suggestions: str | None = None
    follow_up_refs: list[EvidenceRef] = Field(default_factory=list)


# 最终层：返回给前端的完整规范结构
class AssessmentDraftOutput(BaseModel):
    """最终层：返回给前端的完整 AI 草案输出。

    字段职责严格分离：
      后端生成：challenge_id / hypothesis_idx / input_snapshot_hash / ai_generated_at /
                model_name / is_temporary_draft / scope_is_empty / has_formal_evaluations /
                data_consistent / data_changed_since_generation / degraded_to_partial /
                degradation_reason / conclusion_source
      AI 生成：六个业务模块（suggested_conclusion / conclusion_reasoning_draft / ...）
    """

    model_config = ConfigDict(extra="forbid")

    # ===== 后端元信息 =====
    challenge_id: int
    hypothesis_idx: int
    input_snapshot_hash: str
    ai_generated_at: datetime
    model_name: str
    is_temporary_draft: Literal[True] = True

    # ===== Scope 统计（后端计算）=====
    scope_is_empty: bool
    has_formal_evaluations: bool

    # ===== 数据一致性保护 =====
    data_consistent: bool
    data_changed_since_generation: bool = False

    # ===== 六个业务模块（AI 生成）=====
    suggested_conclusion: Literal[
        "supported", "partially_supported",
        "not_yet_supported", "insufficient_evidence",
    ]
    conclusion_reasoning_draft: str = ""
    basis_status_suggestion: str | None = None
    basis_status_detail_draft: str | None = None

    evidence_support_analysis: str = ""
    evidence_support_refs: list[EvidenceRef] = Field(default_factory=list)

    contradictions_and_weaknesses: str = ""
    contradiction_refs: list[EvidenceRef] = Field(default_factory=list)

    follow_up_suggestions: str = ""
    follow_up_refs: list[EvidenceRef] = Field(default_factory=list)

    # ===== 兜底结论来源 =====
    conclusion_source: Literal["ai_generated", "backend_fallback"] = "ai_generated"

    # ===== 不完整/降级标记 =====
    degraded_to_partial: bool = False
    degradation_reason: str | None = None


# =====================================================================
# Scope Preview（S4 AI 审查草案 V1 阶段 C 新增）
# ---------------------------------------------------------------------
# GET /scope 返回值 — 前端展示当前自动 Scope 明细。
# 纯展示用途，不持久化，不参与 Hash 计算，不返回 Hash。
# formal_evidences 与 POST /draft + create_assessment 内部 Scope 计算
# 来自同一个函数 get_assessment_ai_draft_input — 保证完全一致。
# =====================================================================


class FormalEvaluationPreview(BaseModel):
    """Scope Preview 里展示用的正式 Evaluation 精简字段。"""

    evaluation_id: int
    user_direction: str
    user_reasoning: str
    user_confirmed_at: str


class FormalEvidenceWithEvals(BaseModel):
    """进入正式审查依据的 Evidence — 至少有一个 user_confirmed Evaluation。"""

    evidence_id: int
    evidence_name: str
    evidence_type: str | None = None
    evidence_source: str | None = None
    evidence_summary: str | None = None
    formal_evaluations: list[FormalEvaluationPreview]


class BackgroundEvidence(BaseModel):
    """进入 Scope 但没有符合条件正式 Evaluation 的 Evidence — 背景材料。

    明确不作为正式审查方向依据，只作为参考。
    """

    evidence_id: int
    evidence_name: str
    evidence_type: str | None = None
    evidence_source: str | None = None
    evidence_summary: str | None = None


class AssessmentScopePreview(BaseModel):
    """GET /api/challenges/{cid}/hypotheses/{idx}/scope 返回值。

    纯展示用途。不返回 Hash。正式提交 Hash 校验只在 POST 路径。
    """

    model_config = ConfigDict(extra="forbid")

    challenge_id: int
    hypothesis_idx: int
    hypothesis_content: str | None = None
    hypothesis_active: bool

    scope_is_empty: bool
    has_formal_evaluations: bool

    formal_evidences: list[FormalEvidenceWithEvals]
    background_evidences: list[BackgroundEvidence]


class AssessmentTextRevision(BaseModel):
    """纯文字修订（P7.1 / P7.7 / P7.8）。

    T1 技术决策（Phase 1 验收）：
      - conclusion_reasoning   — 允许修改（必填，至少一个非空）
      - basis_status_detail    — 允许修改（可选传；不传或传 null 表示不改）
      - conclusion             — 锁定（Schema 过滤）
      - basis_status           — 锁定（Schema 过滤）
      - Scope-ID 快照          — 锁定（Schema 过滤）
      - archive_snapshot       — 不重新生成（后端实现保证）

    后端强制：extra="forbid" 防止绕过。
    """

    model_config = ConfigDict(extra="forbid")

    conclusion_reasoning: str = Field(..., min_length=1)
    # 可选：不传 / null → 不改；传非空字符串 → 覆盖（可以改为空字符串）
    basis_status_detail: str | None = None
    reason: str | None = None


class AssessmentRead(BaseModel):
    """读取 Assessment 当前版本（对外完整内容）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    challenge_id: int
    hypothesis_idx: int
    hypothesis_id: str | None = None
    version_num: int
    parent_version_id: int | None = None
    is_current: bool
    revision_type: str  # full / re_judged / text_revision

    conclusion: str
    conclusion_reasoning: str
    basis_status: str | None = None
    basis_status_detail: str | None = None

    evidence_ids_in_scope: str  # JSON.dumps(list[int])
    evaluation_ids_in_scope: str  # JSON.dumps(list[int])
    archive_snapshot: str  # JSON.dumps({hypothesis, evidences, evaluations, assessment, archived_at})

    is_stale: bool
    stale_first_at: datetime | None = None
    stale_first_reason: str | None = None

    created_at: datetime


class AssessmentHistoryItem(BaseModel):
    """单条 History 记录（P8.6：Stale 变化本身不生成 History）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    assessment_id: int
    challenge_id: int
    hypothesis_idx: int
    action: str  # create / re_judged / text_revision

    previous_conclusion: str | None = None
    new_conclusion: str | None = None
    previous_scope_snapshot: str | None = None
    new_scope_snapshot: str | None = None
    text_diff: str | None = None

    by: str = "user"
    reason: str | None = None
    created_at: datetime

