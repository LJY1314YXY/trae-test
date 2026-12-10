"""便捷启动脚本：python run.py 等价于 uvicorn app.main:app。

本地默认：127.0.0.1:8000 + reload=True（开发模式）
云端部署：通过 HOST / PORT / RELOAD 环境变量覆盖（Railway 会注入 PORT）
"""

from __future__ import annotations

import os

from app.db import init_db

if __name__ == "__main__":
    init_db()  # 幂等：只创建缺失表

    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    reload = os.getenv("RELOAD", "true").lower() in ("true", "1", "yes")

    import uvicorn

    uvicorn.run("app.main:app", host=host, port=port, reload=reload)
