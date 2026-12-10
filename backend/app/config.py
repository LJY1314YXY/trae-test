"""应用配置。

使用 pydantic-settings + python-dotenv，从 `backend/.env`（可用时）或系统环境变量读取。
所有敏感字段在日志 / repr 中都不会明文输出。
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py → 向上两级为 backend/
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_ENV_FILE = _BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """后端统一配置。"""

    # ---------- DeepSeek ----------
    deepseek_api_key: str = Field(
        default="",
        description="DeepSeek API Key。留空表示未配置，相关接口会返回 400 明确提示。",
    )
    deepseek_base_url: str = Field(
        default="https://api.deepseek.com",
        description="DeepSeek API 基础地址（官方 OpenAI 兼容端点）。",
    )
    deepseek_model: str = Field(
        default="deepseek-flash",
        description="模型名称，如 deepseek-flash / deepseek-reasoner。",
    )
    deepseek_timeout: float = Field(
        default=30.0, description="HTTP 请求超时（秒）。"
    )

    # ---------- FastAPI ----------
    cors_origins: list[str] = Field(
        default=["http://localhost:5173", "http://127.0.0.1:5173"],
        description="CORS 允许的源。",
    )

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,  # 允许用大写/小写的环境变量（DEEPSEEK_API_KEY 也能读）
        extra="ignore",
    )

    # ---------- 帮助方法 ----------

    def is_deepseek_configured(self) -> bool:
        """判断 DeepSeek API Key 是否已配置（非空且非占位字符串）。"""
        key = self.deepseek_api_key.strip()
        if not key:
            return False
        # 防止有人误填了 .env.example 里的占位值
        lowered = key.lower()
        if lowered.startswith("your_") or lowered == "dummydummydummy":
            return False
        return True

    def __repr__(self) -> str:  # 禁止敏感字段出现在日志里
        return (
            f"Settings("
            f"deepseek_api_key={'***' if self.is_deepseek_configured() else '<未配置>'}, "
            f"deepseek_base_url={self.deepseek_base_url!r}, "
            f"deepseek_model={self.deepseek_model!r}, "
            f"deepseek_timeout={self.deepseek_timeout}, "
            f"env_file={str(_ENV_FILE)!r})"
        )


# 全局单例：导入即加载一次配置
settings = Settings()
