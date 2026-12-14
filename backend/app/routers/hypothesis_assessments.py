"""HypothesisAssessment 路由（S4 Phase 1 + AI 审查草案 V1）。

Phase 1: Assessment 基础 CRUD + 版本管理 + 并发保护。
Phase 2b: SQLite 锁冲突 exception 层。
AI 草案 V1: POST /draft endpoint（两个短 SessionLocal + Hash 一致性保护 + 零持久化）。
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from .. import crud, models, schemas
from ..db import SessionLocal, get_db
from ..services.deepseek_client import (
    AINetworkError,
    AINotConfiguredError,
    AIHttpError,
    AIResponseParseError,
    AIServiceError,
    AITimeoutError,
    DeepSeekClient,
    analyze_assessment_draft,
)
from ..config import settings

router = APIRouter(
    prefix="/api/challenges/{challenge_id}/hypotheses/{hypothesis_idx}/assessments",
    tags=["hypothesis_assessments"],
)


@router.get(
    "/current",
    response_model=schemas.AssessmentRead,
    summary="读取当前版本",
    description="返回 is_current=True 的 Assessment 完整内容；不存在返回 404。",
)
def read_current_assessment(
    challenge_id: int,
    hypothesis_idx: int,
    db: Session = Depends(get_db),
) -> models.HypothesisAssessment:
    assessment = crud.get_current_assessment(db, challenge_id, hypothesis_idx)
    if assessment is None:
        raise HTTPException(
            status_code=404,
            detail=f"Hypothesis #{hypothesis_idx} 在 Challenge #{challenge_id} 没有 Assessment",
        )
    return assessment


@router.get(
    "/history",
    response_model=list[schemas.AssessmentHistoryItem],
    summary="读取 History",
    description="按 created_at DESC 返回 History 列表。只有 3 种 action（create / re_judged / text_revision）。",
)
def read_assessment_history(
    challenge_id: int,
    hypothesis_idx: int,
    db: Session = Depends(get_db),
) -> list[models.HypothesisAssessmentHistory]:
    return crud.get_assessment_history(db, challenge_id, hypothesis_idx)


@router.get(
    "/scope",
    response_model=schemas.AssessmentScopePreview,
    summary="读取当前 Scope 明细（只读展示）",
    description=(
        "返回自动 Scope 计算结果：formal_evidences（正式审查依据，至少有一个"
        " user_confirmed Evaluation）和 background_evidences（背景材料，进入 Scope"
        " 但无符合条件正式 Evaluation）。"
        "\n\n"
        "本接口纯展示用途，不返回 Hash，不调 AI，不写 DB。"
        "与 POST /draft 和正式提交内部使用同一个 Scope 计算函数 — 保证一致。"
        "\n\n"
        "使用 FastAPI Depends(get_db) —— 只读请求，请求结束自动 close Session 释放 SHARED 锁。"
    ),
)
def read_assessment_scope(
    challenge_id: int,
    hypothesis_idx: int,
    db: Session = Depends(get_db),
) -> schemas.AssessmentScopePreview:
    """GET /scope — 只读。

    使用 Depends(get_db) 保证：
      - 测试 fixture 的 DB session override 正确生效；
      - 请求结束自动 close() — SHARED 锁立即释放。

    Scope 已在 crud.get_assessment_ai_draft_input 内部完成 Challenge/Hypothesis
    归属校验 + 状态检查（不存在 → 404；idx 越界 → 400；withdrawn → 403）。
    """
    input_dict = crud.get_assessment_ai_draft_input(db, challenge_id, hypothesis_idx)
    return _build_scope_preview_from_input(input_dict)


@router.get(
    "/{assessment_id}",
    response_model=schemas.AssessmentRead,
    summary="读取指定 Assessment 版本（历史归档）",
    description=(
        "按 assessment_id 精确读取一个 Assessment 版本。"
        "必须同时匹配 URL 中的 challenge_id + hypothesis_idx 归属 —— "
        "跨 Challenge / 跨 Hypothesis / 无效 ID 全部 404。"
        "\n\n"
        "本端点**不退化**为读取 /current。历史版本（is_current=False）"
        "也能返回 — 其中 archive_snapshot 即为该版本提交时保存的归档副本。"
    ),
)
def read_assessment_by_id(
    challenge_id: int,
    hypothesis_idx: int,
    assessment_id: int,
    db: Session = Depends(get_db),
) -> models.HypothesisAssessment:
    """按 Assessment ID 精确读取 — 独立于 /current。

    归属校验强制：WHERE id = :aid AND challenge_id = :cid AND hypothesis_idx = :idx
    """
    assessment = (
        db.query(models.HypothesisAssessment)
        .filter(
            models.HypothesisAssessment.id == assessment_id,
            models.HypothesisAssessment.challenge_id == challenge_id,
            models.HypothesisAssessment.hypothesis_idx == hypothesis_idx,
        )
        .first()
    )
    if assessment is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Assessment #{assessment_id} 在 Challenge #{challenge_id} / "
                f"Hypothesis #{hypothesis_idx} 不存在或归属不匹配"
            ),
        )
    return assessment


@router.post(
    "/",
    response_model=schemas.AssessmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="首次创建 Assessment",
    description=(
        "首次为 Hypothesis 创建 Assessment（revision_type='full'）。"
        "Hypothesis 必须 active（否则 403）。"
        "已有 Assessment 时返回 409（请用 re_judged 端点）。"
        "空 Scope 时正式结论只能选 insufficient_evidence（P5.5）。"
    ),
)
def create_assessment_route(
    challenge_id: int,
    hypothesis_idx: int,
    payload: schemas.AssessmentCreate,
    db: Session = Depends(get_db),
) -> models.HypothesisAssessment:
    return crud.create_assessment(
        db=db,
        challenge_id=challenge_id,
        hypothesis_idx=hypothesis_idx,
        conclusion=payload.conclusion.value,
        conclusion_reasoning=payload.conclusion_reasoning,
        basis_status=payload.basis_status,
        basis_status_detail=payload.basis_status_detail,
        submission_mode=payload.submission_mode,
        draft_hash=payload.draft_hash,
    )


@router.post(
    "/re-judge",
    response_model=schemas.AssessmentRead,
    summary="重新审查",
    description=(
        "形成新版本（revision_type='re_judged'）+ 新快照。"
        "Hypothesis 必须 active。Stale 状态也可以 re_judged（P7.5）。"
        "必须有现存 Assessment（否则 404）。"
    ),
)
def re_judged_assessment_route(
    challenge_id: int,
    hypothesis_idx: int,
    payload: schemas.AssessmentReJudged,
    db: Session = Depends(get_db),
) -> models.HypothesisAssessment:
    return crud.re_judged_assessment(
        db=db,
        challenge_id=challenge_id,
        hypothesis_idx=hypothesis_idx,
        conclusion=payload.conclusion.value,
        conclusion_reasoning=payload.conclusion_reasoning,
        basis_status=payload.basis_status,
        basis_status_detail=payload.basis_status_detail,
        reason=payload.reason,
        submission_mode=payload.submission_mode,
        draft_hash=payload.draft_hash,
    )


@router.post(
    "/text-revision",
    response_model=schemas.AssessmentRead,
    summary="纯文字修订",
    description=(
        "只改 conclusion_reasoning（P7.1 / P7.7）。"
        "conclusion / basis_status / Scope 全部锁定。"
        "Stale 状态禁止（P7.5 → 403）。"
        "Hypothesis 必须 active（→ 403）。"
    ),
)
def text_revision_route(
    challenge_id: int,
    hypothesis_idx: int,
    payload: schemas.AssessmentTextRevision,
    db: Session = Depends(get_db),
) -> models.HypothesisAssessment:
    return crud.text_revision_assessment(
        db=db,
        challenge_id=challenge_id,
        hypothesis_idx=hypothesis_idx,
        new_conclusion_reasoning=payload.conclusion_reasoning,
        new_basis_status_detail=payload.basis_status_detail,
        reason=payload.reason,
    )


# =====================================================================
# S4 AI 审查草案 V1 — POST /draft
# =====================================================================


@router.post(
    "/draft",
    response_model=schemas.AssessmentDraftOutput,
    summary="AI 审查草案预览（不持久化）",
    description=(
        "基于当前自动 Scope 生成 AI 审查草案 V1（六模块）。"
        "不写入 Assessment / History / 版本；只在前端临时展示。"
        "使用两个独立短 SessionLocal：AI 调用期间零锁持有。"
        "前后两次 Read + Hash 比较：检测 AI 分析期间的数据一致性。"
    ),
)
def get_assessment_ai_draft(
    challenge_id: int,
    hypothesis_idx: int,
    # 注意：函数签名不含 db: Session = Depends(get_db)。
    # Router 内部自己管理两个 SessionLocal()（短生命周期，不依赖 FastAPI 注入）。
) -> schemas.AssessmentDraftOutput:
    # ===== s1: 第一次短 Session（构造输入 + 计算 hash_before）=====
    s1 = SessionLocal()
    try:
        input_before = crud.get_assessment_ai_draft_input(s1, challenge_id, hypothesis_idx)
        hash_before = crud._compute_input_hash(input_before)
        scope_case, _ = crud._classify_scope_case(input_before)
    finally:
        s1.close()  # 立即释放所有 SQLite 锁（SHARED / RESERVED 都释放）
    # 此时 SQLite 上零锁持有；其他写事务可以立即 BEGIN IMMEDIATE

    # ===== DeepSeek 调用（此时数据库完全空闲）=====
    messages = crud._build_assessment_draft_prompt(input_before, scope_case)
    try:
        ds = DeepSeekClient()
        raw_ai_dict = analyze_assessment_draft(ds, messages)
    except (
        AINotConfiguredError, AIHttpError, AINetworkError,
        AITimeoutError, AIResponseParseError,
    ) as exc:
        # AI 真正失败 → 返回 HTTP 502/504 明确错误，不伪造空壳 200
        status_code = {
            AINotConfiguredError: 502,
            AIHttpError: 502,
            AINetworkError: 502,
            AIResponseParseError: 502,
            AITimeoutError: 504,
        }.get(type(exc), 502)
        safe_msg = (
            str(exc.message)[:200]
            if getattr(exc, "message", None) else str(exc)[:200]
        )
        raise HTTPException(status_code=status_code, detail=safe_msg)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI 调用失败：{str(exc)[:200]}") from exc

    # ===== s2: 第二次短 Session（重新读取 + hash_after）=====
    s2 = SessionLocal()
    try:
        input_after = crud.get_assessment_ai_draft_input(s2, challenge_id, hypothesis_idx)
        hash_after = crud._compute_input_hash(input_after)
    finally:
        s2.close()

    # ===== 组装最终输出 =====
    model_name = settings.deepseek_model or "unknown"
    output = crud._build_assessment_draft_output(
        raw_ai_dict=raw_ai_dict,
        input_dict=input_before,
        hash_before=hash_before,
        hash_after=hash_after,
        scope_case=scope_case,
        challenge_id=challenge_id,
        hypothesis_idx=hypothesis_idx,
        model_name=model_name,
    )
    return output


# =====================================================================
# Scope Preview 构造辅助
# ---------------------------------------------------------------------
# 从 get_assessment_ai_draft_input 的输出组装 AssessmentScopePreview。
# 只做字段重命名和映射，不引入任何额外规则 —— Scope 规则唯一来源
# 是 compute_scope_for_hypothesis → get_assessment_ai_draft_input。
# =====================================================================


def _build_scope_preview_from_input(input_dict: dict) -> schemas.AssessmentScopePreview:
    """组装 Scope Preview 返回值。

    formal_evidences 来自 scope_evidences_with_formal_evaluations（有 user_confirmed Eval 的 Evidence）。
    background_evidences 来自 scope_evidences_as_background_only（进 Scope 但无 formal Eval）。
    """
    formal_list = input_dict.get("scope_evidences_with_formal_evaluations", [])
    bg_list = input_dict.get("scope_evidences_as_background_only", [])

    formal_out = []
    for ev in formal_list:
        evals_out = []
        for fe in ev.get("formal_evaluations", []):
            evals_out.append(
                schemas.FormalEvaluationPreview(
                    evaluation_id=int(fe["evaluation_id"]),
                    user_direction=str(fe.get("user_direction", "")),
                    user_reasoning=str(fe.get("user_reasoning", "")),
                    user_confirmed_at=str(fe.get("user_confirmed_at", "")),
                )
            )
        formal_out.append(
            schemas.FormalEvidenceWithEvals(
                evidence_id=int(ev["evidence_id"]),
                evidence_name=str(ev.get("name", "")),
                evidence_type=ev.get("evidence_type"),
                evidence_source=ev.get("evidence_source"),
                evidence_summary=ev.get("summary"),
                formal_evaluations=evals_out,
            )
        )

    bg_out = []
    for ev in bg_list:
        bg_out.append(
            schemas.BackgroundEvidence(
                evidence_id=int(ev["evidence_id"]),
                evidence_name=str(ev.get("name", "")),
                evidence_type=ev.get("evidence_type"),
                evidence_source=ev.get("evidence_source"),
                evidence_summary=ev.get("summary"),
            )
        )

    hypothesis_dict = input_dict.get("hypothesis", {})
    hypothesis_active = bool(input_dict.get("hypothesis_active", True))

    return schemas.AssessmentScopePreview(
        challenge_id=int(input_dict["challenge_id"]),
        hypothesis_idx=int(input_dict["hypothesis_idx"]),
        hypothesis_content=hypothesis_dict.get("content"),
        hypothesis_active=hypothesis_active,
        scope_is_empty=(len(formal_out) == 0 and len(bg_out) == 0),
        has_formal_evaluations=(len(formal_out) > 0),
        formal_evidences=formal_out,
        background_evidences=bg_out,
    )
