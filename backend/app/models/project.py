"""
项目基础档案 ORM 模型
阶段1 —— 仅一张 projects 表

禁止包含：文件上传关联、评估引擎结果、证据链记录（留到后续阶段）
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,  # 预留，阶段2 关联材料时使用
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class Project(Base):
    """项目基础档案"""

    __tablename__ = "projects"

    # ---- 主键 & 时间戳 ----
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # ---- 业务字段 ----
    # 项目名称（必填，创业项目识别的唯一入口）
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)

    # 项目简介（选填，对项目做简明描述）
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 创业赛道（必填，枚举值见 Pydantic schema 定义）
    track: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # 团队基本信息（选填）
    team_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    team_size: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 投入预算（选填）
    budget_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(15, 2), nullable=True, comment="预算金额，精确到分"
    )
    budget_currency: Mapped[str | None] = mapped_column(
        String(10), default="CNY", nullable=True
    )

    # 目标市场描述（选填）
    target_market: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 项目当前状态（必填，枚举值见 Pydantic schema 定义）
    status: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    def __repr__(self) -> str:
        return f"<Project id={self.id} name={self.name!r} track={self.track!r} status={self.status!r}>"
