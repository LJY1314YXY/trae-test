"""
项目基础档案 Pydantic 校验模型
阶段1

- 严格区分 Create / Update / Response / ResponseList
- 文本长度、预算数值、赛道/状态枚举均在 schema 层校验
- 不引入虚构业务数据、不存储敏感个人信息
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------------------------------------------------------------------------
# 业务枚举（Literal 常量集合，后续可移至常量文件）
# ---------------------------------------------------------------------------
TRACKS = Literal[
    "hard_tech",          # 硬科技
    "digital_economy",    # 数字经济
    "rural_revitalize",   # 乡村振兴
    "culture_creative",   # 文化创意
    "biomedical",         # 生物医药
    "new_energy_material",# 新能源新材料
    "social_enterprise",  # 社会企业
    "other",              # 其他
]

STATUSES = Literal[
    "idea",        # 创意期
    "seed",        # 种子期
    "series_a",    # A 轮
    "series_b",    # B 轮
    "growth",      # 成长期
    "suspended",   # 暂停
    "exited",      # 已退出
]


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------
class ProjectCreate(BaseModel):
    """创建项目档案请求体（必填字段：name / track / status）"""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(
        ...,
        min_length=1, max_length=200,
        description="项目名称，必填，1~200 字",
        examples=["InnoVerify 反向质询评估系统"],
    )
    description: Optional[str] = Field(
        default=None, max_length=2000,
        description="项目简介，选填，≤2000 字",
    )
    track: TRACKS = Field(
        ...,
        description="创业赛道（枚举值）",
    )
    team_name: Optional[str] = Field(default=None, max_length=100)
    team_size: Optional[int] = Field(
        default=None, ge=1, le=1000,
        description="团队人数，1~1000",
    )
    budget_amount: Optional[Decimal] = Field(
        default=None, ge=0, max_digits=15, decimal_places=2,
        description="投入预算金额，≥0，精确到分",
    )
    budget_currency: Optional[str] = Field(default="CNY", max_length=10)
    target_market: Optional[str] = Field(default=None, max_length=1000)
    status: STATUSES = Field(..., description="项目当前状态（枚举值）")


class ProjectUpdate(BaseModel):
    """更新项目档案请求体（所有字段可选）"""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    track: Optional[TRACKS] = None
    team_name: Optional[str] = Field(default=None, max_length=100)
    team_size: Optional[int] = Field(default=None, ge=1, le=1000)
    budget_amount: Optional[Decimal] = Field(
        default=None, ge=0, max_digits=15, decimal_places=2,
    )
    budget_currency: Optional[str] = Field(default=None, max_length=10)
    target_market: Optional[str] = Field(default=None, max_length=1000)
    status: Optional[STATUSES] = None

    @field_validator("name")
    @classmethod
    def _name_not_empty_if_present(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("name 不能为空白字符串")
        return v


# ---------------------------------------------------------------------------
# 响应模型（ORM → Schema 转换依赖 model_config.from_attributes）
# ---------------------------------------------------------------------------
class ProjectResponse(BaseModel):
    """查询单个项目档案响应"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str] = None
    track: str
    team_name: Optional[str] = None
    team_size: Optional[int] = None
    budget_amount: Optional[Decimal] = None
    budget_currency: Optional[str] = None
    target_market: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: datetime


class ProjectListResponse(BaseModel):
    """项目列表响应"""

    total: int
    items: list[ProjectResponse]


class ProjectDeletedResponse(BaseModel):
    """删除成功响应"""

    id: int
    deleted: bool = True
