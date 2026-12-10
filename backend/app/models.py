"""SQLAlchemy ORM 模型。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    """创新创业方案（阶段 1）。"""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    background: Mapped[str] = mapped_column(Text, nullable=False)
    target_users: Mapped[str] = mapped_column(Text, nullable=False)
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    solution: Mapped[str] = mapped_column(Text, nullable=False)
    alternatives: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    business_model: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    existing_evidence: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    # 反向关联：一个 Project 可以有多条 Challenge（阶段 2.2）
    # passive_deletes=True：让 DB 的 ON DELETE CASCADE 负责删子对象，ORM 不预加载列表
    challenges: Mapped[list["Challenge"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    # 反向关联：一个 Project 可以有多条 Evidence（阶段 3.0）
    evidences: Mapped[list["Evidence"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Challenge(Base):
    """AI 反向质询记录（阶段 2.2）。

    每条记录关联一个已存在的 Project。只有在 AI 调用**完整成功**后才会写入。
    若 AI 调用失败，则以 status="failed" + error_message 保存（便于查看失败历史）；
    这种 failed 记录不包含 hypotheses/questions 内容。
    """

    __tablename__ = "challenges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # "succeeded" / "failed"；只有 succeeded 才有完整 JSON 内容
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="succeeded")
    hypotheses_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    questions_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )
    # 安全错误摘要：只存 code + 简短 message，不存 traceback 或密钥
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    project: Mapped[Project] = relationship(back_populates="challenges")

    # 反向关联：一条 Challenge 可以有多条 Evidence（阶段 3.0）
    # passive_deletes=True：Challenge 被 DB CASCADE 删除时，Evidence 也跟着 DB CASCADE 删
    evidences: Mapped[list["Evidence"]] = relationship(
        back_populates="challenge",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<Challenge #{self.id} project_id={self.project_id} status={self.status}>"


class Evidence(Base):
    """证据材料登记（阶段 3.0）。

    每条 Evidence 必须锚定在一条 Challenge 上（challenge_id 非空），
    通过 Challenge 间接关联到 Project（project_id 冗余存储，后端自动复制）。

    hypothesis_idx 为空时表示：属于该 Challenge 但不针对其中某条具体 Hypothesis。

    Project 硬删 → DB ON DELETE CASCADE 删 Challenge → DB ON DELETE CASCADE 删 Evidence。
    三层级联由数据库外键保证，ORM passive_deletes=True 让 DB 负责执行。
    """

    __tablename__ = "evidences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # ===== 关联字段 =====
    # 主锚点：必须存在的 Challenge（succeeded 状态才能挂 Evidence）
    challenge_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("challenges.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # 冗余存储 Project ID（后端自动从 Challenge 复制）
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # 关联到哪条 Hypothesis；null 表示属于此 Challenge 但不针对某条具体假设
    hypothesis_idx: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # ===== 证据元数据 =====
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source: Mapped[str | None] = mapped_column(String(300), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ===== 验证状态 =====
    # pending / in_progress / verified / not_passed
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )

    # ===== 时间戳 =====
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    # ===== 反向关联 =====
    project: Mapped[Project] = relationship(back_populates="evidences")
    challenge: Mapped[Challenge] = relationship(back_populates="evidences")

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return (
            f"<Evidence #{self.id} challenge_id={self.challenge_id} "
            f"status={self.status} name={self.name!r}>"
        )
