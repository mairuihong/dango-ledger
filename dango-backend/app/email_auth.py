"""邮箱验证码、邮箱注册凭证与邮件通道。

- 验证码只存 HMAC 哈希，数据库泄露也无法直接还原 6 位数字；
- 验证通过后下发短时效 JWT（scope=email_signup），注册与绑定都凭它证明邮箱归属；
- 邮件通道可插拔：开发用 console（日志打码），生产可用 webhook 或 SMTP。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import smtplib
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Protocol

import jwt

from .auth import TOKEN_ISSUER
from .config import Settings
from .db import Database
from .errors import AppError

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
EMAIL_SCOPE = "email_signup"
MAX_EMAIL_LENGTH = 254
_MAIL_LOGGER = logging.getLogger("dango.email")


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


def normalize_email(raw: str) -> str:
    """归一化邮箱：去掉首尾空白并转小写，校验基本格式与长度。"""

    text = raw.strip().lower()
    if len(text) > MAX_EMAIL_LENGTH:
        raise AppError("auth.email_invalid", 400, "请输入正确的邮箱地址")
    if not EMAIL_RE.fullmatch(text):
        raise AppError("auth.email_invalid", 400, "请输入正确的邮箱地址")
    local, _, domain = text.partition("@")
    if len(local) > 64 or local.startswith(".") or local.endswith(".") or ".." in text:
        raise AppError("auth.email_invalid", 400, "请输入正确的邮箱地址")
    labels = domain.split(".")
    if any(not label or label.startswith("-") or label.endswith("-") for label in labels):
        raise AppError("auth.email_invalid", 400, "请输入正确的邮箱地址")
    return text


def mask_username(name: str) -> str:
    """用户名脱敏：只留前两位。"""

    if len(name) <= 2:
        return "***"
    return name[:2] + "***"


def mask_email(email: str) -> str:
    """展示用掩码：al***@example.com / a***@example.com。"""

    local, sep, domain = email.partition("@")
    if not sep:
        return email
    if len(local) <= 2:
        return (local[:1] if local else "") + "***@" + domain
    return local[:2] + "***@" + domain


def generate_email_code() -> str:
    return f"{secrets.randbelow(900000) + 100000:06d}"


def hash_email_code(email: str, code: str, secret: str) -> str:
    """HMAC(secret, email:code)：同一验证码换邮箱后哈希不同，无法跨邮箱复用。"""

    return hmac.new(
        secret.encode("utf-8"),
        f"{email}:{code}".encode(),
        hashlib.sha256,
    ).hexdigest()


def create_email_token(email: str, settings: Settings) -> str:
    now = utc_now()
    payload = {
        "scope": EMAIL_SCOPE,
        "email": email,
        "iss": TOKEN_ISSUER,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.email_token_expire_minutes)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_email_token(token: str, settings: Settings) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            issuer=TOKEN_ISSUER,
            options={"require": ["exp", "scope", "email"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(
            "auth.email_token_expired",
            401,
            "邮箱验证已过期，请重新验证",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(
            "auth.email_token_invalid",
            401,
            "邮箱验证凭证无效，请重新验证",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    if payload.get("scope") != EMAIL_SCOPE:
        raise AppError(
            "auth.email_token_invalid",
            401,
            "邮箱验证凭证无效，请重新验证",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


def suggest_username(db: Database, email: str) -> str:
    """由邮箱前缀生成默认用户名；冲突时加两位随机数，最后退到随机串。"""

    local = email.split("@", 1)[0].lower()
    clean = "".join(ch for ch in local if ch.isascii() and (ch.isalnum() or ch == "_"))[:12].strip(
        "_"
    )
    base = f"dango_{clean}" if clean else "dango"
    base = base[:32]
    for index in range(8):
        candidate = base if index == 0 else f"{base}{secrets.randbelow(90) + 10}"
        exists = db.fetchone("SELECT 1 FROM users WHERE username = ?", (candidate,))
        if exists is None:
            return candidate
    return f"dango{secrets.token_hex(4)}"[:32]


class EmailSendError(RuntimeError):
    """邮件通道不可用；调用方负责把验证码标记为已消费并返回 502。"""


class EmailSender(Protocol):
    def send(self, email: str, code: str, expires_minutes: int) -> None: ...


class ConsoleEmailSender:
    """开发通道：验证码写日志（邮箱打码），不产生任何外部请求。"""

    def send(self, email: str, code: str, expires_minutes: int) -> None:
        _MAIL_LOGGER.warning(
            "邮箱验证码（开发通道） email=%s code=%s expires=%min",
            mask_email(email),
            code,
            expires_minutes,
        )


class WebhookEmailSender:
    """生产通道：把发送请求转给外部邮件服务。"""

    def __init__(self, url: str, token: str = "") -> None:
        self.url = url
        self.token = token

    def send(self, email: str, code: str, expires_minutes: int) -> None:
        body = json.dumps(
            {
                "email": email,
                "code": code,
                "template": "dango_email_code",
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
                    raise EmailSendError(f"邮件服务返回 {response.status}")
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise EmailSendError(str(exc)) from exc


class SmtpEmailSender:
    """标准库 SMTP 通道：适合已有邮箱账号的小规模部署。"""

    def __init__(
        self,
        host: str,
        port: int,
        username: str = "",
        password: str = "",
        from_addr: str = "",
        starttls: bool = True,
        timeout: float = 10.0,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.from_addr = from_addr or username
        self.starttls = starttls
        self.timeout = timeout

    def send(self, email: str, code: str, expires_minutes: int) -> None:
        message = EmailMessage()
        message["Subject"] = "团子账本 · Dango Ledger verification code"
        message["From"] = self.from_addr
        message["To"] = email
        message.set_content(
            f"Your Dango Ledger verification code is {code}. "
            f"It expires in {expires_minutes} minutes.\n\n"
            f"团子账本邮箱验证码：{code}，{expires_minutes} 分钟内有效。\n"
            "如果这不是你本人操作，请忽略这封邮件。"
        )
        try:
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as server:
                if self.starttls:
                    server.starttls()
                if self.username:
                    server.login(self.username, self.password)
                server.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise EmailSendError(str(exc)) from exc


class UnavailableEmailSender:
    """生产环境没配邮件通道时的占位实现。

    启动不报错（否则 /api/health、静态资源、历史接口全部起不来），
    但任何人请求验证码都会拿到明确的 502，而不是把验证码写进日志。
    """

    def send(self, email: str, code: str, expires_minutes: int) -> None:
        raise EmailSendError(
            "生产环境未配置邮件通道：请设置 DANGO_EMAIL_PROVIDER=webhook 与 DANGO_EMAIL_WEBHOOK_URL，"
            "或 DANGO_EMAIL_PROVIDER=smtp 并配置 DANGO_SMTP_*"
        )


def build_email_sender(settings: Settings) -> EmailSender:
    provider = (settings.email_provider or "console").strip().lower()
    if provider == "console":
        if settings.env in {"prod", "production"}:
            return UnavailableEmailSender()
        return ConsoleEmailSender()
    if provider == "webhook":
        if not settings.email_webhook_url:
            raise RuntimeError("DANGO_EMAIL_PROVIDER=webhook 但未配置 DANGO_EMAIL_WEBHOOK_URL")
        return WebhookEmailSender(settings.email_webhook_url, settings.email_webhook_token)
    if provider == "smtp":
        if not settings.smtp_host or not (settings.smtp_from or settings.smtp_username):
            raise RuntimeError(
                "DANGO_EMAIL_PROVIDER=smtp 需配置 DANGO_SMTP_HOST 与 DANGO_SMTP_FROM"
            )
        return SmtpEmailSender(
            settings.smtp_host,
            settings.smtp_port,
            settings.smtp_username,
            settings.smtp_password,
            settings.smtp_from or settings.smtp_username,
            settings.smtp_starttls,
        )
    raise RuntimeError(f"未知的邮件通道：{settings.email_provider}")
