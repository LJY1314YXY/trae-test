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
    project_name = challenge.project.project_name if challenge.project else None
    body = crud.serialize_challenge_response(
        challenge, project_name=project_name
    ).model_dump(mode="json")
    return JSONResponse(status_code=status.HTTP_200_OK, content=body)


# main.py include 用的合并 router
router = APIRouter()
router.include_router(router_project_scope)
router.include_router(router_global)
