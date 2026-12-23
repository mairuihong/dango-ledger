"""外部账单解析：支付宝 / 微信支付 / 通用 CSV -> 待入库流水候选。

解析原则：
- 只做「读得懂就读」，不做猜测性修复；读不懂的行标记 skip 并给出原因，由前端展示。
- 指纹优先用外部订单号（同一笔账单在多次导出中稳定），没有订单号时用
  sha256(日期|金额|类型|备注) 前 16 位，保证重复导入幂等。
"""

from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

MAX_ROWS_PER_PREVIEW = 2000

DATE_ROLES = ("交易时间", "交易创建时间", "交易日期", "记账日期", "日期", "时间", "date")
AMOUNT_ROLES = ("金额", "金额(元)", "金额（元）", "交易金额", "amount", "money")
DIRECTION_ROLES = ("收/支", "收／支", "收支", "收支类型", "资金流向", "direction")
NOTE_ROLES = ("商品说明", "商品", "商品名称", "交易说明", "摘要", "备注", "note")
PAYEE_ROLES = ("交易对方", "对方", "商户名称", "merchant")
ORDER_ROLES = ("交易订单号", "交易单号", "订单号", "订单编号", "order_id", "order")
STATUS_ROLES = ("交易状态", "当前状态", "状态", "status")
METHOD_ROLES = ("收/付款方式", "支付方式", "付款方式", "method")
CATEGORY_ROLES = ("交易分类", "分类", "category")

HEADER_PROBE_LINES = 40

REFUND_STATUS = ("交易关闭", "已全额退款", "退款成功", "已退款", "已撤销", "交易失败", "已关闭")
IGNORED_DIRECTION = ("不计收支", "中性交易")

_CURRENCY_RE = re.compile(r"[^0-9,.\-+]")
_DATE_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:\s*(\d{1,2}):(\d{2})(?::(\d{2}))?)?")
_SPACE_RE = re.compile(r"\s+")


@dataclass
class Candidate:
    occurred_at: str
    amount: int
    type: str
    note: str
    fingerprint: str
    status: str = "ok"
    reason: str = ""


@dataclass
class ParseResult:
    format: str
    header_index: int = -1
    mapping: dict[str, str] = field(default_factory=dict)
    rows: list[Candidate] = field(default_factory=list)
    total_lines: int = 0
    skipped: int = 0
    truncated: bool = False

    @property
    def ok_rows(self) -> list[Candidate]:
        return [row for row in self.rows if row.status == "ok"]


def _norm_header(value: str) -> str:
    return (value or "").strip().strip('"').strip()


def _detect_role(header: str) -> str | None:
    for roles, role in (
        (DATE_ROLES, "date"),
        (AMOUNT_ROLES, "amount"),
        (DIRECTION_ROLES, "direction"),
        (NOTE_ROLES, "note"),
        (PAYEE_ROLES, "payee"),
        (ORDER_ROLES, "order"),
        (STATUS_ROLES, "status"),
        (METHOD_ROLES, "method"),
        (CATEGORY_ROLES, "category"),
    ):
        if header in roles:
            return role
    for roles, role in (
        (DATE_ROLES, "date"),
        (AMOUNT_ROLES, "amount"),
        (DIRECTION_ROLES, "direction"),
        (NOTE_ROLES, "note"),
        (PAYEE_ROLES, "payee"),
        (ORDER_ROLES, "order"),
        (STATUS_ROLES, "status"),
    ):
        if any(roles_key in header for roles_key in roles if len(roles_key) >= 3):
            return role
    return None


def _parse_amount(raw: str) -> int | None:
    """把 '￥1,234.56' / '-88.00' / '1234' 转成整数分。"""

    text = _CURRENCY_RE.sub("", (raw or "").strip())
    if not text or text in ("-", "+", ".", "-.", "+."):
        return None
    negative = text.startswith("-")
    text = text.lstrip("+-")
    if "." in text and "," in text:
        text = text.replace(",", "")
    elif text.count(",") == 1 and "." not in text and len(text.rsplit(",", 1)[1]) == 2:
        text = text.replace(",", ".")
    else:
        text = text.replace(",", "")
    try:
        yuan = Decimal(text)
    except InvalidOperation:
        return None
    cents = int((yuan * 100).to_integral_value(rounding="ROUND_HALF_UP"))
    return -cents if negative else cents


def normalize_datetime(raw: str) -> str:
    text = _SPACE_RE.sub(" ", (raw or "").strip().strip('"'))
    text = text.replace("/", "-").replace("年", "-").replace("月", "-").replace("日", " ")
    match = _DATE_RE.search(text)
    if not match:
        return ""
    year, mon, day, hour, minute, second = match.groups()
    date_part = f"{int(year):04d}-{int(mon):02d}-{int(day):02d}"
    if hour is None:
        return date_part
    return f"{date_part}T{int(hour):02d}:{int(minute):02d}:{int(second or 0):02d}"


