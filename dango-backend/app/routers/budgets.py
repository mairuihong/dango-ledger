"""预算接口：整月总预算 + 分类预算（同一张表，category_id 为空表示总额）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, status

from ..db import Database, current_month, now_iso
from ..deps import get_current_user, get_db
from ..errors import AppError
from ..schemas import MONTH_PATTERN, BudgetSet

router = APIRouter(prefix="/budgets", tags=["预算"])


def _category_budgets(db: Database, user_id: str, month: str) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT b.category_id, b.amount, c.name, c.i18n_key, c.icon, c.color
        FROM budgets b
        LEFT JOIN categories c
               ON c.id = b.category_id
              AND (c.user_id = b.user_id OR c.user_id = '__system__')
        WHERE b.user_id = ? AND b.month = ? AND b.category_id IS NOT NULL
        ORDER BY b.amount DESC
        """,
        (user_id, month),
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
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    target_month = month or current_month()
    row = db.fetchone(
        """
        SELECT amount FROM budgets
        WHERE user_id = ? AND month = ? AND category_id IS NULL
        """,
        (user_id, target_month),
    )
    return {
        "month": target_month,
        "amount": int(row["amount"]) if row is not None else 0,
        "categories": _category_budgets(db, user_id, target_month),
    }


@router.put("", summary="设置预算（amount=0 表示删除该项）")
def set_budget(
    payload: BudgetSet,
    user: dict[str, Any] = Depends(get_current_user),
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
                WHERE id = ? AND deleted_at IS NULL AND (user_id = ? OR user_id = '__system__')
                """,
                (category_id, user_id),
            ).fetchone()
            if exists is None:
                raise AppError("budget.category_not_found", status.HTTP_404_NOT_FOUND, "分类不存在")

        if payload.amount == 0:
            if category_id:
                conn.execute(
                    "DELETE FROM budgets WHERE user_id = ? AND month = ? AND category_id = ?",
                    (user_id, payload.month, category_id),
                )
            else:
                conn.execute(
                    "DELETE FROM budgets WHERE user_id = ? AND month = ? AND category_id IS NULL",
                    (user_id, payload.month),
                )
            return {"month": payload.month, "amount": 0, "category_id": category_id}

        if category_id:
            current = conn.execute(
                "SELECT amount FROM budgets WHERE user_id = ? AND month = ? AND category_id = ?",
                (user_id, payload.month, category_id),
            ).fetchone()
            if current is None:
                conn.execute(
                    "INSERT INTO budgets (user_id, month, category_id, amount, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (user_id, payload.month, category_id, payload.amount, timestamp),
                )
            else:
                conn.execute(
                    "UPDATE budgets SET amount = ?, updated_at = ? "
                    "WHERE user_id = ? AND month = ? AND category_id = ?",
                    (payload.amount, timestamp, user_id, payload.month, category_id),
                )
        else:
            current = conn.execute(
                "SELECT amount FROM budgets WHERE user_id = ? AND month = ? AND category_id IS NULL",
                (user_id, payload.month),
            ).fetchone()
            if current is None:
                conn.execute(
                    "INSERT INTO budgets (user_id, month, category_id, amount, updated_at) "
                    "VALUES (?, ?, NULL, ?, ?)",
                    (user_id, payload.month, payload.amount, timestamp),
                )
            else:
                conn.execute(
                    "UPDATE budgets SET amount = ?, updated_at = ? "
                    "WHERE user_id = ? AND month = ? AND category_id IS NULL",
                    (payload.amount, timestamp, user_id, payload.month),
                )

    return {
        "month": payload.month,
        "amount": payload.amount,
        "category_id": category_id,
        "categories": _category_budgets(db, user_id, payload.month),
    }
