"""SQLAlchemy ORM 模型。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, CheckConstraint, text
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

    # ===== 软删除（Step 3.2）=====
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)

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

    # ===== 软删除（Step 3.2）=====
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)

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

    # ===== 软删除（Phase 1 Step 1 新增）=====
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # ===== 反向关联 =====
    project: Mapped[Project] = relationship(back_populates="evidences")
    challenge: Mapped[Challenge] = relationship(back_populates="evidences")

    # EvidenceEvaluation 反向关联：一条 Evidence 可以有多条 Evaluation（多对多关联锚定）
    evidence_evaluations: Mapped[list["EvidenceEvaluation"]] = relationship(
        back_populates="evidence",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return (
            f"<Evidence #{self.id} challenge_id={self.challenge_id} "
            f"status={self.status} name={self.name!r}>"
        )


class EvidenceEvaluation(Base):
    """证据评价（Phase 1 Step 1 新增）。

    锚定一组 (Evidence, Challenge, Hypothesis) 三元组的评价状态。
    同一 Evidence 可以关联多条 Hypothesis（多对多），每条对应一条 Evaluation。

    状态机（唯一状态来源，无 is_deleted 列）：
        linked         — 刚建立关联，还没评价（AI + 用户字段全 NULL）
        ai_suggested   — AI 已分析（current_ai_* 有值，user_* 全 NULL）
        user_confirmed — 用户已确认/手动填写（user_* 有值）
        withdrawn      — 用户撤回（物理保留，状态变 withdrawn，可重新激活）

    FK 级联规则：
        evidence_id FK CASCADE  — Evidence 物理删除时 Evaluation 也物理删
        challenge_id FK CASCADE — Challenge 物理删除时 Evaluation 也物理删
        软删除（Evidence.is_deleted=TRUE）不触发 FK CASCADE
    """

    __tablename__ = "evidence_evaluations"
    __table_args__ = (
        # Partial unique index：同一组合最多一条 active Evaluation（status != withdrawn）
        # SQLite 3.49.1 + PostgreSQL 均支持 partial unique index
        CheckConstraint("hypothesis_idx >= 0", name="ev_eval_hypothesis_idx_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # ===== 关联锚点 =====
    evidence_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("evidences.id", ondelete="CASCADE"), nullable=False, index=True
    )
    challenge_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("challenges.id", ondelete="CASCADE"), nullable=False, index=True
    )
    hypothesis_idx: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    hypothesis_id: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)

    # ===== 状态机 =====
    # linked / ai_suggested / user_confirmed / withdrawn
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="linked", index=True)

    # ===== AI 建议（最近一次）=====
    current_ai_direction: Mapped[str | None] = mapped_column(String(20), nullable=True)
    current_ai_confidence: Mapped[float | None] = mapped_column(nullable=True)
    current_ai_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_ai_key_points: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON.dumps(list)
    current_ai_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    current_ai_prompt_hash: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_ai_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ===== 用户最终评价 =====
    user_direction: Mapped[str | None] = mapped_column(String(20), nullable=True)
    user_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ===== 快照 =====
    hypothesis_content_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_summary_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ===== 时间戳 =====
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    # ===== 反向关联 =====
    evidence: Mapped[Evidence] = relationship(back_populates="evidence_evaluations")
    history_entries: Mapped[list["EvidenceEvaluationHistory"]] = relationship(
        back_populates="evaluation",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class EvidenceEvaluationHistory(Base):
    """证据评价历史（Phase 1 Step 1 新增，append-only）。

    每次 EvidenceEvaluation 状态/字段变更 → 追加一条，包含完整 before/after。
    不提供修改或删除接口，纯 append-only。

    FK 级联：EvidenceEvaluation 物理删除时，History 也跟着物理删（CASCADE）。
    EvidenceEvaluation 撤回（status='withdrawn'）不触发物理删除。
    """

    __tablename__ = "evidence_evaluation_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # ===== 关联 =====
    evaluation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("evidence_evaluations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ===== 操作类型 =====
    action: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    # linked / ai_analyzed / ai_reactivated /
    # user_confirmed / user_modified / user_withdrawn /
    # evidence_deleted / challenge_deleted

    # ===== 完整 before/after =====
    previous_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    new_status: Mapped[str | None] = mapped_column(String(30), nullable=True)

    # AI direction 变化
    previous_ai_direction: Mapped[str | None] = mapped_column(String(20), nullable=True)
    new_ai_direction: Mapped[str | None] = mapped_column(String(20), nullable=True)
    previous_ai_confidence: Mapped[float | None] = mapped_column(nullable=True)
    new_ai_confidence: Mapped[float | None] = mapped_column(nullable=True)
    previous_ai_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_ai_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    # AI key_points before/after（JSON.dumps 存 TEXT）
    previous_ai_key_points: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_ai_key_points: Mapped[str | None] = mapped_column(Text, nullable=True)
    # AI metadata
    ai_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ai_prompt_hash: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_raw_output: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 用户方向变化
    previous_user_direction: Mapped[str | None] = mapped_column(String(20), nullable=True)
    new_user_direction: Mapped[str | None] = mapped_column(String(20), nullable=True)
    previous_user_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_user_reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    previous_user_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    new_user_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ===== 时间 =====
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    # ===== 反向关联 =====
    evaluation: Mapped[EvidenceEvaluation] = relationship(back_populates="history_entries")

    # ===== CHECK 约束 =====
    __table_args__ = (
        CheckConstraint(
            "action IN ("
            "'linked','ai_analyzed','ai_reactivated',"
            "'user_confirmed','user_modified','user_withdrawn','user_rejected',"
            "'evidence_deleted','challenge_deleted'"
            ")",
            name="history_action_check",
        ),
    )


class AuditLog(Base):
    """审计日志（Step 3.2 新增，append-only）。

    独立于业务 History 表，覆盖 Project/Challenge/Evidence 三层的软删除和恢复。
    EvidenceEvaluation 的生命周期继续由 EvidenceEvaluationHistory 覆盖。
    """

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # ===== 审计目标 =====
    # project / challenge / evidence
    entity_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)

    # ===== 操作 =====
    # soft_deleted / restored
    action: Mapped[str] = mapped_column(String(20), nullable=False, index=True)

    # ===== 来源 =====
    # user — 用户主动操作（DELETE / restore）
    # parent_cascade — 父级级联删除或恢复
    cascade_source: Mapped[str] = mapped_column(String(20), nullable=False)

    # ===== 原因 =====
    # user_deleted / project_cascade / challenge_cascade
    deleted_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # ===== 级联链追溯 =====
    # 父实体类型/ID（级联操作时填入，用于审计链追溯）
    parent_entity_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    parent_entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # ===== 时间 =====
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    __table_args__ = (
        CheckConstraint(
            "entity_type IN ('project', 'challenge', 'evidence')",
            name="audit_entity_type_check",
        ),
        CheckConstraint(
            "action IN ('soft_deleted', 'restored')",
            name="audit_action_check",
        ),
        CheckConstraint(
            "cascade_source IN ('user', 'parent_cascade')",
            name="audit_source_check",
        ),
    )


# =====================================================================
# S2：HypothesisLifecycleHistory —— Hypothesis 撤回/恢复 History
# =====================================================================


class HypothesisLifecycleHistory(Base):
    """Hypothesis 生命周期 History（S2 新增，append-only）。

    每次 Hypothesis 状态变更（active ↔ withdrawn）→ 追加一条。
    不复用 AuditLog（它的 entity_type CHECK 约束不含 hypothesis）。

    FK 级联：Challenge 物理删除时，History 也跟着物理删（CASCADE）。
    Challenge 软删除（is_deleted=TRUE）不触发 FK CASCADE。
    """

    __tablename__ = "hypothesis_lifecycle_history"
    __table_args__ = (
        CheckConstraint("action IN ('withdrawn', 'reactivated')", name="hlh_action_check"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # ===== 关联 =====
    challenge_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("challenges.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    hypothesis_idx: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    hypothesis_id: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)

    # ===== 状态变迁 =====
    action: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    previous_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    new_status: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # ===== 来源 =====
    by: Mapped[str | None] = mapped_column(String(20), nullable=True)  # 当前只允许 "user"
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)  # withdrawn_reason，恢复时 NULL

    # ===== 时间 =====
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )


# =====================================================================
# S4：HypothesisAssessment —— 用户对单个 Hypothesis 的正式审查档案
# =====================================================================


class HypothesisAssessment(Base):
    """Hypothesis 正式审查档案（S4 Phase 1 新增）。

    锚定 (challenge_id, hypothesis_idx)，一个 Hypothesis 有最多一个 current 版本。
    每次 re_judged 形成新版本（is_current=True → 旧版置 False）；
    文字修订只改 current 版本的 conclusion_reasoning（不改变 revision_type，不生成新快照）。

    FK 级联：Challenge 物理删除 → Assessment + AssessmentHistory 一起物理删。
    Challenge 软删除不触发 FK CASCADE。

    SQLite 部分唯一索引保证同一 Hypothesis 最多一个 current 版本：
        UNIQUE(challenge_id, hypothesis_idx) WHERE is_current = 1
    """

    __tablename__ = "hypothesis_assessments"
    __table_args__ = (
        CheckConstraint(
            "version_num >= 1",
            name="ha_version_num_positive",
        ),
        CheckConstraint(
            "conclusion IN ('supported','partially_supported','not_yet_supported','insufficient_evidence')",
            name="ha_conclusion_check",
        ),
        CheckConstraint(
            "revision_type IN ('full','re_judged','text_revision')",
            name="ha_revision_type_check",
        ),
        # 跨方言部分唯一索引：同一 Hypothesis 同时只有一个 current 版本
        # sqlite_where 只在 SQLite 上生效；postgresql_where 只在 PostgreSQL 上生效
        Index(
            "ha_current_unique",
            "challenge_id",
            "hypothesis_idx",
            unique=True,
            sqlite_where=text("is_current = 1"),
            postgresql_where=text("is_current = TRUE"),
        ),
        Index(
            "ha_current_lookup",
            "challenge_id",
            "hypothesis_idx",
            "is_current",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # ===== 主锚点 =====
    challenge_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("challenges.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    hypothesis_idx: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    hypothesis_id: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)

    # ===== 版本管理 =====
    version_num: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("hypothesis_assessments.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # full=首次创建 / re_judged=重新审查 / text_revision=纯文字修订
    revision_type: Mapped[str] = mapped_column(String(20), nullable=False, default="full")

    # ===== 正式结论（P4）=====
    conclusion: Mapped[str] = mapped_column(String(30), nullable=False)
    conclusion_reasoning: Mapped[str] = mapped_column(Text, nullable=False)

    # ===== 依据状态（P4，与 conclusion 分开存储）=====
    basis_status: Mapped[str | None] = mapped_column(String(100), nullable=True)
    basis_status_detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ===== Scope 快照（P5）=====
    evidence_ids_in_scope: Mapped[str] = mapped_column(Text, nullable=False)
    evaluation_ids_in_scope: Mapped[str] = mapped_column(Text, nullable=False)

    # ===== 正式审查归档快照（P6）=====
    # JSON.dumps({hypothesis, evidences, evaluations, assessment, archived_at})
    archive_snapshot: Mapped[str] = mapped_column(Text, nullable=False)

    # ===== Stale 过期状态（P8）=====
    is_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    stale_first_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    stale_first_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # ===== 时间戳 =====
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    # ===== 反向关联 =====
    history_entries: Mapped[list["HypothesisAssessmentHistory"]] = relationship(
        back_populates="assessment",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class HypothesisAssessmentHistory(Base):
    """HypothesisAssessment History（S4 Phase 1 新增，append-only）。

    只有 3 种 action（P8.6：Stale 变化本身不追加 History）：
        create          — 首次创建
        re_judged       — 重新审查（形成新版本）
        text_revision   — 纯文字修订（只记录 diff，不复制新快照）

    FK 级联：Assessment 物理删除 → History 也物理删（CASCADE）。
    """

    __tablename__ = "hypothesis_assessment_history"
    __table_args__ = (
        CheckConstraint(
            "action IN ('create','re_judged','text_revision')",
            name="hah_action_check",
        ),
        Index(
            "hah_assessment_idx",
            "assessment_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # ===== 关联 =====
    assessment_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("hypothesis_assessments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    challenge_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("challenges.id", ondelete="CASCADE"),
        nullable=False,
    )
    hypothesis_idx: Mapped[int] = mapped_column(Integer, nullable=False)

    # ===== 操作类型 =====
    action: Mapped[str] = mapped_column(String(30), nullable=False, index=True)

    # ===== 结论对比 =====
    previous_conclusion: Mapped[str | None] = mapped_column(String(30), nullable=True)
    new_conclusion: Mapped[str | None] = mapped_column(String(30), nullable=True)

    # ===== Scope 对比 =====
    previous_scope_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_scope_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ===== 文字修订 diff（P7.8）=====
    text_diff: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ===== 来源 =====
    by: Mapped[str] = mapped_column(String(20), nullable=False, default="user")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ===== 时间 =====
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, index=True
    )

    # ===== 反向关联 =====
    assessment: Mapped[HypothesisAssessment] = relationship(back_populates="history_entries")
