"""Evidence 业务 REST 路由（阶段 3.0）。

统一风格：扁平 JSONResponse，不依赖 FastAPI 默认 HTTPException 包层。
错误结构 {"status":"error", "code":"xxx", "message":"..."}。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import crud, models as orm, schemas
from ..db import get_db

# 两个 scope 的路由（和 challenges.py 风格一致）：
#   /api/evidences                       （新建、详情、更新、删除）
#   /api/projects/{project_id}/evidences （项目维度列表）
router_global = APIRouter(prefix="/api/evidences", tags=["evidences"])
router_project_scope = APIRouter(prefix="/api/projects", tags=["evidences"])


def _err_json(code: str, message: str, *, http_status: int) -> JSONResponse:
    """统一扁平错误结构，复用 challenges.py 的风格。"""
    return JSONResponse(
        status_code=http_status,
        content={"status": "error", "code": code, "message": message},
    )


def _evidence_to_list_item(ev: orm.Evidence) -> dict:
    """ORM Evidence → EvidenceListItem dict。"""
    return schemas.EvidenceListItem(
        id=ev.id,
        challenge_id=ev.challenge_id,
        hypothesis_idx=ev.hypothesis_idx,
        name=ev.name,
        evidence_type=ev.evidence_type,
        status=ev.status,
        created_at=ev.created_at,
    ).model_dump(mode="json")


def _evidence_to_response(ev: orm.Evidence) -> dict:
    """ORM Evidence → EvidenceResponse dict。"""
    return schemas.EvidenceResponse(
        id=ev.id,
        challenge_id=ev.challenge_id,
        project_id=ev.project_id,
        hypothesis_idx=ev.hypothesis_idx,
        name=ev.name,
        evidence_type=ev.evidence_type,
        source=ev.source,
        summary=ev.summary,
        status=ev.status,
        created_at=ev.created_at,
        updated_at=ev.updated_at,
    ).model_dump(mode="json")


def _handle_crud_exc(exc: Exception) -> JSONResponse | None:
    """将 CRUD 层抛出的 HTTPException 转成扁平 JSONResponse。

    CRUD 层用 FastAPI HTTPException（raise HTTPException(status_code, detail)）。
    路由层手动 try-catch 避免 FastAPI 默认把它包成 {"detail": "..."} 层。
    """
    from fastapi import HTTPException
    if isinstance(exc, HTTPException):
        code_map = {404: "not_found", 422: "validation_error", 400: "bad_request"}
        return _err_json(
            code=code_map.get(exc.status_code, "bad_request"),
            message=str(exc.detail),
            http_status=exc.status_code,
        )
    return None


# =====================================================================
# 1. POST /api/evidences — 新建
# =====================================================================


@router_global.post(
    "",
    response_model=schemas.EvidenceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="登记一条证据材料",
)
def create_evidence(
    payload: schemas.EvidenceCreate,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.create_evidence(db, payload)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content=_evidence_to_response(obj),
    )


# =====================================================================
# 2. GET /api/projects/{project_id}/evidences — 项目维度列表
# =====================================================================


@router_project_scope.get(
    "/{project_id}/evidences",
    response_model=list[schemas.EvidenceListItem],
    summary="列出某项目的全部证据",
)
def list_project_evidences(
    project_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    # 项目不存在 → 404（保持与 challenges.py 一致的风格）
    if db.get(orm.Project, project_id) is None:
        return _err_json(
            "not_found", f"方案 #{project_id} 不存在", http_status=404
        )
    items = crud.get_project_evidences(db, project_id)
    body = [_evidence_to_list_item(i) for i in items]
    return JSONResponse(status_code=status.HTTP_200_OK, content=body)


# =====================================================================
# 3. GET /api/evidences/{evidence_id} — 详情
# =====================================================================


@router_global.get(
    "/{evidence_id}",
    response_model=schemas.EvidenceResponse,
    summary="查看某条证据详情",
)
def read_evidence(
    evidence_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    obj = crud.get_evidence_by_id(db, evidence_id)
    if obj is None:
        return _err_json(
            "not_found", f"证据 #{evidence_id} 不存在", http_status=404
        )
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=_evidence_to_response(obj),
    )


@router_global.patch(
    "/{evidence_id}",
    response_model=schemas.EvidenceResponse,
    summary="更新某条证据",
)
def update_evidence(
    evidence_id: int,
    payload: schemas.EvidenceUpdate,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.update_evidence(db, evidence_id, payload)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=_evidence_to_response(obj),
    )


# =====================================================================
# 5. DELETE /api/evidences/{evidence_id} — 删除
# =====================================================================


@router_global.delete(
    "/{evidence_id}",
    summary="软删除某条证据（级联 Evaluation withdrawn）",
)
def delete_evidence(
    evidence_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.delete_evidence_soft(db, evidence_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={"status": "ok", "message": f"证据 #{evidence_id} 已软删除"},
    )


@router_global.post(
    "/{evidence_id}/restore",
    summary="恢复某条软删除的证据（需父级 Challenge/Project 均已恢复）",
)
def restore_evidence(
    evidence_id: int,
    db: Session = Depends(get_db),
) -> JSONResponse:
    try:
        obj = crud.restore_evidence(db, evidence_id)
    except Exception as exc:
        err = _handle_crud_exc(exc)
        if err is not None:
            return err
        raise
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "ok",
            "message": f"证据 #{evidence_id} 已恢复",
            "evidence_id": obj.id,
            "is_deleted": obj.is_deleted,
        },
    )


# main.py include 用的合并 router
router = APIRouter()
router.include_router(router_global)
router.include_router(router_project_scope)
