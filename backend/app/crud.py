"""业务逻辑层。

阶段 1：Project CRUD
阶段 2.2：Challenge CRUD + 序列化
"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3  # 只用于 SQLite lock 失败异常精准识别
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import desc
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from . import models, schemas
from .schemas import EvidenceEvaluationAIOutput  # noqa: F401 — _apply_ai_to_evaluation type hint


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =====================================================================
# 阶段 1：Project CRUD（必须完整保留）
# =====================================================================


def create_project(db: Session, payload: schemas.ProjectCreate) -> models.Project:
    db_obj = models.Project(**payload.model_dump())
    db.add(db_obj)
    db.commit()
    db.refresh(db_obj)
    return db_obj


def list_projects(db: Session) -> list[models.Project]:
    return (
        db.query(models.Project)
        .filter(models.Project.is_deleted.is_(False))  # Step 3.2
        .order_by(models.Project.updated_at.desc(), models.Project.id.desc())
        .all()
    )


def get_project(db: Session, project_id: int) -> models.Project:
    obj = db.get(models.Project, project_id)
    if obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"方案 #{project_id} 不存在",
        )
    # Step 3.2：软删 → 410
    if obj.is_deleted:
        _emit_410("方案", project_id)
    return obj


def update_project(
    db: Session, project_id: int, payload: schemas.ProjectUpdate
) -> models.Project:
    obj = get_project(db, project_id)
    # exclude_unset=True：只覆盖请求里显式提供的字段
    # 再排除 None：区分"没改"和"显式设为 None"
    patch = {
        k: v
        for k, v in payload.model_dump(exclude_unset=True, exclude_none=False).items()
        if v is not None
    }
    if "project_name" in patch and not patch["project_name"].strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="项目名称不能为空或纯空白",
        )
    for field, value in patch.items():
        setattr(obj, field, value)
    obj.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(obj)
    return obj


def delete_project(db: Session, project_id: int) -> None:
    """项目物理删除（底层备用，Step 3.2 业务层改走 delete_project_soft）。"""
    obj = db.get(models.Project, project_id)
    if obj is not None:
        db.delete(obj)
        db.commit()
    return None


# =====================================================================
# Step 3.2：三层软删除与恢复（Project / Challenge / Evidence）
# =====================================================================


def _append_audit_log(
    db: Session,
    *,
    entity_type: str,
    entity_id: int,
    action: str,
    cascade_source: str,
    deleted_reason: str | None = None,
    parent_entity_type: str | None = None,
    parent_entity_id: int | None = None,
) -> None:
    """统一 AuditLog 追加 helper（append-only）。"""
    h = models.AuditLog(
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        cascade_source=cascade_source,
        deleted_reason=deleted_reason,
        parent_entity_type=parent_entity_type,
        parent_entity_id=parent_entity_id,
    )
    db.add(h)


# --- 查询过滤：默认排除软删 ---


def _project_active_filter(q):
    """Project 查询默认排除 is_deleted=TRUE。"""
    return q.filter(models.Project.is_deleted.is_(False))


def _challenge_active_filter(q):
    """Challenge 查询默认排除 is_deleted=TRUE。"""
    return q.filter(models.Challenge.is_deleted.is_(False))


def _evidence_active_filter(q):
    """Evidence 查询默认排除 is_deleted=TRUE。"""
    return q.filter(models.Evidence.is_deleted.is_(False))


def _check_no_parent_deleted(
    db: Session,
    *,
    project_id: int | None = None,
    challenge_id: int | None = None,
) -> None:
    """检查父级是否软删。父级仍处于删除状态 → raise HTTPException。

    用于恢复前校验（R1 规则）。
    """
    if project_id is not None:
        pr = db.get(models.Project, project_id)
        if pr is not None and pr.is_deleted:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"所属方案 #{project_id} 已删除，请先恢复父级",
            )
    if challenge_id is not None:
        ch = db.get(models.Challenge, challenge_id)
        if ch is not None and ch.is_deleted:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"所属质询 #{challenge_id} 已删除，请先恢复父级",
            )


def _emit_410(entity_type: str, entity_id: int) -> None:
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail=f"{entity_type} #{entity_id} 已删除（410 Gone）",
    )


def get_project_or_410(db: Session, project_id: int) -> models.Project:
    """Project 详情：不存在 → 404；软删 → 410。"""
    obj = db.get(models.Project, project_id)
    if obj is None:
        raise HTTPException(404, f"方案 #{project_id} 不存在")
    if obj.is_deleted:
        _emit_410("方案", project_id)
    return obj


def get_challenge_or_410(db: Session, challenge_id: int) -> models.Challenge:
    """Challenge 详情：不存在 → 404；自身软删或 Project 软删 → 410。"""
    obj = db.get(models.Challenge, challenge_id)
    if obj is None:
        raise HTTPException(404, f"质询记录 #{challenge_id} 不存在")
    if obj.is_deleted:
        _emit_410("质询", challenge_id)
    if obj.project.is_deleted:
        _emit_410("方案", obj.project_id)
    return obj


def get_evidence_or_410(db: Session, evidence_id: int) -> models.Evidence:
    """Evidence 详情：不存在 → 404；自身软删或 Challenge/Project 软删 → 410。"""
    obj = db.get(models.Evidence, evidence_id)
    if obj is None:
        raise HTTPException(404, f"证据 #{evidence_id} 不存在")
    if obj.is_deleted:
        _emit_410("证据", evidence_id)
    ch = db.get(models.Challenge, obj.challenge_id)
    if ch is None or ch.is_deleted:
        _emit_410("质询", obj.challenge_id)
    if ch.project.is_deleted:
        _emit_410("方案", ch.project_id)
    return obj


# --- Project 软删/恢复 ---


def delete_project_soft(db: Session, project_id: int) -> models.Project:
    """Project 级联软删除。

    事务内完成：
      Project.is_deleted = TRUE
        → 级联 Challenge（project_cascade）
          → 级联 Evidence（challenge_cascade）
            → EvidenceEvaluation → withdrawn + History(evidence_deleted)
      + 各层 AuditLog

    幂等：已软删 → 返回原对象（deleted_reason 保持）。
    """
    pr = db.get(models.Project, project_id)
    if pr is None:
        raise HTTPException(404, f"方案 #{project_id} 不存在")
    if pr.is_deleted:
        # 幂等：已软删，不再重复处理
        db.commit()
        return pr

    try:
        # 1. Project 自身软删
        pr.is_deleted = True
        pr.deleted_at = _utcnow()
        pr.deleted_reason = "user_deleted"
        db.flush()

        # 2. 级联 Challenge
        for ch in db.query(models.Challenge).filter(
            models.Challenge.project_id == project_id,
            models.Challenge.is_deleted.is_(False),
        ).all():
            ch.is_deleted = True
            ch.deleted_at = _utcnow()
            ch.deleted_reason = "project_cascade"
            db.flush()

            # 3. 级联 Evidence
            for ev in db.query(models.Evidence).filter(
                models.Evidence.challenge_id == ch.id,
                models.Evidence.is_deleted.is_(False),
            ).all():
                ev.is_deleted = True
                ev.deleted_at = _utcnow()
                ev.deleted_reason = "challenge_cascade"
                db.flush()

                # 4. EvidenceEvaluation 撤回（只处理非 withdrawn）
                _cascade_withdraw_evaluations_for_evidence(db, ev.id)

                # 4a. Evidence 级联 AuditLog
                _append_audit_log(
                    db,
                    entity_type="evidence", entity_id=ev.id,
                    action="soft_deleted", cascade_source="parent_cascade",
                    deleted_reason="challenge_cascade",
                    parent_entity_type="challenge", parent_entity_id=ch.id,
                )
                db.flush()

            _append_audit_log(
                db,
                entity_type="challenge", entity_id=ch.id,
                action="soft_deleted", cascade_source="parent_cascade",
                deleted_reason="project_cascade",
                parent_entity_type="project", parent_entity_id=project_id,
            )
            db.flush()

        _append_audit_log(
            db,
            entity_type="project", entity_id=pr.id,
            action="soft_deleted", cascade_source="user",
            deleted_reason="user_deleted",
        )
        db.flush()
        db.commit()

    except Exception:
        db.rollback()
        raise

    db.refresh(pr)
    return pr


def restore_project(db: Session, project_id: int) -> models.Project:
    """Project 级联恢复（R1-R4 规则）。

    - 只恢复 deleted_reason='project_cascade' 的 Challenge（R2）
    - Challenge 恢复时级联恢复自己级联删除的 Evidence（'challenge_cascade'）
    - 不恢复用户主动删除的 Challenge/Evidence（R2, R3）
    - 恢复 Evidence 时不自动恢复 Evaluation（产品规则）
    """
    pr = db.get(models.Project, project_id)
    if pr is None:
        raise HTTPException(404, f"方案 #{project_id} 不存在")
    if not pr.is_deleted:
        # 幂等
        db.commit()
        return pr


    try:
        # 1. Project 自身恢复
        pr.is_deleted = False
        pr.deleted_at = None
        pr.deleted_reason = None
        db.flush()

        # 2. 级联恢复 Challenge（只匹配 project_cascade）
        restored_challenge_ids: list[int] = []
        for ch in db.query(models.Challenge).filter(
            models.Challenge.project_id == project_id,
            models.Challenge.is_deleted.is_(True),
            models.Challenge.deleted_reason == "project_cascade",
        ).all():
            ch.is_deleted = False
            ch.deleted_at = None
            ch.deleted_reason = None
            restored_challenge_ids.append(ch.id)
            db.flush()

            # 3. Challenge 级联恢复 Evidence（只匹配 challenge_cascade）
            for ev in db.query(models.Evidence).filter(
                models.Evidence.challenge_id == ch.id,
                models.Evidence.is_deleted.is_(True),
                models.Evidence.deleted_reason == "challenge_cascade",
            ).all():
                ev.is_deleted = False
                ev.deleted_at = None
                ev.deleted_reason = None
                db.flush()

                _append_audit_log(
                    db,
                    entity_type="evidence", entity_id=ev.id,
                    action="restored", cascade_source="parent_cascade",
                    deleted_reason="challenge_cascade",
                    parent_entity_type="challenge", parent_entity_id=ch.id,
                )
                db.flush()

            _append_audit_log(
                db,
                entity_type="challenge", entity_id=ch.id,
                action="restored", cascade_source="parent_cascade",
                deleted_reason="project_cascade",
                parent_entity_type="project", parent_entity_id=project_id,
            )
            db.flush()

        _append_audit_log(
            db,
            entity_type="project", entity_id=pr.id,
            action="restored", cascade_source="user",
            deleted_reason=None,
        )
        db.flush()
        db.commit()

    except Exception:
        db.rollback()
        raise

    db.refresh(pr)
    return pr


# --- Challenge 软删/恢复 ---


def delete_challenge_soft(db: Session, challenge_id: int) -> models.Challenge:
    """Challenge 级联软删除。

    事务内完成：
      Challenge.is_deleted = TRUE
        → 级联 Evidence（challenge_cascade）
          → EvidenceEvaluation → withdrawn + History(evidence_deleted)
      + 各层 AuditLog
    """
    ch = db.get(models.Challenge, challenge_id)
    if ch is None:
        raise HTTPException(404, f"质询记录 #{challenge_id} 不存在")
    if ch.is_deleted:
        db.commit()
        return ch


    try:
        ch.is_deleted = True
        ch.deleted_at = _utcnow()
        ch.deleted_reason = "user_deleted"
        db.flush()

        for ev in db.query(models.Evidence).filter(
            models.Evidence.challenge_id == challenge_id,
            models.Evidence.is_deleted.is_(False),
        ).all():
            ev.is_deleted = True
            ev.deleted_at = _utcnow()
            ev.deleted_reason = "challenge_cascade"
            db.flush()
            _cascade_withdraw_evaluations_for_evidence(db, ev.id)

            _append_audit_log(
                db,
                entity_type="evidence", entity_id=ev.id,
                action="soft_deleted", cascade_source="parent_cascade",
                deleted_reason="challenge_cascade",
                parent_entity_type="challenge", parent_entity_id=challenge_id,
            )
            db.flush()

        _append_audit_log(
            db,
            entity_type="challenge", entity_id=ch.id,
            action="soft_deleted", cascade_source="user",
            deleted_reason="user_deleted",
        )
        db.flush()
        db.commit()

    except Exception:
        db.rollback()
        raise

    db.refresh(ch)
    return ch


def restore_challenge(db: Session, challenge_id: int) -> models.Challenge:
    """Challenge 恢复。

    R1：Project 已软删 → 禁止
    R2：只恢复自己级联删除的 Evidence（challenge_cascade）
    """
    ch = db.get(models.Challenge, challenge_id)
    if ch is None:
        raise HTTPException(404, f"质询记录 #{challenge_id} 不存在")
    if not ch.is_deleted:
        db.commit()
        return ch

    # R1：父级检查
    _check_no_parent_deleted(db, project_id=ch.project_id)


    try:
        ch.is_deleted = False
        ch.deleted_at = None
        ch.deleted_reason = None
        db.flush()

        for ev in db.query(models.Evidence).filter(
            models.Evidence.challenge_id == challenge_id,
            models.Evidence.is_deleted.is_(True),
            models.Evidence.deleted_reason == "challenge_cascade",
        ).all():
            ev.is_deleted = False
            ev.deleted_at = None
            ev.deleted_reason = None
            db.flush()

            _append_audit_log(
                db,
                entity_type="evidence", entity_id=ev.id,
                action="restored", cascade_source="parent_cascade",
                deleted_reason="challenge_cascade",
                parent_entity_type="challenge", parent_entity_id=challenge_id,
            )
            db.flush()

        _append_audit_log(
            db,
            entity_type="challenge", entity_id=ch.id,
            action="restored", cascade_source="user",
            deleted_reason=None,
        )
        db.flush()
        db.commit()

    except Exception:
        db.rollback()
        raise

    db.refresh(ch)
    return ch


# --- Evidence 软删/恢复 ---


def delete_evidence_soft(db: Session, evidence_id: int) -> models.Evidence:
    """Evidence 软删除。

    - 自身软删（user_deleted）
    - 级联 EvidenceEvaluation withdrawn + History(evidence_deleted)
    """
    ev = db.get(models.Evidence, evidence_id)
    if ev is None:
        raise HTTPException(404, f"证据 #{evidence_id} 不存在")
    if ev.is_deleted:
        db.commit()
        return ev


    try:
        ev.is_deleted = True
        ev.deleted_at = _utcnow()
        ev.deleted_reason = "user_deleted"
        db.flush()

        _cascade_withdraw_evaluations_for_evidence(db, evidence_id)

        _append_audit_log(
            db,
            entity_type="evidence", entity_id=evidence_id,
            action="soft_deleted", cascade_source="user",
            deleted_reason="user_deleted",
        )
        db.flush()

        # Phase 2b: Evidence 软删除 → Assessment Stale（P8.1 第 2 条）
        # 第二次 flush 之后，Evidence is_deleted=TRUE 已落 SQLite
        if ev.hypothesis_idx is not None:
            _stale_if_in_history_scope(
                db, ev.challenge_id, ev.hypothesis_idx,
                evidence_id=evidence_id, reason="evidence_deleted",
            )

        db.commit()

    except OperationalError as e:
        db.rollback()
        if _is_sqlite_lock_error(e):
            raise HTTPException(
                status_code=503,
                detail="数据库暂时被其他操作锁定，请稍后重试。",
            ) from e
        raise
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(ev)
    return ev


def restore_evidence(db: Session, evidence_id: int) -> models.Evidence:
    """Evidence 恢复。

    R1：Challenge 或 Project 已软删 → 禁止
    """
    ev = db.get(models.Evidence, evidence_id)
    if ev is None:
        raise HTTPException(404, f"证据 #{evidence_id} 不存在")
    if not ev.is_deleted:
        db.commit()
        return ev

    # R1：父级检查
    _check_no_parent_deleted(db, challenge_id=ev.challenge_id)


    try:
        ev.is_deleted = False
        ev.deleted_at = None
        ev.deleted_reason = None
        db.flush()

        _append_audit_log(
            db,
            entity_type="evidence", entity_id=evidence_id,
            action="restored", cascade_source="user",
            deleted_reason=None,
        )
        db.flush()

        # Phase 2b: Evidence 恢复 → 重新进入实时 Scope → Assessment Stale（P8.1 第 8 条）
        # 第二次 flush 之后，Evidence is_deleted=FALSE 已落 SQLite
        if ev.hypothesis_idx is not None and _evidence_enters_real_time_scope(db, ev):
            _maybe_mark_assessment_stale(
                db, ev.challenge_id, ev.hypothesis_idx, "evidence_added_new",
            )

        db.commit()

    except OperationalError as e:
        db.rollback()
        if _is_sqlite_lock_error(e):
            raise HTTPException(
                status_code=503,
                detail="数据库暂时被其他操作锁定，请稍后重试。",
            ) from e
        raise
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(ev)
    return ev


# --- Evaluation 级联撤回（Evidence 被软删时调用）---


def _cascade_withdraw_evaluations_for_evidence(
    db: Session, evidence_id: int
) -> None:
    """Evidence 级联撤回 Evaluation。

    只处理 status != withdrawn 的。已 withdrawn 的跳过（不重复处理）。
    每条撤回都追加 History(action='evidence_deleted')。

    必须在同一个事务内调用方 commit 前执行。
    """
    for eval in db.query(models.EvidenceEvaluation).filter(
        models.EvidenceEvaluation.evidence_id == evidence_id,
        models.EvidenceEvaluation.status != "withdrawn",
    ).all():
        prev_status = eval.status
        eval.status = "withdrawn"
        db.flush()
        _append_history(
            db,
            evaluation_id=eval.id,
            action="evidence_deleted",
            previous_status=prev_status,
            new_status="withdrawn",
        )
        db.flush()


# =====================================================================
# 阶段 2.2：Challenge
# =====================================================================


def get_project_or_404(db: Session, project_id: int) -> models.Project:
    """projects 路由和 challenges 路由共用的 helper。"""
    return get_project(db, project_id)


def list_challenges(db: Session, project_id: int) -> list[models.Challenge]:
    return (
        db.query(models.Challenge)
        .filter(models.Challenge.project_id == project_id)
        .filter(models.Challenge.is_deleted.is_(False))  # Step 3.2
        .order_by(desc(models.Challenge.created_at))
        .all()
    )


def get_challenge(db: Session, challenge_id: int) -> models.Challenge:
    obj = db.get(models.Challenge, challenge_id)
    if obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"质询记录 #{challenge_id} 不存在",
        )
    # Step 3.2：Challenge 自身软删 → 410
    if obj.is_deleted:
        _emit_410("质询", challenge_id)
    # Step 3.2：父级 Project 软删 → 410
    if obj.project.is_deleted:
        _emit_410("方案", obj.project_id)
    return obj


def _redact_safe(msg: str) -> str:
    safe = (msg or "")[:500]
    for bad in ("sk-", "api_key", "authorization", "bearer", "password", "traceback"):
        safe = safe.replace(bad.lower(), "[REDACTED]")
    return safe


def create_challenge_succeeded(
    db: Session,
    project_id: int,
    output: schemas.ChallengeOutput,
    model_name: str,
) -> models.Challenge:
    """创建状态为 succeeded 的 Challenge，并为每条 Hypothesis 注入稳定 hypothesis_id。

    ID 格式：h_{uuid4().hex[:10]}_{idx}
      - 每轮 Challenge 创建前统一生成
      - 同一 Challenge 内天然不重复（idx 递增）
      - 跨 Challenge 靠 uuid4 保证唯一性
      - 历史 Challenge 无 ID 的继续兼容（注入只对新 Challenge 生效）
    """
    import uuid

    # 统一为每条 Hypothesis 生成稳定 ID（无条件覆盖，冻结规则要求）
    for idx, hyp in enumerate(output.hypotheses):
        hyp.hypothesis_id = f"h_{uuid.uuid4().hex[:10]}_{idx}"

    obj = models.Challenge(
        project_id=project_id,
        status="succeeded",
        hypotheses_json=output.model_dump_json(),
        questions_json=None,
        model_name=model_name,
        error_message=None,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


def create_challenge_failed(
    db: Session,
    project_id: int,
    model_name: str,
    error_code: str,
    error_message: str,
) -> models.Challenge:
    obj = models.Challenge(
        project_id=project_id,
        status="failed",
        hypotheses_json=None,
        questions_json=None,
        model_name=model_name,
        error_message=(
            f"{error_code}: {_redact_safe(error_message)}"
            if error_code
            else _redact_safe(error_message)
        ),
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return obj


def serialize_challenge_response(
    challenge: models.Challenge, *, project_name: str | None = None
) -> schemas.ChallengeResponse:
    hypotheses: list[schemas.Hypothesis] = []
    questions: list[schemas.ChallengeQuestion] = []

    if challenge.status == "succeeded" and challenge.hypotheses_json:
        try:
            parsed = schemas.ChallengeOutput.model_validate_json(
                challenge.hypotheses_json
            )
            hypotheses = parsed.hypotheses
            questions = parsed.questions
        except Exception:
            hypotheses, questions = [], []

    return schemas.ChallengeResponse(
        id=challenge.id,
        project_id=challenge.project_id,
        project_name=project_name,
        status=challenge.status,
        model_name=challenge.model_name,
        hypotheses=hypotheses,
        questions=questions,
        created_at=challenge.created_at,
        error_message=challenge.error_message,
    )


def serialize_challenge_list_item(
    challenge: models.Challenge,
) -> schemas.ChallengeListItem:
    return schemas.ChallengeListItem(
        id=challenge.id,
        project_id=challenge.project_id,
        status=challenge.status,
        model_name=challenge.model_name,
        created_at=challenge.created_at,
        error_message=challenge.error_message,
    )


# =====================================================================
# 阶段 3.0：Evidence CRUD
# =====================================================================


def create_evidence(
    db: Session, payload: schemas.EvidenceCreate
) -> models.Evidence:
    """创建 Evidence 记录。

    校验规则：
      1. challenge_id 必须存在 → 否则 404
      2. Challenge.status 必须是 "succeeded" → 否则 400（failed 质询不挂证据）
      3. project_id 从 Challenge.project_id 自动复制，不信任前端提交
      4. hypothesis_idx 非 null 时，反序列化 hypotheses_json 检查越界
         （null 合法，代表"属于本次 Challenge 但不针对某条具体假设"）
    """
    challenge = db.get(models.Challenge, payload.challenge_id)
    if challenge is None:
        raise HTTPException(
            status_code=404,
            detail=f"Challenge #{payload.challenge_id} 不存在",
        )
    if challenge.status != "succeeded":
        raise HTTPException(
            status_code=400,
            detail=f"Challenge #{challenge.id} 状态为 {challenge.status!r}，不能登记证据",
        )

    # hypothesis_idx 非 null → 边界校验
    if payload.hypothesis_idx is not None:
        hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
        if not parse_ok:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Challenge #{challenge.id} 的 hypotheses_json 无法解析，"
                    "无法校验 hypothesis_idx 边界。请联系开发者检查数据库完整性。"
                ),
            )
        if payload.hypothesis_idx >= len(hypotheses):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"hypothesis_idx={payload.hypothesis_idx} 越界，"
                    f"该 Challenge 只有 {len(hypotheses)} 条假设"
                    + (f"（下标 0–{len(hypotheses) - 1}）" if len(hypotheses) > 0 else "")
                ),
            )

        # S2：禁止关联 withdrawn 的 Hypothesis（产品规则 P3 — 撤回后禁止新建评价）
        if hypotheses[payload.hypothesis_idx].status == "withdrawn":
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Hypothesis[{payload.hypothesis_idx}] 已经 withdrawn，"
                    "不能创建关联 Evidence 或 Evaluation"
                ),
            )

    # EvidenceType Enum → str（ORM 存 String 列）
    etype_value = (
        payload.evidence_type.value
        if isinstance(payload.evidence_type, schemas.EvidenceType)
        else payload.evidence_type
    )

    obj = models.Evidence(
        challenge_id=challenge.id,
        project_id=challenge.project_id,  # 自动复制
        hypothesis_idx=payload.hypothesis_idx,
        name=payload.name,
        evidence_type=etype_value,
        source=payload.source,
        summary=payload.summary,
        status="pending",  # 新建默认 pending
    )
    db.add(obj)
    # Phase 2b: flush 让 obj.id 可用 → Stale Core UPDATE 需要 obj.id + 同事务原子性
    try:
        db.flush()  # flush pending INSERT → SQLite 有 obj 行但未 COMMIT
        # 实时 Scope 资格判断 → 进入则触发 Stale
        if _evidence_enters_real_time_scope(db, obj):
            _maybe_mark_assessment_stale(
                db, challenge.id, obj.hypothesis_idx, "evidence_added_new"
            )
        db.commit()
    except OperationalError as e:
        db.rollback()
        if _is_sqlite_lock_error(e):
            raise HTTPException(
                status_code=503,
                detail="数据库暂时被其他操作锁定，请稍后重试。",
            ) from e
        raise
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    db.refresh(obj)
    return obj


def get_evidence_by_id(db: Session, evidence_id: int) -> models.Evidence | None:
    """按 ID 查询 Evidence；不存在返回 None（CRUD 统一风格）。

    Step 3.2：自身软删 → 返回 None（路由层会统一 404）。
    父级软删（Challenge/Project）在路由层或 get_evidence_or_410 里处理。
    """
    obj = db.get(models.Evidence, evidence_id)
    if obj is None or obj.is_deleted:
        return None
    # 父级软删 → 410
    ch = db.get(models.Challenge, obj.challenge_id)
    if ch is None or ch.is_deleted or ch.project.is_deleted:
        _emit_410("证据", evidence_id)
    return obj


def get_project_evidences(db: Session, project_id: int) -> list[models.Evidence]:
    """查询某个 Project 下的全部 Evidence。

    Step 3.2：默认排除 is_deleted=TRUE + Challenge/Project 级联软删的。
    排序规则：created_at DESC, id DESC。
    """
    return (
        db.query(models.Evidence)
        .filter(models.Evidence.project_id == project_id)
        .filter(models.Evidence.is_deleted.is_(False))  # Step 3.2
        .order_by(
            models.Evidence.created_at.desc(),
            models.Evidence.id.desc(),
        )
        .all()
    )


def update_evidence(
    db: Session, evidence_id: int, patch: schemas.EvidenceUpdate
) -> models.Evidence:
    """更新 Evidence。

    使用 EvidenceUpdate.model_fields_set 判断哪些字段被**实际提交**。
    业务层规则：
      - name / evidence_type / status：允许不提交，但**显式提交 null 必须拒绝** → 422
      - source / summary：允许显式 null → 清空 DB 字段
      - hypothesis_idx：允许显式 null → 解除假设关联；非 null 重新校验边界
      - status 合法转换遵守 EVIDENCE_STATUS_ALLOWED_NEXT
    """
    obj = db.get(models.Evidence, evidence_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"Evidence #{evidence_id} 不存在")

    submitted = patch.model_fields_set

    # 1. 拒绝 name / evidence_type / status 的显式 null
    for field_name in ("name", "evidence_type", "status"):
        if field_name in submitted and getattr(patch, field_name) is None:
            raise HTTPException(
                status_code=422,
                detail=f"字段 {field_name} 不允许显式提交 null",
            )

    # 2. status 状态转换校验
    if "status" in submitted:
        new_status_value = (
            patch.status.value
            if isinstance(patch.status, schemas.EvidenceStatus)
            else patch.status
        )
        allowed_next = schemas.EVIDENCE_STATUS_ALLOWED_NEXT.get(obj.status, set())
        if new_status_value not in allowed_next:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"非法状态转换：{obj.status!r} → {new_status_value!r}。"
                    f"允许：{sorted(allowed_next) or '无'}"
                ),
            )
        setattr(obj, "status", new_status_value)

    # 3. hypothesis_idx 边界校验（非 null 时）
    if "hypothesis_idx" in submitted and patch.hypothesis_idx is not None:
        challenge = db.get(models.Challenge, obj.challenge_id)
        if challenge is None or challenge.status != "succeeded":
            raise HTTPException(
                status_code=400,
                detail="关联的 Challenge 不可用，无法更新 hypothesis_idx",
            )
        hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
        if not parse_ok:
            raise HTTPException(
                status_code=400,
                detail="关联 Challenge 的 hypotheses_json 无法解析，无法校验 hypothesis_idx 边界",
            )
        if patch.hypothesis_idx >= len(hypotheses):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"hypothesis_idx={patch.hypothesis_idx} 越界，"
                    f"该 Challenge 只有 {len(hypotheses)} 条假设"
                ),
            )

        # S2：禁止改关联到 withdrawn 的 Hypothesis
        if hypotheses[patch.hypothesis_idx].status == "withdrawn":
            raise HTTPException(
                status_code=400,
                detail=f"Hypothesis[{patch.hypothesis_idx}] 已 withdrawn，不能关联 Evidence",
            )

    # 4. 其他字段直接 setattr（包括 source/summary/hypothesis_idx 的显式 null）
    #    注意：保存 hypothesis_idx 旧值（在 setattr 之前）
    old_hypothesis_idx = obj.hypothesis_idx  # setattr 之前！
    for field_name in submitted:
        if field_name in ("name", "evidence_type"):
            val = getattr(patch, field_name)
            # EvidenceType Enum → str
            val = val.value if isinstance(val, schemas.EvidenceType) else val
            setattr(obj, field_name, val)
        elif field_name == "status":
            continue  # 已单独处理过
        else:
            setattr(obj, field_name, getattr(patch, field_name))

    # Phase 2b: Stale 触发（在 flush 之后、commit 之前）
    # --- 先 flush 让所有 ORM 脏状态落 SQLite ---
    # --- 再 Stale（Core UPDATE 能看到最新 obj 状态）---
    # 注意：L931 已 setattr obj.status，L973 已 setattr obj.hypothesis_idx 等

    try:
        # flush 让所有 ORM 脏落 SQLite（Evidence.status 新值、hypothesis_idx 新值都可见）
        db.flush()

        # --- Stale 触发 1：Evidence status 变化（P8.1 第 3 条）---
        if "status" in submitted:
            _stale_if_in_history_scope(
                db, obj.challenge_id, obj.hypothesis_idx if obj.hypothesis_idx is not None else -1,
                evidence_id=obj.id, reason="evidence_status_changed",
            )

        # --- Stale 触发 2：Evidence hypothesis_idx 归属变化（P8.1 第 8 条）---
        # L973 setattr 已完成，obj.hypothesis_idx 已是新值；obj 进入实时 Scope 判断新归属
        # 旧归属在 L934 校验后、L973 setattr 之前已保存在 submitted 里：通过 patch 取值
        if "hypothesis_idx" in submitted:
            new_idx = obj.hypothesis_idx  # 现在是新值（setattr 之后）
            old_idx = old_hypothesis_idx  # setattr 之前保存的旧值

            # 旧归属：Evidence 出旧 Scope → 旧 Assessment Stale
            # 注意：即使 old_idx 之前是 NULL → 不触发（旧 Assessment 不存在或旧 Evidence 不属于它）
            if old_idx is not None:
                # 旧归属的 Evidence ID 可能不在旧 Assessment 历史 Scope → _stale_if_in_history_scope 内部跳过
                _stale_if_in_history_scope(
                    db, obj.challenge_id, old_idx,
                    evidence_id=obj.id, reason="evidence_scope_departed",
                )

            # 新归属：Evidence 进入新 Scope（或出 NULL 归属）
            if new_idx is not None and new_idx != old_idx:
                if _evidence_enters_real_time_scope(db, obj):
                    _maybe_mark_assessment_stale(
                        db, obj.challenge_id, new_idx, "evidence_scope_entered"
                    )

        db.commit()
    except OperationalError as e:
        db.rollback()
        if _is_sqlite_lock_error(e):
            raise HTTPException(
                status_code=503,
                detail="数据库暂时被其他操作锁定，请稍后重试。",
            ) from e
        raise
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(obj)
    return obj


def delete_evidence(db: Session, evidence_id: int) -> None:
    """Evidence 软删除（Step 3.2：业务层改走 delete_evidence_soft）。"""
    ev = delete_evidence_soft(db, evidence_id)
    return None


# =====================================================================
# 内部工具函数
# =====================================================================


def _parse_challenge_hypotheses(challenge: models.Challenge) -> tuple[list[schemas.Hypothesis], bool]:
    """从 Challenge.hypotheses_json 反序列化出 hypotheses 数组。

    返回 (hypotheses_list, parse_ok)：
      - hypotheses_json 为空  → ([], True)   正常：确实没有假设
      - 解析 / 校验失败        → ([], False)  异常：数据损坏或格式错误
      - 正常解析               → ([H1,H2,...], True)

    调用方：create_evidence / update_evidence。
      hypothesis_idx 非 null 时 parse_ok=False 要明确返回 400，
      hypothesis_idx 为 null 时不需要解析假设数据，正常继续。
    """
    if not challenge.hypotheses_json:
        return [], True
    try:
        parsed = schemas.ChallengeOutput.model_validate_json(challenge.hypotheses_json)
        return parsed.hypotheses, True
    except Exception:
        return [], False


# =====================================================================
# Phase 1 Step 2.2：EvidenceEvaluation CRUD
# =====================================================================

# 状态机允许转换
_EVAL_STATUS_ALLOWED_NEXT: dict[str, set[str]] = {
    "linked":        {"ai_suggested", "user_confirmed", "withdrawn"},
    "ai_suggested":  {"user_confirmed", "withdrawn"},
    "user_confirmed": {"withdrawn"},
    "withdrawn":     {"linked", "ai_suggested", "user_confirmed"},  # 重新激活走"重新创建"路径
}

_ACTIVE_STATUSES = {"linked", "ai_suggested", "user_confirmed"}


def _serialize_eval_response(
    ev: models.EvidenceEvaluation,
) -> schemas.EvidenceEvaluationResponse:
    """ORM Evaluation → API Response。

    current_ai_key_points 是 TEXT 列（存 JSON.dumps(list)），
    反序列化回 list[str] 再填 Response。
    """
    key_points_list: list[str] | None = None
    if ev.current_ai_key_points:
        try:
            key_points_list = json.loads(ev.current_ai_key_points)
        except Exception:
            key_points_list = None

    return schemas.EvidenceEvaluationResponse(
        id=ev.id,
        evidence_id=ev.evidence_id,
        challenge_id=ev.challenge_id,
        hypothesis_idx=ev.hypothesis_idx,
        hypothesis_id=ev.hypothesis_id,
        status=ev.status,
        current_ai_direction=ev.current_ai_direction,
        current_ai_confidence=ev.current_ai_confidence,
        current_ai_reasoning=ev.current_ai_reasoning,
        current_ai_key_points=key_points_list,
        current_ai_model=ev.current_ai_model,
        current_ai_prompt_hash=ev.current_ai_prompt_hash,
        current_ai_generated_at=ev.current_ai_generated_at,
        user_direction=ev.user_direction,
        user_reasoning=ev.user_reasoning,
        user_confirmed_at=ev.user_confirmed_at,
        hypothesis_content_snapshot=ev.hypothesis_content_snapshot,
        evidence_summary_snapshot=ev.evidence_summary_snapshot,
        created_at=ev.created_at,
        updated_at=ev.updated_at,
    )


def _serialize_eval_list_item(
    ev: models.EvidenceEvaluation,
) -> schemas.EvidenceEvaluationListItem:
    return schemas.EvidenceEvaluationListItem(
        id=ev.id,
        evidence_id=ev.evidence_id,
        challenge_id=ev.challenge_id,
        hypothesis_idx=ev.hypothesis_idx,
        hypothesis_id=ev.hypothesis_id,
        status=ev.status,
        current_ai_direction=ev.current_ai_direction,
        current_ai_confidence=ev.current_ai_confidence,
        user_direction=ev.user_direction,
        created_at=ev.created_at,
        updated_at=ev.updated_at,
    )


def _serialize_eval_history_list(
    entries: list[models.EvidenceEvaluationHistory],
) -> list[schemas.EvidenceEvaluationHistoryItem]:
    return [
        schemas.EvidenceEvaluationHistoryItem(
            id=h.id,
            evaluation_id=h.evaluation_id,
            action=h.action,
            previous_status=h.previous_status,
            new_status=h.new_status,
            previous_ai_direction=h.previous_ai_direction,
            new_ai_direction=h.new_ai_direction,
            previous_ai_confidence=h.previous_ai_confidence,
            new_ai_confidence=h.new_ai_confidence,
            previous_user_direction=h.previous_user_direction,
            new_user_direction=h.new_user_direction,
            created_at=h.created_at,
        )
        for h in entries
    ]


def _append_history(
    db: Session,
    evaluation_id: int,
    *,
    action: str,
    previous_status: str | None,
    new_status: str | None,
    prev_ai_dir: str | None = None,
    new_ai_dir: str | None = None,
    prev_ai_conf: float | None = None,
    new_ai_conf: float | None = None,
    prev_ai_reason: str | None = None,
    new_ai_reason: str | None = None,
    prev_ai_kp: str | None = None,
    new_ai_kp: str | None = None,
    ai_model: str | None = None,
    ai_prompt_hash: str | None = None,
    ai_raw_output: str | None = None,
    prev_user_dir: str | None = None,
    new_user_dir: str | None = None,
    prev_user_reason: str | None = None,
    new_user_reason: str | None = None,
    prev_user_confirmed_at: datetime | None = None,
    new_user_confirmed_at: datetime | None = None,
) -> None:
    """统一 History 追加 helper（append-only）。

    调用方先更新 Evaluation 字段，再调此函数追加一条 History。
    两者在同一个 commit 事务里保持一致。
    """
    h = models.EvidenceEvaluationHistory(
        evaluation_id=evaluation_id,
        action=action,
        previous_status=previous_status,
        new_status=new_status,
        previous_ai_direction=prev_ai_dir,
        new_ai_direction=new_ai_dir,
        previous_ai_confidence=prev_ai_conf,
        new_ai_confidence=new_ai_conf,
        previous_ai_reasoning=prev_ai_reason,
        new_ai_reasoning=new_ai_reason,
        previous_ai_key_points=prev_ai_kp,
        new_ai_key_points=new_ai_kp,
        ai_model=ai_model,
        ai_prompt_hash=ai_prompt_hash,
        ai_raw_output=ai_raw_output,
        previous_user_direction=prev_user_dir,
        new_user_direction=new_user_dir,
        previous_user_reasoning=prev_user_reason,
        new_user_reasoning=new_user_reason,
        previous_user_confirmed_at=prev_user_confirmed_at,
        new_user_confirmed_at=new_user_confirmed_at,
    )
    db.add(h)


def _check_evidence_and_get_hypothesis(
    db: Session,
    evidence_id: int,
    hypothesis_idx_requested: int | None,
    hypothesis_id: str | None,
) -> tuple[models.Evidence, models.Hypothesis, int, str | None]:
    """校验 Evidence + Hypothesis 三元组合法性。

    返回 (Evidence, Hypothesis, resolved_hypothesis_idx, resolved_hypothesis_id)。

    hypothesis_idx 条件必填解析规则：
      1. 请求显式提供 → 优先用请求值（允许覆盖 Evidence 原有绑定）
      2. 请求未提供 + Evidence.hypothesis_idx 非空 → fallback Evidence
      3. 两者都没有 → 400（Evaluation 必须锚定三元组）

    校验链：
      1. Evidence 存在且未软删 → 否则 404
      2. Evidence 所属 Challenge 存在 + status=succeeded
      3. hypothesis_idx 越界 → 400
      4. hypothesis_id 如果提供，必须与下标匹配
    """
    ev = db.get(models.Evidence, evidence_id)
    if ev is None:
        raise HTTPException(
            status_code=404, detail=f"Evidence #{evidence_id} 不存在"
        )
    if ev.is_deleted:
        raise HTTPException(
            status_code=404, detail=f"Evidence #{evidence_id} 已软删除"
        )

    challenge = db.get(models.Challenge, ev.challenge_id)
    if challenge is None:
        raise HTTPException(
            status_code=404,
            detail=f"Evidence #{evidence_id} 所属 Challenge #{ev.challenge_id} 不存在",
        )
    if challenge.status != "succeeded":
        raise HTTPException(
            status_code=400,
            detail=(
                f"Evidence #{evidence_id} 所属 Challenge 状态为 {challenge.status!r}，"
                "只有 succeeded 的 Challenge 可以创建评价"
            ),
        )

    # hypothesis_idx 条件必填解析
    resolved_idx: int | None
    if hypothesis_idx_requested is not None:
        resolved_idx = hypothesis_idx_requested
    else:
        resolved_idx = ev.hypothesis_idx

    if resolved_idx is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "必须指定目标 hypothesis_idx：请在请求中提供 hypothesis_idx 参数，"
                "或先在 Evidence 上绑定 hypothesis_idx"
            ),
        )

    hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
    if not parse_ok:
        raise HTTPException(
            status_code=400,
            detail="Challenge 的 hypotheses_json 无法解析，无法校验 hypothesis_idx",
        )
    if resolved_idx >= len(hypotheses):
        raise HTTPException(
            status_code=400,
            detail=(
                f"hypothesis_idx={resolved_idx} 越界，"
                f"该 Challenge 只有 {len(hypotheses)} 条假设"
            ),
        )

    hypothesis = hypotheses[resolved_idx]

    # S2：禁止对 withdrawn 的 Hypothesis 新建 Evaluation（产品规则 P3）
    if hypothesis.status == "withdrawn":
        raise HTTPException(
            status_code=400,
            detail=(
                f"Hypothesis[{resolved_idx}] 已 withdrawn，不能创建 Evaluation"
            ),
        )

    if hypothesis_id is not None:
        if hypothesis.hypothesis_id is None:
            # 历史 Hypothesis 没有 hypothesis_id —— 信任调用方提供的值
            pass
        elif hypothesis.hypothesis_id != hypothesis_id:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"hypothesis_id 不匹配：hypothesis_idx={resolved_idx} "
                    f"对应 hypothesis_id={hypothesis.hypothesis_id!r}，"
                    f"但请求提供了 {hypothesis_id!r}"
                ),
            )

    resolved_id = hypothesis_id if hypothesis_id is not None else hypothesis.hypothesis_id
    return ev, hypothesis, resolved_idx, resolved_id


def _has_active_evaluation(
    db: Session, evidence_id: int, hypothesis_idx: int
) -> models.EvidenceEvaluation | None:
    """查找同一 (evidence_id, hypothesis_idx) 组合是否已有非 withdrawn Evaluation。"""
    return (
        db.query(models.EvidenceEvaluation)
        .filter(
            models.EvidenceEvaluation.evidence_id == evidence_id,
            models.EvidenceEvaluation.hypothesis_idx == hypothesis_idx,
            models.EvidenceEvaluation.status.in_(list(_ACTIVE_STATUSES)),
        )
        .first()
    )


def _resolve_evaluation_id(
    db: Session, evaluation_id: int
) -> models.EvidenceEvaluation:
    ev = db.get(models.EvidenceEvaluation, evaluation_id)
    if ev is None:
        raise HTTPException(
            status_code=404, detail=f"EvidenceEvaluation #{evaluation_id} 不存在"
        )
    return ev


def _check_evaluation_hypothesis_not_withdrawn(
    db: Session, ev: models.EvidenceEvaluation
) -> None:
    """S2 P3 统一拦截：Evaluation 关联的 Hypothesis 如果 withdrawn，
    所有评价修改操作（编辑/确认/拒绝/撤回/重新激活）一律禁止。

    新建评价另有 _check_evidence_and_get_hypothesis 拦截（L1229），
    本函数只给"修改已有 Evaluation"的 5 条 CRUD 路径用。

    必须在任何业务字段修改之前调用 —— 保证错误时 DB 零脏写。
    """
    challenge = db.get(models.Challenge, ev.challenge_id)
    if challenge is None:
        raise HTTPException(
            status_code=404,
            detail=f"Challenge #{ev.challenge_id} 不存在",
        )
    hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
    if not parse_ok:
        raise HTTPException(
            status_code=400,
            detail=f"Challenge #{ev.challenge_id} 的 hypotheses_json 无法解析，无法校验 withdrawn 状态",
        )
    if not hypotheses or ev.hypothesis_idx < 0 or ev.hypothesis_idx >= len(hypotheses):
        raise HTTPException(
            status_code=400,
            detail=(
                f"hypothesis_idx={ev.hypothesis_idx} 越界，"
                f"该 Challenge 只有 {len(hypotheses)} 条假设，无法校验 Evaluation 冻结状态"
            ),
        )
    # 历史 Hypothesis 没有显式 status 时默认为 active — 兼容 S1 老数据
    hypothesis = hypotheses[ev.hypothesis_idx]
    if getattr(hypothesis, "status", "active") == "withdrawn":
        raise HTTPException(
            status_code=400,
            detail=(
                f"关联的 Hypothesis[{ev.hypothesis_idx}] 已撤回，"
                "该 Evaluation 已冻结，不能编辑/确认/拒绝/撤回/重新激活。"
                "请先重新激活 Hypothesis。"
            ),
        )


# --- Create / Get List / Get Detail ---


def create_evaluation(
    db: Session,
    *,
    evidence_id: int,
    hypothesis_idx: int | None = None,
    hypothesis_id: str | None = None,
) -> models.EvidenceEvaluation:
    """手动创建 Evaluation 关联（status=linked，不调 AI）。

    带 partial unique check：同一组合已有 active → 409 Conflict。
    """
    ev, hypothesis, resolved_idx, resolved_id = _check_evidence_and_get_hypothesis(
        db, evidence_id, hypothesis_idx, hypothesis_id
    )

    existing = _has_active_evaluation(db, evidence_id, resolved_idx)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Evidence #{evidence_id} 与 hypothesis_idx={resolved_idx} "
                f"已有一条非 withdrawn 的 Evaluation（#{existing.id}，status={existing.status}）。"
                "如需新建，请先撤回现有记录。"
            ),
        )

    obj = models.EvidenceEvaluation(
        evidence_id=ev.id,
        challenge_id=ev.challenge_id,
        hypothesis_idx=resolved_idx,
        hypothesis_id=resolved_id,
        status="linked",
        hypothesis_content_snapshot=hypothesis.content,
        evidence_summary_snapshot=ev.summary,
    )
    db.add(obj)
    # 提前 flush 让 obj.id 可用，History 能引用它
    db.flush()

    _append_history(
        db,
        evaluation_id=obj.id,
        action="linked",
        previous_status=None,
        new_status="linked",
    )
    db.commit()
    db.refresh(obj)
    return obj


def get_evaluations_by_evidence(
    db: Session, evidence_id: int
) -> list[models.EvidenceEvaluation]:
    """列出某条 Evidence 的全部 Evaluation（含 withdrawn，客户端自己过滤）。"""
    # Evidence 必须存在（404）
    if db.get(models.Evidence, evidence_id) is None:
        raise HTTPException(
            status_code=404, detail=f"Evidence #{evidence_id} 不存在"
        )
    return (
        db.query(models.EvidenceEvaluation)
        .filter(models.EvidenceEvaluation.evidence_id == evidence_id)
        .order_by(
            models.EvidenceEvaluation.updated_at.desc(),
            models.EvidenceEvaluation.id.desc(),
        )
        .all()
    )


def get_evaluations_by_hypothesis(
    db: Session, challenge_id: int, hypothesis_idx: int
) -> list[models.EvidenceEvaluation]:
    """列出某 Challenge + hypothesis_idx 组合下的全部 Evaluation。

    用于"某条假设关联了哪些证据评价"的反向查询。
    """
    return (
        db.query(models.EvidenceEvaluation)
        .filter(
            models.EvidenceEvaluation.challenge_id == challenge_id,
            models.EvidenceEvaluation.hypothesis_idx == hypothesis_idx,
        )
        .order_by(
            models.EvidenceEvaluation.updated_at.desc(),
            models.EvidenceEvaluation.id.desc(),
        )
        .all()
    )


def get_evaluation_detail(
    db: Session, evaluation_id: int
) -> models.EvidenceEvaluation:
    """单条详情（含 History —— History 单独列表端点查）。"""
    return _resolve_evaluation_id(db, evaluation_id)


def get_evaluation_history(
    db: Session, evaluation_id: int
) -> list[models.EvidenceEvaluationHistory]:
    """History 按 created_at ASC 返回（append-only，时间顺序可读）。"""
    # existence check — 404
    _resolve_evaluation_id(db, evaluation_id)
    return (
        db.query(models.EvidenceEvaluationHistory)
        .filter(models.EvidenceEvaluationHistory.evaluation_id == evaluation_id)
        .order_by(models.EvidenceEvaluationHistory.created_at.asc())
        .all()
    )


# --- AI 评价（trigger） ---


def trigger_ai_evaluation(
    db: Session,
    *,
    evidence_id: int,
    hypothesis_idx: int | None = None,
    hypothesis_id: str | None = None,
) -> models.EvidenceEvaluation:
    """创建（或复用）一条 Evaluation，然后调 DeepSeek evaluate_evidence() 写入 AI 结果。

    新建路径：flush 一次取 obj.id → 写 linked History → 调 AI（异常则 session 不 commit，
    FastAPI finally 自动 rollback）→ AI 成功 flush History + commit。
    复用路径：用 savepoint 包住 AI 调用和 History 写入，失败回滚 savepoint。
    """
    from .services.deepseek_client import DeepSeekClient, _build_evaluation_prompt

    ev, hypothesis, resolved_idx, resolved_id = _check_evidence_and_get_hypothesis(
        db, evidence_id, hypothesis_idx, hypothesis_id
    )

    existing = _has_active_evaluation(db, evidence_id, resolved_idx)

    if existing is None:
        # --- 新建路径 ---
        obj = models.EvidenceEvaluation(
            evidence_id=ev.id,
            challenge_id=ev.challenge_id,
            hypothesis_idx=resolved_idx,
            hypothesis_id=resolved_id,
            status="linked",
            hypothesis_content_snapshot=hypothesis.content,
            evidence_summary_snapshot=ev.summary,
        )
        db.add(obj)
        db.flush()  # 仅取 obj.id，Evaluation 还在 session pending

        # linked History（也还没 commit）
        _append_history(
            db,
            evaluation_id=obj.id,
            action="linked",
            previous_status=None,
            new_status="linked",
        )

        # AI 调用 —— 任何异常直接抛出，session 不 commit
        input_data = _build_eval_input(ev, hypothesis)
        messages = _build_evaluation_prompt(input_data)
        client = DeepSeekClient()

        prev_status = obj.status
        prev_ai_dir = obj.current_ai_direction
        prev_ai_conf = obj.current_ai_confidence
        prev_ai_reason = obj.current_ai_reasoning
        prev_ai_kp = obj.current_ai_key_points

        ai_result = client.evaluate_evidence(input_data)  # 异常直接冒泡

        # AI 成功 → 写字段 + flush History + commit 全部
        _apply_ai_to_evaluation(obj, client, messages, ai_result)
        obj.status = "ai_suggested"

        _append_history(
            db,
            evaluation_id=obj.id,
            action="ai_analyzed",
            previous_status=prev_status,
            new_status=obj.status,
            prev_ai_dir=prev_ai_dir,
            new_ai_dir=obj.current_ai_direction,
            prev_ai_conf=prev_ai_conf,
            new_ai_conf=obj.current_ai_confidence,
            prev_ai_reason=prev_ai_reason,
            new_ai_reason=obj.current_ai_reasoning,
            prev_ai_kp=prev_ai_kp,
            new_ai_kp=obj.current_ai_key_points,
            ai_model=obj.current_ai_model,
            ai_prompt_hash=obj.current_ai_prompt_hash,
            ai_raw_output=ai_result.model_dump_json(),
        )
        db.flush()  # 把 History 也刷进去，确保 commit 全量一致
        db.commit()
        db.refresh(obj)
        return obj

    else:
        # --- 复用路径：savepoint 包住 AI + 更新 ---
        obj = existing
        db.begin_nested()

        input_data = _build_eval_input(ev, hypothesis)
        messages = _build_evaluation_prompt(input_data)
        client = DeepSeekClient()

        prev_status = obj.status
        prev_ai_dir = obj.current_ai_direction
        prev_ai_conf = obj.current_ai_confidence
        prev_ai_reason = obj.current_ai_reasoning
        prev_ai_kp = obj.current_ai_key_points

        ai_result = client.evaluate_evidence(input_data)  # 异常冒泡

        was_user_confirmed = obj.status == "user_confirmed"
        _apply_ai_to_evaluation(obj, client, messages, ai_result)
        if not was_user_confirmed:
            obj.status = "ai_suggested"

        _append_history(
            db,
            evaluation_id=obj.id,
            action="ai_analyzed",
            previous_status=prev_status,
            new_status=obj.status,
            prev_ai_dir=prev_ai_dir,
            new_ai_dir=obj.current_ai_direction,
            prev_ai_conf=prev_ai_conf,
            new_ai_conf=obj.current_ai_confidence,
            prev_ai_reason=prev_ai_reason,
            new_ai_reason=obj.current_ai_reasoning,
            prev_ai_kp=prev_ai_kp,
            new_ai_kp=obj.current_ai_key_points,
            ai_model=obj.current_ai_model,
            ai_prompt_hash=obj.current_ai_prompt_hash,
            ai_raw_output=ai_result.model_dump_json(),
        )
        db.commit()  # savepoint commit
        db.commit()  # 外层
        db.refresh(obj)
        return obj


def _build_eval_input(
    ev: models.Evidence, hypothesis
) -> schemas.EvidenceEvaluationInput:
    """把 ORM 三元组组装成 EvidenceEvaluationInput。"""
    hypothesis_type_val = (
        hypothesis.hypothesis_type.value
        if hasattr(hypothesis.hypothesis_type, "value")
        else hypothesis.hypothesis_type
    )
    return schemas.EvidenceEvaluationInput(
        hypothesis_content=hypothesis.content,
        hypothesis_type=hypothesis_type_val,
        evidence_summary=ev.summary or "",
        evidence_type=ev.evidence_type,
        source=ev.source,
        verification_status=ev.status,
    )


def _apply_ai_to_evaluation(
    obj: models.EvidenceEvaluation,
    client: DeepSeekClient,
    messages: list[dict],
    ai_result: EvidenceEvaluationAIOutput,
) -> None:
    """把 AI 结果写入 Evaluation 字段（不 commit）。"""
    obj.current_ai_direction = ai_result.direction
    obj.current_ai_confidence = ai_result.confidence
    obj.current_ai_reasoning = ai_result.reasoning
    obj.current_ai_key_points = json.dumps(ai_result.key_points, ensure_ascii=False)
    obj.current_ai_model = client.cfg.deepseek_model
    obj.current_ai_prompt_hash = client.compute_prompt_hash(messages)
    obj.current_ai_generated_at = _utcnow()


# --- 用户确认 / 用户修改 / 撤回 / 重新激活 ---


def user_confirm_evaluation(
    db: Session, evaluation_id: int
) -> models.EvidenceEvaluation:
    """用户"一键确认"当前 AI 建议作为最终评价。

    只有当 current_ai_direction 非空时才有意义 —— 如果没有 AI 建议，
    返回 400 提示先跑 AI 分析或手动编辑。
    """
    obj = _resolve_evaluation_id(db, evaluation_id)
    _check_evaluation_hypothesis_not_withdrawn(db, obj)  # S2 P3 前置拦截

    if obj.current_ai_direction is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"EvidenceEvaluation #{evaluation_id} 没有 AI 建议可供确认。"
                "请先触发 AI 分析，或直接手动写评价（PATCH user_edit）。"
            ),
        )

    prev_status = obj.status
    prev_user_dir = obj.user_direction
    prev_user_reason = obj.user_reasoning
    prev_user_confirmed_at = obj.user_confirmed_at

    obj.user_direction = obj.current_ai_direction
    obj.user_reasoning = obj.current_ai_reasoning
    obj.user_confirmed_at = _utcnow()
    obj.status = "user_confirmed"

    try:
        db.flush()

        # Phase 2b: Stale 触发（prev 值已在 L1705-1708 保存）
        if prev_status != "user_confirmed":
            # 首次进入 user_confirmed（linked → user_confirmed 或 ai_suggested → user_confirmed）
            if _evaluation_enters_real_time_scope(db, obj):
                _maybe_mark_assessment_stale(
                    db, obj.challenge_id, obj.hypothesis_idx, "evaluation_confirmed_new",
                )
        else:
            # 已是 user_confirmed → 检查方向/理由实际变化（P8.1 第 6+7 条）
            # 注意：V3 user_confirm 会覆盖 user_direction/user_reasoning 为 current_ai_* 值
            # 如果 current_ai_* 和当前 user_* 值不同 → 触发 Stale
            if prev_user_dir != obj.user_direction:
                _stale_if_in_history_scope(
                    db, obj.challenge_id, obj.hypothesis_idx,
                    evaluation_id=obj.id, reason="evaluation_direction_changed",
                )
            if prev_user_reason != obj.user_reasoning:
                _stale_if_in_history_scope(
                    db, obj.challenge_id, obj.hypothesis_idx,
                    evaluation_id=obj.id, reason="evaluation_reason_changed",
                )

        _append_history(
            db,
            evaluation_id=obj.id,
            action="user_confirmed",
            previous_status=prev_status,
            new_status=obj.status,
            prev_user_dir=prev_user_dir,
            new_user_dir=obj.user_direction,
            prev_user_reason=prev_user_reason,
            new_user_reason=obj.user_reasoning,
            prev_user_confirmed_at=prev_user_confirmed_at,
            new_user_confirmed_at=obj.user_confirmed_at,
        )
        db.commit()
    except OperationalError as e:
        db.rollback()
        if _is_sqlite_lock_error(e):
            raise HTTPException(
                status_code=503,
                detail="数据库暂时被其他操作锁定，请稍后重试。",
            ) from e
        raise
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(obj)
    return obj


def user_edit_evaluation(
    db: Session,
    evaluation_id: int,
    payload: schemas.EvidenceEvaluationUserEdit,
) -> models.EvidenceEvaluation:
    """用户手动写最终评价（覆盖/绕过 AI 建议）。"""
    obj = _resolve_evaluation_id(db, evaluation_id)
    _check_evaluation_hypothesis_not_withdrawn(db, obj)  # S2 P3 前置拦截

    prev_status = obj.status
    prev_user_dir = obj.user_direction
    prev_user_reason = obj.user_reasoning
    prev_user_confirmed_at = obj.user_confirmed_at

    obj.user_direction = payload.direction
    obj.user_reasoning = payload.reasoning
    obj.user_confirmed_at = _utcnow()
    obj.status = "user_confirmed"

    try:
        db.flush()

        # Phase 2b: Stale 触发（prev 值已在 L1771-1774 保存）
        if prev_status != "user_confirmed":
            # 首次进入 user_confirmed（linked → user_confirmed / ai_suggested → user_confirmed）
            if _evaluation_enters_real_time_scope(db, obj):
                _maybe_mark_assessment_stale(
                    db, obj.challenge_id, obj.hypothesis_idx, "evaluation_confirmed_new",
                )
        else:
            # 已是 user_confirmed → 检查方向/理由实际变化（P8.1 第 6+7 条）
            if prev_user_dir != obj.user_direction:
                _stale_if_in_history_scope(
                    db, obj.challenge_id, obj.hypothesis_idx,
                    evaluation_id=obj.id, reason="evaluation_direction_changed",
                )
            if prev_user_reason != obj.user_reasoning:
                _stale_if_in_history_scope(
                    db, obj.challenge_id, obj.hypothesis_idx,
                    evaluation_id=obj.id, reason="evaluation_reason_changed",
                )

        _append_history(
            db,
            evaluation_id=obj.id,
            action="user_modified",
            previous_status=prev_status,
            new_status=obj.status,
            prev_user_dir=prev_user_dir,
            new_user_dir=obj.user_direction,
            prev_user_reason=prev_user_reason,
            new_user_reason=obj.user_reasoning,
            prev_user_confirmed_at=prev_user_confirmed_at,
            new_user_confirmed_at=obj.user_confirmed_at,
        )
        db.commit()
    except OperationalError as e:
        db.rollback()
        if _is_sqlite_lock_error(e):
            raise HTTPException(
                status_code=503,
                detail="数据库暂时被其他操作锁定，请稍后重试。",
            ) from e
        raise
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(obj)
    return obj


def withdraw_evaluation(
    db: Session, evaluation_id: int
) -> models.EvidenceEvaluation:
    """撤回 —— status 变 withdrawn，物理保留。"""
    obj = _resolve_evaluation_id(db, evaluation_id)
    _check_evaluation_hypothesis_not_withdrawn(db, obj)  # S2 P3 前置拦截

    if obj.status == "withdrawn":
        raise HTTPException(
            status_code=400,
            detail=f"EvidenceEvaluation #{evaluation_id} 已经是 withdrawn，无需重复撤回",
        )

    prev_status = obj.status
    obj.status = "withdrawn"

    try:
        db.flush()

        # Phase 2b: Stale 触发（P8.1 第 4 条）
        # 只有 prev_status 是 user_confirmed 时才可能在历史 Scope → 检查
        if prev_status == "user_confirmed":
            _stale_if_in_history_scope(
                db, obj.challenge_id, obj.hypothesis_idx,
                evaluation_id=obj.id, reason="evaluation_withdrawn",
            )

        _append_history(
            db,
            evaluation_id=obj.id,
            action="user_withdrawn",
            previous_status=prev_status,
            new_status="withdrawn",
        )
        db.commit()
    except OperationalError as e:
        db.rollback()
        if _is_sqlite_lock_error(e):
            raise HTTPException(
                status_code=503,
                detail="数据库暂时被其他操作锁定，请稍后重试。",
            ) from e
        raise
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(obj)
    return obj


def reactivate_evaluation(
    db: Session, evaluation_id: int
) -> models.EvidenceEvaluation:
    """重新激活 withdrawn 记录。

    重新激活时必须检查同一组合是否已存在其他 active Evaluation（partial unique index）。
    如果有，返回 409 提示用户先处理冲突。
    """
    obj = _resolve_evaluation_id(db, evaluation_id)
    _check_evaluation_hypothesis_not_withdrawn(db, obj)  # S2 P3 前置拦截

    if obj.status != "withdrawn":
        raise HTTPException(
            status_code=400,
            detail=(
                f"EvidenceEvaluation #{evaluation_id} 当前 status={obj.status!r}，"
                "只有 withdrawn 的记录可以重新激活"
            ),
        )

    # 冲突检查：其他 active Evaluation（注意排除自身）
    conflict = (
        db.query(models.EvidenceEvaluation)
        .filter(
            models.EvidenceEvaluation.evidence_id == obj.evidence_id,
            models.EvidenceEvaluation.hypothesis_idx == obj.hypothesis_idx,
            models.EvidenceEvaluation.status.in_(list(_ACTIVE_STATUSES)),
            models.EvidenceEvaluation.id != obj.id,
        )
        .first()
    )
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"无法重新激活：同一 Evidence + hypothesis_idx 组合已经有 "
                f"一条 active Evaluation（#{conflict.id}，status={conflict.status}）。"
                "请先撤回/删除那条冲突记录。"
            ),
        )

    prev_status = obj.status
    # 重新激活到 linked —— 让用户决定是手动确认还是重新 AI 分析
    obj.status = "linked"

    try:
        db.flush()

        # Phase 2b: Stale 触发（P8.1 第 5 条）
        # 重新激活固定回到 linked（S1 方案 A 已确定）→ 不走实时 Scope 判断
        # 只走历史 Scope 包含检测：Evaluation ID 曾在历史 Scope 内 → 重新出现 → Stale
        _stale_if_in_history_scope(
            db, obj.challenge_id, obj.hypothesis_idx,
            evaluation_id=obj.id, reason="evaluation_reactivated",
        )

        _append_history(
            db,
            evaluation_id=obj.id,
            action="ai_reactivated",
            previous_status=prev_status,
            new_status="linked",
        )
        db.commit()
    except OperationalError as e:
        db.rollback()
        if _is_sqlite_lock_error(e):
            raise HTTPException(
                status_code=503,
                detail="数据库暂时被其他操作锁定，请稍后重试。",
            ) from e
        raise
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(obj)
    return obj


# --- 用户拒绝 AI 建议 ---


def user_reject_evaluation(
    db: Session, evaluation_id: int
) -> models.EvidenceEvaluation:
    """用户拒绝当前 AI 建议。

    前置条件：
      - Evaluation 存在 → 404
      - status == "ai_suggested" → 其他状态 400
      - current_ai_direction 非空（有 AI 建议可拒绝）

    拒绝后：
      - status → "linked"（不增加新状态，回到等待决定）
      - current_ai_* 全部保留（被拒绝的 AI 原始建议仍可追溯）
      - user_* 全部保留
      - Evidence.status 不受影响
      - 追加 History action="user_rejected"
    """
    obj = _resolve_evaluation_id(db, evaluation_id)
    _check_evaluation_hypothesis_not_withdrawn(db, obj)  # S2 P3 前置拦截

    if obj.status != "ai_suggested":
        raise HTTPException(
            status_code=400,
            detail=(
                f"EvidenceEvaluation #{evaluation_id} 当前 status={obj.status!r}，"
                "只有 ai_suggested 状态的记录才能执行拒绝 AI 建议操作"
            ),
        )

    if obj.current_ai_direction is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"EvidenceEvaluation #{evaluation_id} 没有 AI 建议可供拒绝"
                "（current_ai_direction 为空）"
            ),
        )

    prev_status = obj.status
    prev_ai_dir = obj.current_ai_direction
    prev_ai_conf = obj.current_ai_confidence
    prev_ai_reason = obj.current_ai_reasoning
    prev_ai_kp = obj.current_ai_key_points
    prev_user_dir = obj.user_direction
    prev_user_reason = obj.user_reasoning
    prev_user_confirmed_at = obj.user_confirmed_at

    obj.status = "linked"

    db.flush()
    _append_history(
        db,
        evaluation_id=obj.id,
        action="user_rejected",
        previous_status=prev_status,
        new_status="linked",
        prev_ai_dir=prev_ai_dir,
        new_ai_dir=obj.current_ai_direction,  # 不变，保留快照
        prev_ai_conf=prev_ai_conf,
        new_ai_conf=obj.current_ai_confidence,
        prev_ai_reason=prev_ai_reason,
        new_ai_reason=obj.current_ai_reasoning,
        prev_ai_kp=prev_ai_kp,
        new_ai_kp=obj.current_ai_key_points,
        ai_raw_output=_fetch_last_ai_raw_output(db, obj.id),
        prev_user_dir=prev_user_dir,
        new_user_dir=obj.user_direction,
        prev_user_reason=prev_user_reason,
        new_user_reason=obj.user_reasoning,
        prev_user_confirmed_at=prev_user_confirmed_at,
        new_user_confirmed_at=obj.user_confirmed_at,
    )
    db.commit()
    db.refresh(obj)
    return obj


def _fetch_last_ai_raw_output(
    db: Session, evaluation_id: int
) -> str | None:
    """追溯最近一次 ai_analyzed History 的 ai_raw_output。"""
    row = (
        db.query(models.EvidenceEvaluationHistory)
        .filter(
            models.EvidenceEvaluationHistory.evaluation_id == evaluation_id,
            models.EvidenceEvaluationHistory.action == "ai_analyzed",
        )
        .order_by(models.EvidenceEvaluationHistory.created_at.desc())
        .first()
    )
    return row.ai_raw_output if row else None


# =====================================================================
# S2：Hypothesis 生命周期管理
# =====================================================================

# 最多重试次数（Session 遇到 "database is locked" 时）
_HLH_MAX_RETRY = 3


def _begin_immediate_write_lock(db: Session) -> None:
    """SQLite BEGIN IMMEDIATE —— 在任何业务查询之前拿到全局唯一写资格（RESERVED 锁）。

    锁语义（DELETE journal_mode 下）：
      - BEGIN IMMEDIATE 拿 **RESERVED** 锁，不是 EXCLUSIVE。
      - RESERVED 可以与其他 Session 的 SHARED 读锁共存（不阻塞读）。
      - RESERVED **不叠加**：同一 DB 同一时刻只能有一个持有者。
      - 真写操作（INSERT/UPDATE/DELETE）前 SQLite 内部 RESERVED → PENDING → 等所有
        SHARED 释放 → EXCLUSIVE。COMMIT 时 EXCLUSIVE 已持有，COMMIT 后释放。
      - busy_timeout=5000 覆盖 RESERVED/EXCLUSIVE/COMMIT 所有等待，超时抛 OperationalError。

    设计要点（修订 v2 —— 解决事务已存在时的静默降级问题）：

      1. **精准 dialect 识别**：PostgreSQL/MySQL 跳过（BEGIN IMMEDIATE 是 SQLite 专有）。
      2. **已有事务时先 ROLLBACK 再 BEGIN IMMEDIATE**：
         - SQLAlchemy Session(autocommit=False) 在第一次 SQL 时会隐式 BEGIN 普通事务
         - 普通事务**不会**给我们独占写锁 → 同 Challenge 并发修改会丢更新
         - 我们不能在已有事务上再发 BEGIN IMMEDIATE（SQLite 不允许嵌套）
         - 所以正确做法是：先 ROLLBACK 当前隐式事务（如果它只是由 SELECT 启动、
           没有未提交的脏数据），然后立即发 BEGIN IMMEDIATE 拿到独占锁
         - **调用方必须确保自己是 Session 里第一个写操作** —— 如果前序代码
           改过数据再调用 withdraw，ROLLBACK 会把前序改动也撤销
      3. **精准异常捕获**：只把 sqlite3/SQLAlchemy 的 "database is locked"/"busy"
         错误转 HTTPException(503) —— 其他错误直接 raise 让上层知道
      4. **HTTPException 不是锁失败**：业务校验错误（404/400）走正常 try/except 块里的
         rollback 逻辑，不从这个函数抛出
      5. **锁失败显式回滚 + 清晰错误**：锁获取失败后 Session 没有活动事务状态（隐式/我们的都没开），
         不会留下脏状态

    PRAGMA busy_timeout=5000 已在 db.py connect 事件里配置（等锁 5s）。
    """
    engine = db.get_bind()
    dialect_name = engine.dialect.name
    if dialect_name != "sqlite":
        return

    # 🔑 关键修订：去掉"事务已存在就 return"。
    # 如果 Session 已有普通事务（由前序 SELECT 隐式 BEGIN 启动），
    # 我们必须 ROLLBACK 它（安全，因为它只会由 SELECT 启动、不会有脏数据），
    # 然后立即发 BEGIN IMMEDIATE 拿到独占锁。
    try:
        tx = getattr(db, "_transaction", None)
        if tx is not None:
            # Session 已有活动事务 —— ROLLBACK 它（安全：调用方是第一个写操作）
            db.rollback()
    except Exception:
        pass

    try:
        conn = db.connection()
        conn.exec_driver_sql("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as e:
        msg = str(e).lower()
        if "locked" in msg or "busy" in msg:
            db.rollback()  # 显式回滚 —— 不让 Session 处于半成品状态
            raise HTTPException(
                status_code=503,
                detail=(
                    "数据库暂时被其他操作锁定，请稍后重试。"
                    f"（原始错误: {e}）"
                ),
            ) from e
        # 非锁错误（语法错/表不存在等）也回滚再抛
        db.rollback()
        raise
    except OperationalError as e:
        cause = str(getattr(e, "__cause__", e)).lower()
        if "locked" in cause or "busy" in cause:
            db.rollback()
            raise HTTPException(
                status_code=503,
                detail=(
                    "数据库暂时被其他操作锁定，请稍后重试。"
                    f"（原始错误: {e}）"
                ),
            ) from e
        db.rollback()
        raise


def _is_sqlite_lock_error(exc: Exception) -> bool:
    """Phase 2b: 判断 OperationalError 是否为 SQLite 锁冲突。

    依据: exc.orig.sqlite_errorcode & 0xFF in (SQLITE_BUSY, SQLITE_LOCKED)
    - & 0xFF 同时覆盖基础码和 SQLite 预定义扩展码（如 SQLITE_BUSY_SNAPSHOT=517, &0xFF=5）
    - probe9 验证: BUSY=5/LOCKED=6/BUSY_SNAPSHOT=517 → True；READONLY=8/IOERR=10/非 SAOperationalError → False
    - 只判断，不做 rollback，不 raise — 调用方负责完整异常链处理
    """
    if not isinstance(exc, OperationalError):
        return False
    orig = getattr(exc, "orig", None)
    if orig is None:
        return False
    code = getattr(orig, "sqlite_errorcode", None)
    if code is None:
        return False
    base = code & 0xFF
    return base in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _append_hypothesis_history(
    db: Session,
    *,
    challenge_id: int,
    hypothesis_idx: int,
    hypothesis_id: str | None,
    action: str,
    previous_status: str | None,
    new_status: str | None,
    by: str | None = "user",
    reason: str | None = None,
) -> models.HypothesisLifecycleHistory:
    """追加一条 HypothesisLifecycleHistory（append-only）。"""
    h = models.HypothesisLifecycleHistory(
        challenge_id=challenge_id,
        hypothesis_idx=hypothesis_idx,
        hypothesis_id=hypothesis_id,
        action=action,
        previous_status=previous_status,
        new_status=new_status,
        by=by,
        reason=reason,
    )
    db.add(h)
    db.flush()
    return h


def withdraw_hypothesis(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int,
    *,
    withdrawn_reason: str | None = None,
    by: str = "user",
) -> models.Challenge:
    """撤回一条 Hypothesis（status → withdrawn）。

    并发安全：BEGIN IMMEDIATE 必须在**任何** SQL 语句（包括 SELECT）之前触发。
    一旦 db.get 执行过，SQLAlchemy 隐式 BEGIN 就已经启动（autocommit=False），
    之后再发 BEGIN IMMEDIATE 会失败。因此把 Challenge 存在性检查也移到锁之后。

    JSON UPDATE + History INSERT 同事务 commit。
    """
    # 🔒 在任何 SQL 之前触发独占写锁 —— 这一行必须是事务里的第一条语句
    _begin_immediate_write_lock(db)

    try:
        # Challenge 存在性校验（已在锁保护下）
        challenge = db.get(models.Challenge, challenge_id)
        if challenge is None:
            raise HTTPException(status_code=404, detail=f"Challenge #{challenge_id} 不存在")

        hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
        if not parse_ok or not hypotheses:
            raise HTTPException(
                status_code=400,
                detail=f"Challenge #{challenge_id} 的 hypotheses_json 无法解析或为空",
            )

        if hypothesis_idx < 0 or hypothesis_idx >= len(hypotheses):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"hypothesis_idx={hypothesis_idx} 越界，"
                    f"该 Challenge 只有 {len(hypotheses)} 条假设"
                    + (f"（下标 0–{len(hypotheses) - 1}）" if len(hypotheses) > 0 else "")
                ),
            )

        h = hypotheses[hypothesis_idx]
        if h.status == "withdrawn":
            raise HTTPException(
                status_code=400,
                detail=f"Hypothesis[{hypothesis_idx}] 已经是 withdrawn，不能重复撤回",
            )

        prev_status = h.status  # 一定是 "active"
        h.status = "withdrawn"
        h.withdrawn_reason = withdrawn_reason
        h.withdrawn_at = _utcnow()
        h.withdrawn_by = by

        # 写回 JSON —— 保留原始 JSON 里的 questions 字段（不通过 ChallengeOutput 校验）
        import json as _json

        raw = _json.loads(challenge.hypotheses_json) if challenge.hypotheses_json else {}
        raw["hypotheses"] = [hh.model_dump(mode="json") for hh in hypotheses]
        challenge.hypotheses_json = _json.dumps(raw, ensure_ascii=False)

        # 同事务写 HypothesisLifecycleHistory
        _append_hypothesis_history(
            db,
            challenge_id=challenge_id,
            hypothesis_idx=hypothesis_idx,
            hypothesis_id=h.hypothesis_id,
            action="withdrawn",
            previous_status=prev_status,
            new_status="withdrawn",
            by=by,
            reason=withdrawn_reason,
        )

        # 同事务：当前 Assessment 标记 Stale（P8.5）。
        # 不存在 Assessment 时 rowcount=0 正常返回，不报错。
        # 已经 Stale 时也幂等跳过（rowcount=0，不覆盖首次时间/原因）。
        # 历史版本（is_current=False）不处理 — P8 Stale 只作用于当前版本。
        _maybe_mark_assessment_stale(
            db,
            challenge_id=challenge_id,
            hypothesis_idx=hypothesis_idx,
            reason_code="hypothesis_withdrawn",
        )

        # 整体 commit — Hypothesis 撤回 + HLH History + Assessment Stale 三者原子提交。
        # 任意一步失败（如 Stale Core UPDATE 执行异常）都走下方 except → rollback。
        db.commit()
        db.refresh(challenge)
        return challenge

    except Exception:
        db.rollback()
        raise


def reactivate_hypothesis(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int,
    *,
    by: str = "user",
) -> models.Challenge:
    """重新激活一条已撤回的 Hypothesis（status → active）。

    并发安全：同 withdraw_hypothesis —— BEGIN IMMEDIATE 在最前面。
    """
    _begin_immediate_write_lock(db)

    try:
        challenge = db.get(models.Challenge, challenge_id)
        if challenge is None:
            raise HTTPException(status_code=404, detail=f"Challenge #{challenge_id} 不存在")

        hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
        if not parse_ok or not hypotheses:
            raise HTTPException(
                status_code=400,
                detail=f"Challenge #{challenge_id} 的 hypotheses_json 无法解析或为空",
            )

        if hypothesis_idx < 0 or hypothesis_idx >= len(hypotheses):
            raise HTTPException(
                status_code=400,
                detail=f"hypothesis_idx={hypothesis_idx} 越界",
            )

        h = hypotheses[hypothesis_idx]
        if h.status != "withdrawn":
            raise HTTPException(
                status_code=400,
                detail=f"Hypothesis[{hypothesis_idx}] 当前 status={h.status!r}，只有 withdrawn 才能重新激活",
            )

        prev_status = h.status
        h.status = "active"
        h.withdrawn_reason = None
        h.withdrawn_at = None
        h.withdrawn_by = None

        import json as _json

        raw = _json.loads(challenge.hypotheses_json) if challenge.hypotheses_json else {}
        raw["hypotheses"] = [hh.model_dump(mode="json") for hh in hypotheses]
        challenge.hypotheses_json = _json.dumps(raw, ensure_ascii=False)

        _append_hypothesis_history(
            db,
            challenge_id=challenge_id,
            hypothesis_idx=hypothesis_idx,
            hypothesis_id=h.hypothesis_id,
            action="reactivated",
            previous_status=prev_status,
            new_status="active",
            by=by,
            reason=None,
        )

        db.commit()
        db.refresh(challenge)
        return challenge

    except Exception:
        db.rollback()
        raise


def list_hypothesis_lifecycle_history(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int | None = None,
) -> list[models.HypothesisLifecycleHistory]:
    """查询 Hypothesis 生命周期 History（可选按 hypothesis_idx 过滤）。

    返回按 created_at DESC 排序的记录。
    """
    challenge = db.get(models.Challenge, challenge_id)
    if challenge is None:
        raise HTTPException(status_code=404, detail=f"Challenge #{challenge_id} 不存在")

    query = db.query(models.HypothesisLifecycleHistory).filter(
        models.HypothesisLifecycleHistory.challenge_id == challenge_id,
    )
    if hypothesis_idx is not None:
        query = query.filter(
            models.HypothesisLifecycleHistory.hypothesis_idx == hypothesis_idx
        )
    return query.order_by(
        models.HypothesisLifecycleHistory.created_at.desc()
    ).all()


# --- 汇总层辅助：检查 Hypothesis 是否 withdrawn ---


def _is_hypothesis_active(
    db: Session, challenge_id: int, hypothesis_idx: int | None
) -> bool:
    """返回 Hypothesis 是否 active。

    - hypothesis_idx 为 None → 表示 Challenge 整体维度（永远 active，不被假设撤回影响）
    - 索引越界或 Challenge 不存在 → 返回 False（防御性）
    - JSON 无法解析 → 返回 False
    """
    if hypothesis_idx is None:
        return True  # 整体 Challenge 维度不受假设撤回影响

    challenge = db.get(models.Challenge, challenge_id)
    if challenge is None:
        return False

    hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
    if not parse_ok or hypothesis_idx >= len(hypotheses):
        return False

    return hypotheses[hypothesis_idx].status == "active"


# --- S3 Phase A：Challenge 级正式 Evaluation 汇总 ---


_VALID_EVALUATION_DIRECTIONS = frozenset(
    {"support", "contradict", "neutral", "uncertain"}
)


def get_challenge_evaluation_summary(
    db: Session, challenge_id: int
) -> schemas.ChallengeEvaluationSummary:
    """返回 Challenge 级正式 Evaluation 汇总。

    正式统计规则（S3 Phase A 产品规则）：
      纳入条件（全部满足）：
        ① Evaluation.challenge_id == challenge_id
        ② Evaluation.status == "user_confirmed"（用户最终确认的评价）
        ③ 关联 Evidence.is_deleted == False（非软删除）
        ④ 关联 Hypothesis 当前有效（未撤回）
        ⑤ user_direction 属于正式四方向枚举
      排除：
        - AI 建议字段（current_ai_*）不纳入
        - 非 user_confirmed 的 Evaluation（ai_suggested / linked / withdrawn）
        - 已撤回 Hypothesis 的 Evaluation
        - 已软删除 Evidence 的 Evaluation
        - hypothesis_idx 越界 / 无效方向

    本函数是纯只读 —— 不修改任何 DB 状态，不触发写锁。
    """
    from collections import defaultdict, Counter

    challenge = db.get(models.Challenge, challenge_id)
    if challenge is None:
        raise HTTPException(
            status_code=404,
            detail=f"Challenge #{challenge_id} 不存在，无法汇总",
        )

    hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
    if not parse_ok:
        raise HTTPException(
            status_code=400,
            detail=f"Challenge #{challenge_id} 的 hypotheses_json 无法解析",
        )

    # 一次性拉取所有非软删除 Evidence，用于 JOIN 过滤 Evaluation
    valid_evidence_ids = {
        row[0]
        for row in db.query(models.Evidence.id)
        .filter(models.Evidence.challenge_id == challenge_id)
        .filter(models.Evidence.is_deleted == False)
        .all()
    }

    # 拉取正式 Evaluation（只取必要字段，避免拉全行）
    evaluations = (
        db.query(models.EvidenceEvaluation)
        .filter(models.EvidenceEvaluation.challenge_id == challenge_id)
        .filter(models.EvidenceEvaluation.status == "user_confirmed")
        .filter(models.EvidenceEvaluation.evidence_id.in_(valid_evidence_ids))
        .all()
    )

    # 按 hypothesis_idx 聚合 + 方向分桶
    per_idx_counters: dict[int, Counter] = defaultdict(Counter)
    per_idx_details: dict[int, list[dict]] = defaultdict(list)

    for ev in evaluations:
        idx = ev.hypothesis_idx

        # ① hypothesis_idx 越界 → 跳过（防御性，不导致 500）
        if idx < 0 or idx >= len(hypotheses):
            continue

        hypothesis = hypotheses[idx]
        # ② 撤回 Hypothesis → 排除
        if getattr(hypothesis, "status", "active") == "withdrawn":
            continue

        direction = ev.user_direction
        # ③ 方向无效 → 跳过
        if direction not in _VALID_EVALUATION_DIRECTIONS:
            continue

        per_idx_counters[idx][direction] += 1

        # Evidence 名称（只读，失败降级为 None）
        evidence_title: str | None = None
        try:
            evid = db.get(models.Evidence, ev.evidence_id)
            if evid is not None and not evid.is_deleted:
                evidence_title = (evid.name or "").strip() or None
        except Exception:
            evidence_title = None

        per_idx_details[idx].append(
            {
                "evaluation_id": ev.id,
                "evidence_id": ev.evidence_id,
                "evidence_title": evidence_title,
                "user_direction": direction,
                "user_reasoning": ev.user_reasoning,
                "user_confirmed_at": ev.user_confirmed_at,
            }
        )

    # 逐 Hypothesis 组装输出（只对 active 的生成条目）
    hypothesis_summaries: list[schemas.HypothesisEvaluationSummary] = []
    for i, h in enumerate(hypotheses):
        # 跳过 withdrawn Hypothesis（S2 P3 规则）
        if getattr(h, "status", "active") == "withdrawn":
            continue

        counts = per_idx_counters.get(i, Counter())
        counts_out = schemas.EvaluationDirectionCounts(
            support=counts.get("support", 0),
            contradict=counts.get("contradict", 0),
            neutral=counts.get("neutral", 0),
            uncertain=counts.get("uncertain", 0),
        )

        details = per_idx_details.get(i, [])
        hypothesis_summaries.append(
            schemas.HypothesisEvaluationSummary(
                hypothesis_idx=i,
                hypothesis_id=getattr(h, "hypothesis_id", None),
                hypothesis_content=(h.content or "").strip(),
                hypothesis_status=getattr(h, "status", "active"),
                counts=counts_out,
                has_formal_evaluations=len(details) > 0,
                evaluations=[
                    schemas.EvaluationSummaryDetail(**d) for d in details
                ],
            )
        )

    # Challenge 整体四方向汇总（所有 active Hypothesis 的合并）
    overall: Counter = Counter()
    for s in hypothesis_summaries:
        overall.update(
            {
                "support": s.counts.support,
                "contradict": s.counts.contradict,
                "neutral": s.counts.neutral,
                "uncertain": s.counts.uncertain,
            }
        )
    overall_counts = schemas.EvaluationDirectionCounts(
        support=overall.get("support", 0),
        contradict=overall.get("contradict", 0),
        neutral=overall.get("neutral", 0),
        uncertain=overall.get("uncertain", 0),
    )

    return schemas.ChallengeEvaluationSummary(
        challenge_id=challenge_id,
        total_hypotheses=len(hypotheses),
        active_hypotheses=len(hypothesis_summaries),
        overall_counts=overall_counts,
        hypotheses=hypothesis_summaries,
    )


def _serialize_hypothesis_history(
    entries: list[models.HypothesisLifecycleHistory],
) -> list[schemas.HypothesisLifecycleHistoryItem]:
    """ORM → Schema 序列化。"""
    return [
        schemas.HypothesisLifecycleHistoryItem(
            id=h.id,
            challenge_id=h.challenge_id,
            hypothesis_idx=h.hypothesis_idx,
            hypothesis_id=h.hypothesis_id,
            action=h.action,
            previous_status=h.previous_status,
            new_status=h.new_status,
            by=h.by,
            reason=h.reason,
            created_at=h.created_at,
        )
        for h in entries
    ]


# =====================================================================
# S3 Phase B：AI 辅助诊断 — 输入组装 / 硬规则层 / Hash
# =====================================================================


def compute_input_snapshot_hash(input_dict: dict) -> str:
    """对规范化 AI 输入做稳定 hash，用于过期检测。

    算法与 DeepSeekClient.compute_prompt_hash 完全相同（SHA-256 前 16 位 hex）。
    """
    blob = json.dumps(input_dict, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def get_challenge_ai_input(db: Session, challenge_id: int) -> dict:
    """组装 Phase B AI 诊断的规范化输入。

    过滤链（严格遵守 C2 约束）：
      ① Challenge 必须存在
      ② hypotheses_json 可解析
      ③ Hypothesis: status == "active"
      ④ Evidence:   is_deleted == False
      ⑤ Evaluation: 排除 status == "withdrawn"
      ⑥ Evaluation: 按 user_confirmed / ai_suggested / linked 三桶分开（D2 + X1）

    字段白名单严格遵守 S3_PHASE_B_FINAL_PREAUTH_REVIEW.md 第四节。
    """
    challenge = db.get(models.Challenge, challenge_id)
    if challenge is None:
        raise HTTPException(status_code=404, detail=f"Challenge {challenge_id} 不存在")

    hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
    if not parse_ok:
        raise HTTPException(status_code=400, detail="hypotheses_json 无法解析")

    total_hypotheses = len(hypotheses)
    active_hyps = [h for h in hypotheses if getattr(h, "status", "active") != "withdrawn"]

    # ---- Evidence：只 is_deleted=False ----
    evidences: list[models.Evidence] = (
        db.query(models.Evidence)
        .filter(models.Evidence.challenge_id == challenge_id)
        .filter(models.Evidence.is_deleted == False)  # noqa: E712
        .all()
    )

    # 反查 evidence.name 字典（Evaluation 里只存 evidence_id）
    ev_name_map: dict[int, str] = {e.id: e.name for e in evidences}

    # ---- Evaluation：排除 withdrawn ----
    evaluations: list[models.EvidenceEvaluation] = (
        db.query(models.EvidenceEvaluation)
        .filter(models.EvidenceEvaluation.challenge_id == challenge_id)
        .filter(models.EvidenceEvaluation.status.in_(list(_ACTIVE_STATUSES)))
        .all()
    )

    # ---- 组装 hypotheses[] ----
    # idx 必须是 Hypothesis 在完整 hypotheses 数组中的原始位置
    hypotheses_out = []
    for i, h in enumerate(hypotheses):
        if getattr(h, "status", "active") == "withdrawn":
            continue
        hypotheses_out.append(
            {
                "idx": i,  # 原始位置，不是 enumerate(active) 之后的位置
                "hypothesis_content": (h.content or "").strip(),
                "hypothesis_type": getattr(h, "hypothesis_type", "unknown"),
                "why_needed": getattr(h, "why_needed", None),
                "current_evidence": getattr(h, "current_evidence", None),
                "evidence_level": getattr(h, "evidence_level", None),
                "hypothesis_id": getattr(h, "hypothesis_id", None),
            }
        )

    # ---- evidences_by_hypothesis：key 为 str(hypothesis_idx) 或 "overall" ----
    evidences_by_key: dict[str, list[dict]] = defaultdict(list)
    for e in evidences:
        key = str(e.hypothesis_idx) if e.hypothesis_idx is not None else "overall"
        evidences_by_key[key].append(
            {
                "evidence_id": e.id,
                "evidence_name": e.name,
                "evidence_type": e.evidence_type,
                "evidence_source": e.source,
                "evidence_summary": e.summary,
                "evidence_status": e.status,
            }
        )

    # ---- evaluations_by_hypothesis_statuses_separated ----
    evals_by_status: dict[str, dict[str, list[dict]]] = {
        "user_confirmed": defaultdict(list),
        "ai_suggested": defaultdict(list),
        "linked": defaultdict(list),
    }

    for ev in evaluations:
        key = str(ev.hypothesis_idx)
        title = ev_name_map.get(ev.evidence_id, "")

        if ev.status == "user_confirmed":
            item = {
                "evaluation_id": ev.id,
                "evidence_id": ev.evidence_id,
                "evidence_title": title,
                "user_direction": ev.user_direction,
                "user_reasoning": ev.user_reasoning,
                "user_confirmed_at": (
                    ev.user_confirmed_at.isoformat() if ev.user_confirmed_at else None
                ),
            }
            evals_by_status["user_confirmed"][key].append(item)

        elif ev.status == "ai_suggested":
            item = {
                "evaluation_id": ev.id,
                "evidence_id": ev.evidence_id,
                "evidence_title": title,
                "ai_direction": ev.current_ai_direction,
                "ai_confidence": ev.current_ai_confidence,
                "ai_reasoning": ev.current_ai_reasoning,
            }
            evals_by_status["ai_suggested"][key].append(item)

        elif ev.status == "linked":
            # X1 决策：linked 只给最少 4 字段（evaluation_id / evidence_id / evidence_title / status），不给评价方向
            item = {
                "evaluation_id": ev.id,
                "evidence_id": ev.evidence_id,
                "evidence_title": title,
                "status": ev.status,
            }
            evals_by_status["linked"][key].append(item)

    return {
        "challenge_snapshot": {
            "challenge_id": challenge_id,
            "total_hypotheses": total_hypotheses,
            "active_hypotheses": len(active_hyps),
        },
        "hypotheses": hypotheses_out,
        "evidences_by_hypothesis": dict(evidences_by_key),
        "evaluations_by_hypothesis_statuses_separated": {
            "user_confirmed": {k: v for k, v in evals_by_status["user_confirmed"].items() if v},
            "ai_suggested": {k: v for k, v in evals_by_status["ai_suggested"].items() if v},
            "linked": {k: v for k, v in evals_by_status["linked"].items() if v},
        },
    }


def get_hard_rule_diagnosis(
    db: Session, input_dict: dict | None = None
) -> schemas.ChallengeAIDiagnosisOutput:
    """Phase B 硬规则层诊断（不调 AI）。

    能产出的缺口类型：D6 四种 Evidence 状态 + ai_suggested_only + no_formal_evaluation + no_evidence + pending_evaluation
    不能产出的：single_evidence / quality_insufficient（需 AI 综合判断）
    contradictions：空（需 AI 语义理解）
    suggestions：空（需 AI 综合判断）

    降级时也调用本函数，返回 degraded_to_quick=True。
    """
    if input_dict is None:
        # 需要先有 input_dict 才能计算 hash 和生成输入；调用方负责提供
        raise ValueError("input_dict 不能为 None（应由调用方先调 get_challenge_ai_input）")

    ch_snap = input_dict["challenge_snapshot"]
    challenge_id = ch_snap["challenge_id"]
    hash_val = compute_input_snapshot_hash(input_dict)

    hypotheses = input_dict["hypotheses"]
    evidences_by_key = input_dict["evidences_by_hypothesis"]
    user_confirmed = input_dict["evaluations_by_hypothesis_statuses_separated"]["user_confirmed"]
    ai_suggested = input_dict["evaluations_by_hypothesis_statuses_separated"]["ai_suggested"]
    linked = input_dict["evaluations_by_hypothesis_statuses_separated"]["linked"]

    gaps: list[schemas.EvidenceGapItem] = []

    for hyp in hypotheses:
        idx = hyp["idx"]
        content = hyp["hypothesis_content"]
        key = str(idx)

        h_evs = evidences_by_key.get(key, [])
        h_conf = user_confirmed.get(key, [])
        h_ai = ai_suggested.get(key, [])
        h_link = linked.get(key, [])

        h_evidence_ids = [e["evidence_id"] for e in h_evs]

        # --- no_evidence ---
        if not h_evs:
            gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="no_evidence",
                    hypothesis_idx=idx,
                    hypothesis_content=content,
                    severity="high",
                    reason="该假设目前没有任何关联证据",
                )
            )
            continue

        # --- D6 四种 Evidence 状态分别分析 ---
        status_counts: dict[str, int] = defaultdict(int)
        for e in h_evs:
            status_counts[e["evidence_status"]] += 1

        if status_counts.get("pending", 0) > 0:
            related_eids = [e["evidence_id"] for e in h_evs if e["evidence_status"] == "pending"]
            gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="evidence_not_started",
                    hypothesis_idx=idx,
                    hypothesis_content=content,
                    severity="medium",
                    reason=f"有 {status_counts['pending']} 条证据尚未开始验证",
                    related_evidence_ids=related_eids,
                )
            )

        if status_counts.get("in_progress", 0) > 0:
            related_eids = [e["evidence_id"] for e in h_evs if e["evidence_status"] == "in_progress"]
            gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="evidence_in_progress",
                    hypothesis_idx=idx,
                    hypothesis_content=content,
                    severity="low",
                    reason=f"有 {status_counts['in_progress']} 条证据正在验证中",
                    related_evidence_ids=related_eids,
                )
            )

        if status_counts.get("not_passed", 0) > 0:
            related_eids = [e["evidence_id"] for e in h_evs if e["evidence_status"] == "not_passed"]
            gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="evidence_not_passed",
                    hypothesis_idx=idx,
                    hypothesis_content=content,
                    severity="medium",
                    reason=f"有 {status_counts['not_passed']} 条证据未通过验证",
                    related_evidence_ids=related_eids,
                )
            )

        unverified_count = status_counts.get("pending", 0) + status_counts.get("in_progress", 0) + status_counts.get("not_passed", 0)
        verified_count = status_counts.get("verified", 0)

        if unverified_count > 0 and verified_count == 0:
            gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="evidence_unverified",
                    hypothesis_idx=idx,
                    hypothesis_content=content,
                    severity="high",
                    reason=f"所有 {unverified_count} 条证据均未核验通过",
                    related_evidence_ids=h_evidence_ids,
                )
            )

        # --- no_formal_evaluation ---
        if verified_count > 0 and len(h_conf) == 0:
            verified_eids = [e["evidence_id"] for e in h_evs if e["evidence_status"] == "verified"]
            gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="no_formal_evaluation",
                    hypothesis_idx=idx,
                    hypothesis_content=content,
                    severity="medium",
                    reason=f"有 {verified_count} 条证据已核验但无用户正式评价",
                    related_evidence_ids=verified_eids,
                )
            )

        # --- ai_suggested_only ---
        if verified_count > 0 and len(h_conf) == 0 and len(h_ai) > 0:
            gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="ai_suggested_only",
                    hypothesis_idx=idx,
                    hypothesis_content=content,
                    severity="medium",
                    reason=f"有 {len(h_ai)} 条 AI 建议等待用户确认",
                    related_evidence_ids=[ev["evidence_id"] for ev in h_ai],
                    related_evaluation_ids=[ev["evaluation_id"] for ev in h_ai],
                )
            )

        # --- pending_evaluation（linked 状态：有证据、无评价、linked>0）---
        if len(h_evs) > 0 and len(h_conf) == 0 and len(h_ai) == 0 and len(h_link) > 0:
            gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="pending_evaluation",
                    hypothesis_idx=idx,
                    hypothesis_content=content,
                    severity="low",
                    reason=f"有 {len(h_link)} 条 Evidence 已关联但尚未做任何评价",
                    related_evidence_ids=[ev["evidence_id"] for ev in h_link],
                    related_evaluation_ids=[ev["evaluation_id"] for ev in h_link],
                )
            )

    # --- 整体 Evidence（hypothesis_idx=null）独立处理 ---
    # P5 决策：单独 bucket，独立顶层字段，不混入逐假设 gaps
    overall_evs = evidences_by_key.get("overall", [])
    overall_conf = user_confirmed.get("overall", [])
    overall_ai = ai_suggested.get("overall", [])
    overall_link = linked.get("overall", [])

    overall_gaps: list[schemas.EvidenceGapItem] = []

    if not overall_evs:
        overall_summary = "暂无整体证据（hypothesis_idx=null 的 Evidence 为 0）"
    else:
        o_status_counts: dict[str, int] = defaultdict(int)
        for e in overall_evs:
            o_status_counts[e["evidence_status"]] += 1
        o_verified = o_status_counts.get("verified", 0)
        o_pending = o_status_counts.get("pending", 0)
        o_progress = o_status_counts.get("in_progress", 0)
        o_notpass = o_status_counts.get("not_passed", 0)
        total_ov = len(overall_evs)

        parts = []
        if o_verified > 0:
            parts.append(f"{o_verified} 条已验证")
        if o_pending > 0:
            parts.append(f"{o_pending} 条未开始验证")
        if o_progress > 0:
            parts.append(f"{o_progress} 条验证中")
        if o_notpass > 0:
            parts.append(f"{o_notpass} 条未通过")
        overall_summary = f"整体证据 {total_ov} 条：" + "、".join(parts)

        # 整体 Evidence 缺口
        overall_ids = [e["evidence_id"] for e in overall_evs]
        if o_pending + o_progress + o_notpass > 0 and o_verified == 0:
            overall_gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="evidence_unverified",
                    hypothesis_idx=-1,  # P1 禁止用 -1 混入逐假设，这里临时用是因为
                    hypothesis_content="[Challenge 整体证据]",  # 前端整体区域单独渲染
                    severity="medium",
                    reason=f"整体证据全部未通过核验（验证中/未通过 {o_pending + o_progress + o_notpass} 条）",
                    related_evidence_ids=overall_ids,
                )
            )
        elif o_pending > 0:
            overall_gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="evidence_not_started",
                    hypothesis_idx=-1,
                    hypothesis_content="[Challenge 整体证据]",
                    severity="low",
                    reason=f"有 {o_pending} 条整体证据尚未开始验证",
                    related_evidence_ids=[e["evidence_id"] for e in overall_evs if e["evidence_status"] == "pending"],
                )
            )

        # 整体 Evidence 有已验证但无任何 Evaluation
        if o_verified > 0 and len(overall_conf) == 0 and len(overall_ai) == 0 and len(overall_link) == 0:
            verified_ids = [e["evidence_id"] for e in overall_evs if e["evidence_status"] == "verified"]
            overall_gaps.append(
                schemas.EvidenceGapItem(
                    gap_type="no_formal_evaluation",
                    hypothesis_idx=-1,
                    hypothesis_content="[Challenge 整体证据]",
                    severity="low",
                    reason=f"有 {o_verified} 条整体证据已验证但无任何评价",
                    related_evidence_ids=verified_ids,
                )
            )

    return schemas.ChallengeAIDiagnosisOutput(
        challenge_id=challenge_id,
        active_hypotheses_count=ch_snap["active_hypotheses"],
        input_snapshot_hash=hash_val,
        ai_generated_at=_utcnow(),
        model_name="rule_based_hardcoded",
        gaps=gaps,
        contradictions=[],
        suggestions=[],
        overall_evidence_count=len(overall_evs),
        overall_gaps=overall_gaps,
        overall_evidence_summary=overall_summary,
    )


# =====================================================================
# S4 Phase 1：HypothesisAssessment —— 正式审查档案 CRUD
# =====================================================================


from sqlalchemy import text as _sa_text


# --- 常量 ---

_HYPOTHESIS_CONCLUSION_VALUES = frozenset(
    {"supported", "partially_supported", "not_yet_supported", "insufficient_evidence"}
)

# Phase A 过滤链复用：与 get_challenge_evaluation_summary 和 get_challenge_ai_input 完全一致
_SCOPE_EVALUATION_STATUS = frozenset({"user_confirmed"})

# 历史 Stale 触发原因编码（P8.1，固定长度 ≤ 100）
_STALE_REASON_CODES = frozenset(
    {
        # Evidence 相关
        "evidence_added_new",
        "evidence_deleted",  # 软删除（is_deleted=TRUE）
        "evidence_status_changed",
        "evidence_scope_departed",  # hypothesis_idx 改走，旧 Assessment
        "evidence_scope_entered",   # hypothesis_idx 改来，新 Assessment
        # Evaluation 相关
        "evaluation_added_new",  # 首次 user_confirmed 入 Scope
        "evaluation_confirmed_new",  # 别名，语义更清晰
        "evaluation_direction_changed",
        "evaluation_reason_changed",
        "evaluation_withdrawn",
        "evaluation_reactivated",
        # Hypothesis 相关
        "hypothesis_content_changed",
        "hypothesis_withdrawn",
        "hypothesis_reactivated",
    }
)


def compute_scope_for_hypothesis(
    db: Session, challenge_id: int, hypothesis_idx: int
) -> dict:
    """P5 自动 Scope 计算（正式审查时的材料范围）。

    过滤链（严格复用 Phase A）：
      ① Challenge 存在 → 否则 404
      ② hypotheses_json 可解析 → 否则 400
      ③ hypothesis_idx 在有效范围 → 否则 400
      ④ Hypothesis.status == active → 否则 空 Scope（不 404，Phase 1 先让调用方决定后续行为）
      ⑤ Evidence:   challenge_id == 此 Challenge AND is_deleted == False AND hypothesis_idx == 此 idx
      ⑥ Evaluation: challenge_id == 此 Challenge AND hypothesis_idx == 此 idx AND
                     evidence_id IN (⑤ 结果) AND status == "user_confirmed"

    返回 dict（纯 Python 基础类型，直接 JSON.dumps 安全）：
      {
        "evidence_ids": [int, ...],
        "evaluation_ids": [int, ...],
        "has_formal_evaluations": bool,
        "evidences_with_details": [{id, name, status, summary}, ...],
        "is_empty_scope": bool,  # 没有有效 Evidence（空 Scope）
        "hypothesis_content": str,
        "hypothesis_active": bool,
      }
    """
    challenge = db.get(models.Challenge, challenge_id)
    if challenge is None:
        raise HTTPException(status_code=404, detail=f"Challenge {challenge_id} 不存在")

    hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
    if not parse_ok:
        raise HTTPException(status_code=400, detail="hypotheses_json 无法解析")

    if hypothesis_idx < 0 or hypothesis_idx >= len(hypotheses):
        raise HTTPException(
            status_code=400,
            detail=f"hypothesis_idx={hypothesis_idx} 越界（Challenge 共 {len(hypotheses)} 条假设）",
        )

    hypothesis = hypotheses[hypothesis_idx]
    hypothesis_active = getattr(hypothesis, "status", "active") != "withdrawn"

    if not hypothesis_active:
        # P3：withdrawn Hypothesis → Scope 自动变空（调用方决定是否拒绝 Assessment 创建）
        return {
            "evidence_ids": [],
            "evaluation_ids": [],
            "has_formal_evaluations": False,
            "evidences_with_details": [],
            "is_empty_scope": True,
            "hypothesis_content": (getattr(hypothesis, "content", "") or "").strip(),
            "hypothesis_active": False,
        }

    # --- Evidence ---
    evidences: list[models.Evidence] = (
        db.query(models.Evidence)
        .filter(models.Evidence.challenge_id == challenge_id)
        .filter(models.Evidence.is_deleted == False)  # noqa: E712
        .filter(models.Evidence.hypothesis_idx == hypothesis_idx)
        .all()
    )
    evidence_ids = [e.id for e in evidences]

    # --- Evaluation ---
    evaluation_ids: list[int] = []
    evaluations: list[models.EvidenceEvaluation] = []  # Phase 2b: 默认空，if evidence_ids 时覆盖
    has_formal_evaluations = False

    if evidence_ids:
        evaluations: list[models.EvidenceEvaluation] = (
            db.query(models.EvidenceEvaluation)
            .filter(models.EvidenceEvaluation.challenge_id == challenge_id)
            .filter(models.EvidenceEvaluation.hypothesis_idx == hypothesis_idx)
            .filter(models.EvidenceEvaluation.evidence_id.in_(evidence_ids))
            .filter(models.EvidenceEvaluation.status == "user_confirmed")
            .all()
        )
        evaluation_ids = [ev.id for ev in evaluations]
        has_formal_evaluations = len(evaluation_ids) > 0

    # Phase 2b + S4: per-evidence "正式评价依据 vs 背景材料" 区分（P5）
    # evaluations 查询之后才能知道哪些 Evidence 有 user_confirmed Evaluation
    evidence_ids_with_formal: set[int] = {ev.evidence_id for ev in evaluations}
    # 按 evidence_id 分桶 evaluations（S4 AI draft 需要 per-Evidence 正式评价详情）
    evals_by_eid: dict[int, list[models.EvidenceEvaluation]] = {}
    for ev in evaluations:
        evals_by_eid.setdefault(ev.evidence_id, []).append(ev)

    evidences_details = [
        {
            "id": e.id,
            "name": e.name,
            "status": e.status,
            "summary": e.summary,
            "evidence_type": e.evidence_type,
            "evidence_source": e.source,
            "has_formal_evaluations": e.id in evidence_ids_with_formal,
            "formal_evaluations": [
                {
                    "evaluation_id": ev.id,
                    "user_direction": ev.user_direction,
                    "user_reasoning": ev.user_reasoning,
                    "user_confirmed_at": (
                        ev.user_confirmed_at.isoformat() if ev.user_confirmed_at else None
                    ),
                }
                for ev in evals_by_eid.get(e.id, [])
            ],
        }
        for e in evidences
    ]

    return {
        "evidence_ids": evidence_ids,
        "evaluation_ids": evaluation_ids,
        "has_formal_evaluations": has_formal_evaluations,
        "evidences_with_details": evidences_details,
        "is_empty_scope": len(evidence_ids) == 0,
        "hypothesis_content": (getattr(hypothesis, "content", "") or "").strip(),
        "hypothesis_active": True,
    }


def _build_archive_snapshot(
    scope: dict,
    conclusion: str,
    conclusion_reasoning: str,
    basis_status: str | None,
    basis_status_detail: str | None,
) -> str:
    """P6 正式审查归档快照构建（不调数据库，用 compute_scope_for_hypothesis 已返回的数据）。

    返回 JSON.dumps 的字符串 — 存到 HypothesisAssessment.archive_snapshot 字段。
    """
    snapshot = {
        "hypothesis": {
            "content": scope["hypothesis_content"],
        },
        "evidences": scope["evidences_with_details"],
        # evaluations 细节暂不展开（Phase 1 先存 ID 列表 + 空 details，Phase 2 再补）
        "evaluations": [],
        "assessment": {
            "conclusion": conclusion,
            "conclusion_reasoning": conclusion_reasoning,
            "basis_status": basis_status,
            "basis_status_detail": basis_status_detail,
        },
        "archived_at": _utcnow().isoformat(),
    }
    return json.dumps(snapshot, ensure_ascii=False, default=str)


def _check_hypothesis_active(
    db: Session, challenge_id: int, hypothesis_idx: int
) -> None:
    """P3 前置拦截：Hypothesis 必须 active。

    已存在 withdrawn Hypothesis 时，任何 Assessment 创建/重新审查/文字修订都返回 403。
    """
    challenge = db.get(models.Challenge, challenge_id)
    if challenge is None:
        raise HTTPException(status_code=404, detail=f"Challenge {challenge_id} 不存在")

    hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
    if not parse_ok:
        raise HTTPException(status_code=400, detail="hypotheses_json 无法解析")

    if hypothesis_idx < 0 or hypothesis_idx >= len(hypotheses):
        raise HTTPException(
            status_code=400,
            detail=f"hypothesis_idx={hypothesis_idx} 越界",
        )

    hypothesis = hypotheses[hypothesis_idx]
    if getattr(hypothesis, "status", "active") == "withdrawn":
        raise HTTPException(
            status_code=403,
            detail=(
                f"Hypothesis #{hypothesis_idx} 已撤回，"
                f"不允许创建/修改 Assessment（P3 规则）"
            ),
        )


# =====================================================================
# Assessment CRUD
# =====================================================================


def get_current_assessment(
    db: Session, challenge_id: int, hypothesis_idx: int
) -> models.HypothesisAssessment | None:
    """读取当前版本（is_current=True）。"""
    return (
        db.query(models.HypothesisAssessment)
        .filter(models.HypothesisAssessment.challenge_id == challenge_id)
        .filter(models.HypothesisAssessment.hypothesis_idx == hypothesis_idx)
        .filter(models.HypothesisAssessment.is_current == True)  # noqa: E712
        .first()
    )


def get_assessment_history(
    db: Session, challenge_id: int, hypothesis_idx: int
) -> list[models.HypothesisAssessmentHistory]:
    """读取 History（按 created_at DESC）。"""
    return (
        db.query(models.HypothesisAssessmentHistory)
        .filter(models.HypothesisAssessmentHistory.challenge_id == challenge_id)
        .filter(models.HypothesisAssessmentHistory.hypothesis_idx == hypothesis_idx)
        .order_by(desc(models.HypothesisAssessmentHistory.created_at))
        .all()
    )


def create_assessment(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int,
    conclusion: str,
    conclusion_reasoning: str,
    basis_status: str | None = None,
    basis_status_detail: str | None = None,
    submission_mode: str = "manual",
    draft_hash: str | None = None,
) -> models.HypothesisAssessment:
    """首次创建 HypothesisAssessment（revision_type='full'，S4 Phase 1 + AI 草案 V1 扩展）。

    事务保护：BEGIN IMMEDIATE 在第一次数据库操作之前（C1 条件）。
    操作顺序（全部在同一 RESERVED→EXCLUSIVE 锁保护下）：
      ① BEGIN IMMEDIATE —— 全局唯一写资格（RESERVED）
      ①.5 submission_mode + draft_hash 校验（BEGIN IMMEDIATE 锁保护下）
      ② Hypothesis 状态检查 + Scope 计算（锁内执行）
      ③ 没有现存 Assessment → 是；否则 409
      ④ INSERT version=1 + INSERT History(action='create')
      ⑤ commit → 释放锁

    submission_mode 路径区分（AI 草案 V1）：
      "manual"   → 纯手动审查；draft_hash 必须为 None（有则 400）
      "ai_draft" → 使用 AI 草案；draft_hash 必须非空且校验通过（不通过 → 409）
      None / 非法 → 400（Router 层 Schema 通常已拦截；此处是 CRUD 层兜底）
    """
    # --- ① BEGIN IMMEDIATE：必须在任何 SQL 之前（C1 条件）---
    _begin_immediate_write_lock(db)
    try:
        # --- ①.5 锁保护下：submission_mode + draft_hash 路径区分校验 ---
        if submission_mode not in ("manual", "ai_draft"):
            raise HTTPException(
                status_code=400,
                detail=(
                    "submission_mode 必须是 'manual' 或 'ai_draft'。"
                    "未提供或非法值已被拒绝。"
                ),
            )

        if submission_mode == "ai_draft":
            if not draft_hash:
                raise HTTPException(
                    status_code=400,
                    detail="使用 AI 草案提交时必须携带 draft_hash 参数。",
                )
            # 用和 AI draft endpoint 完全相同的输入构造 + hash 函数
            current_input = get_assessment_ai_draft_input(db, challenge_id, hypothesis_idx)
            current_hash = _compute_input_hash(current_input)
            if current_hash != draft_hash:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Scope 数据在 AI 草案生成后已发生变化。"
                        "请重新生成草案或进行纯手动审查。"
                    ),
                )
        else:  # manual
            if draft_hash is not None:
                raise HTTPException(
                    status_code=400,
                    detail="纯手动审查不应携带 draft_hash 参数，请移除后重试。",
                )

        # --- ② 锁保护下：Hypothesis 状态检查 ---
        _check_hypothesis_active(db, challenge_id, hypothesis_idx)

        # --- ③ 锁保护下：查当前 Assessment（首次创建要求不存在）---
        existing = get_current_assessment(db, challenge_id, hypothesis_idx)
        if existing is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Hypothesis #{hypothesis_idx} 已有 Assessment "
                    f"(version={existing.version_num}, id={existing.id})，"
                    f"首次创建请改用 re_judged_assessment"
                ),
            )

        # 锁保护下：Compute Scope
        scope = compute_scope_for_hypothesis(db, challenge_id, hypothesis_idx)

        # P5.5：空 Scope 时锁定 conclusion
        if scope["is_empty_scope"] and conclusion != "insufficient_evidence":
            raise HTTPException(
                status_code=400,
                detail=(
                    "本次审查 Scope 为空（无有效证据），"
                    "正式结论只能选 ‘证据不足，无法判断’（P5.5 规则）"
                ),
            )

        archive_snapshot = _build_archive_snapshot(
            scope, conclusion, conclusion_reasoning, basis_status, basis_status_detail
        )

        evidence_ids_json = json.dumps(scope["evidence_ids"])
        evaluation_ids_json = json.dumps(scope["evaluation_ids"])

        # 首次创建 version_num=1
        new_assessment = models.HypothesisAssessment(
            challenge_id=challenge_id,
            hypothesis_idx=hypothesis_idx,
            hypothesis_id=None,  # Hypothesis JSON blob 里没有 hypothesis_id 字段
            version_num=1,
            parent_version_id=None,
            is_current=True,
            revision_type="full",
            conclusion=conclusion,
            conclusion_reasoning=conclusion_reasoning,
            basis_status=basis_status,
            basis_status_detail=basis_status_detail,
            evidence_ids_in_scope=evidence_ids_json,
            evaluation_ids_in_scope=evaluation_ids_json,
            archive_snapshot=archive_snapshot,
            # is_stale 默认 False（Python default + DB NOT NULL 双重保证）
        )
        db.add(new_assessment)
        db.flush()  # 生成 obj.id

        # History(action='create')
        db.add(
            models.HypothesisAssessmentHistory(
                assessment_id=new_assessment.id,
                challenge_id=challenge_id,
                hypothesis_idx=hypothesis_idx,
                action="create",
                previous_conclusion=None,
                new_conclusion=conclusion,
                previous_scope_snapshot=None,
                new_scope_snapshot=evidence_ids_json,
                text_diff=None,
                by="user",
                reason=None,
            )
        )

        db.commit()
        db.refresh(new_assessment)
        return new_assessment

    except Exception:
        db.rollback()
        raise


def re_judged_assessment(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int,
    conclusion: str,
    conclusion_reasoning: str,
    basis_status: str | None = None,
    basis_status_detail: str | None = None,
    reason: str | None = None,
    submission_mode: str = "manual",
    draft_hash: str | None = None,
) -> models.HypothesisAssessment:
    """重新审查（revision_type='re_judged'，S4 Phase 1 + AI 草案 V1 扩展）。

    事务保护：BEGIN IMMEDIATE 在第一次数据库操作之前（C1 条件）。
    操作顺序（全部在同一 RESERVED→EXCLUSIVE 锁保护下）：
      ① BEGIN IMMEDIATE —— 全局唯一写资格（RESERVED）
      ①.5 submission_mode + draft_hash 校验（BEGIN IMMEDIATE 锁保护下）
      ② Hypothesis active + 必须有现存 current Assessment（锁内检查）
      ③ 重新 Compute Scope
      ④ 先 UPDATE old SET is_current=False（释放占位）
      ⑤ 再 INSERT new is_current=True（获取占位）
      ⑥ INSERT History(action='re_judged')
      ⑦ commit → 释放锁

    Stale 状态也可以 re_judged（P7.5：Stale 期间必须重新审查才能恢复有效）。
    submission_mode 路径区分同 create_assessment。
    """
    # --- ① BEGIN IMMEDIATE ---
    _begin_immediate_write_lock(db)
    try:
        # --- ①.5 锁保护下：submission_mode + draft_hash 路径区分校验 ---
        if submission_mode not in ("manual", "ai_draft"):
            raise HTTPException(
                status_code=400,
                detail=(
                    "submission_mode 必须是 'manual' 或 'ai_draft'。"
                    "未提供或非法值已被拒绝。"
                ),
            )

        if submission_mode == "ai_draft":
            if not draft_hash:
                raise HTTPException(
                    status_code=400,
                    detail="使用 AI 草案提交时必须携带 draft_hash 参数。",
                )
            current_input = get_assessment_ai_draft_input(db, challenge_id, hypothesis_idx)
            current_hash = _compute_input_hash(current_input)
            if current_hash != draft_hash:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Scope 数据在 AI 草案生成后已发生变化。"
                        "请重新生成草案或进行纯手动审查。"
                    ),
                )
        else:  # manual
            if draft_hash is not None:
                raise HTTPException(
                    status_code=400,
                    detail="纯手动审查不应携带 draft_hash 参数，请移除后重试。",
                )

        # --- ② 锁保护下：Hypothesis active + 现存 current Assessment ---
        _check_hypothesis_active(db, challenge_id, hypothesis_idx)

        old = get_current_assessment(db, challenge_id, hypothesis_idx)
        if old is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Hypothesis #{hypothesis_idx} 没有现存 Assessment，"
                    f"无法重新审查（请先 create_assessment）"
                ),
            )

        # 锁保护下：Compute Scope（重新读取最新数据）
        scope = compute_scope_for_hypothesis(db, challenge_id, hypothesis_idx)

        if scope["is_empty_scope"] and conclusion != "insufficient_evidence":
            raise HTTPException(
                status_code=400,
                detail="Scope 为空时正式结论只能选 ‘证据不足’（P5.5）",
            )

        archive_snapshot = _build_archive_snapshot(
            scope, conclusion, conclusion_reasoning, basis_status, basis_status_detail
        )

        evidence_ids_json = json.dumps(scope["evidence_ids"])
        evaluation_ids_json = json.dumps(scope["evaluation_ids"])

        # --- ① 先释放旧版本（部分唯一索引要求！）---
        old.is_current = False
        db.flush()

        # --- ② 再插入新版本 ---
        new_version_num = old.version_num + 1
        new_assessment = models.HypothesisAssessment(
            challenge_id=challenge_id,
            hypothesis_idx=hypothesis_idx,
            hypothesis_id=old.hypothesis_id,
            version_num=new_version_num,
            parent_version_id=old.id,
            is_current=True,
            revision_type="re_judged",
            conclusion=conclusion,
            conclusion_reasoning=conclusion_reasoning,
            basis_status=basis_status,
            basis_status_detail=basis_status_detail,
            evidence_ids_in_scope=evidence_ids_json,
            evaluation_ids_in_scope=evaluation_ids_json,
            archive_snapshot=archive_snapshot,
        )
        db.add(new_assessment)
        db.flush()

        # --- ③ History(action='re_judged') ---
        db.add(
            models.HypothesisAssessmentHistory(
                assessment_id=new_assessment.id,
                challenge_id=challenge_id,
                hypothesis_idx=hypothesis_idx,
                action="re_judged",
                previous_conclusion=old.conclusion,
                new_conclusion=conclusion,
                previous_scope_snapshot=old.evidence_ids_in_scope,
                new_scope_snapshot=evidence_ids_json,
                text_diff=None,
                by="user",
                reason=reason,
            )
        )

        db.commit()
        db.refresh(new_assessment)
        return new_assessment

    except Exception:
        db.rollback()
        raise


def text_revision_assessment(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int,
    new_conclusion_reasoning: str,
    new_basis_status_detail: str | None = None,
    reason: str | None = None,
) -> models.HypothesisAssessment:
    """纯文字修订（P7.1 / P7.7 / P7.8 + T1 技术决策）。

    T1 技术决策（Phase 1 验收修正）：
      - conclusion_reasoning  — 允许修改（必填，至少一个非空）
      - basis_status_detail   — 允许修改（可选传 None 表示不改）
      - conclusion / basis_status / Scope / revision_type — 全部锁定
      - archive_snapshot — 不重新生成（P7.8）
      - Stale 状态禁止（P7.5）

    事务：autobegin 隐式事务（不需要 BEGIN IMMEDIATE — 只 UPDATE 单行 + INSERT 单行 History）。
    """
    _check_hypothesis_active(db, challenge_id, hypothesis_idx)

    assessment = get_current_assessment(db, challenge_id, hypothesis_idx)
    if assessment is None:
        raise HTTPException(
            status_code=404,
            detail=f"Hypothesis #{hypothesis_idx} 没有现存 Assessment",
        )

    # P7.5：Stale 状态禁止文字修订
    if assessment.is_stale:
        raise HTTPException(
            status_code=403,
            detail=(
                "Assessment 处于 Stale 过期状态，"
                "文字修订被禁止（P7.5）。请先重新审查（re_judged）"
            ),
        )

    # P7.1 边界：conclusion_reasoning 不应和旧值完全相同
    old_text = assessment.conclusion_reasoning or ""
    if new_conclusion_reasoning.strip() == old_text.strip():
        raise HTTPException(
            status_code=400,
            detail="修订后的结论理由与旧文本完全相同，没有实际变化",
        )

    # T1 边界：basis_status_detail 可选修改
    old_basis_detail = assessment.basis_status_detail or ""
    basis_detail_changed = new_basis_status_detail is not None and (
        new_basis_status_detail.strip() != old_basis_detail.strip()
    )

    if not basis_detail_changed:
        # 只有 conclusion_reasoning 变化也可以（已在上校验过）
        pass
    # 如果传了但值相同 → 允许（和 conclusion_reasoning 的严格性不同，basis_status_detail 细节允许相同修订）

    # 执行修改（revision_type 锁定在 insert 时的值 — 永远不会因文字修订改变）
    assessment.conclusion_reasoning = new_conclusion_reasoning
    if new_basis_status_detail is not None:
        assessment.basis_status_detail = new_basis_status_detail

    # P7.8 History：只记录 text_diff（不复制全套快照，不重新生成 archive_snapshot）
    text_diff = f"[conclusion_reasoning]\n之前：{old_text}\n之后：{new_conclusion_reasoning}"
    if basis_detail_changed:
        text_diff += f"\n\n[basis_status_detail]\n之前：{old_basis_detail}\n之后：{new_basis_status_detail}"

    db.add(
        models.HypothesisAssessmentHistory(
            assessment_id=assessment.id,
            challenge_id=challenge_id,
            hypothesis_idx=hypothesis_idx,
            action="text_revision",
            previous_conclusion=None,  # 文字修订不改 conclusion
            new_conclusion=None,
            previous_scope_snapshot=None,  # 不改 Scope
            new_scope_snapshot=None,
            text_diff=text_diff,
            by="user",
            reason=reason,
        )
    )

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(assessment)
    return assessment


# =====================================================================
# Stale helper（供 Phase 2a / 2b 调用；Phase 1 测试验证幂等）
# =====================================================================


def _maybe_mark_assessment_stale(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int,
    reason_code: str,
) -> int:
    """将 Assessment 从有效状态标记为 Stale（P8）。

    使用单条 Core 原子条件 UPDATE：
        SET is_stale=TRUE, stale_first_at=COALESCE(..., :now), stale_first_reason=COALESCE(..., :reason)
        WHERE challenge_id=? AND hypothesis_idx=? AND is_current=TRUE AND is_stale=FALSE

    返回值：
      0 — Assessment 已经 Stale（幂等跳过）
      1 — 本次完成首次 FALSE→TRUE 转换（写入了 stale_first_at + stale_first_reason）

    关键设计（来自 Phase 1 技术核查）：
      - 开头无条件 db.flush()：保证本事务 ORM 挂起变更（如 create_evidence 的 pending INSERT）
        被发送到 SQLite，后续 Scope 查询能看到它们。
      - Core UPDATE 直接发 SQL 绕过 ORM Unit of Work：不需要额外 db.flush()。
      - WHERE is_stale=FALSE 是主保护；COALESCE 是双重保险（防止未来有人不小心删了 WHERE）。
      - 不自行 commit，由外层 CRUD 统一管理事务。
    """
    if reason_code not in _STALE_REASON_CODES:
        raise ValueError(f"非法 stale reason_code: {reason_code!r}")

    # ① 无条件 flush — 解决 create_evidence 等场景的 pending INSERT 漏检问题
    db.flush()

    # ② 单条 Core 原子条件 UPDATE
    now = _utcnow()
    result = db.execute(
        _sa_text("""
            UPDATE hypothesis_assessments
            SET
                is_stale           = TRUE,
                stale_first_at     = COALESCE(stale_first_at,     :now),
                stale_first_reason = COALESCE(stale_first_reason, :reason)
            WHERE challenge_id   = :cid
              AND hypothesis_idx = :idx
              AND is_current     = TRUE
              AND is_stale       = FALSE
        """),
        {
            "now": now,
            "reason": reason_code,
            "cid": challenge_id,
            "idx": hypothesis_idx,
        },
    )
    # Core execute() 直接发 SQL — 不需要额外 db.flush()
    # 返回 rowcount：0=已 Stale（跳过）；1=本次首次转换
    return result.rowcount


# =====================================================================
# Phase 2b 新增：Stale 辅助函数
# =====================================================================


def _hypothesis_is_active(db: Session, challenge_id: int, hypothesis_idx: int) -> bool:
    """Hypothesis 是否处于活跃状态（不 withdrawn，且 idx 有效）。复用 Scope 过滤链。"""
    challenge = db.get(models.Challenge, challenge_id)
    if challenge is None:
        return False
    hypotheses, _ = _parse_challenge_hypotheses(challenge)
    if hypothesis_idx < 0 or hypothesis_idx >= len(hypotheses):
        return False
    hyp = hypotheses[hypothesis_idx]
    return getattr(hyp, "status", None) != "withdrawn"


def _evidence_enters_real_time_scope(db: Session, evidence: models.Evidence) -> bool:
    """Evidence 是否进入当前实时 Scope（Evidence 层过滤条件）。

    同时满足：
      ① hypothesis_idx 非 NULL
      ② is_deleted = FALSE
      ③ Hypothesis active（不 withdrawn）
    """
    if evidence.hypothesis_idx is None:
        return False
    if evidence.is_deleted:
        return False
    return _hypothesis_is_active(db, evidence.challenge_id, evidence.hypothesis_idx)


def _evaluation_enters_real_time_scope(db: Session, evaluation: models.EvidenceEvaluation) -> bool:
    """Evaluation 是否进入当前实时 Scope（正式 user_confirmed + Evidence 有效 + Hypothesis active）。"""
    if evaluation.status != "user_confirmed":
        return False
    ev = db.get(models.Evidence, evaluation.evidence_id)
    if ev is None or ev.is_deleted:
        return False
    if ev.challenge_id != evaluation.challenge_id or ev.hypothesis_idx != evaluation.hypothesis_idx:
        return False
    return _hypothesis_is_active(db, evaluation.challenge_id, evaluation.hypothesis_idx)


def _stale_if_in_history_scope(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int,
    *,
    evidence_id: int | None = None,
    evaluation_id: int | None = None,
    reason: str,
) -> int:
    """Evidence/Evaluation ID 是否存在于当前 Assessment 的历史 Scope-ID 快照里。
    如果在，标记 Assessment Stale（幂等 Core UPDATE）。

    使用 Application 层 Python membership 检测（比 JSON1 Core SQL 更清晰易测试）。
    只标记当前版本（is_current=TRUE）。历史版本不动。

    返回值同 _maybe_mark_assessment_stale：
      0 — 未命中历史 Scope 或 Assessment 已 Stale → 跳过
      1 — 命中历史 Scope 且完成首次 FALSE→TRUE 转换
    """
    assess = (
        db.query(models.HypothesisAssessment)
        .filter(
            models.HypothesisAssessment.challenge_id == challenge_id,
            models.HypothesisAssessment.hypothesis_idx == hypothesis_idx,
            models.HypothesisAssessment.is_current == True,
        )
        .first()
    )
    if assess is None or assess.is_stale:
        return 0

    # evidence_ids_in_scope / evaluation_ids_in_scope 是 JSON 字符串（NOT NULL Text）
    import json as _json
    try:
        ev_ids_list = _json.loads(assess.evidence_ids_in_scope) if assess.evidence_ids_in_scope else []
    except Exception:
        ev_ids_list = []
    try:
        eval_ids_list = _json.loads(assess.evaluation_ids_in_scope) if assess.evaluation_ids_in_scope else []
    except Exception:
        eval_ids_list = []

    in_scope = False
    if evidence_id is not None:
        in_scope = evidence_id in ev_ids_list
    if evaluation_id is not None:
        in_scope = evaluation_id in eval_ids_list

    if not in_scope:
        return 0

    return _maybe_mark_assessment_stale(db, challenge_id, hypothesis_idx, reason)


# =====================================================================
# S4 AI 审查草案 V1 — AI 输入构造 / Hash / Prompt
# =====================================================================


def _canonicalize_for_hash(input_dict: dict) -> dict:
    """深拷贝 + 稳定排序 + 规范化。不原地修改输入对象。

    纳入 hash 的完整字段（业务输入 + 审查对象身份）：
      challenge_id, hypothesis_idx
      hypothesis: content, hypothesis_type, why_needed, current_evidence, evidence_level
      hypothesis_active: bool
      scope_evidences_with_formal_evaluations[]: 按 evidence_id 稳定排序
        * evidence_id, evidence_name (aka name), evidence_type, evidence_source,
          evidence_summary (aka summary), evidence_status (aka status)
        * formal_evaluations[]: 按 evaluation_id 稳定排序
            - evaluation_id, user_direction, user_reasoning, user_confirmed_at
      scope_evidences_as_background_only[]: 按 evidence_id 稳定排序
        * evidence_id, evidence_name (aka name), evidence_type, evidence_source,
          evidence_summary, evidence_status
    """
    d = copy.deepcopy(input_dict)

    # 正式评价依据桶（按 evidence_id 排序；每个 Evidence 下 formal_evaluations 按 evaluation_id 排序）
    formal = d.get("scope_evidences_with_formal_evaluations", [])
    formal.sort(key=lambda e: e["evidence_id"])
    for ev in formal:
        fe = ev.get("formal_evaluations", [])
        fe.sort(key=lambda x: x["evaluation_id"])
        ev["formal_evaluations"] = fe

    # 背景材料桶（按 evidence_id 排序）
    bg = d.get("scope_evidences_as_background_only", [])
    bg.sort(key=lambda e: e["evidence_id"])

    return d


def _compute_input_hash(input_dict: dict) -> str:
    """对 AI 输入做稳定 SHA-256 hash（完整 64 hex 字符，不截断）。

    同时绑定：业务输入内容 + 审查对象身份（challenge_id + hypothesis_idx）。
    用于两次 Read 之间的数据一致性比较 + 正式提交时的 Hash 校验。
    """
    canonical = _canonicalize_for_hash(input_dict)
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _classify_scope_case(input_dict: dict) -> tuple[str, bool]:
    """三种子自动分类（PR-B 已确认的产品规则）：

    情况 A：empty    — Hypothesis 无任何有效 Evidence → 强制 insufficient_evidence
    情况 B：no_formal — 有 Evidence 但无 formal Evaluation → 强制 insufficient_evidence（PR-B）
    情况 C：full     — 有 Evidence 且有 formal Evaluation → AI 可自由选四枚举
    """
    hypothesis_active = input_dict.get("hypothesis_active", True)
    formal = input_dict.get("scope_evidences_with_formal_evaluations", [])
    bg = input_dict.get("scope_evidences_as_background_only", [])

    all_evidences = len(formal) + len(bg)
    has_formal = len(formal) > 0

    if not hypothesis_active or all_evidences == 0:
        return ("empty", True)
    if not has_formal:
        return ("no_formal", True)   # PR-B：情况 B 同样强制 insufficient_evidence
    return ("full", False)


def get_assessment_ai_draft_input(
    db: Session,
    challenge_id: int,
    hypothesis_idx: int,
) -> dict:
    """构造规范化的 S4 AI 审查草案 V1 输入。

    只基于当前 Scope 计算（复用 compute_scope_for_hypothesis 的过滤链）：
      - Hypothesis: 从 hypotheses_json 解析当前 idx
      - Scope formal: 有 user_confirmed Evaluation 的 Evidence + per-Evidence 分桶的 formal_evaluations 详情
      - Scope background: 有 Evidence 但无 formal Evaluation 的（Phase 2b + S4 draft 区分）
      - 不读取当前 Assessment 结论/版本/Stale 状态（独立分析）
      - 跨 Challenge / Hypothesis 严格隔离（compute_scope 过滤链已保证）
      - challenge_id + hypothesis_idx 纳入 hash（绑定审查对象身份）
    """
    challenge = db.query(models.Challenge).filter(models.Challenge.id == challenge_id).first()
    if not challenge:
        raise HTTPException(status_code=404, detail=f"Challenge {challenge_id} 不存在")

    hypotheses, parse_ok = _parse_challenge_hypotheses(challenge)
    if not parse_ok or len(hypotheses) == 0:
        raise HTTPException(status_code=400, detail="hypotheses_json 无法解析")
    if hypothesis_idx < 0 or hypothesis_idx >= len(hypotheses):
        raise HTTPException(
            status_code=400,
            detail=f"hypothesis_idx={hypothesis_idx} 越界（当前 Challenge 有 {len(hypotheses)} 个假设）",
        )
    hypothesis = hypotheses[hypothesis_idx]
    # Hypothesis schema 解析后是 Pydantic 对象 —— 转为 dict 方便后续处理
    hypothesis_dict = hypothesis.model_dump() if hasattr(hypothesis, "model_dump") else hypothesis
    hypothesis_active = hypothesis_dict.get("status", "active") == "active"

    # === 复用 compute_scope_for_hypothesis 的完整过滤链 ===
    scope = compute_scope_for_hypothesis(db, challenge_id, hypothesis_idx)
    evidence_details = scope.get("evidences_with_details", [])
    formal_list = [e for e in evidence_details if e.get("has_formal_evaluations")]
    bg_list = [e for e in evidence_details if not e.get("has_formal_evaluations")]

    # === 规范化字段名（统一命名：id→evidence_id, name→evidence_name, status→evidence_status, summary→evidence_summary ===
    def _normalize(e: dict) -> dict:
        return {
            "evidence_id": e["id"],
            "evidence_name": e["name"],
            "evidence_type": e.get("evidence_type"),
            "evidence_source": e.get("evidence_source"),
            "evidence_summary": e.get("summary"),
            "evidence_status": e.get("status"),
        }

    def _normalize_formal(e: dict) -> dict:
        base = _normalize(e)
        base["formal_evaluations"] = [
            {
                "evaluation_id": fe["evaluation_id"],
                "user_direction": fe["user_direction"],
                "user_reasoning": fe["user_reasoning"],
                "user_confirmed_at": fe["user_confirmed_at"],
            }
            for fe in e.get("formal_evaluations", [])
        ]
        return base

    input_dict = {
        "challenge_id": challenge_id,
        "hypothesis_idx": hypothesis_idx,
        "hypothesis": {
            "content": hypothesis_dict.get("content", ""),
            "hypothesis_type": hypothesis_dict.get("hypothesis_type"),
            "why_needed": hypothesis_dict.get("why_needed"),
            "current_evidence": hypothesis_dict.get("current_evidence"),
            "evidence_level": hypothesis_dict.get("evidence_level"),
            "status": hypothesis_dict.get("status", "active"),
        },
        "hypothesis_active": hypothesis_active,
        "scope_evidences_with_formal_evaluations": [_normalize_formal(e) for e in formal_list],
        "scope_evidences_as_background_only": [_normalize(e) for e in bg_list],
    }
    return input_dict


def _build_assessment_draft_prompt(
    input_dict: dict,
    scope_case: str,
) -> list[dict]:
    """构造 S4 AI 审查草案 V1 的 system + user messages。

    system prompt: 六模块输出约束 + 正式评价 vs 背景材料区分 + PR-B 约束 + JSON 格式
    user prompt:   json.dumps(input_dict, ensure_ascii=False, indent=2) + 明确说明
    """
    system_prompt = f"""你是 INNO-VERIFY 系统的研究假设正式审查 AI 助手。你的职责是根据当前自动 Scope 内的数据，为用户提供"AI 审查草案"——六个模块的分析建议。最终正式审查结论由用户自己决定。

