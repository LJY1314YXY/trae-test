"""FastAPI 入口。

阶段 0：健康检查；阶段 1：方案 CRUD；阶段 2.1：DeepSeek 连接测试；
阶段 2.2：AI 反向质询（Challenge）。
数据库初始化由 backend/run.py 在启动时显式调用 init_db()，避免测试被真实引擎污染。
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .routers import ai as ai_router
from .routers import challenges as challenges_router
from .routers import evidence_evaluations as evaluations_router
from .routers import evidences as evidences_router
from .routers import hypothesis_assessments as assessments_router
from .routers import projects as projects_router

app = FastAPI(
    title="INNO-VERIFY API",
    version="0.2.2",
    description="创新创业方案反向质询评估系统 —— 后端 MVP",
)

# 开发阶段放行前端（默认运行在 Vite 5173）；生产部署后按需收紧
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check() -> dict:
    """服务健康检查。"""
    return {"status": "ok", "service": "inno-verify", "version": "0.2.2"}


@app.get("/")
def root() -> dict:
    return {
        "service": "INNO-VERIFY",
        "docs": "/docs",
        "health": "/health",
        "endpoints": [
            "/api/projects",
            "/api/projects/{id}/challenges",
            "/api/challenges/{id}",
            "/api/ai/connection-test",
        ],
    }


app.include_router(projects_router.router)
app.include_router(ai_router.router)
app.include_router(challenges_router.router)
app.include_router(evidences_router.router)
app.include_router(evaluations_router.router)
app.include_router(assessments_router.router)
