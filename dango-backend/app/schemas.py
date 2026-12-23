"""Pydantic 请求模型与字段校验。"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, field_validator

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

MAX_AMOUNT = 10**12  # 单笔/预算上限，避免异常大数破坏统计
MAX_NOTE_LENGTH = 500
_OCCURRED_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def normalize_occurred_at(value: str) -> str:
    """校验 ISO8601 日期/日期时间，并保留用户原始写法。

    账本按用户选择的“日期”归类，因此这里不把带时区的时间换算到 UTC，
    避免月初/月末发生时间跨月。
    """

    text = value.strip()
    if not text:
        raise ValueError("occurred_at 不能为空")
    if not _OCCURRED_PREFIX_RE.match(text):
        raise ValueError("occurred_at 需为 YYYY-MM-DD 或 ISO8601 日期时间")

    probe = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        datetime.fromisoformat(probe)
    except ValueError as exc:
        raise ValueError("occurred_at 不是合法的日期时间") from exc
    return text


def _clean_name(value: str, label: str = "名称") -> str:
    text = value.strip()
    if not text:
        raise ValueError(f"{label}不能为空")
    return text


def _clean_username(value: str, label: str = "用户名") -> str:
    text = _clean_name(value, label)
    if "@" in text:
        raise ValueError("用户名不能包含 @，请使用邮箱注册")
    return text


class RegisterRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        return _clean_username(value, label="用户名")


class LoginRequest(BaseModel):
    """登录标识可以是用户名或邮箱；兼容旧客户端继续传 username 字段。"""

    identifier: str = Field(
        min_length=1,
        max_length=254,
        validation_alias=AliasChoices("identifier", "username"),
    )
    password: str = Field(min_length=1, max_length=128)

    @field_validator("identifier")
    @classmethod
    def _validate_identifier(cls, value: str) -> str:
        return _clean_name(value, label="用户名或邮箱")


class EmailCodeRequest(BaseModel):
    """发送邮箱验证码：格式在服务层归一化（去空白 + 转小写）。"""

    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        text = "".join(value.split())
        if not text:
            raise ValueError("邮箱不能为空")
        return text


class EmailVerifyRequest(EmailCodeRequest):
    code: str = Field(min_length=4, max_length=8)

    @field_validator("code")
    @classmethod
    def _validate_code(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("验证码不能为空")
        return text


class EmailRegisterRequest(BaseModel):
    """邮箱验证通过后创建账号：email_token 由 /auth/email/verify 下发。"""

    email_token: str = Field(min_length=10, max_length=4096)
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("email_token")
    @classmethod
    def _validate_email_token(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("邮箱验证凭证不能为空")
        return text

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        return _clean_username(value, label="用户名")


class EmailBindRequest(EmailRegisterRequest):
    """把已验证的邮箱绑定到已有账号，用户名与密码用于证明账号归属。"""

    # 账号安全页在已登录状态下换绑时显式传 true；邮箱注册的绑定流程默认不改写已有邮箱，
    # 而是返回 auth.email_bind_conflict，让前端提示改用用户名登录。
    replace_existing: bool = Field(default=False)


class DevTokenRequest(BaseModel):
    """调试 token 请求体可省略，默认使用 dango 用户。"""

    username: str = Field(default="dango", min_length=1, max_length=32)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        return _clean_name(value, "用户名")


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    type: str = Field(default="cash", min_length=1, max_length=20)
    initial_balance: int = Field(default=0, ge=-(10**12), le=10**12)
    # 信用卡账户：额度、账单日、还款日；普通账户保持 0。
    credit_limit: int = Field(default=0, ge=0, le=MAX_AMOUNT)
    bill_day: int = Field(default=0, ge=0, le=31)
    due_day: int = Field(default=0, ge=0, le=31)
    # 多币种：账户余额与初始余额都按该币种的最小单位（分）存。
    currency: str = Field(default="CNY", min_length=3, max_length=3, pattern="^[A-Z]{3}$")

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _clean_name(value, "账户名称")

    @field_validator("type")
    @classmethod
    def _validate_type(cls, value: str) -> str:
        return _clean_name(value, "账户类型")


class AccountPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=32)
    initial_balance: int | None = Field(default=None, ge=-(10**12), le=10**12)
    sort: int | None = Field(default=None, ge=-(10**6), le=10**6)
    credit_limit: int | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    bill_day: int | None = Field(default=None, ge=0, le=31)
    due_day: int | None = Field(default=None, ge=0, le=31)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern="^[A-Z]{3}$")

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_name(value, "账户名称")


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    kind: Literal["expense", "income"]
    icon: str = Field(default="🍡", max_length=16)
    color: str = Field(default="#FF8A65", max_length=32)
    # 二级分类：指向同 kind 的父分类；为空表示一级分类
    parent_id: str | None = Field(default=None, max_length=64)

    @field_validator("parent_id", mode="before")
    @classmethod
    def _blank_parent_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        return _clean_name(value, "分类名称")


class CategoryUpdate(BaseModel):
    """自定义分类改名/换图标/换颜色；收支方向与父子关系不可改。"""

    name: str | None = Field(default=None, min_length=1, max_length=32)
    icon: str | None = Field(default=None, max_length=16)
    color: str | None = Field(default=None, max_length=32)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_name(value, "分类名称")


class TransactionCreate(BaseModel):
    type: Literal["expense", "income", "transfer"]
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    # 记账可以不绑定账户：account_id 为空表示这笔收支不联动任何账户余额。
    account_id: str | None = Field(default=None, max_length=64)
    to_account_id: str | None = Field(default=None, max_length=64)
    category_id: str | None = Field(default=None, max_length=64)
    occurred_at: str | None = None
    note: str = Field(default="", max_length=MAX_NOTE_LENGTH)
    # 客户端生成的幂等键：网络重试/连点时服务端只落一条
    client_request_id: str | None = Field(
        default=None, max_length=64, pattern="^[A-Za-z0-9_-]{8,64}$"
    )

    @field_validator("client_request_id", mode="before")
    @classmethod
    def _blank_request_id_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("account_id", "to_account_id", "category_id", mode="before")
    @classmethod
    def _blank_id_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("occurred_at")
    @classmethod
    def _validate_occurred_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_occurred_at(value)

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str) -> str:
        return value.strip()


class TransactionPatch(BaseModel):
    amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    # 编辑时允许改类型与账户：以前只能改金额、分类、日期、备注。
    type: Literal["expense", "income"] | None = None
    account_id: str | None = Field(default=None, max_length=64)
    category_id: str | None = Field(default=None, max_length=64)
    occurred_at: str | None = None
    note: str | None = Field(default=None, max_length=MAX_NOTE_LENGTH)
    # 乐观锁：客户端可带上读取时的 updated_at，服务端不一致就拒绝，避免并发覆盖。
    expected_updated_at: str | None = Field(default=None, max_length=64)

    @field_validator("account_id", "category_id", mode="before")
    @classmethod
    def _blank_id_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("occurred_at")
    @classmethod
    def _validate_occurred_at(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_occurred_at(value)

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class PasswordChange(BaseModel):
    """B3 修改密码：旧密码校验通过后写新哈希，并使所有旧令牌失效。"""

    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class BudgetSet(BaseModel):
    month: str = Field(pattern=MONTH_PATTERN)
    amount: int = Field(ge=0, le=MAX_AMOUNT)
    # 为空表示整月总预算；给出 category_id 时是分类预算。
    category_id: str | None = Field(default=None, max_length=64)
    # 结转：上月没花完的额度滚到本月（只对总预算生效）。
    rollover: bool = False

    @field_validator("category_id", mode="before")
    @classmethod
    def _blank_category_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value
