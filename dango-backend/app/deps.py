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

# 会改数据的方法；viewer 对这些一律 403
_WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")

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
        SELECT id, username, created_at, token_version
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


def get_ledger_id(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> str:
    """当前账本 id：优先请求头 X-Ledger-Id，其次查询参数 ledger_id，缺省为默认账本。

    默认账本直接复用 user_id（见 db.ensure_default_ledger），所以没传时不必查库。
    """

    raw = (
        request.headers.get("X-Ledger-Id") or request.query_params.get("ledger_id") or ""
    ).strip()
    if not raw or raw == str(user["id"]):
        return str(user["id"])

    row = db.fetchone(
        """
        SELECT m.role
        FROM ledgers l
        JOIN ledger_members m
          ON m.ledger_id = l.id AND m.user_id = ? AND m.deleted_at IS NULL
        WHERE l.id = ? AND l.deleted_at IS NULL
        """,
        (str(user["id"]), raw),
    )
    if row is None:
        raise AppError("ledger.not_found", status.HTTP_404_NOT_FOUND, "账本不存在或没有访问权限")
    # viewer 是只读角色：读接口照常，写接口统一在这里挡下，避免每个路由各写一遍
    if str(row["role"]) == "viewer" and request.method.upper() in _WRITE_METHODS:
        raise AppError(
            "ledger.read_only",
            status.HTTP_403_FORBIDDEN,
            "当前账本是只读权限，请联系账本创建者调整角色",
        )
    return raw
