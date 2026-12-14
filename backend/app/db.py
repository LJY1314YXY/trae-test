"""数据库引擎与会话管理。

数据库路径固定为 backend/data/inno_verify.db，不依赖当前工作目录。
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# backend/app/db.py → 向上两级为 backend/
_BACKEND_DIR = Path(__file__).resolve().parents[1]

# 加载 backend/.env，让本地启动时可以从中读取 DATABASE_URL。
# override=False：系统环境变量（如 Railway 注入的）优先于 .env 文件。
# .env 中未设置的键不影响 os.getenv 的后续逻辑。
load_dotenv(_BACKEND_DIR / ".env", override=False)

_DATA_DIR = _BACKEND_DIR / "data"
_DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = _DATA_DIR / "inno_verify.db"

SQLALCHEMY_DATABASE_URL = os.getenv(
    "DATABASE_URL",
    f"sqlite:///{DB_PATH}",
)

_is_sqlite = SQLALCHEMY_DATABASE_URL.startswith("sqlite")

if _is_sqlite:
    connect_args = {"check_same_thread": False}
else:
    connect_args = {}

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args=connect_args,
    future=True,
)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _sqlite_enable_foreign_keys(dbapi_connection, connection_record):
        """SQLite 默认 FK 关闭，PG 默认开启，只在 SQLite 上注册此事件。"""
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.execute("PRAGMA busy_timeout = 5000")  # 等锁 5s 再报 locked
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
