"""密码哈希与 JWT 签发/校验。"""

from __future__ import annotations

import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from .config import Settings

PBKDF2_ALGORITHM = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 120_000
TOKEN_ISSUER = "dango-ledger"


def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256，格式：算法$迭代次数$盐$摘要。"""

    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"{PBKDF2_ALGORITHM}${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """校验密码；格式不合法时直接失败，不抛异常。"""

    try:
        algorithm, iterations_raw, salt_hex, digest_hex = encoded.split("$", 3)
        if algorithm != PBKDF2_ALGORITHM:
            return False
        iterations = int(iterations_raw)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False

    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def create_access_token(user: dict[str, Any], settings: Settings) -> str:
    """签发 Bearer token。sub 为服务端用户 UUID。"""

    now = datetime.now(timezone.utc)
    payload = {
        "sub": user["id"],
        "username": user["username"],
        "iss": TOKEN_ISSUER,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.token_expire_minutes)).timestamp()),
        # 令牌代次：改密码 / 登出所有设备后 +1，旧 token 自动失效
        "ver": int(user.get("token_version") or 0),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """解析并校验 token；失败时抛 PyJWT 的 InvalidTokenError 子类。"""

    return jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
        issuer=TOKEN_ISSUER,
        options={"require": ["exp", "sub"]},
    )


def decode_access_token_allow_expired(token: str, settings: Settings) -> dict[str, Any]:
    """解析 token，但把过期（exp）当作合法。

    只给「刷新令牌」用：是否可用由调用方按宽限期判断（见 refresh_grace_minutes），
    其它接口仍然走 decode_access_token，过期即 401。
    """

    return jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
        issuer=TOKEN_ISSUER,
        options={"require": ["exp", "sub"], "verify_exp": False},
    )


def token_expires_at(payload: dict[str, Any]) -> int:
    """payload 里的 exp 转成 UTC 时间戳（秒）；缺失返回 0。"""

    try:
        return int(payload.get("exp") or 0)
    except (TypeError, ValueError):
        return 0