【输入数据来源】
- 输入 JSON 包含：Challenge ID、Hypothesis 索引、Hypothesis 原文、Hypothesis 当前有效状态。
- "scope_evidences_with_formal_evaluations" 数组内的条目 = 有正式 user_confirmed Evaluation 的 Evidence。
  每个条目下的 formal_evaluations[] 数组包含 user_direction（support/contradict/neutral/uncertain）和 user_reasoning（用户正式理由）。
  这部分是**正式评价依据**，只有这部分能用于方向推导。
- "scope_evidences_as_background_only" 数组内的条目 = Evidence 存在但没有正式 user_confirmed Evaluation。
  这部分只能作为**背景材料**，可以描述事实、识别缺口、提出假设线索，但**绝对不能**用于正式方向推导（不得得出 support / contradict / partially_supported 方向结论）。

【关键区分规则（必须严格遵守）】
1. 正式评价依据（formal_evaluations）→ 可以依据 user_direction + user_reasoning 完整分析方向。
2. 背景材料（无 formal Evaluation 的 Evidence）→ 只能描述事实、识别缺口、提出假设方向，不得推导 support/contradict 方向。
3. AI 建议、未确认评价或其他 Hypothesis 的数据都不在本次输入范围内（已由系统过滤）。

【当前 Scope 情况】
- Scope 分类：{scope_case}
  - empty = 无有效 Evidence → 建议结论必须是 insufficient_evidence
  - no_formal = 有 Evidence 但无 formal Evaluation → 建议结论必须是 insufficient_evidence（PR-B 规则）
  - full = 有 Evidence 且有 formal Evaluation → 可以自由选四种结论

