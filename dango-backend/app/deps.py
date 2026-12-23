"""FastAPI 公共依赖：数据库、配置、当前登录用户。"""

from __future__ import annotations

from typing import Any

import jwt
from fastapi import Depends, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .auth import decode_access_token
from .config import Settings
from .db import Database
from .errors import AppError

bearer_scheme = HTTPBearer(
    auto_error=False,
    description="Authorization: Bearer <token>",
)


def unauthorized(
    detail: str = "未登录或登录已过期",
    code: str = "auth.required",
) -> AppError:
    """统一的 401；按规范带 WWW-Authenticate: Bearer，并附稳定 code。"""

    return AppError(
        code,
        status.HTTP_401_UNAUTHORIZED,
        detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """从 Bearer token 取用户；无效/过期/已删除都返回 401。"""

    if credentials is None or not credentials.credentials:
        raise unauthorized()

    try:
        payload = decode_access_token(credentials.credentials, settings)
    except jwt.ExpiredSignatureError as exc:
        raise unauthorized("登录已过期，请重新登录", "auth.token_expired") from exc
    except jwt.InvalidTokenError as exc:
        raise unauthorized("无效的登录凭证", "auth.token_invalid") from exc

    user_id = payload.get("sub")
    if not user_id:
        raise unauthorized()

    row = db.fetchone(
        """
        SELECT id, username, email, created_at, token_version
        FROM users
        WHERE id = ? AND deleted_at IS NULL
        """,
        (user_id,),
    )
    if row is None:
        raise unauthorized("用户不存在或已注销", "auth.user_not_found")

    # 改密码 / 登出所有设备会把 token_version +1，旧令牌从此无效
    token_version = int(row["token_version"] or 0)
    if int(payload.get("ver") or 0) != token_version:
        raise unauthorized("登录状态已失效，请重新登录", "auth.token_revoked")

    return dict(row)


def get_current_user_id(user: dict[str, Any] = Depends(get_current_user)) -> str:
    return str(user["id"])


def get_ledger_id(user: dict[str, Any] = Depends(get_current_user)) -> str:
    """当前账本 id。

    v2 简化后是单账本产品：每个用户只有一本账，账本 id 恒等于 user_id
    （见 db.ensure_default_ledger）。多账本、成员与角色概念已下线，
    请求头 X-Ledger-Id 被忽略，历史客户端也不会因此报错。
    """

    return str(user["id"])
