"""周期账单补齐的核心逻辑。

抽成独立模块的原因：既要给 HTTP 接口用（POST /api/recurring/apply），
也要给后台调度用（没人打开前端时也能自动补记）。
两边共用同一份实现，避免「接口补了、调度没补」的分叉。

设计取舍：仍然不引入常驻调度器依赖，只用 asyncio 后台协程 + 幂等指纹，
重复执行不会重复记账。
"""

from __future__ import annotations

import calendar
import sqlite3
import uuid
from typing import Any

from ..db import Database, current_month, now_iso, shift_month

# 单次最多补这么多个月，避免长期未登录一次写几千笔
MAX_CATCH_UP_MONTHS = 24


def days_in_month(month: str) -> int:
    year, mon = (int(part) for part in month.split("-", 1))
    return calendar.monthrange(year, mon)[1]


def apply_for_user(
    conn: sqlite3.Connection,
    ledger_id: str,
    target_month: str,
    *,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """把某个账本的周期规则补齐到 target_month；调用方负责事务。"""

    stamp = timestamp or now_iso()
    created = 0
    skipped = 0
    rules_touched = 0

    rules = conn.execute(
        """
        SELECT * FROM recurring_rules
        WHERE ledger_id = ? AND deleted_at IS NULL
        """,
        (ledger_id,),
    ).fetchall()

    for rule in rules:
        start_month = str(rule["start_month"])
        end_month = rule["end_month"]
        last_run = rule["last_run_month"]
        first = shift_month(last_run, 1) if last_run else start_month
        if first < start_month:
            first = start_month
        if end_month and first > end_month:
            continue
        horizon = target_month
        if end_month and end_month < horizon:
            horizon = end_month
        if first > horizon:
            continue

        months: list[str] = []
        cursor_month = first
        while cursor_month <= horizon and len(months) < MAX_CATCH_UP_MONTHS:
            months.append(cursor_month)
            cursor_month = shift_month(cursor_month, 1)
        if not months:
            continue
        # 只补最近 MAX_CATCH_UP_MONTHS 个月
        if shift_month(months[-1], 1) <= horizon:
            months = months[-MAX_CATCH_UP_MONTHS:]

        rules_touched += 1
        for month in months:
            day = min(int(rule["day_of_month"]), days_in_month(month))
            occurred_at = f"{month}-{day:02d}T09:00:00"
            fingerprint = f"recur:{rule['id']}:{month}"
            transaction_id = str(uuid.uuid4())
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO transactions (
                    id, user_id, ledger_id, account_id, to_account_id, category_id,
                    amount, type, occurred_at, note, source, fingerprint,
                    created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, 'recurring', ?, ?, ?, NULL)
                """,
                (
                    transaction_id,
                    rule["user_id"] or ledger_id,
                    ledger_id,
                    rule["account_id"],
                    rule["category_id"],
                    int(rule["amount"]),
                    rule["type"],
                    occurred_at,
                    rule["note"],
                    fingerprint,
                    stamp,
                    stamp,
                ),
            )
            if cursor.rowcount == 0:
                skipped += 1
                continue
            created += 1
            if rule["account_id"]:
                delta = -int(rule["amount"]) if rule["type"] == "expense" else int(rule["amount"])
                conn.execute(
                    """
                    UPDATE accounts
                    SET balance = balance + ?, updated_at = ?
                    WHERE id = ? AND deleted_at IS NULL
                    """,
                    (delta, stamp, rule["account_id"]),
                )

        conn.execute(
            """
            UPDATE recurring_rules
            SET last_run_month = ?, updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (months[-1], stamp, rule["id"], ledger_id),
        )

    return {
        "until_month": target_month,
        "rules": rules_touched,
        "created": created,
        "skipped": skipped,
    }


def apply_for_all_users(
    db: Database, target_month: str | None = None
) -> list[tuple[str, dict[str, Any]]]:
    """后台调度用：给所有未删除账本补齐到 target_month，返回 [(ledger_id, 结果)]。"""

    target = target_month or current_month()
    rows = db.fetchall("SELECT id FROM ledgers WHERE deleted_at IS NULL")
    results: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        ledger_id = str(row["id"])
        with db.transaction() as conn:
            results.append((ledger_id, apply_for_user(conn, ledger_id, target)))
    return results
