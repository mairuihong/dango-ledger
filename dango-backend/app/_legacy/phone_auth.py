"""手机号验证码、手机号注册凭证与短信通道。

- 验证码只存 HMAC 哈希，数据库泄露也无法直接还原 6 位数字；
- 验证通过后下发短时效 JWT（scope=phone_signup），注册与绑定都凭它证明手机号归属；
- 短信通道可插拔：开发用 console（日志打码），生产用 webhook 交给外部短信服务。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

import jwt

from .auth import TOKEN_ISSUER
from .config import Settings
from .db import Database
from .errors import AppError

PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
PHONE_SCOPE = "phone_signup"
_SMS_LOGGER = logging.getLogger("dango.sms")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(value: datetime) -> str:
    """统一成数据库里的秒级 UTC 字符串，保证字符串排序等于时间排序。"""

    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def normalize_phone(raw: str) -> str:
    """归一化中国大陆手机号：去掉空格/连字符/括号与 +86、0086 前缀。"""

    text = "".join(ch for ch in raw.strip() if ch not in " -()\t")
    if text.startswith("+86"):
        text = text[3:]
    elif text.startswith("0086"):
        text = text[4:]
    if not PHONE_RE.match(text):
        raise AppError("auth.phone_invalid", 400, "请输入正确的 11 位手机号")
    return text


def mask_username(name: str) -> str:
    """用户名脱敏：只留前两位。"""

    if len(name) <= 2:
        return "***"
    return name[:2] + "***"


def mask_phone(phone: str) -> str:
    """展示用掩码：138****8000。"""

    if len(phone) != 11:
        return phone
    return phone[:3] + "****" + phone[-4:]


def generate_phone_code() -> str:
    return f"{secrets.randbelow(900000) + 100000:06d}"


def hash_phone_code(phone: str, code: str, secret: str) -> str:
    """HMAC(secret, phone:code)：同一验证码换手机号后哈希不同，无法跨号复用。"""

    return hmac.new(
        secret.encode("utf-8"),
        f"{phone}:{code}".encode(),
        hashlib.sha256,
    ).hexdigest()


def create_phone_token(phone: str, settings: Settings) -> str:
    now = utc_now()
    payload = {
        "scope": PHONE_SCOPE,
        "phone": phone,
        "iss": TOKEN_ISSUER,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.phone_token_expire_minutes)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_phone_token(token: str, settings: Settings) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            issuer=TOKEN_ISSUER,
            options={"require": ["exp", "scope", "phone"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(
            "auth.phone_token_expired",
            401,
            "手机号验证已过期，请重新验证",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(
            "auth.phone_token_invalid",
            401,
            "手机号验证凭证无效，请重新验证",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    if payload.get("scope") != PHONE_SCOPE:
        raise AppError("auth.phone_token_invalid", 401, "手机号验证凭证无效，请重新验证")
    return payload


def suggest_username(db: Database, phone: str) -> str:
    """用手机号后四位生成默认用户名；冲突时加两位随机数，最后退到随机串。"""

    base = f"dango{phone[-4:]}"[:32]
    for index in range(8):
        candidate = base if index == 0 else f"{base}{secrets.randbelow(90) + 10}"
        exists = db.fetchone("SELECT 1 FROM users WHERE username = ?", (candidate,))
        if exists is None:
            return candidate
    return f"dango{secrets.token_hex(4)}"[:32]


class SmsSendError(RuntimeError):
    """短信通道不可用；调用方负责把验证码标记为已消费并返回 502。"""


class SmsSender(Protocol):
    def send(self, phone: str, code: str, expires_minutes: int) -> None: ...


class ConsoleSmsSender:
    """开发通道：验证码写日志（手机号打码），不产生任何外部请求。"""

    def send(self, phone: str, code: str, expires_minutes: int) -> None:
        _SMS_LOGGER.warning(
            "短信验证码（开发通道） phone=%s code=%s expires=%smin",
            mask_phone(phone),
            code,
            expires_minutes,
        )


class WebhookSmsSender:
    """生产通道：把发送请求转给外部短信服务，由它对接运营商。"""

    def __init__(self, url: str, token: str = "") -> None:
        self.url = url
        self.token = token

    def send(self, phone: str, code: str, expires_minutes: int) -> None:
        body = json.dumps(
            {
                "phone": phone,
                "code": code,
                "template": "dango_phone_code",
                "expires_minutes": expires_minutes,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(self.url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                if response.status >= 300:
                    raise SmsSendError(f"短信服务返回 {response.status}")
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise SmsSendError(str(exc)) from exc


class UnavailableSmsSender:
    """生产环境没配短信通道时的占位实现。

    启动不报错（否则 /api/health、静态资源、历史接口全部起不来），
    但任何人请求验证码都会拿到明确的 502，而不是把验证码写进日志。
    """

    def send(self, phone: str, code: str, expires_minutes: int) -> None:
        raise SmsSendError(
            "生产环境未配置短信通道：请设置 DANGO_SMS_PROVIDER=webhook 与 DANGO_SMS_WEBHOOK_URL"
        )


def build_sms_sender(settings: Settings) -> SmsSender:
    provider = (settings.sms_provider or "console").strip().lower()
    if provider == "console":
        if settings.env in {"prod", "production"}:
            return UnavailableSmsSender()
        return ConsoleSmsSender()
    if provider == "webhook":
        if not settings.sms_webhook_url:
            raise RuntimeError("DANGO_SMS_PROVIDER=webhook 但未配置 DANGO_SMS_WEBHOOK_URL")
        return WebhookSmsSender(settings.sms_webhook_url, settings.sms_webhook_token)
    raise RuntimeError(f"未知的短信通道：{settings.sms_provider}")
