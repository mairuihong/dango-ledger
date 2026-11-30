"""认证接口：注册、登录、当前用户、调试 token。"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

import jwt
from fastapi import APIRouter, Depends, status
from fastapi.security import HTTPAuthorizationCredentials

from ..auth import (
    create_access_token,
    decode_access_token_allow_expired,
    hash_password,
    token_expires_at,
    verify_password,
)
from ..config import Settings
from ..db import Database, ensure_default_ledger, now_iso
from ..deps import bearer_scheme, get_current_user, get_db, get_settings, unauthorized
from ..errors import AppError
from ..hardening import auth_rate_limit
from ..schemas import DevTokenRequest, LoginRequest, PasswordChange, RegisterRequest

router = APIRouter(prefix="/auth", tags=["认证"])


def _user_public(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "created_at": row["created_at"],
    }


def _token_response(user: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """同时返回 token / access_token，兼容不同前端习惯。"""

    token = create_access_token(user, settings)
    return {
        "token": token,
        "access_token": token,
        "token_type": "bearer",
        "expires_in": settings.token_expire_minutes * 60,
        "user": _user_public(user),
    }


@router.post("/register", summary="注册", dependencies=[Depends(auth_rate_limit)])
def register(
    payload: RegisterRequest,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    existing = db.fetchone(
        "SELECT id FROM users WHERE username = ?",
        (payload.username,),
    )
    if existing is not None:
        raise AppError("auth.username_taken", status.HTTP_409_CONFLICT, "用户名已被注册")

    user_id = str(uuid.uuid4())
    timestamp = now_iso()
    try:
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    id, username, password_hash, created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (
                    user_id,
                    payload.username,
                    hash_password(payload.password),
                    timestamp,
                    timestamp,
                ),
            )
            # 每个新用户自带一个默认账本（id 复用 user_id）
            ensure_default_ledger(conn, user_id, timestamp)
    except sqlite3.IntegrityError as exc:
        # 并发注册时由唯一索引兜底
        raise AppError("auth.username_taken", status.HTTP_409_CONFLICT, "用户名已被注册") from exc

    row = db.fetchone(
        "SELECT id, username, created_at FROM users WHERE id = ?",
        (user_id,),
    )
    assert row is not None
    return _token_response(dict(row), settings)


@router.post("/login", summary="登录", dependencies=[Depends(auth_rate_limit)])
def login(
    payload: LoginRequest,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    row = db.fetchone(
        """
        SELECT id, username, password_hash, created_at, token_version
        FROM users
        WHERE username = ? AND deleted_at IS NULL
        """,
        (payload.username,),
    )
    if row is None or not verify_password(payload.password, row["password_hash"]):
        # 不区分用户不存在与密码错误，避免账号枚举
        raise unauthorized("用户名或密码错误", "auth.invalid_credentials")

    return _token_response(dict(row), settings)


@router.get("/me", summary="当前用户")
def me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return _user_public(user)


@router.post(
    "/dev-token",
    summary="调试 token（可通过 DANGO_DEV_TOKEN=0 关闭）",
    dependencies=[Depends(auth_rate_limit)],
)
def dev_token(
    payload: DevTokenRequest | None = None,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    # 关闭时按规范返回 404，而不是 403，避免暴露调试接口存在
    if not settings.dev_token_enabled:
        raise AppError("auth.dev_token_disabled", status.HTTP_404_NOT_FOUND, "调试接口已关闭")

    username = payload.username if payload is not None else "dango"
    row = db.fetchone(
        """
        SELECT id, username, created_at, token_version
        FROM users
        WHERE username = ? AND deleted_at IS NULL
        """,
        (username,),
    )

    if row is None:
        user_id = str(uuid.uuid4())
        timestamp = now_iso()
        try:
            with db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO users (
                        id, username, password_hash, created_at, updated_at, deleted_at
                    ) VALUES (?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        user_id,
                        username,
                        # 调试用户没有可用密码，随机串占位
                        hash_password(uuid.uuid4().hex),
                        timestamp,
                        timestamp,
                    ),
                )
                ensure_default_ledger(conn, user_id, timestamp)
        except sqlite3.IntegrityError:
            pass

        row = db.fetchone(
            """
            SELECT id, username, created_at, token_version
            FROM users
            WHERE username = ? AND deleted_at IS NULL
            """,
            (username,),
        )

    if row is None:
        raise AppError(
            "auth.dev_user_create_failed", status.HTTP_500_INTERNAL_SERVER_ERROR, "调试用户创建失败"
        )

    return _token_response(dict(row), settings)


@router.post("/password", summary="修改密码（改完所有旧令牌立即失效）")
def change_password(
    payload: PasswordChange,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    row = db.fetchone(
        """
        SELECT id, username, password_hash, created_at, token_version
        FROM users
        WHERE id = ? AND deleted_at IS NULL
        """,
        (str(user["id"]),),
    )
    if row is None:
        raise unauthorized("用户不存在或已注销", "auth.user_not_found")
    if not verify_password(payload.old_password, row["password_hash"]):
        raise AppError("auth.wrong_password", status.HTTP_400_BAD_REQUEST, "原密码不正确")
    if payload.new_password == payload.old_password:
        raise AppError(
            "auth.password_unchanged",
            status.HTTP_400_BAD_REQUEST,
            "新密码不能与原密码相同",
        )

    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE users
            SET password_hash = ?, token_version = token_version + 1, updated_at = ?
            WHERE id = ?
            """,
            (hash_password(payload.new_password), now_iso(), str(user["id"])),
        )

    fresh = db.fetchone(
        """
        SELECT id, username, created_at, token_version
        FROM users
        WHERE id = ?
        """,
        (str(user["id"]),),
    )
    assert fresh is not None
    # 直接下发新一代令牌，前端不用再让用户重新登录
    return _token_response(dict(fresh), settings)


@router.post("/refresh", summary="刷新令牌（过期后仍可在宽限期内续期）")
def refresh_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """用旧令牌换新令牌。

    这里不直接用 get_current_user：令牌刚过期（默认宽限 24 小时）也允许换新，
    否则用户离线超过有效期就只能重新登录。宽限期外的令牌照旧 401，
    令牌代次（token_version）校验与 /me 保持一致。
    """

    if credentials is None or not credentials.credentials:
        raise unauthorized()
    try:
        payload = decode_access_token_allow_expired(credentials.credentials, settings)
    except jwt.InvalidTokenError as exc:
        raise unauthorized("无效的登录凭证", "auth.token_invalid") from exc

    grace_seconds = max(0, settings.refresh_grace_minutes) * 60
    now_seconds = int(datetime.now(timezone.utc).timestamp())
    if now_seconds > token_expires_at(payload) + grace_seconds:
        raise unauthorized("登录已过期，请重新登录", "auth.token_expired")

    user_id = payload.get("sub")
    if not user_id:
        raise unauthorized()
    row = db.fetchone(
        """
        SELECT id, username, created_at, token_version
        FROM users
        WHERE id = ? AND deleted_at IS NULL
        """,
        (str(user_id),),
    )
    if row is None:
        raise unauthorized("用户不存在或已注销", "auth.user_not_found")
    if int(payload.get("ver") or 0) != int(row["token_version"] or 0):
        raise unauthorized("登录状态已失效，请重新登录", "auth.token_revoked")
    return _token_response(dict(row), settings)


@router.post("/logout-all", summary="登出所有设备（令牌代次 +1）")
def logout_all(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE users
            SET token_version = token_version + 1, updated_at = ?
            WHERE id = ?
            """,
            (now_iso(), str(user["id"])),
        )
    return {"ok": True}
