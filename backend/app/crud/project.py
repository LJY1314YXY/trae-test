"""
项目基础档案 CRUD 数据访问层
阶段1 —— 仅 projects 表

所有 SQLAlchemy Session 操作集中在此，路由层保持薄
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models.project import Project
from ..schemas.project import ProjectCreate, ProjectUpdate


def create_project(db: Session, payload: ProjectCreate) -> Project:
    """创建项目档案"""
    db_project = Project(**payload.model_dump())
    db.add(db_project)
    db.commit()
    db.refresh(db_project)
    return db_project


def get_project(db: Session, project_id: int) -> Optional[Project]:
    """查询单个项目档案（含 is_deleted=False 过滤）"""
    stmt = select(Project).where(Project.id == project_id, Project.is_deleted == False)  # noqa: E712
    return db.execute(stmt).scalar_one_or_none()


def list_projects(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    track: Optional[str] = None,
    status: Optional[str] = None,
) -> tuple[list[Project], int]:
    """
    查询项目列表（支持分页 + 过滤）

    返回 (items, total_count)
    """
    stmt = select(Project).where(Project.is_deleted == False)  # noqa: E712

    if track:
        stmt = stmt.where(Project.track == track)
    if status:
        stmt = stmt.where(Project.status == status)

    # total 必须复用过滤条件（之前 bug：total 只过滤了 is_deleted）
    count_stmt = select(Project).where(Project.is_deleted == False)  # noqa: E712
    if track:
        count_stmt = count_stmt.where(Project.track == track)
    if status:
        count_stmt = count_stmt.where(Project.status == status)
    total = db.execute(
        select(func.count()).select_from(count_stmt.subquery())
    ).scalar_one()

    # 排序加 id DESC 作为二级稳定排序（秒级 created_at 重复时保证最新 id 在前）
    items = db.execute(
        stmt.order_by(Project.created_at.desc(), Project.id.desc()).offset(skip).limit(limit)
    ).scalars().all()

    return items, total


def update_project(
    db: Session,
    db_project: Project,
    payload: ProjectUpdate,
) -> Project:
    """
    更新项目档案

    只覆盖 payload 中显式提供的非 None 字段；
    db_project 必须由调用方先通过 get_project 取得（并确认存在）
    """
    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(db_project, key, value)
    db.add(db_project)
    db.commit()
    db.refresh(db_project)
    return db_project


def soft_delete_project(db: Session, db_project: Project) -> Project:
    """
    软删除项目档案（is_deleted=True）

    阶段1 使用软删除，保留历史记录供审计追溯；
    后续阶段（证据链、评估引擎）可能外键关联此表，硬删除会破坏数据完整性
    """
    db_project.is_deleted = True
    db.add(db_project)
    db.commit()
    db.refresh(db_project)
    return db_project
