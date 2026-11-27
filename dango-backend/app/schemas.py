"""Pydantic 请求模型与字段校验。"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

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


class RegisterRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        return _clean_name(value, "用户名")


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        return _clean_name(value, "用户名")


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

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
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
    tags: list[str] = Field(default_factory=list)
    # 客户端生成的幂等键：网络重试/连点时服务端只落一条
    client_request_id: str | None = Field(
        default=None, max_length=64, pattern="^[A-Za-z0-9_-]{8,64}$"
    )

    @field_validator("tags")
    @classmethod
    def _clean_tag_list(cls, value: list[str]) -> list[str]:
        return clean_tags(value)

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
    category_id: str | None = Field(default=None, max_length=64)
    occurred_at: str | None = None
    note: str | None = Field(default=None, max_length=MAX_NOTE_LENGTH)
    tags: list[str] | None = None

    @field_validator("tags")
    @classmethod
    def _clean_tag_list(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else clean_tags(value)

    @field_validator("category_id", mode="before")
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


MAX_TAG_LENGTH = 16
MAX_TAGS_PER_TRANSACTION = 8

IMPORT_FORMATS = ("auto", "alipay", "wechat", "generic")


def clean_tags(values: list[str] | None) -> list[str]:
    """标签清洗：去 # 前缀、去重、限制数量与长度。"""

    if not values:
        return []
    cleaned: list[str] = []
    for raw in values:
        tag = (raw or "").strip().lstrip("#")
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            raise ValueError(f"标签最长 {MAX_TAG_LENGTH} 个字符")
        if tag not in cleaned:
            cleaned.append(tag)
        if len(cleaned) > MAX_TAGS_PER_TRANSACTION:
            raise ValueError(f"最多 {MAX_TAGS_PER_TRANSACTION} 个标签")
    return cleaned


class ImportPreviewRequest(BaseModel):
    """粘贴或读取的账单文本（CSV/TSV），上限 2MB。"""

    content: str = Field(min_length=1, max_length=2 * 1024 * 1024)
    format: Literal["auto", "alipay", "wechat", "generic"] = "auto"


class ImportRow(BaseModel):
    occurred_at: str
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    type: Literal["expense", "income"]
    note: str = Field(default="", max_length=MAX_NOTE_LENGTH)
    fingerprint: str = Field(default="", max_length=64)
    category_id: str | None = Field(default=None, max_length=64)
    skip: bool = False

    @field_validator("occurred_at")
    @classmethod
    def _validate_occurred_at(cls, value: str) -> str:
        return normalize_occurred_at(value)


class ImportCommitRequest(BaseModel):
    rows: list[ImportRow] = Field(min_length=1)
    account_id: str | None = Field(default=None, max_length=64)
    source: str = Field(default="import", min_length=1, max_length=16)

    @field_validator("rows")
    @classmethod
    def _limit_rows(cls, value: list[ImportRow]) -> list[ImportRow]:
        if len(value) > 2000:
            raise ValueError("单次最多导入 2000 条")
        return value


class RecurringCreate(BaseModel):
    type: Literal["expense", "income"]
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    name: str = Field(default="", max_length=32)
    account_id: str | None = Field(default=None, max_length=64)
    category_id: str | None = Field(default=None, max_length=64)
    note: str = Field(default="", max_length=MAX_NOTE_LENGTH)
    frequency: Literal["monthly"] = "monthly"
    day_of_month: int = Field(default=1, ge=1, le=28)
    start_month: str = Field(pattern=MONTH_PATTERN)
    end_month: str | None = Field(default=None, pattern=MONTH_PATTERN)

    @field_validator("account_id", "category_id", "end_month", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("note", "name")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class RecurringPatch(BaseModel):
    amount: int | None = Field(default=None, gt=0, le=MAX_AMOUNT)
    name: str | None = Field(default=None, max_length=32)
    category_id: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=MAX_NOTE_LENGTH)
    day_of_month: int | None = Field(default=None, ge=1, le=28)
    end_month: str | None = Field(default=None, pattern=MONTH_PATTERN)
    active: bool | None = None


class RecurringApplyRequest(BaseModel):
    until_month: str | None = Field(default=None, pattern=MONTH_PATTERN)


class PasswordChange(BaseModel):
    """B3 修改密码：旧密码校验通过后写新哈希，并使所有旧令牌失效。"""

    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class DeleteAccountRequest(BaseModel):
    """注销要求显式确认词，避免误触。"""

    confirm: Literal["delete"]


class BudgetSet(BaseModel):
    month: str = Field(pattern=MONTH_PATTERN)
    amount: int = Field(ge=0, le=MAX_AMOUNT)
    # 为空表示整月总预算；给出 category_id 时是分类预算。
    category_id: str | None = Field(default=None, max_length=64)

    @field_validator("category_id", mode="before")
    @classmethod
    def _blank_category_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value