【输出 JSON 格式】
你必须输出一个合法 JSON 对象，包含以下字段（每个字段都必须有值，缺失字段会被系统标记为不完整）：

{{
  "suggested_conclusion": "supported | partially_supported | not_yet_supported | insufficient_evidence",
  "conclusion_reasoning_draft": "解释建议结论的依据。请区分：事实（来自输入 JSON）/解释（你的解读）/推测（你的推测）。分段写，用简洁但充分的表达。",
  "basis_status_suggestion": "对依据充分程度的建议（自由文本，无固定枚举）。",
  "basis_status_detail_draft": "依据状态的详细说明（可以是 None，如果无法判断）。",
  "evidence_support_analysis": "证据支持分析：说明证据实际证明了什么、与假设的关系、有什么局限。",
  "evidence_support_refs": [{{"evidence_id": 数字, "note": "为什么关联这条 Evidence 的简短说明"}}],
  "contradictions_and_weaknesses": "反证与薄弱环节：证据矛盾、未验证的关键假设、证据过度解释、其他可能解释。",
  "contradiction_refs": [{{"evidence_id": 数字, "note": "为什么关联"}}],
  "follow_up_suggestions": "后续验证建议：尚待解决的问题、需要补充的证据、下一步验证方向。建议要具体、可执行，避免泛化。",
  "follow_up_refs": [{{"evidence_id": 数字, "note": "为什么关联"}}]
}}

