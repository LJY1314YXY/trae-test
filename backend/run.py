"""便捷启动脚本：python run.py 等价于 uvicorn app.main:app。"""

from app.db import init_db

if __name__ == "__main__":
    init_db()  # 幂等：只创建缺失表
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
