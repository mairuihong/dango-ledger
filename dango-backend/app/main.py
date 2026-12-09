"""团子账本 · Dango Ledger FastAPI 应用入口。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import BASE_DIR, Settings
from .db import Database
from .errors import AppError, app_error_handler
from .hardening import REQUEST_ID_HEADER, request_context_middleware
from .maintenance import maintenance_loop
from .ratelimit import SlidingWindowLimiter
from .recurring_service import apply_for_all_users
from .routers import (
    accounts,
    ai,
    auth,
    budgets,
    categories,
    debts,
    export,
    fx,
    goals,
    imports,
    ledgers,
    notifications,
    privacy,
    quick_notes,
    receipts,
    recurring,
    splits,
    stats,
    tags,
    templates,
    transactions,
    trash,
)
from .seed import seed_system_categories


def _resolve_path(path: str | Path) -> Path:
    resolved = Path(path).expanduser()
    if not resolved.is_absolute():
        resolved = (BASE_DIR / resolved).resolve()
    return resolved


async def _recurring_loop(application: FastAPI, interval: int) -> None:
    """周期账单后台补齐：启动后先等一会儿，之后每 interval 秒跑一遍。

    没人打开前端时也能自动记账；失败只记日志，不拖垮进程。
    """

    logger = logging.getLogger("dango.recurring")
    await asyncio.sleep(min(30, interval))
    while True:
        try:
            database: Database = application.state.db
            # 同步 sqlite 操作放线程池，避免阻塞事件循环
            results = await asyncio.to_thread(apply_for_all_users, database)
            created = sum(item["created"] for _, item in results)
            if created:
                logger.info("周期账单自动补齐：%s 位用户，共 %s 笔", len(results), created)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 后台任务不允许因为单次失败退出
            logger.exception("周期账单自动补齐失败")
        await asyncio.sleep(interval)


def create_app(
    settings: Settings | None = None,
    *,
    database_path: str | Path | None = None,
    dev_token_enabled: bool | None = None,
    recurring_scheduler: bool | None = None,
    refresh_grace_minutes: int | None = None,
    backup_enabled: bool | None = None,
    trash_retention_days: int | None = None,
    credit_remind_days: int | None = None,
) -> FastAPI:
    """创建应用；测试可传入独立的临时 SQLite 路径。"""

    current = settings or Settings.from_env()
    if database_path is not None:
        current = replace(current, database_path=_resolve_path(database_path))
    if dev_token_enabled is not None:
        current = replace(current, dev_token_enabled=dev_token_enabled)
    if recurring_scheduler is not None:
        current = replace(current, recurring_scheduler=recurring_scheduler)
    if refresh_grace_minutes is not None:
        current = replace(current, refresh_grace_minutes=max(0, refresh_grace_minutes))
    if backup_enabled is not None:
        current = replace(current, backup_enabled=backup_enabled)
    if trash_retention_days is not None:
        current = replace(current, trash_retention_days=max(0, trash_retention_days))
    if credit_remind_days is not None:
        current = replace(current, credit_remind_days=max(0, credit_remind_days))

    logging.basicConfig(
        level=getattr(logging, current.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    runtime_log = logging.getLogger("dango.startup")
    is_prod = current.env in {"prod", "production"}
    if is_prod and current.jwt_secret.endswith("change-me"):
        # 生产环境沿用默认密钥 = 所有人共享同一签名密钥，等于没有鉴权：拒绝启动而不是给个警告
        raise RuntimeError(
            "DANGO_ENV=prod 但 JWT 密钥仍是默认值；请设置 DANGO_JWT_SECRET（建议 32 个字符以上）"
        )
    if current.dev_token_enabled and current.env in {"prod", "production"}:
        runtime_log.warning("生产环境开启了调试 token（DANGO_DEV_TOKEN=1），确认这是有意为之")
    elif current.dev_token_enabled:
        # 生产默认是关的，这里只是提醒：开发态能拿到免密 token，搬到公网前记得切 env
        runtime_log.info(
            "调试 token 已启用（非生产默认）：公网部署前请设置 DANGO_ENV=prod 或 DANGO_DEV_TOKEN=0"
        )
    if is_prod and "*" in current.cors_origins:
        runtime_log.warning(
            "生产环境 CORS 允许任意来源（DANGO_CORS_ORIGINS=*），建议收紧到站点域名"
        )

    database = Database(current.database_path)
    database.initialize()
    seed_system_categories(database)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        tasks: list[asyncio.Task[None]] = []
        if current.recurring_scheduler:
            tasks.append(
                asyncio.create_task(
                    _recurring_loop(application, current.recurring_interval_seconds)
                )
            )
        # 备份、回收站清理、还款提醒：启动先跑一次，之后按小时轮询
        if (
            current.backup_enabled
            or current.trash_retention_days > 0
            or current.credit_remind_days > 0
        ):
            tasks.append(
                asyncio.create_task(
                    maintenance_loop(application, current.maintenance_interval_seconds)
                )
            )
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    application = FastAPI(
        lifespan=lifespan,
        title=current.app_name,
        version=current.version,
        description=(
            "团子账本（Dango Ledger）在线账本后端："
            "认证、账户、分类、流水、预算与统计。所有金额单位均为「分」。"
        ),
        # 生产默认不暴露 /docs、/redoc、/openapi.json（DANGO_DOCS=1 可显式打开）
        docs_url="/docs" if current.docs_enabled else None,
        redoc_url="/redoc" if current.docs_enabled else None,
        openapi_url="/openapi.json" if current.docs_enabled else None,
    )
    application.state.settings = current
    application.state.db = database
    # 认证接口的进程内限流器：每个应用实例独立计数，测试之间不会串
    application.state.auth_limiter = SlidingWindowLimiter(current.auth_rate_limit_per_minute, 60.0)

    # 请求 ID + 访问日志：日志里每行都带 rid，排查时能和客户端对得上
    application.middleware("http")(request_context_middleware())

    # CORS 收紧到明确的方法/头：不再用 "*" 放行一切
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(current.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "Accept-Language",
            REQUEST_ID_HEADER,
            # 多账本：前端切换账本后每个请求都带这个头，缺失会让 H5 跨域预检直接 400
            "X-Ledger-Id",
        ],
        expose_headers=[REQUEST_ID_HEADER],
        max_age=600,
    )

    @application.get("/api/health", tags=["系统"], summary="健康检查")
    def health(request: Request) -> dict[str, Any]:
        database.fetchone("SELECT 1")
        return {
            "status": "ok",
            "name": "团子账本",
            "version": current.version,
            "request_id": getattr(request.state, "request_id", ""),
        }

    application.add_exception_handler(AppError, app_error_handler)

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """把 Pydantic 校验错误统一成 {detail, code, params}，同时保留 errors 明细。"""

        errors = exc.errors()
        detail = "请求参数不合法"
        field = ""
        if errors:
            first = errors[0]
            location = ".".join(
                str(part) for part in first.get("loc", ()) if part not in ("body", "query", "path")
            )
            field = location
            message = first.get("msg", "参数不合法")
            detail = f"参数校验失败：{location + ' ' if location else ''}{message}"
        return JSONResponse(
            status_code=422,
            content={
                "detail": detail,
                "code": "validation.invalid",
                "params": {"field": field},
                "errors": jsonable_encoder(errors),
            },
        )

    application.include_router(auth.router, prefix="/api")
    application.include_router(ledgers.router, prefix="/api")
    application.include_router(accounts.router, prefix="/api")
    application.include_router(categories.router, prefix="/api")
    application.include_router(transactions.router, prefix="/api")
    application.include_router(splits.router, prefix="/api")
    application.include_router(budgets.router, prefix="/api")
    application.include_router(stats.router, prefix="/api")
    application.include_router(imports.router, prefix="/api")
    application.include_router(recurring.router, prefix="/api")
    application.include_router(tags.router, prefix="/api")
    application.include_router(quick_notes.router, prefix="/api")
    application.include_router(export.router, prefix="/api")
    application.include_router(privacy.router, prefix="/api")
    application.include_router(receipts.router, prefix="/api")
    application.include_router(trash.router, prefix="/api")
    application.include_router(templates.router, prefix="/api")
    application.include_router(debts.router, prefix="/api")
    application.include_router(goals.router, prefix="/api")
    application.include_router(fx.router, prefix="/api")
    application.include_router(notifications.router, prefix="/api")
    application.include_router(ai.router, prefix="/api")

    return application


app = create_app()
