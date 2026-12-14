"""Challenge 业务 REST 路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import models as orm
from .. import crud, schemas
from ..config import settings
from ..db import get_db
from ..routers import projects as projects_router
from ..services.deepseek_client import (
    AINetworkError,
    AINotConfiguredError,
    AIHttpError,
    AIResponseParseError,
    AIServiceError,
    AITimeoutError,
    DeepSeekClient,
)

# 分两组路由：
#   POST /api/projects/{project_id}/challenges
#   GET  /api/projects/{project_id}/challenges
#   GET  /api/challenges/{challenge_id}
router_project_scope = APIRouter(prefix="/api/projects", tags=["challenges"])
router_global = APIRouter(prefix="/api/challenges", tags=["challenges"])


def _err_json(code: str, message: str, *, http_status: int) -> JSONResponse:
    """返回统一扁平的错误结构 {status, code, message, provider?}。

    刻意不走 FastAPI 默认 HTTPException（会把 dict 包成 {"detail": {...}}）。
    """
    body: dict = {"status": "error", "code": code, "message": message}
    if code != "not_found":
        body["provider"] = "deepseek" if code != "not_configured" else None
    return JSONResponse(status_code=http_status, content=body)


# -----------------------------------------------------------------------


@router_project_scope.post(
    "/{project_id}/challenges",
    response_model=schemas.ChallengeResponse,
    status_code=status.HTTP_201_CREATED,
    summary="开始一次 AI 反向质询",
)
def start_challenge(
    project_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    # 1. Project 存在？（直接查 ORM，不走 crud 避免 raise HTTPException 被 FastAPI 包层）
    project = db.get(orm.Project, project_id)
    if project is None:
        return _err_json(
            "not_found", f"方案 #{project_id} 不存在", http_status=404
        )

    # 2. 调 AI
    client = DeepSeekClient()
    try:
        result = client.analyze_project(
            {
                "project_name": project.project_name,
                "background": project.background,
                "target_users": project.target_users,
                "problem": project.problem,
                "solution": project.solution,
                "alternatives": project.alternatives,
                "business_model": project.business_model,
                "existing_evidence": project.existing_evidence,
            }
        )
    except AINotConfiguredError as exc:
        # 未配置 → 400，**不写 DB**
        return _err_json(exc.code, exc.message, http_status=exc.http_status)
    except (AIHttpError, AITimeoutError, AINetworkError, AIResponseParseError, AIServiceError) as exc:
        # 失败 → 写一条 failed 记录 + 返回错误
        crud.create_challenge_failed(
            db,
            project_id=project_id,
            model_name=settings.deepseek_model,
            error_code=exc.code,
            error_message=exc.message,
        )
        return _err_json(exc.code, exc.message, http_status=exc.http_status)

    # 3. 成功 → 写 succeeded
    challenge = crud.create_challenge_succeeded(
        db,
        project_id=project_id,
        output=result,
        model_name=settings.deepseek_model,
    )
    resp = crud.serialize_challenge_response(
        challenge, project_name=project.project_name
    )
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content=resp.model_dump(mode="json"),
    )


@router_project_scope.get(
    "/{project_id}/challenges",
    response_model=list[schemas.ChallengeListItem],
    summary="列出某方案的历史质询",
)
def list_challenges(
    project_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    if db.get(orm.Project, project_id) is None:
        return _err_json(
            "not_found", f"方案 #{project_id} 不存在", http_status=404
        )
    items = crud.list_challenges(db, project_id)
    body = [crud.serialize_challenge_list_item(i).model_dump(mode="json") for i in items]
    return JSONResponse(status_code=status.HTTP_200_OK, content=body)


@router_global.get(
    "/{challenge_id}",
    response_model=schemas.ChallengeResponse,
    summary="查看某次质询完整结果",
)
def read_challenge(
    challenge_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    challenge = db.get(orm.Challenge, challenge_id)
    if challenge is None:
        return _err_json(
            "not_found", f"质询记录 #{challenge_id} 不存在", http_status=404
        )
    # Step 3.2：软删 → 410
    if challenge.is_deleted:
        return _err_json(
            "gone", f"质询记录 #{challenge_id} 已删除", http_status=410
        )
    if challenge.project.is_deleted:
        return _err_json(
            "gone", f"所属方案 #{challenge.project_id} 已删除", http_status=410
        )
    project_name = challenge.project.project_name if challenge.project else None
    body = crud.serialize_challenge_response(
        challenge, project_name=project_name
    ).model_dump(mode="json")
    return JSONResponse(status_code=status.HTTP_200_OK, content=body)


@router_global.delete(
    "/{challenge_id}",
    summary="软删除质询记录（级联 Evidence + Evaluation）",
)
def delete_challenge(challenge_id: int, db: Session = Depends(get_db)) -> JSONResponse:
    try:
        obj = crud.delete_challenge_soft(db, challenge_id)
    except Exception as exc:
        from fastapi import HTTPException
        if isinstance(exc, HTTPException):
            return _err_json(
                "not_found" if exc.status_code == 404 else "bad_request",
                str(exc.detail),
                http_status=exc.status_code,
            )
        raise
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ok",
            "message": f"质询记录 #{challenge_id} 已软删除",
            "challenge_id": obj.id,
            "is_deleted": obj.is_deleted,
        },
    )


@router_global.post(
    "/{challenge_id}/restore",
    summary="恢复质询记录（级联恢复自身级联删除的 Evidence）",
)
def restore_challenge(challenge_id: int, db: Session = Depends(get_db)) -> JSONResponse:
    try:
        obj = crud.restore_challenge(db, challenge_id)
    except Exception as exc:
        from fastapi import HTTPException
        if isinstance(exc, HTTPException):
            return _err_json(
                "not_found" if exc.status_code == 404 else "bad_request",
                str(exc.detail),
                http_status=exc.status_code,
            )
        raise
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ok",
            "message": f"质询记录 #{challenge_id} 已恢复",
            "challenge_id": obj.id,
            "is_deleted": obj.is_deleted,
        },
    )


# =====================================================================
# S2：Hypothesis 生命周期管理 —— 撤回 / 重新激活 / History
# =====================================================================


@router_global.post(
    "/{challenge_id}/hypotheses/{hypothesis_idx}/withdraw",
    summary="撤回某条 Hypothesis（status → withdrawn）",
)
def withdraw_hypothesis(
    challenge_id: int,
    hypothesis_idx: int,
    payload: schemas.HypothesisWithdrawRequest | None = None,
    db: Session = Depends(get_db),
) -> JSONResponse:
    from fastapi import HTTPException
    try:
        reason = payload.withdrawn_reason if payload else None
        ch = crud.withdraw_hypothesis(
            db, challenge_id, hypothesis_idx,
            withdrawn_reason=reason, by="user",
        )
    except HTTPException as he:
        return JSONResponse(
            status_code=he.status_code,
            content={"code": "validation_error" if he.status_code == 422 else "bad_request",
                     "message": str(he.detail)},
        )

    resp = crud.serialize_challenge_response(ch)
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=resp.model_dump(mode="json"),
    )


@router_global.post(
    "/{challenge_id}/hypotheses/{hypothesis_idx}/reactivate",
    summary="重新激活某条已撤回的 Hypothesis（status → active）",
)
def reactivate_hypothesis(
    challenge_id: int,
    hypothesis_idx: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    from fastapi import HTTPException
    try:
        ch = crud.reactivate_hypothesis(
            db, challenge_id, hypothesis_idx, by="user",
        )
    except HTTPException as he:
        return JSONResponse(
            status_code=he.status_code,
            content={"code": "validation_error" if he.status_code == 422 else "bad_request",
                     "message": str(he.detail)},
        )

    resp = crud.serialize_challenge_response(ch)
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=resp.model_dump(mode="json"),
    )


@router_global.get(
    "/{challenge_id}/hypothesis-lifecycle-history",
    summary="查看某 Challenge 的 Hypothesis 生命周期 History（可选按 hypothesis_idx 过滤）",
)
def get_hypothesis_history(
    challenge_id: int,
    hypothesis_idx: int | None = None,
    db: Session = Depends(get_db),
) -> JSONResponse:
    from fastapi import HTTPException
    try:
        items = crud.list_hypothesis_lifecycle_history(
            db, challenge_id, hypothesis_idx=hypothesis_idx,
        )
    except HTTPException as he:
        return JSONResponse(
            status_code=he.status_code,
            content={"code": "validation_error" if he.status_code == 422 else "bad_request",
                     "message": str(he.detail)},
        )

    body = crud._serialize_hypothesis_history(items)
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=[i.model_dump(mode="json") for i in body],
    )


# --- S3 Phase A：Challenge 级正式 Evaluation 汇总 ---


@router_global.get(
    "/{challenge_id}/evaluation-summary",
    response_model=schemas.ChallengeEvaluationSummary,
    summary="Challenge 级正式 Evaluation 汇总（四方向分桶 + 可追溯明细）",
)
def read_evaluation_summary(
    challenge_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """纯只读 endpoint。

    正式统计规则见 crud.get_challenge_evaluation_summary 文档：
      - 只纳入 Evaluation.status=user_confirmed 的正式评价
      - 排除 withdrawn Hypothesis 的关联 Evaluation
      - 排除软删除 Evidence 关联的 Evaluation
      - 排除 AI 建议字段（current_ai_*）
      - 逐 Hypothesis 四方向分桶 + 整体汇总
      - 无正式评价的 active Hypothesis 仍返回（标记 has_formal_evaluations=false）
    """
    from fastapi import HTTPException
    try:
        summary = crud.get_challenge_evaluation_summary(db, challenge_id)
    except HTTPException as he:
        return JSONResponse(
            status_code=he.status_code,
            content={"code": "not_found" if he.status_code == 404 else "bad_request",
                     "message": str(he.detail)},
        )

    body = summary.model_dump(mode="json")
    return JSONResponse(status_code=status.HTTP_200_OK, content=body)


# --- S3 Phase B：Challenge 级 AI 辅助诊断 ---


@router_global.get(
    "/{challenge_id}/ai-diagnosis",
    response_model=schemas.ChallengeAIDiagnosisOutput,
    summary="Challenge 级 AI 辅助诊断（证据缺口 / 矛盾 / 下一步建议）",
)
def read_ai_diagnosis(
    challenge_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Phase B AI 诊断 endpoint（单一入口，D4 决策：不提供 mode 参数）。

    执行流程：
      L0: 输入组装 get_challenge_ai_input() —— 404 Challenge 不存在 / 400 解析失败
      L1: quick 硬规则层（预先执行，作为 AI 失败时的 fallback）
      L2: full AI 层（DeepSeekClient）—— 任何异常 → L1 降级
      L3: 统一返回 ChallengeAIDiagnosisOutput（degraded_to_quick 标记降级）

    产品规则：
      - 默认 full AI 分析；AI 不可用时自动降级（D4）
      - quick 结果必须明确提示可能不完整（X4）
      - 纯只读，不修改任何 DB 状态
      - user_confirmed / ai_suggested / linked 分桶独立（D2 + X1）
      - contradictions 只从 user_confirmed 桶判断（C2）
    """
    import logging

    from fastapi import HTTPException

    from app.services.deepseek_client import (
        AINetworkError,
        AIHttpError,
        AINotConfiguredError,
        AIResponseParseError,
        AITimeoutError,
        DeepSeekClient,
        DeepSeekDiagnosisClient,
    )

    logger = logging.getLogger("phase_b_diagnosis")

    # ---- L0: 输入组装 ----
    try:
        input_dict = crud.get_challenge_ai_input(db, challenge_id)
    except HTTPException as he:
        # 404 / 400 直接返回，不走降级（硬规则层也需要有效 Challenge）
        return JSONResponse(
            status_code=he.status_code,
            content={"code": "not_found" if he.status_code == 404 else "bad_request",
                     "message": str(he.detail)},
        )

    hash_val = crud.compute_input_snapshot_hash(input_dict)

    # ---- L1: 先跑硬规则 ----
    hard_result = crud.get_hard_rule_diagnosis(db, input_dict)

    # ---- L2: full AI 层 ----
    try:
        ds_client = DeepSeekClient()
        diag_client = DeepSeekDiagnosisClient(ds_client)
        ai_result = diag_client.analyze_challenge_diagnosis(input_dict, hash_val)

        # AI 输出可能不包含 overall 顶层字段（AI 可能不知道要输出），
        # 这里从 input_dict 补充：确保 API 始终有 overall_evidence_count / overall_gaps / overall_evidence_summary
        overall_evs = input_dict["evidences_by_hypothesis"].get("overall", [])
        if ai_result.overall_evidence_count == 0 and overall_evs:
            # AI 没产出 overall 字段 → 用硬规则的 overall 逻辑补（保证顶层完整性）
            ai_result.overall_evidence_count = len(overall_evs)
            # 简单统计：status 分布
            if not overall_evs:
                ai_result.overall_evidence_summary = "暂无整体证据"
            else:
                from collections import Counter
                sc = Counter(e["evidence_status"] for e in overall_evs)
                total_ov = len(overall_evs)
                parts = []
                if sc.get("verified"): parts.append(f"{sc['verified']} 已验证")
                if sc.get("pending"): parts.append(f"{sc['pending']} 未开始")
                if sc.get("in_progress"): parts.append(f"{sc['in_progress']} 验证中")
                if sc.get("not_passed"): parts.append(f"{sc['not_passed']} 未通过")
                ai_result.overall_evidence_summary = f"整体证据 {total_ov} 条：" + "、".join(parts)

        body = ai_result.model_dump(mode="json")
        return JSONResponse(status_code=status.HTTP_200_OK, content=body)

    except (
        AINotConfiguredError,
        AIHttpError,
        AINetworkError,
        AITimeoutError,
        AIResponseParseError,
    ) as exc:
        # D4 决策：任何 AI 异常 → L1 降级，degraded_to_quick=True
        reason_map: dict[str, str] = {
            AINotConfiguredError.__name__: (
                "AI 功能未启用（API Key 未配置）。以下为系统规则检查结果，仅覆盖基础缺口识别，完整分析需 AI 服务恢复后重试"
            ),
            AIHttpError.__name__: (
                f"AI 服务调用失败（{exc}）。以下为系统规则检查结果，仅覆盖基础缺口识别，完整分析需 AI 服务恢复后重试"
            ),
            AINetworkError.__name__: (
                "无法访问 AI 服务或请求超时。以下为系统规则检查结果，仅覆盖基础缺口识别，完整分析需 AI 服务恢复后重试"
            ),
            AITimeoutError.__name__: (
                "AI 请求超时（30s 内未返回）。以下为系统规则检查结果，仅覆盖基础缺口识别，完整分析需 AI 服务恢复后重试"
            ),
            AIResponseParseError.__name__: (
                f"AI 返回内容无法解析为预期结构（{exc}）。以下为系统规则检查结果，仅覆盖基础缺口识别，完整分析需 AI 服务恢复后重试"
            ),
        }
        degradation_reason = reason_map.get(type(exc).__name__, str(exc))

        logger.warning(
            "Phase B 诊断降级 challenge_id=%s hash=%s 原因=%s",
            challenge_id, hash_val, type(exc).__name__,
        )

        # 方案 A：用 model_copy 复制 hard_result，避免 Schema 扩展时手动重建遗漏字段
        degraded = hard_result.model_copy(deep=True)
        degraded.degraded_to_quick = True
        degraded.degradation_reason = degradation_reason
        body = degraded.model_dump(mode="json")
        return JSONResponse(status_code=status.HTTP_200_OK, content=body)

    except Exception as exc:
        # 兜底：任何未预期异常也降级
        logger.exception("Phase B 诊断未预期异常 challenge_id=%s", challenge_id)
        degraded = hard_result.model_copy(deep=True)
        degraded.degraded_to_quick = True
        degraded.degradation_reason = "AI 分析出现未预期错误。以下为系统规则检查结果，仅覆盖基础缺口识别，完整分析需 AI 服务恢复后重试"
        body = degraded.model_dump(mode="json")
        return JSONResponse(status_code=status.HTTP_200_OK, content=body)


# main.py include 用的合并 router
router = APIRouter()
router.include_router(router_project_scope)
router.include_router(router_global)
