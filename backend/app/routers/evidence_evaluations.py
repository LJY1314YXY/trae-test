"""EvidenceEvaluation API 路由（Phase 1 Step 2.2）。

风格与 evidences.py 完全一致：
  - 扁平 JSONResponse，不包 FastAPI 默认 HTTPException.detail 层
  - 错误结构 {"status":"error", "code":"xxx", "message":"..."}
  - 所有 CRUD 异常在路由层统一转换
"""

from __future__ import annotations

import json as _json

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import crud, models as orm, schemas
from ..db import get_db

router = APIRouter(prefix="/api/evaluations", tags=["evidence-evaluations"])


def _err_json(code: str, message: str, *, http_status: int) -> JSONResponse:
    return JSONResponse(
        status_code=http_status,
        content={"status": "error", "code": code, "message": message},
    )


def _handle_crud_exc(exc: Exception) -> JSONResponse | None:
    from fastapi import HTTPException
    if isinstance(exc, HTTPException):
        return _err_json(
            code="validation_error" if exc.status_code == 422 else "bad_request",
            message=str(exc.detail),
            http_status=exc.status_code,
        )
    return None


def _resp(ev: orm.EvidenceEvaluation, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=crud._serialize_eval_response(ev).model_dump(mode="json"),
    )


# =====================================================================
# 1. POST /api/evaluations — 手动创建 linked
# =====================================================================


@router.post("", status_code=201, summary="手动创建 Evaluation 关联（linked）")
def create_evaluation(
    payload: schemas.EvidenceEvaluationCreate,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.create_evaluation(
            db,
            evidence_id=payload.evidence_id,
            hypothesis_idx=payload.hypothesis_idx,
            hypothesis_id=payload.hypothesis_id,
        )
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return _resp(obj, 201)


# =====================================================================
# 2. POST /api/evaluations/ai-trigger — 创建（或复用）+ 触发 AI 评价
# =====================================================================


@router.post("/ai-trigger", status_code=201, summary="创建并触发 AI 评价（单请求完成）")
def trigger_ai(
    payload: schemas.EvidenceEvaluationAIRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """创建或复用一条 Evaluation，然后调用 DeepSeek evaluate_evidence()。

    AI 分析失败时（404 Evidence 不存在 / 400 hypothesis_idx 越界 /
    409 已有 active Evaluation / 502 AI 返回非法等），事务回滚，
    不产生任何 DB 记录。
    """
    try:
        obj = crud.trigger_ai_evaluation(
            db,
            evidence_id=payload.evidence_id,
            hypothesis_idx=payload.hypothesis_idx,
            hypothesis_id=payload.hypothesis_id,
        )
    except Exception as exc:
        # AI 异常（AINotConfigured / AITimeout / AIHttpError / AIResponseParseError）
        # 都是 AIServiceError 子类，status_code 已经在异常里定义好了
        from app.services.deepseek_client import AIServiceError

        if isinstance(exc, AIServiceError):
            return _err_json(
                code=exc.code,
                message=exc.message,
                http_status=exc.http_status,
            )
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return _resp(obj, 201)


# =====================================================================
# 3. GET /api/evaluations?evidence_id=X — 按 Evidence 查列表
# =====================================================================


@router.get("", summary="列出 Evidence 下的全部 Evaluation")
def list_by_evidence(
    evidence_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        items = crud.get_evaluations_by_evidence(db, evidence_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    body = [
        crud._serialize_eval_list_item(i).model_dump(mode="json") for i in items
    ]
    return JSONResponse(status_code=200, content=body)


# =====================================================================
# 4. GET /api/evaluations/{evaluation_id} — 详情
# =====================================================================


@router.get("/{evaluation_id}", summary="查看单条 Evaluation 详情")
def read_detail(
    evaluation_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.get_evaluation_detail(db, evaluation_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return _resp(obj, 200)


# =====================================================================
# 5. GET /api/evaluations/{evaluation_id}/history — History 列表
# =====================================================================


@router.get("/{evaluation_id}/history", summary="查看 Evaluation 的 History（append-only）")
def read_history(
    evaluation_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        entries = crud.get_evaluation_history(db, evaluation_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    body = [
        h.model_dump(mode="json") for h in crud._serialize_eval_history_list(entries)
    ]
    return JSONResponse(status_code=200, content=body)


# =====================================================================
# 6. POST /api/evaluations/{evaluation_id}/user-confirm — 用户确认 AI 建议
# =====================================================================


@router.post(
    "/{evaluation_id}/user-confirm",
    summary="用户一键确认当前 AI 建议为最终评价",
)
def user_confirm(
    evaluation_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.user_confirm_evaluation(db, evaluation_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return _resp(obj, 200)


# =====================================================================
# 7. PATCH /api/evaluations/{evaluation_id} — 用户手动编辑最终评价
# =====================================================================


@router.patch(
    "/{evaluation_id}",
    summary="用户手动写最终评价（覆盖/绕过 AI 建议）",
)
def user_edit(
    evaluation_id: int,
    payload: schemas.EvidenceEvaluationUserEdit,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.user_edit_evaluation(db, evaluation_id, payload)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return _resp(obj, 200)


# =====================================================================
# 8. POST /api/evaluations/{evaluation_id}/withdraw — 撤回
# =====================================================================


@router.post(
    "/{evaluation_id}/withdraw",
    summary="撤回（status→withdrawn，物理保留）",
)
def withdraw(
    evaluation_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.withdraw_evaluation(db, evaluation_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return _resp(obj, 200)


# =====================================================================
# 9. POST /api/evaluations/{evaluation_id}/reactivate — 重新激活 withdrawn
# =====================================================================


@router.post(
    "/{evaluation_id}/reactivate",
    summary="重新激活 withdrawn 记录",
)
def reactivate(
    evaluation_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.reactivate_evaluation(db, evaluation_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return _resp(obj, 200)


# =====================================================================
# 10. POST /api/evaluations/{evaluation_id}/reject-ai — 用户拒绝 AI 建议
# =====================================================================


@router.post(
    "/{evaluation_id}/reject-ai",
    summary="用户拒绝当前 AI 建议（status→linked，AI 原始建议保留）",
)
def reject_ai(
    evaluation_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """拒绝当前 AI 建议。

    前置条件：Evaluation.status == "ai_suggested"（必须有 AI 建议可拒绝）。
    拒绝后：status → "linked"，current_ai_* 全部保留，追加 History action=user_rejected。
    不撤回、不删除、不修改 Evidence.status。
    """
    try:
        obj = crud.user_reject_evaluation(db, evaluation_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return _resp(obj, 200)
