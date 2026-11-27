"""数据导出：CSV（Excel 友好，带 BOM）与 JSON 全量快照。"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response

from ..db import Database, month_range
from ..deps import get_current_user, get_db
from ..schemas import MONTH_PATTERN

router = APIRouter(prefix="/export", tags=["导出"])

_CSV_HEADER = [
    "日期",
    "类型",
    "金额",
    "分类",
    "账户",
    "转入账户",
    "备注",
    "标签",
    "来源",
    "创建时间",
]

_TX_SQL = """
SELECT
    t.id, t.type, t.amount, t.occurred_at, t.note, t.source, t.created_at,
    a.name AS account_name,
    ta.name AS to_account_name,
    c.name AS category_name,
    c.i18n_key AS category_i18n_key
FROM transactions t
LEFT JOIN accounts a ON a.id = t.account_id
LEFT JOIN accounts ta ON ta.id = t.to_account_id
LEFT JOIN categories c
       ON c.id = t.category_id
      AND (c.user_id = t.user_id OR c.user_id = '__system__')
WHERE t.user_id = ? AND t.deleted_at IS NULL AND t.type <> 'transfer_in'
"""


def _tag_map(db: Database, user_id: str) -> dict[str, list[str]]:
    rows = db.fetchall(
        """
        SELECT transaction_id, tag
        FROM transaction_tags
        WHERE user_id = ?
        ORDER BY tag ASC
        """,
        (user_id,),
    )
    mapping: dict[str, list[str]] = {}
    for row in rows:
        mapping.setdefault(str(row["transaction_id"]), []).append(str(row["tag"]))
    return mapping


def _yuan(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    value = abs(int(cents))
    return f"{sign}{value // 100}.{value % 100:02d}"


def _category_label(row: Any) -> str:
    name = row["category_name"] or ""
    key = row["category_i18n_key"] or ""
    return name or key or ""


@router.get("", summary="导出流水（csv / json）")
def export_data(
    format: Literal["csv", "json"] = Query(default="csv"),
    month: str | None = Query(default=None, pattern=MONTH_PATTERN),
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> Response:
    user_id = str(user["id"])
    params: list[Any] = [user_id]
    where = ""
    if month:
        start, end = month_range(month)
        where = " AND t.occurred_at >= ? AND t.occurred_at < ?"
        params.extend([start, end])
    rows = db.fetchall(_TX_SQL + where + " ORDER BY t.occurred_at ASC, t.created_at ASC", params)
    tags = _tag_map(db, user_id)

    if format == "json":
        accounts = db.fetchall(
            "SELECT id, name, type, balance, initial_balance FROM accounts "
            "WHERE user_id = ? AND deleted_at IS NULL ORDER BY sort ASC",
            (user_id,),
        )
        budgets = db.fetchall(
            "SELECT month, category_id, amount FROM budgets WHERE user_id = ? ORDER BY month ASC",
            (user_id,),
        )
        rules = db.fetchall(
            "SELECT id, name, type, amount, day_of_month, start_month, end_month, last_run_month "
            "FROM recurring_rules WHERE user_id = ? AND deleted_at IS NULL",
            (user_id,),
        )
        payload = {
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "month": month or "",
            "accounts": [dict(row) for row in accounts],
            "budgets": [dict(row) for row in budgets],
            "recurring": [dict(row) for row in rules],
            "transactions": [
                {
                    "id": row["id"],
                    "type": row["type"],
                    "amount": int(row["amount"]),
                    "occurred_at": row["occurred_at"],
                    "note": row["note"],
                    "account": row["account_name"] or "",
                    "to_account": row["to_account_name"] or "",
                    "category": _category_label(row),
                    "source": row["source"],
                    "tags": tags.get(str(row["id"]), []),
                }
                for row in rows
            ],
        }
        body = json.dumps(payload, ensure_ascii=False, indent=2)
        filename = f"dango-ledger-{month or 'all'}.json"
        return Response(
            content=body.encode("utf-8"),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_CSV_HEADER)
    for row in rows:
        writer.writerow(
            [
                str(row["occurred_at"]).replace("T", " "),
                row["type"],
                _yuan(int(row["amount"]))
                if row["type"] == "income"
                else _yuan(-int(row["amount"])),
                _category_label(row),
                row["account_name"] or "",
                row["to_account_name"] or "",
                row["note"],
                " ".join(tags.get(str(row["id"]), [])),
                row["source"] or "manual",
                row["created_at"],
            ]
        )
    body = buffer.getvalue()
    filename = f"dango-ledger-{month or 'all'}.csv"
    return Response(
        content=b"\xef\xbb\xbf" + body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
