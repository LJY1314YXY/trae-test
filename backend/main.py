"""
INNO-VERIFY 后端入口
阶段0.2 / 阶段1

- 阶段0.2：最小 FastAPI 骨架 + /health 健康检查 + python_version 真实值
- 阶段1：接入 /api/projects 项目档案 CRUD 路由

运行方式：
    uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
"""

from __future__ import annotations

from datetime import datetime, timezone
from platform import python_version

from fastapi import FastAPI

# -------- 阶段1 新增：路由 & DB 初始化 --------
# 使用 backend.app 绝对路径，确保无论从 /workspace 还是 backend/ 启动都能找到
from backend.app.routers import projects as projects_router
from backend.app.database import Base, engine

# ---------------------------------------------------------------------------
# FastAPI 应用实例
# ---------------------------------------------------------------------------
app = FastAPI(
    title="INNO-VERIFY",
    description=(
        "INNO-VERIFY：面向创新创业方案的反向质询评估系统后端。"
        "阶段1 提供项目基础档案 CRUD；文件归档、评估引擎等功能在后续阶段逐步交付。"
    ),
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# 记录应用启动时间（用于 health 返回 uptime）
_START_TIME = datetime.now(timezone.utc)


# -------- 阶段1 新增：数据库自动建表（仅首次） --------
# 使用 SQLAlchemy 2.0 的 Base.metadata.create_all，不引入 Alembic
# 阶段0.1 规则明确本阶段不使用迁移工具
Base.metadata.create_all(bind=engine)


# -------- 阶段1 新增：注册路由 --------
app.include_router(projects_router.router, prefix="/api/projects", tags=["projects"])


# ---------------------------------------------------------------------------
# 基础端点
# ---------------------------------------------------------------------------
@app.get("/health")
def health() -> dict:
    """
    健康检查接口。
    仅返回服务运行状态与基础运行元信息；不包含任何虚构业务数据或评估结果。
    """
    now = datetime.now(timezone.utc)
    return {
        "status": "ok",
        "service": "INNO-VERIFY-backend",
        "version": "0.1.0",
        "python_version": python_version(),
        "started_at": _START_TIME.isoformat(),
        "checked_at": now.isoformat(),
        "uptime_seconds": int((now - _START_TIME).total_seconds()),
    }


@app.get("/")
def root() -> dict:
    """根路径入口提示。"""
    return {
        "service": "INNO-VERIFY-backend",
        "note": "阶段1：项目基础档案 CRUD 已交付。后续阶段依次交付文件归档、四大评估引擎、AI 质询、报告导出。",
        "health_endpoint": "/health",
        "projects_endpoint": "/api/projects",
        "docs_endpoint": "/docs",
    }
