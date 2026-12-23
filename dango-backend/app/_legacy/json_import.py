"""JSON 快照回灌：把 /api/export?format=json 导出的文件重新读成待入库流水。

导出的 JSON 是「给人看也给你自己回灌」的快照，结构比较宽松：
- transactions 里带的是账户名与分类名，不是 id，所以这里用名字（含系统分类的
  i18n_key）反查当前账本里的 id，反查不到就留空，不阻断导入；
- 转账在快照里是一条 transfer 记录，导入侧只支持收支，所以标成跳过；
- 指纹沿用导入器那套 sha256(日期|金额|类型|备注)，保证同一份快照重复导入幂等。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ..errors import AppError
from ..schemas import MAX_NOTE_LENGTH, normalize_occurred_at
from .importer import fingerprint_of

MAX_JSON_ROWS = 2000


@dataclass
class JsonRow:
    occurred_at: str
    amount: int
    type: str
    note: str
    fingerprint: str
    category_id: str | None = None
    account_name: str = ""
    status: str = "ok"
    reason: str = ""


def _category_lookup(rows: list[Any]) -> dict[tuple[str, str], str]:
    """(类型, 名字) -> 分类 id；同时登记 i18n_key，兜住「只有 key 没有名字」的老快照。"""

    mapping: dict[tuple[str, str], str] = {}
    for row in rows:
        category_id = str(row["id"])
        kind = str(row["kind"])
        for label in (row["name"], row["i18n_key"]):
            text = str(label or "").strip().casefold()
            if text:
                mapping.setdefault((kind, text), category_id)
    return mapping


def _account_lookup(rows: list[Any]) -> dict[str, str]:
    return {str(row["name"]).strip().casefold(): str(row["id"]) for row in rows}


def _pick_type(raw: Any) -> str:
    text = str(raw or "").strip().lower()
    return text if text in ("expense", "income") else ""


def parse_export(
    text: str,
    *,
    categories: list[Any],
    accounts: list[Any],
) -> tuple[list[JsonRow], int, bool]:
    """解析快照，返回 (行, 总行数, 是否被截断)。"""

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AppError(
            "import.json_invalid",
            422,
            "这不是有效的 JSON 文件，请重新从「数据导出」下载",
        ) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("transactions"), list):
        raise AppError(
            "import.json_invalid",
            422,
            "JSON 里没有 transactions 数组，确认是团子账本导出的文件",
        )
    category_ids = _category_lookup(categories)
    account_ids = _account_lookup(accounts)
    raw_rows = payload["transactions"]
    total = len(raw_rows)
    truncated = total > MAX_JSON_ROWS
    result: list[JsonRow] = []

    for raw in raw_rows[:MAX_JSON_ROWS]:
        if not isinstance(raw, dict):
            result.append(JsonRow("", 0, "", "", "", status="skip", reason="row_invalid"))
            continue
        tx_type = _pick_type(raw.get("type"))
        note = str(raw.get("note") or "").strip()[:MAX_NOTE_LENGTH]
        try:
            amount = int(raw.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0
        if tx_type == "":
            result.append(
                JsonRow("", amount, "", note, "", status="skip", reason="transfer_unsupported")
            )
            continue
        if amount <= 0:
            result.append(
                JsonRow("", amount, tx_type, note, "", status="skip", reason="amount_invalid")
            )
            continue
        try:
            occurred_at = normalize_occurred_at(str(raw.get("occurred_at") or ""))
        except ValueError:
            result.append(
                JsonRow("", amount, tx_type, note, "", status="skip", reason="date_invalid")
            )
            continue
        account_name = str(raw.get("account") or "").strip()
        category_label = str(raw.get("category") or "").strip().casefold()
        result.append(
            JsonRow(
                occurred_at=occurred_at,
                amount=amount,
                type=tx_type,
                note=note,
                fingerprint=fingerprint_of("", occurred_at, amount, tx_type, note),
                category_id=category_ids.get((tx_type, category_label)),
                account_name=account_name if account_name.casefold() in account_ids else "",
            )
        )
    return result, total, truncated
