"""AI 服务层（独立模块，避免把业务逻辑堆进 main.py）。"""

from .deepseek_client import (
    AINetworkError,
    AINotConfiguredError,
    AIServiceError,
    AITimeoutError,
    AIHttpError,
    ConnectionTestResult,
    DeepSeekClient,
)

__all__ = [
    "AINetworkError",
    "AINotConfiguredError",
    "AIServiceError",
    "AITimeoutError",
    "AIHttpError",
    "ConnectionTestResult",
    "DeepSeekClient",
]