def _compose_note(parts: list[str]) -> str:
    values: list[str] = []
    for part in parts:
        cleaned = _SPACE_RE.sub(" ", (part or "").strip().strip('"'))
        if cleaned and cleaned not in values:
            values.append(cleaned)
    text = " · ".join(values)
    return text[:490]


def _fingerprint(order: str, occurred_at: str, amount: int, tx_type: str, note: str) -> str:
    order_clean = _SPACE_RE.sub("", (order or "").strip().strip('"'))
    if order_clean:
        return "o:" + order_clean[-44:]
    raw = f"{occurred_at}|{amount}|{tx_type}|{note}"
    return "h:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def fingerprint_of(order: str, occurred_at: str, amount: int, tx_type: str, note: str) -> str:
    """对外暴露的指纹：导入与 JSON 回灌共用同一套规则，保证两边幂等口径一致。"""

    return _fingerprint(order, occurred_at, amount, tx_type, note)


def _split_lines(text: str) -> list[str]:
    payload = text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    return [line for line in payload.split("\n") if line.strip()]


def _header_cells(line: str) -> list[str]:
    try:
        return [_norm_header(cell) for cell in next(csv.reader([line]))]
    except (StopIteration, csv.Error):
        return []


def _find_header(lines: list[str]) -> tuple[int, dict[str, str]]:
    for index in range(min(HEADER_PROBE_LINES, len(lines))):
        cells = _header_cells(lines[index])
        if not cells:
            continue
        mapping: dict[str, str] = {}
        for position, cell in enumerate(cells):
            role = _detect_role(cell)
            if role and role not in mapping:
                mapping[role] = str(position)
        if "date" in mapping and "amount" in mapping:
            return index, mapping
    return -1, {}


def _cell(cells: list[str], mapping: dict[str, str], role: str) -> str:
    position = mapping.get(role)
    if position is None:
        return ""
    index = int(position)
    if index >= len(cells):
        return ""
    return cells[index]


def parse_bill(text: str, fmt: str = "auto") -> ParseResult:
    lines = _split_lines(text)
    result = ParseResult(format=fmt, total_lines=len(lines))
    header_index, mapping = _find_header(lines)
    if header_index < 0:
        result.format = "unknown"
        return result
    result.header_index = header_index
    result.mapping = {role: str(pos) for role, pos in mapping.items()}
    if fmt in ("auto", "unknown"):
        joined = " ".join(lines[header_index : header_index + 1])
        if "支付宝" in " ".join(lines[:header_index]) or "收/付款方式" in joined:
            result.format = "alipay"
        elif "微信" in " ".join(lines[:header_index]) or "微信支付" in joined:
            result.format = "wechat"
        else:
            result.format = "generic"

    body = "\n".join(lines[header_index + 1 :])
    reader = csv.reader(body.split("\n"))
    seen: set[str] = set()
    for cells in reader:
        if not cells or not any((cell or "").strip() for cell in cells):
            continue
        if len(result.rows) >= MAX_ROWS_PER_PREVIEW:
            result.truncated = True
            break
        raw_date = _cell(cells, mapping, "date")
        raw_amount = _cell(cells, mapping, "amount")
        occurred_at = normalize_datetime(raw_date)
        amount = _parse_amount(raw_amount)
        direction = _cell(cells, mapping, "direction").strip()
        status = _cell(cells, mapping, "status").strip()
        note = _compose_note(
            [
                _cell(cells, mapping, "note"),
                _cell(cells, mapping, "payee"),
            ]
        )
        order = _cell(cells, mapping, "order")

        if not occurred_at or amount is None or amount == 0:
            result.skipped += 1
            result.rows.append(Candidate("", 0, "expense", note, "", "skip", "invalid_row"))
            continue
        if any(word in status for word in REFUND_STATUS):
            result.skipped += 1
            result.rows.append(
                Candidate(
                    occurred_at, abs(amount), "expense", note, "", "skip", "refunded_or_closed"
                )
            )
            continue
        if any(word in direction for word in IGNORED_DIRECTION):
            result.skipped += 1
            result.rows.append(
                Candidate(occurred_at, abs(amount), "expense", note, "", "skip", "not_a_bill")
            )
            continue

        if "收" in direction and "支" not in direction:
            tx_type = "income"
        elif "支" in direction:
            tx_type = "expense"
        else:
            tx_type = "income" if amount > 0 and direction == "收入" else "expense"
        if amount < 0:
            tx_type = "expense"
        amount = abs(amount)

        fingerprint = _fingerprint(order, occurred_at, amount, tx_type, note)
        if fingerprint in seen:
            result.skipped += 1
            result.rows.append(
                Candidate(
                    occurred_at, amount, tx_type, note, fingerprint, "skip", "duplicate_in_file"
                )
            )
            continue
        seen.add(fingerprint)
        result.rows.append(Candidate(occurred_at, amount, tx_type, note, fingerprint))

    return result
