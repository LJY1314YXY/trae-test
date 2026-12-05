"""
项目基础档案 API 路由
阶段1 —— /api/projects CRUD

职责：参数绑定 / 错误响应 / 调用 crud 层
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..crud import project as crud_project
from ..database import get_db
from ..schemas.project import (
    ProjectCreate,
    ProjectDeletedResponse,
    ProjectListResponse,
    ProjectResponse,
    ProjectUpdate,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# POST /api/projects — 创建项目档案
# ---------------------------------------------------------------------------
@router.post(
    "",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建项目档案",
)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)) -> ProjectResponse:
    project = crud_project.create_project(db, payload)
    return ProjectResponse.model_validate(project)


# ---------------------------------------------------------------------------
# GET /api/projects — 列表 + 分页 + 过滤
# ---------------------------------------------------------------------------
@router.get(
    "",
    response_model=ProjectListResponse,
    summary="查询项目档案列表",
)
def list_projects(
    skip: int = Query(0, ge=0, description="跳过条数"),
    limit: int = Query(100, ge=1, le=500, description="每页条数，1~500"),
    track: Optional[str] = Query(default=None, description="按赛道过滤"),
    status_filter: Optional[str] = Query(default=None, alias="status", description="按状态过滤"),
    db: Session = Depends(get_db),
) -> ProjectListResponse:
    items, total = crud_project.list_projects(
        db, skip=skip, limit=limit, track=track, status=status_filter
    )
    return ProjectListResponse(
        total=total,
        items=[ProjectResponse.model_validate(p) for p in items],
    )


# ---------------------------------------------------------------------------
# GET /api/projects/{project_id} — 单条查询
# ---------------------------------------------------------------------------
@router.get(
    "/{project_id}",
    response_model=ProjectResponse,
    summary="查询单个项目档案",
)
def get_project(project_id: int, db: Session = Depends(get_db)) -> ProjectResponse:
    project = crud_project.get_project(db, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"项目档案不存在: id={project_id}",
        )
    return ProjectResponse.model_validate(project)


# ---------------------------------------------------------------------------
# PUT /api/projects/{project_id} — 全量/部分更新
# ---------------------------------------------------------------------------
@router.put(
    "/{project_id}",
    response_model=ProjectResponse,
    summary="修改项目档案",
)
def update_project(
    project_id: int,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
) -> ProjectResponse:
    project = crud_project.get_project(db, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"项目档案不存在: id={project_id}",
        )
    updated = crud_project.update_project(db, project, payload)
    return ProjectResponse.model_validate(updated)


# ---------------------------------------------------------------------------
# DELETE /api/projects/{project_id} — 软删除
# ---------------------------------------------------------------------------
@router.delete(
    "/{project_id}",
    response_model=ProjectDeletedResponse,
    summary="删除项目档案（软删除）",
)
def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
) -> ProjectDeletedResponse:
    project = crud_project.get_project(db, project_id)
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"项目档案不存在: id={project_id}（可能已删除）",
        )
    crud_project.soft_delete_project(db, project)
    return ProjectDeletedResponse(id=project_id)
