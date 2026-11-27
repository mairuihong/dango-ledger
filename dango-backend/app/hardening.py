"""请求上下文与限流：请求 ID、访问日志、认证接口限速。"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response, status

from .errors import AppError
from .ratelimit import SlidingWindowLimiter

logger = logging.getLogger("dango.request")

REQUEST_ID_HEADER = "X-Request-Id"


def client_key(request: Request) -> str:
    """限流用的客户端标识：默认取直连 IP。

    只有在前面确实有可信反向代理时才读 X-Forwarded-For（DANGO_TRUST_PROXY=1），
    否则任何人都能伪造这个头绕过限速。
    """

    settings = request.app.state.settings
    if getattr(settings, "trust_forwarded_for", False):
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    client = request.client
    return client.host if client and client.host else "unknown"


def auth_rate_limit(request: Request) -> None:
    """登录/注册/调试 token 的按 IP 限速；超限返回 429 + Retry-After。"""

    limiter: SlidingWindowLimiter = request.app.state.auth_limiter
    allowed, retry_after = limiter.check(client_key(request))
    if allowed:
        return
    raise AppError(
        "request.rate_limited",
        status.HTTP_429_TOO_MANY_REQUESTS,
        "请求过于频繁，请稍后再试",
        params={"limit": limiter.limit, "window": int(limiter.window_seconds)},
        headers={"Retry-After": str(int(retry_after) + 1)},
    )


def request_context_middleware(
    logger_name: str = "dango.request",
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    """构造 ASGI 中间件：为每个请求分配 request id，并记一条结构化访问日志。"""

    log = logging.getLogger(logger_name)

    async def middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            elapsed = (time.perf_counter() - started) * 1000
            log.exception(
                "%s %s -> 500 %.1fms rid=%s（未处理的异常）",
                request.method,
                request.url.path,
                elapsed,
                request_id,
            )
            raise
        elapsed = (time.perf_counter() - started) * 1000
        response.headers.setdefault(REQUEST_ID_HEADER, request_id)
        settings = request.app.state.settings
        if getattr(settings, "request_log", True):
            log.info(
                "%s %s -> %s %.1fms rid=%s",
                request.method,
                request.url.path,
                response.status_code,
                elapsed,
                request_id,
            )
        return response

    return middleware
