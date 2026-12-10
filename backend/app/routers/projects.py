"""方案资源的 REST 路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from .. import crud, schemas
from ..db import get_db

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.post(
    "",
    response_model=schemas.ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="创建方案",
)
def create(
    payload: schemas.ProjectCreate,
    db: Session = Depends(get_db),
) -> schemas.ProjectResponse:
    obj = crud.create_project(db, payload)
    return schemas.ProjectResponse.model_validate(obj)


@router.get("", response_model=list[schemas.ProjectListItem], summary="列出方案")
def list_all(db: Session = Depends(get_db)) -> list[schemas.ProjectListItem]:
    items = crud.list_projects(db)
    return [schemas.ProjectListItem.model_validate(i) for i in items]


@router.get("/{project_id}", response_model=schemas.ProjectResponse, summary="方案详情")
def read_one(
    project_id: int,
    db: Session = Depends(get_db),
) -> schemas.ProjectResponse:
    obj = crud.get_project(db, project_id)
    return schemas.ProjectResponse.model_validate(obj)


@router.put("/{project_id}", response_model=schemas.ProjectResponse, summary="更新方案")
def update(
    project_id: int,
    payload: schemas.ProjectUpdate,
    db: Session = Depends(get_db),
) -> schemas.ProjectResponse:
    obj = crud.update_project(db, project_id, payload)
    return schemas.ProjectResponse.model_validate(obj)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除方案")
def remove(project_id: int, db: Session = Depends(get_db)) -> Response:
    crud.delete_project(db, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
