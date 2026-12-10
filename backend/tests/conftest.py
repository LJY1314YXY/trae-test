"""pytest 全局夹具。

每个测试用例拿到一个全新的内存 SQLite 会话，通过 dependency override 注入 FastAPI。
main.py 已移除 startup init_db，因此 TestClient 不会再触发真实文件引擎。

注意：SQLite :memory: 每个 connection 是独立 DB，必须让 create_all 与 session
共享同一个 connection，否则 create_all 建的表在 session 里看不到。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app import models  # noqa: F401  # 让 Base.metadata 收集模型表
from app.db import Base, get_db
from app.main import app


@pytest.fixture()
def client() -> TestClient:
    # 单 connection pool：确保 create_all 和所有 session 共用同一 connection
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        future=True,
    )

    # 与生产 engine 保持一致：每个新 connection 开启 foreign_keys，
    # 让 SQLite 层面的 ON DELETE CASCADE 生效（而不是仅依赖 ORM relationship）
    @event.listens_for(engine, "connect")
    def _sqlite_enable_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    conn = engine.connect()

    # 在共享 connection 上建表
    Base.metadata.create_all(bind=conn)

    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=conn, future=True
    )

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    conn.close()
