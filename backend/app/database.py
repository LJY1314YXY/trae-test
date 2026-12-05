"""
数据库连接与 Session 管理
阶段1 —— SQLite + SQLAlchemy 2.0

设计要点：
- SQLite 文件固定放在 backend/data/inno_verify.db
- 使用 SQLAlchemy 2.0 declarative_base + create_async_engine / sessionmaker
- SQLite 不需要 Alembic 迁移（阶段1 规则禁止），建表由 main.py 启动时 Base.metadata.create_all 完成
- Session 遵循 FastAPI 官方 get_db 依赖注入模式
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# ---------------------------------------------------------------------------
# 数据库文件位置（backend/data/inno_verify.db）
# ---------------------------------------------------------------------------
_BACKEND_DIR = Path(__file__).resolve().parent.parent  # backend/
_DATA_DIR = _BACKEND_DIR / "data"
_DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = _DATA_DIR / "inno_verify.db"

# SQLite 连接串；check_same_thread=False 让 FastAPI 多线程访问安全
SQLALCHEMY_DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False,  # 后续调试可开 True
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


# ---------------------------------------------------------------------------
# FastAPI 依赖注入：每次请求一个 Session
# ---------------------------------------------------------------------------
def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
