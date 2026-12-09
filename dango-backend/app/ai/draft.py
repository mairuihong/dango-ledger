"""把自然语言 / 小票图片转成「记账草稿」。

草稿只是给前端回填表单用的中间态：不落库、不扣账户余额，用户确认后才走
POST /api/transactions。这样模型认错一笔也只是表单填错，不会变成错账。
"""

from __future__ import annotations

import base64
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

MAX_ITEMS = 10
MAX_NOTE_CHARS = 60
_DATE_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})")

SYSTEM_PROMPT = """你是中文记账助手：从用户给的内容里提取支出或收入记录。
只输出 JSON，不要解释，不要 markdown。

结构：
{"items":[{"type":"expense","amount":"48.50","occurred_at":"2026-12-02",
"note":"午饭 麦当劳","category":"餐饮","account":"微信","confidence":0.9}]}

规则：
- type 只能是 expense 或 income；
- amount 用字符串，单位元，最多两位小数，不带货币符号；
- 看不清金额的那条不要输出；
- occurred_at 只写日期；没提到日期就用今天 <today>；
- note 用 6 到 12 个字概括，别写整句话；
- category 从这些里挑最接近的：<categories>；拿不准就填空字符串；
- account 只在内容里明确提到时填（<accounts>），否则填空字符串；
- 一张小票有多件商品就拆成多条，最多 <max_items> 条；
- 没有把握就少输出，不要编造金额。"""


def build_messages(
    *,
    text: str,
    image: tuple[bytes, str] | None,
    today: str,
    categories: list[str],
    accounts: list[str],
) -> list[dict[str, Any]]:
    """拼一次对话：系统提示 + 图片（可选）+ 文字。"""

    names = "、".join(categories[:60]) or "餐饮、交通、购物、居家、娱乐"
    account_names = "、".join(accounts[:30]) or "现金、微信、支付宝、银行卡"
    # 提示词里有 JSON 示例（大括号），所以用占位符替换而不是 str.format
    system = (
        SYSTEM_PROMPT.replace("<today>", today)
        .replace("<categories>", names)
        .replace("<accounts>", account_names)
        .replace("<max_items>", str(MAX_ITEMS))
    )

    content: list[dict[str, Any]] = []
    if image is not None:
        data, mime = image
        encoded = base64.b64encode(data).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}})
    prompt = text.strip() or "识别这张小票里的消费记录"
    content.append({"type": "text", "text": prompt})

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": content},
    ]


def _cents(raw: Any) -> int:
    """「48.50」「¥48.5」「1,200」都转成整数分；转不了返回 0。"""

    text = str(raw if raw is not None else "").strip()
    text = text.replace(",", "").replace("¥", "").replace("￥", "").replace("元", "")
    if not text:
        return 0
    try:
        value = Decimal(text)
    except InvalidOperation:
        return 0
    if value <= 0:
        return 0
    return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _date_of(raw: Any, today: str) -> str:
    match = _DATE_RE.match(str(raw or "").strip())
    if match is None:
        return today
    year, month, day = match.groups()
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def _note_of(raw: Any) -> str:
    text = " ".join(str(raw or "").split())
    return text[:MAX_NOTE_CHARS]


def _match_category(
    exact: dict[tuple[str, str], dict[str, Any]],
    kind: str,
    name: str,
) -> dict[str, Any] | None:
    """先精确命中（名字或 i18n_key），再退一步做包含匹配。"""

    text = name.strip().casefold()
    if not text:
        return None
    found = exact.get((kind, text))
    if found is not None:
        return found
    for (item_kind, label), row in exact.items():
        if item_kind != kind:
            continue
        if text in label or label in text:
            return row
    return None


def normalize(
    payload: dict[str, Any],
    *,
    today: str,
    categories: list[Any],
    accounts: list[Any],
) -> list[dict[str, Any]]:
    """把模型输出规整成草稿：金额挂到分、分类/账户换成 id，脏数据直接丢。"""

    exact_category: dict[tuple[str, str], dict[str, Any]] = {}
    for row in categories:
        item = {
            "id": str(row["id"]),
            "name": str(row["name"] or ""),
            "kind": str(row["kind"] or ""),
        }
        for label in (item["name"], str(row["i18n_key"] or "")):
            key = label.strip().casefold()
            if key:
                exact_category.setdefault((item["kind"], key), item)

    exact_account: dict[str, dict[str, Any]] = {}
    for row in accounts:
        name = str(row["name"] or "").strip()
        if name:
            exact_account.setdefault(name.casefold(), {"id": str(row["id"]), "name": name})

    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raw_items = [payload] if payload.get("amount") is not None else []

    drafts: list[dict[str, Any]] = []
    for raw in raw_items[:MAX_ITEMS]:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("type") or "expense").strip().lower()
        if kind not in ("expense", "income"):
            kind = "expense"
        amount = _cents(raw.get("amount"))
        if amount <= 0:
            continue
        category_name = str(raw.get("category") or "").strip()
        category = _match_category(exact_category, kind, category_name)
        account_name = str(raw.get("account") or "").strip()
        account = exact_account.get(account_name.casefold()) if account_name else None
        try:
            confidence = float(raw.get("confidence") or 0)
        except (TypeError, ValueError):
            confidence = 0.0
        drafts.append(
            {
                "type": kind,
                "amount": amount,
                "occurred_at": _date_of(raw.get("occurred_at"), today),
                "note": _note_of(raw.get("note")),
                "category_id": category["id"] if category is not None else None,
                "category_name": category_name,
                "account_id": account["id"] if account is not None else None,
                "account_name": account_name,
                "confidence": max(0.0, min(1.0, confidence)),
            }
        )
    return drafts