【EvidenceRef 规则】
- evidence_refs 里的 evidence_id **必须**是输入 JSON 里实际存在的 evidence_id（在 formal 或 background 数组里）。
- 不得编造不存在的 evidence_id。编造的会被系统自动过滤。
- note 字段可选，简短说明为什么关联这条 Evidence。

【注意事项】
- 输出 JSON 必须是对象类型（{{...}}），不要输出数组或 Markdown 代码块。
- 所有六个模块都必须有内容（空字符串或 None 也不可以——如果真的没内容，用一行话说明"目前没有明显的 XX"）。
- 分析时区分"事实"（来自输入）和"推测"（你的解读），不要把推测写成事实。
"""

    user_prompt = (
        "以下为规范化后的当前 Challenge + Hypothesis + Scope 数据（JSON）：\n\n"
        + json.dumps(input_dict, ensure_ascii=False, indent=2)
        + "\n\n请严格按上述 system prompt 规则输出合法 JSON。"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _filter_evidence_refs(
    refs: list[dict] | None,
    valid_evidence_ids: set[int],
) -> tuple[list[dict], int]:
    """过滤非法 EvidenceRef。返回 (有效列表, 过滤数量)。"""
    if not refs:
        return ([], 0)
    valid = [r for r in refs if r.get("evidence_id") in valid_evidence_ids]
    return (valid, len(refs) - len(valid))


def _build_assessment_draft_output(
    raw_ai_dict: dict,
    input_dict: dict,
    hash_before: str,
    hash_after: str,
    scope_case: str,
    *,
    challenge_id: int,
    hypothesis_idx: int,
    model_name: str,
) -> schemas.AssessmentDraftOutput:
    """将 AI 原始 dict + 后端元信息 组装为最终 AssessmentDraftOutput。

    完整处理链：
      1. 宽松层提取 AI 原始字段（None → ""）
      2. 枚举校验 suggested_conclusion（非法 → 强制 insufficient_evidence + backend_fallback）
      3. EvidenceRef 合法性过滤（过滤非法 ID → degraded 标记）
      4. Scope 强制覆盖（empty / no_formal → 强制 insufficient_evidence）
      5. Hash 一致性标记
      6. 后端元信息填充（覆盖 AI 可能自造的后端字段）
      7. 检查六个模块是否全部为空
    """
    # ---- Step 1: 宽松层取值 ----
    suggested_conclusion = raw_ai_dict.get("suggested_conclusion")
    reasoning = raw_ai_dict.get("conclusion_reasoning_draft") or ""
    basis_sug = raw_ai_dict.get("basis_status_suggestion") or None
    basis_detail = raw_ai_dict.get("basis_status_detail_draft") or None
    evidence_analysis = raw_ai_dict.get("evidence_support_analysis") or ""
    contradiction_text = raw_ai_dict.get("contradictions_and_weaknesses") or ""
    follow_up = raw_ai_dict.get("follow_up_suggestions") or ""

    evidence_refs = raw_ai_dict.get("evidence_support_refs") or []
    contradiction_refs = raw_ai_dict.get("contradiction_refs") or []
    follow_up_refs = raw_ai_dict.get("follow_up_refs") or []

    # ---- Step 2: 枚举校验 suggested_conclusion ----
    VALID_CONCLUSIONS = {
        "supported", "partially_supported",
        "not_yet_supported", "insufficient_evidence",
    }
    degradation_reasons: list[str] = []
    conclusion_source: str = "ai_generated"

    if suggested_conclusion is None:
        degradation_reasons.append("AI 未返回 suggested_conclusion")
        suggested_conclusion = "insufficient_evidence"
        conclusion_source = "backend_fallback"
    elif suggested_conclusion not in VALID_CONCLUSIONS:
        degradation_reasons.append(
            f"AI 返回的结论枚举值 '{suggested_conclusion}' 不在允许范围内"
        )
        suggested_conclusion = "insufficient_evidence"
        conclusion_source = "backend_fallback"

    # ---- Step 3: EvidenceRef 合法性过滤 ----
    all_valid_ids = {e["evidence_id"] for e in input_dict.get("scope_evidences_with_formal_evaluations", [])} \
                 | {e["evidence_id"] for e in input_dict.get("scope_evidences_as_background_only", [])}

    evidence_refs, filtered1 = _filter_evidence_refs(evidence_refs, all_valid_ids)
    contradiction_refs, filtered2 = _filter_evidence_refs(contradiction_refs, all_valid_ids)
    follow_up_refs, filtered3 = _filter_evidence_refs(follow_up_refs, all_valid_ids)
    total_filtered = filtered1 + filtered2 + filtered3
    if total_filtered > 0:
        degradation_reasons.append(
            f"AI 输出中 {total_filtered} 个 Evidence 引用不在本次 Scope 内，已过滤"
        )

    # ---- Step 4: Scope 强制覆盖（PR-B）----
    scope_is_empty = (scope_case == "empty")
    if scope_case == "empty":
        if suggested_conclusion != "insufficient_evidence":
            suggested_conclusion = "insufficient_evidence"
            conclusion_source = "backend_fallback"
            degradation_reasons.append(
                "Scope 完全为空，AI 返回的结论已被后端强制设为 insufficient_evidence"
            )
    elif scope_case == "no_formal":
        if suggested_conclusion != "insufficient_evidence":
            suggested_conclusion = "insufficient_evidence"
            conclusion_source = "backend_fallback"
            degradation_reasons.append(
                "Scope 有 Evidence 但无 formal Evaluation（PR-B 规则），"
                "AI 返回的结论已被后端强制设为 insufficient_evidence"
            )

    # ---- Step 5: Hash 一致性 ----
    data_consistent = (hash_before == hash_after)
    if not data_consistent:
        degradation_reasons.append(
            "Scope 数据在 AI 分析期间发生变化，此草案可能已过时"
        )

    # ---- Step 6: 检查模块缺失 ----
    missing_modules: list[str] = []
    if not reasoning.strip():
        missing_modules.append("conclusion_reasoning_draft")
    if not evidence_analysis.strip():
        missing_modules.append("evidence_support_analysis")
    if not contradiction_text.strip():
        missing_modules.append("contradictions_and_weaknesses")
    if not follow_up.strip():
        missing_modules.append("follow_up_suggestions")
    if missing_modules:
        degradation_reasons.append(f"AI 输出缺少以下模块：{', '.join(missing_modules)}")

    degraded = bool(degradation_reasons)

    output = schemas.AssessmentDraftOutput(
        # 后端元信息
        challenge_id=challenge_id,
        hypothesis_idx=hypothesis_idx,
        input_snapshot_hash=hash_before,
        ai_generated_at=datetime.now(timezone.utc),
        model_name=model_name,
        is_temporary_draft=True,

        # Scope 统计
        scope_is_empty=scope_is_empty,
        has_formal_evaluations=(
            len(input_dict.get("scope_evidences_with_formal_evaluations", [])) > 0
        ),

        # 数据一致性
        data_consistent=data_consistent,
        data_changed_since_generation=not data_consistent,

        # 六个业务模块
        suggested_conclusion=suggested_conclusion,
        conclusion_reasoning_draft=reasoning,
        basis_status_suggestion=basis_sug,
        basis_status_detail_draft=basis_detail,
        evidence_support_analysis=evidence_analysis,
        evidence_support_refs=[schemas.EvidenceRef(**r) for r in evidence_refs],
        contradictions_and_weaknesses=contradiction_text,
        contradiction_refs=[schemas.EvidenceRef(**r) for r in contradiction_refs],
        follow_up_suggestions=follow_up,
        follow_up_refs=[schemas.EvidenceRef(**r) for r in follow_up_refs],

        # 兜底来源
        conclusion_source=conclusion_source,

        # degraded 标记
        degraded_to_partial=degraded,
        degradation_reason="；".join(degradation_reasons) if degraded else None,
    )
    return output
