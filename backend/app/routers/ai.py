"""AI 资源 REST 路由。"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..services.deepseek_client import (
    AINetworkError,
    AINotConfiguredError,
    AIServiceError,
    AITimeoutError,
    AIHttpError,
    DeepSeekClient,
)

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.post(
    "/connection-test",
    summary="DeepSeek API 连接测试",
    description=(
        "未配置 API Key 时返回 400；已配置才会发起真实调用。"
        "响应中不包含任何敏感字段。"
    ),
)
def connection_test() -> JSONResponse:
    """验证 DeepSeek API 是否可用。

    - 400：未配置 API Key（引导用户）
    - 502 / 504：上游不可用 / 超时
    - 200：连通性 OK
    """
    client = DeepSeekClient()
    try:
        result = client.test_connection()
    except AINotConfiguredError as exc:
        # 400：明确告诉用户去配 .env，不暴露其他信息
        return JSONResponse(
            status_code=exc.http_status,
            content={
                "status": "error",
                "code": exc.code,
                "message": exc.message,
            },
        )
    except (AIHttpError, AINetworkError, AITimeoutError, AIServiceError) as exc:
        return JSONResponse(
            status_code=exc.http_status,
            content={
                "status": "error",
                "code": exc.code,
                "message": exc.message,
                "provider": "deepseek",
            },
        )

    # 成功
    return JSONResponse(status_code=200, content=result.model_dump(mode="json"))
