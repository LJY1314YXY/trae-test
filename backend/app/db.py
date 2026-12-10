"""数据库引擎与会话管理。

数据库路径固定为 backend/data/inno_verify.db，不依赖当前工作目录。
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# backend/app/db.py → 向上两级为 backend/
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_DATA_DIR = _BACKEND_DIR / "data"
_DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = _DATA_DIR / "inno_verify.db"

SQLALCHEMY_DATABASE_URL = f"sqlite:///{DB_PATH}"

# check_same_thread=False 仅为开发便利，MVP 阶段够用
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    future=True,
)

# SQLite 默认 foreign_keys=0，必须在**每个新 connection** 上显式开启。
# 否则 Challenge.project_id → projects.id 的 ON DELETE CASCADE 只有
# SQLAlchemy ORM relationship 路径能工作，绕过 ORM 的 raw SQL DELETE
# 会留下孤儿 Challenge 记录。
@event.listens_for(engine, "connect")
def _sqlite_enable_foreign_keys(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI 依赖注入用的生成器。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """根据当前声明的模型在 SQLite 上创建缺失表（幂等）。"""
    # 导入 models 让 SQLAlchemy registry 感知到它们
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
