"""统一业务错误：稳定 code + params + 中文 detail。

设计：
- 响应体保留 `{"detail": "中文说明"}`，旧客户端与日志不受影响；
- 追加 `code` 与 `params`，前端据此走 `t('error.' + code, params)`；
- ASGI 层只翻译一次，Python 侧不为每种语言维护翻译表。
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """业务错误：状态码 + 稳定错误码 + 中文兜底文案 + 可选参数。"""

    def __init__(
        self,
        code: str,
        status_code: int,
        message: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.message = message
        self.params = params or {}
        self.headers = headers


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """把 AppError 渲染成 {detail, code, params}，并透传响应头（如 WWW-Authenticate）。"""

    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "code": exc.code, "params": exc.params},
        headers=exc.headers,
    )
