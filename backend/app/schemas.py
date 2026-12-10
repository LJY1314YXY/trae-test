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
