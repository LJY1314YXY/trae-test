"""业务逻辑层。

阶段 1：Project CRUD
阶段 2.2：Challenge CRUD + 序列化
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from . import models, schemas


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
    obj = get_project(db, project_id)
    db.delete(obj)
    db.commit()
    return None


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
    db.commit()
    db.refresh(obj)
    return obj


def get_evidence_by_id(db: Session, evidence_id: int) -> models.Evidence | None:
    """按 ID 查询 Evidence；不存在返回 None（CRUD 统一风格）。"""
    return db.get(models.Evidence, evidence_id)


def get_project_evidences(db: Session, project_id: int) -> list[models.Evidence]:
    """查询某个 Project 下的全部 Evidence。

    排序规则：created_at DESC, id DESC。
    第二排序条件 id DESC 保证创建时间相同的记录也有确定顺序（避免 SQLite 时间精度 flaky）。
    """
    return (
        db.query(models.Evidence)
        .filter(models.Evidence.project_id == project_id)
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

    # 4. 其他字段直接 setattr（包括 source/summary/hypothesis_idx 的显式 null）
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

    db.commit()
    db.refresh(obj)
    return obj


def delete_evidence(db: Session, evidence_id: int) -> None:
    """删除 Evidence；不存在时静默返回（CRUD 统一风格）。"""
    obj = db.get(models.Evidence, evidence_id)
    if obj is not None:
        db.delete(obj)
        db.commit()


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
