"""认证接口：注册、登录、当前用户、调试 token。"""

from __future__ import annotations

import hmac
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import APIRouter, Depends, Request, status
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
from ..email_auth import (
    create_email_token,
    decode_email_token,
    generate_email_code,
    hash_email_code,
    mask_email,
    mask_username,
    normalize_email,
    parse_iso,
    suggest_username,
    to_iso,
    utc_now,
)
from ..errors import AppError
from ..hardening import auth_rate_limit, client_key
from ..schemas import (
    DevTokenRequest,
    EmailBindRequest,
    EmailCodeRequest,
    EmailRegisterRequest,
    EmailVerifyRequest,
    LoginRequest,
    PasswordChange,
    RegisterRequest,
)

router = APIRouter(prefix="/auth", tags=["认证"])


def _user_public(row: Any) -> dict[str, Any]:
    # 老库/部分 SELECT 可能没带 email 列，缺列时按未绑定处理，不能让 /me 500。
    try:
        email = str(row["email"] or "")
    except (KeyError, IndexError, TypeError):
        email = ""
    return {
        "id": row["id"],
        "username": row["username"],
        "created_at": row["created_at"],
        "email_masked": mask_email(email) if email else "",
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
        "SELECT id, username, email, created_at FROM users WHERE id = ?",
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
    # 登录标识可以是用户名（原样精确匹配）或邮箱（归一化小写后匹配）；
    # 非邮箱标识用一个不可能命中的哨兵占位，避免与 email 列误匹配。
    raw_identifier = payload.identifier.strip()
    email_candidate = raw_identifier.lower() if "@" in raw_identifier else "\u0000"
    row = db.fetchone(
        """
        SELECT id, username, password_hash, email, created_at, token_version
        FROM users
        WHERE deleted_at IS NULL AND (username = ? OR (email IS NOT NULL AND email = ?))
        """,
        (raw_identifier, email_candidate),
    )
    if row is None or not verify_password(payload.password, row["password_hash"]):
        # 不区分用户不存在与密码错误，避免账号枚举
        raise unauthorized("用户名或邮箱或密码错误", "auth.invalid_credentials")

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
        SELECT id, username, email, created_at, token_version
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
            SELECT id, username, email, created_at, token_version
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


@router.post("/email/code", summary="发送邮箱验证码", dependencies=[Depends(auth_rate_limit)])
def request_email_code(
    payload: EmailCodeRequest,
    request: Request,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """发送 6 位验证码。

    先查邮箱是否已绑定：已绑定就直接引导登录，不浪费一条邮件。
    冷却时间与每小时上限都在服务端算，客户端倒计时只是提示。
    """

    email = normalize_email(payload.email)
    bound = db.fetchone(
        "SELECT username FROM users WHERE email = ? AND deleted_at IS NULL",
        (email,),
    )
    if bound is not None:
        raise AppError(
            "auth.email_already_bound",
            status.HTTP_409_CONFLICT,
            "该邮箱已绑定账号，请直接登录",
            params={"username": mask_username(bound["username"])},
        )

    now = utc_now()
    last = db.fetchone(
        "SELECT created_at FROM email_verifications WHERE email = ? ORDER BY created_at DESC LIMIT 1",
        (email,),
    )
    if last is not None:
        elapsed = (now - parse_iso(str(last["created_at"]))).total_seconds()
        if elapsed < settings.email_code_resend_seconds:
            wait = int(settings.email_code_resend_seconds - elapsed) + 1
            raise AppError(
                "auth.email_code_cooldown",
                status.HTTP_429_TOO_MANY_REQUESTS,
                "验证码发送太频繁，请稍后再试",
                params={"seconds": wait},
                headers={"Retry-After": str(wait)},
            )

    hourly = int(
        db.scalar(
            "SELECT COUNT(*) FROM email_verifications WHERE email = ? AND created_at >= ?",
            (email, to_iso(now - timedelta(hours=1))),
        )
        or 0
    )
    if hourly >= settings.email_code_hourly_limit:
        raise AppError(
            "auth.email_code_hourly_limit",
            status.HTTP_429_TOO_MANY_REQUESTS,
            "该邮箱一小时内验证码发送次数过多",
            params={"limit": settings.email_code_hourly_limit},
            headers={"Retry-After": "3600"},
        )

    code = generate_email_code()
    record_id = str(uuid.uuid4())
    timestamp = now_iso()
    with db.transaction() as conn:
        # 顺手清掉一天前的记录，避免验证码表无限增长
        conn.execute(
            "DELETE FROM email_verifications WHERE created_at < ?",
            (to_iso(now - timedelta(days=1)),),
        )
        conn.execute(
            """
            INSERT INTO email_verifications (
                id, email, code_hash, purpose, attempts, expires_at, consumed_at,
                created_at, request_ip
            ) VALUES (?, ?, ?, 'register', 0, ?, NULL, ?, ?)
            """,
            (
                record_id,
                email,
                hash_email_code(email, code, settings.jwt_secret),
                to_iso(now + timedelta(minutes=settings.email_code_expire_minutes)),
                timestamp,
                client_key(request),
            ),
        )

    sender = request.app.state.email_sender
    try:
        sender.send(email, code, settings.email_code_expire_minutes)
    except Exception as exc:  # noqa: BLE001 - 通道异常统一转 502，不把内部细节抛给客户端
        db.execute(
            "UPDATE email_verifications SET consumed_at = ? WHERE id = ?", (timestamp, record_id)
        )
        raise AppError(
            "auth.email_send_failed",
            status.HTTP_502_BAD_GATEWAY,
            "邮件发送失败，请稍后再试",
        ) from exc

    response: dict[str, Any] = {
        "ok": True,
        "expires_in": settings.email_code_expire_minutes * 60,
        "resend_after": settings.email_code_resend_seconds,
    }
    # 开发态回传验证码，方便没有邮件通道时联调；生产由 DANGO_邮件_DEV_CODE=0 关闭
    if settings.email_dev_code:
        response["dev_code"] = code
    return response


@router.post("/email/verify", summary="校验邮箱验证码", dependencies=[Depends(auth_rate_limit)])
def verify_email_code(
    payload: EmailVerifyRequest,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    email = normalize_email(payload.email)
    row = db.fetchone(
        """
        SELECT id, email, code_hash, attempts, expires_at, consumed_at
        FROM email_verifications
        WHERE email = ? AND consumed_at IS NULL
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (email,),
    )
    if row is None:
        raise AppError("auth.email_code_expired", 400, "验证码已过期，请重新获取")

    now = utc_now()
    if parse_iso(str(row["expires_at"])) <= now:
        raise AppError("auth.email_code_expired", 400, "验证码已过期，请重新获取")

    attempts = int(row["attempts"] or 0)
    if attempts >= settings.email_code_max_attempts:
        raise AppError(
            "auth.email_code_attempts",
            status.HTTP_429_TOO_MANY_REQUESTS,
            "验证码错误次数过多，请重新获取",
            params={"limit": settings.email_code_max_attempts},
        )

    expected = hash_email_code(email, payload.code.strip(), settings.jwt_secret)
    if not hmac.compare_digest(expected, str(row["code_hash"])):
        next_attempts = attempts + 1
        db.execute(
            "UPDATE email_verifications SET attempts = ? WHERE id = ?",
            (next_attempts, row["id"]),
        )
        remaining = max(0, settings.email_code_max_attempts - next_attempts)
        raise AppError(
            "auth.email_code_invalid",
            400,
            "验证码不正确",
            params={"remaining": remaining},
        )

    with db.transaction() as conn:
        cursor = conn.execute(
            "UPDATE email_verifications SET consumed_at = ? WHERE id = ? AND consumed_at IS NULL",
            (now_iso(), row["id"]),
        )
    if (cursor.rowcount or 0) == 0:
        # 并发下另一请求已经用掉这条验证码
        raise AppError("auth.email_code_expired", 400, "验证码已过期，请重新获取")

    bound = db.fetchone(
        "SELECT username FROM users WHERE email = ? AND deleted_at IS NULL",
        (email,),
    )
    if bound is not None:
        raise AppError(
            "auth.email_already_bound",
            status.HTTP_409_CONFLICT,
            "该邮箱已绑定账号，请直接登录",
            params={"username": bound["username"]},
        )

    return {
        "email_token": create_email_token(email, settings),
        "expires_in": settings.email_token_expire_minutes * 60,
        "email": email,
        "email_masked": mask_email(email),
        "suggested_username": suggest_username(db, email),
    }


@router.post(
    "/email/register", summary="邮箱注册并设置用户名密码", dependencies=[Depends(auth_rate_limit)]
)
def register_with_email(
    payload: EmailRegisterRequest,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    token_payload = decode_email_token(payload.email_token, settings)
    email = str(token_payload["email"])

    existing = db.fetchone("SELECT id FROM users WHERE username = ?", (payload.username,))
    if existing is not None:
        raise AppError(
            "auth.username_taken",
            status.HTTP_409_CONFLICT,
            "用户名已被注册",
            params={"username": payload.username},
        )
    if db.fetchone("SELECT id FROM users WHERE email = ? AND deleted_at IS NULL", (email,)):
        raise AppError("auth.email_already_bound", status.HTTP_409_CONFLICT, "该邮箱已绑定账号")

    user_id = str(uuid.uuid4())
    timestamp = now_iso()
    try:
        with db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    id, username, password_hash, email, email_verified_at,
                    created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    user_id,
                    payload.username,
                    hash_password(payload.password),
                    email,
                    timestamp,
                    timestamp,
                    timestamp,
                ),
            )
            ensure_default_ledger(conn, user_id, timestamp)
    except sqlite3.IntegrityError as exc:
        if "email" in str(exc):
            raise AppError(
                "auth.email_already_bound", status.HTTP_409_CONFLICT, "该邮箱已绑定账号"
            ) from exc
        raise AppError(
            "auth.username_taken",
            status.HTTP_409_CONFLICT,
            "用户名已被注册",
            params={"username": payload.username},
        ) from exc

    row = db.fetchone(
        "SELECT id, username, email, created_at, token_version FROM users WHERE id = ?",
        (user_id,),
    )
    assert row is not None
    return _token_response(dict(row), settings)


@router.post(
    "/email/bind",
    summary="把已验证邮箱绑定或换绑到已有账号",
    dependencies=[Depends(auth_rate_limit)],
)
def bind_email(
    payload: EmailBindRequest,
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    token_payload = decode_email_token(payload.email_token, settings)
    email = str(token_payload["email"])

    row = db.fetchone(
        """
        SELECT id, username, password_hash, email, created_at, token_version
        FROM users
        WHERE username = ? AND deleted_at IS NULL
        """,
        (payload.username,),
    )
    if row is None or not verify_password(payload.password, row["password_hash"]):
        # 与登录一致：不区分账号不存在与密码错误
        raise unauthorized("用户名或密码错误", "auth.invalid_credentials")

    # 邮箱注册后的“绑定已有账号”默认不改写旧邮箱：账号已经绑定其他邮箱时返回
    # auth.email_bind_conflict，前端据此提示改用用户名登录，再进账号安全页换绑。
    # 账号安全页显式传 replace_existing=true，才允许在验证码 + 密码证明归属后换绑。
    current_email = str(row["email"] or "").strip().lower()
    if current_email != "" and current_email != email and not payload.replace_existing:
        raise AppError(
            "auth.email_bind_conflict",
            status.HTTP_409_CONFLICT,
            "该账号已绑定其他邮箱，请用用户名登录后修改绑定邮箱",
            params={"username": row["username"]},
        )

    other = db.fetchone(
        "SELECT id FROM users WHERE email = ? AND id <> ?",
        (email, row["id"]),
    )
    if other is not None:
        raise AppError("auth.email_already_bound", status.HTTP_409_CONFLICT, "该邮箱已绑定其他账号")

    timestamp = now_iso()
    try:
        with db.transaction() as conn:
            conn.execute(
                """
                UPDATE users
                SET email = ?, email_verified_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (email, timestamp, timestamp, row["id"]),
            )
    except sqlite3.IntegrityError as exc:
        raise AppError(
            "auth.email_already_bound", status.HTTP_409_CONFLICT, "该邮箱已绑定其他账号"
        ) from exc

    fresh = db.fetchone(
        "SELECT id, username, email, created_at, token_version FROM users WHERE id = ?",
        (row["id"],),
    )
    assert fresh is not None
    return _token_response(dict(fresh), settings)


@router.post("/password", summary="修改密码（改完所有旧令牌立即失效）")
def change_password(
    payload: PasswordChange,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    row = db.fetchone(
        """
        SELECT id, username, password_hash, email, created_at, token_version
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
        SELECT id, username, email, created_at, token_version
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
        SELECT id, username, email, created_at, token_version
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


@router.post("/delete-account", summary="注销账号（软删除 + 所有令牌失效）")
def delete_account(
    payload: dict[str, Any] | None = None,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """注销当前账号。

    v2 简化后「账号安全」页并入「我的」，注销入口也收到这里：
    先做定时器的墓碑标记，再把 token_version +1 让所有设备的令牌立刻失效。
    数据行保留（deleted_at 非空），30 天内可用同一份备份恢复。
    """

    expected = "注销账号"
    given = ""
    if payload is not None:
        given = str(payload.get("confirm") or "").strip()
    if given != expected:
        raise AppError(
            "auth.delete_confirm_required",
            status.HTTP_400_BAD_REQUEST,
            "注销账号需要二次确认",
            params={"confirm": expected},
        )

    timestamp = now_iso()
    with db.transaction() as conn:
        conn.execute(
            "UPDATE users SET deleted_at = ?, updated_at = ?, token_version = token_version + 1 "
            "WHERE id = ? AND deleted_at IS NULL",
            (timestamp, timestamp, str(user["id"])),
        )
    return {"ok": True}
