"""预算接口：整月总预算 + 分类预算（同一张表，category_id 为空表示总额）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, status

from ..db import Database, current_month, now_iso
from ..deps import get_current_user, get_db, get_ledger_id
from ..errors import AppError
from ..notify import push_ledger_notification
from ..schemas import MONTH_PATTERN, BudgetSet

router = APIRouter(prefix="/budgets", tags=["预算"])


def _month_expense(db: Database, ledger_id: str, month: str) -> int:
    """某个月已经花掉多少（不含转账与收入）。"""

    total = db.scalar(
        """
        SELECT SUM(amount) AS total FROM transactions
        WHERE ledger_id = ? AND type = 'expense' AND deleted_at IS NULL
          AND substr(occurred_at, 1, 7) = ?
        """,
        (ledger_id, month),
    )
    return int(total or 0)


def _previous_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    if mon == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{mon - 1:02d}"


def _carry_in(db: Database, ledger_id: str, month: str) -> int:
    """上月开启结转时，上月没花完的额度顺延到本月。"""

    previous = _previous_month(month)
    row = db.fetchone(
        """
        SELECT amount, rollover FROM budgets
        WHERE ledger_id = ? AND month = ? AND category_id IS NULL
        """,
        (ledger_id, previous),
    )
    if row is None or not int(row["rollover"] or 0):
        return 0
    return max(0, int(row["amount"]) - _month_expense(db, ledger_id, previous))


def _category_budgets(db: Database, ledger_id: str, month: str) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT b.category_id, b.amount, c.name, c.i18n_key, c.icon, c.color
        FROM budgets b
        LEFT JOIN categories c
               ON c.id = b.category_id
              AND (c.ledger_id = b.ledger_id OR c.user_id = '__system__')
        WHERE b.ledger_id = ? AND b.month = ? AND b.category_id IS NOT NULL
        ORDER BY b.amount DESC
        """,
        (ledger_id, month),
    )
    return [
        {
            "category_id": row["category_id"],
            "amount": int(row["amount"]),
            "name": row["name"] or "",
            "i18n_key": row["i18n_key"] or "",
            "icon": row["icon"] or "",
            "color": row["color"] or "",
        }
        for row in rows
    ]


@router.get("", summary="读取预算（总额 + 分类）")
def get_budget(
    month: str | None = Query(default=None, pattern=MONTH_PATTERN),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    target_month = month or current_month()
    row = db.fetchone(
        """
        SELECT amount, rollover FROM budgets
        WHERE ledger_id = ? AND month = ? AND category_id IS NULL
        """,
        (ledger_id, target_month),
    )
    amount = int(row["amount"]) if row is not None else 0
    rollover = bool(int(row["rollover"] or 0)) if row is not None else False
    spent = _month_expense(db, ledger_id, target_month)
    carry_in = _carry_in(db, ledger_id, target_month)
    limit = amount + carry_in
    if limit > 0 and spent > limit:
        # 惰性生成，payload 只放稳定的 month/limit，超支金额变了也不会重复堆通知
        with db.transaction() as conn:
            push_ledger_notification(
                conn,
                ledger_id=ledger_id,
                kind="budget.over",
                title="本月预算已超支",
                body=f"{target_month} 预算 {limit} 分，已花 {spent} 分",
                payload={"month": target_month, "limit": limit, "spent": spent},
                dedupe_key=f"budget.over:{target_month}",
            )
    return {
        "month": target_month,
        "amount": amount,
        "rollover": rollover,
        "spent": spent,
        "carry_in": carry_in,
        # available 为 0 时前端按「未设置预算」处理
        "available": max(0, amount + carry_in - spent),
        "categories": _category_budgets(db, ledger_id, target_month),
    }


@router.put("", summary="设置预算（amount=0 表示删除该项）")
def set_budget(
    payload: BudgetSet,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    timestamp = now_iso()
    category_id = payload.category_id
    with db.transaction() as conn:
        if category_id:
            exists = conn.execute(
                """
                SELECT id FROM categories
                WHERE id = ? AND deleted_at IS NULL AND (ledger_id = ? OR user_id = '__system__')
                """,
                (category_id, ledger_id),
            ).fetchone()
            if exists is None:
                raise AppError("budget.category_not_found", status.HTTP_404_NOT_FOUND, "分类不存在")

        if payload.amount == 0:
            if category_id:
                conn.execute(
                    "DELETE FROM budgets WHERE ledger_id = ? AND month = ? AND category_id = ?",
                    (ledger_id, payload.month, category_id),
                )
            else:
                conn.execute(
                    "DELETE FROM budgets WHERE ledger_id = ? AND month = ? AND category_id IS NULL",
                    (ledger_id, payload.month),
                )
            return {"month": payload.month, "amount": 0, "category_id": category_id}

        if category_id:
            current = conn.execute(
                "SELECT amount FROM budgets WHERE ledger_id = ? AND month = ? AND category_id = ?",
                (ledger_id, payload.month, category_id),
            ).fetchone()
            if current is None:
                conn.execute(
                    "INSERT INTO budgets (user_id, ledger_id, month, category_id, amount, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, ledger_id, payload.month, category_id, payload.amount, timestamp),
                )
            else:
                conn.execute(
                    "UPDATE budgets SET amount = ?, updated_at = ? "
                    "WHERE ledger_id = ? AND month = ? AND category_id = ?",
                    (payload.amount, timestamp, ledger_id, payload.month, category_id),
                )
        else:
            current = conn.execute(
                "SELECT amount FROM budgets WHERE ledger_id = ? AND month = ? AND category_id IS NULL",
                (ledger_id, payload.month),
            ).fetchone()
            rollover_value = 1 if payload.rollover else 0
            if current is None:
                conn.execute(
                    "INSERT INTO budgets (user_id, ledger_id, month, category_id, amount, rollover, updated_at) "
                    "VALUES (?, ?, ?, NULL, ?, ?, ?)",
                    (user_id, ledger_id, payload.month, payload.amount, rollover_value, timestamp),
                )
            else:
                conn.execute(
                    "UPDATE budgets SET amount = ?, rollover = ?, updated_at = ? "
                    "WHERE ledger_id = ? AND month = ? AND category_id IS NULL",
                    (payload.amount, rollover_value, timestamp, ledger_id, payload.month),
                )

    spent = _month_expense(db, ledger_id, payload.month)
    carry_in = _carry_in(db, ledger_id, payload.month)
    return {
        "month": payload.month,
        "amount": payload.amount,
        "rollover": bool(payload.rollover),
        "spent": spent,
        "carry_in": carry_in,
        "available": max(0, payload.amount + carry_in - spent),
        "category_id": category_id,
        "categories": _category_budgets(db, ledger_id, payload.month),
    }
