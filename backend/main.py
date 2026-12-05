"""
INNO-VERIFY 后端入口
阶段0.2 —— 脚手架初始化

本模块仅提供最小 FastAPI 应用骨架和 /health 健康检查端点。
禁止在本文件中提前开发任何业务逻辑、评估引擎、数据库表结构等。

运行方式：
    uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
"""

from __future__ import annotations

from datetime import datetime, timezone
from platform import python_version

from fastapi import FastAPI

# ---------------------------------------------------------------------------
# FastAPI 应用实例
# ---------------------------------------------------------------------------
app = FastAPI(
    title="INNO-VERIFY",
    description=(
        "INNO-VERIFY：面向创新创业方案的反向质询评估系统后端。"
        "阶段0.2 仅提供健康检查接口，禁止包含业务逻辑。"
    ),
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# 记录应用启动时间（用于 health 返回 uptime）
_START_TIME = datetime.now(timezone.utc)


@app.get("/health")
def health() -> dict:
    """
    健康检查接口。

    仅返回服务运行状态与基础运行元信息，
    不得包含任何虚构业务数据或评估结果。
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
    """根路径，重定向/提示入口。"""
    return {
        "service": "INNO-VERIFY-backend",
        "note": "阶段0.2 脚手架初始化完成，业务功能将在后续阶段逐步实现。",
        "health_endpoint": "/health",
        "docs_endpoint": "/docs",
    }
