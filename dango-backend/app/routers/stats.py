"""统计接口：月度概览、分类占比、每日趋势、近 N 月趋势、年度报告。

口径：只统计 type in ('income', 'expense') 且 deleted_at is null 的流水；
转账（transfer / transfer_in）不计入收入或支出。
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query

from ..db import Database, current_month, month_range, shift_month
from ..deps import get_current_user, get_db
from ..schemas import MONTH_PATTERN

router = APIRouter(prefix="/stats", tags=["统计"])

_STATS_FILTER = """
    t.user_id = ?
    AND t.deleted_at IS NULL
    AND t.type IN ('income', 'expense')
    AND t.occurred_at >= ?
    AND t.occurred_at < ?
"""


def _category_items(
    db: Database,
    user_id: str,
    start: str,
    end: str,
    kind: str,
    total: int,
) -> list[dict[str, Any]]:
    """按分类汇总某一收支方向，返回前端图表直接可用的结构。"""

    rows = db.fetchall(
        f"""
        SELECT
            t.category_id AS category_id,
            c.name AS name,
            c.i18n_key AS i18n_key,
            c.icon AS icon,
            c.color AS color,
            SUM(t.amount) AS amount,
            COUNT(*) AS count
        FROM transactions t
        LEFT JOIN categories c
               ON c.id = t.category_id
              AND (c.user_id = t.user_id OR c.user_id = '__system__')
        WHERE {_STATS_FILTER}
          AND t.type = ?
        GROUP BY t.category_id
        ORDER BY amount DESC, name ASC
        """,
        (user_id, start, end, kind),
    )

    items: list[dict[str, Any]] = []
    for row in rows:
        amount = int(row["amount"])
        percent = round(amount * 100 / total, 2) if total > 0 else 0.0
        # 没有分类（或分类已删除）的流水归到「未分类」，前端按 uncategorized 翻译
        i18n_key = row["i18n_key"] or ("uncategorized" if row["category_id"] is None else "")
        items.append(
            {
                "category_id": row["category_id"],
                "name": row["name"] or "未分类",
                "i18n_key": i18n_key,
                "icon": row["icon"] or "❓",
                "color": row["color"] or "#9E9E9E",
                "amount": amount,
                "percent": percent,
                "count": int(row["count"]),
            }
        )
    return items


def _budget_snapshot(
    db: Database,
    user_id: str,
    month: str,
    expense: int,
    categories: list[dict[str, Any]],
) -> dict[str, Any]:
    """把当月预算与实际支出拼成一份可直接渲染的快照。"""

    total_row = db.fetchone(
        """
        SELECT amount FROM budgets
        WHERE user_id = ? AND month = ? AND category_id IS NULL
        """,
        (user_id, month),
    )
    category_rows = db.fetchall(
        """
        SELECT category_id, amount FROM budgets
        WHERE user_id = ? AND month = ? AND category_id IS NOT NULL
        """,
        (user_id, month),
    )
    category_budget = {row["category_id"]: int(row["amount"]) for row in category_rows}

    total_budget = int(total_row["amount"]) if total_row is not None else 0
    total_ratio = round(expense * 100 / total_budget, 2) if total_budget > 0 else 0.0

    items: list[dict[str, Any]] = []
    for item in categories:
        budget = category_budget.get(item["category_id"], 0)
        used = int(item["amount"])
        ratio = round(used * 100 / budget, 2) if budget > 0 else 0.0
        items.append(
            {
                **item,
                "budget": budget,
                "budget_ratio": ratio,
                "overspent": budget > 0 and used > budget,
            }
        )

    return {
        "amount": total_budget,
        "used": expense,
        "remaining": total_budget - expense,
        "ratio": total_ratio,
        "overspent": total_budget > 0 and expense > total_budget,
        "configured": total_budget > 0,
        "categories": items,
        "category_budgets": [
            {"category_id": key, "amount": value}
            for key, value in sorted(category_budget.items(), key=lambda kv: -kv[1])
        ],
    }


@router.get("/overview", summary="月度概览")
def overview(
    month: str | None = Query(default=None, pattern=MONTH_PATTERN),
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    target_month = month or current_month()
    start, end = month_range(target_month)
    params = (user_id, start, end)

    summary = db.fetchone(
        f"""
        SELECT
            COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount ELSE 0 END), 0)
                AS income,
            COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount ELSE 0 END), 0)
                AS expense,
            COUNT(*) AS transaction_count
        FROM transactions t
        WHERE {_STATS_FILTER}
        """,
        params,
    )
    income = int(summary["income"]) if summary is not None else 0
    expense = int(summary["expense"]) if summary is not None else 0
    transaction_count = int(summary["transaction_count"]) if summary is not None else 0

    budget = _budget_snapshot(
        db,
        user_id,
        target_month,
        expense,
        _category_items(db, user_id, start, end, "expense", expense),
    )
    categories = budget.pop("categories")
    category_budgets = budget.pop("category_budgets")
    budget["category_budgets"] = category_budgets

    daily_rows = db.fetchall(
        f"""
        SELECT
            substr(t.occurred_at, 1, 10) AS date,
            COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount ELSE 0 END), 0)
                AS income,
            COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount ELSE 0 END), 0)
                AS expense
        FROM transactions t
        WHERE {_STATS_FILTER}
        GROUP BY substr(t.occurred_at, 1, 10)
        ORDER BY date ASC
        """,
        params,
    )

    daily: list[dict[str, Any]] = []
    for row in daily_rows:
        day_income = int(row["income"])
        day_expense = int(row["expense"])
        daily.append(
            {
                "date": row["date"],
                "income": day_income,
                "expense": day_expense,
                "balance": day_income - day_expense,
            }
        )

    return {
        "month": target_month,
        "income": income,
        "expense": expense,
        "balance": income - expense,
        "transaction_count": transaction_count,
        "categories": categories,
        "budget": budget,
        "daily": daily,
    }


@router.get("/categories", summary="分类占比（支出 / 收入）")
def category_breakdown(
    month: str | None = Query(default=None, pattern=MONTH_PATTERN),
    kind: Literal["expense", "income"] = Query(default="expense"),
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    target_month = month or current_month()
    start, end = month_range(target_month)
    total_row = db.fetchone(
        f"""
        SELECT COALESCE(SUM(t.amount), 0) AS total
        FROM transactions t
        WHERE {_STATS_FILTER}
          AND t.type = ?
        """,
        (user_id, start, end, kind),
    )
    total = int(total_row["total"]) if total_row is not None else 0
    return {
        "month": target_month,
        "kind": kind,
        "total": total,
        "items": _category_items(db, user_id, start, end, kind, total),
    }


@router.get("/monthly-trend", summary="近 N 月收支趋势")
def monthly_trend(
    months: int = Query(default=6, ge=1, le=36),
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    end_month = current_month()
    start_month = shift_month(end_month, -(months - 1))

    start = f"{start_month}-01"
    end = f"{shift_month(end_month, 1)}-01"

    rows = db.fetchall(
        f"""
        SELECT
            substr(t.occurred_at, 1, 7) AS month,
            COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount ELSE 0 END), 0)
                AS income,
            COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount ELSE 0 END), 0)
                AS expense
        FROM transactions t
        WHERE {_STATS_FILTER}
        GROUP BY substr(t.occurred_at, 1, 7)
        ORDER BY month ASC
        """,
        (user_id, start, end),
    )
    by_month = {row["month"]: row for row in rows}

    items: list[dict[str, Any]] = []
    for index in range(months):
        month_key = shift_month(start_month, index)
        row = by_month.get(month_key)
        month_income = int(row["income"]) if row is not None else 0
        month_expense = int(row["expense"]) if row is not None else 0
        items.append(
            {
                "month": month_key,
                "income": month_income,
                "expense": month_expense,
                "balance": month_income - month_expense,
            }
        )

    return {
        "months": months,
        "start_month": start_month,
        "end_month": end_month,
        "items": items,
    }


@router.get("/annual", summary="年度报告")
def annual_report(
    year: int | None = Query(default=None, ge=1970, le=2999),
    detail_limit: int = Query(default=8, ge=1, le=30),
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """整年汇总：12 个月收支、分类排行、笔数与最大月份。"""

    user_id = str(user["id"])
    target_year = year or int(current_month()[:4])
    start = f"{target_year}-01-01"
    end = f"{target_year + 1}-01-01"

    summary = db.fetchone(
        f"""
        SELECT
            COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount ELSE 0 END), 0)
                AS income,
            COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount ELSE 0 END), 0)
                AS expense,
            COUNT(*) AS transaction_count
        FROM transactions t
        WHERE {_STATS_FILTER}
        """,
        (user_id, start, end),
    )
    income = int(summary["income"]) if summary is not None else 0
    expense = int(summary["expense"]) if summary is not None else 0
    count = int(summary["transaction_count"]) if summary is not None else 0

    month_rows = db.fetchall(
        f"""
        SELECT
            substr(t.occurred_at, 1, 7) AS month,
            COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount ELSE 0 END), 0)
                AS income,
            COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount ELSE 0 END), 0)
                AS expense
        FROM transactions t
        WHERE {_STATS_FILTER}
        GROUP BY substr(t.occurred_at, 1, 7)
        ORDER BY month ASC
        """,
        (user_id, start, end),
    )
    by_month = {row["month"]: row for row in month_rows}

    months: list[dict[str, Any]] = []
    for index in range(12):
        month_key = f"{target_year}-{index + 1:02d}"
        row = by_month.get(month_key)
        month_income = int(row["income"]) if row is not None else 0
        month_expense = int(row["expense"]) if row is not None else 0
        months.append(
            {
                "month": month_key,
                "income": month_income,
                "expense": month_expense,
                "balance": month_income - month_expense,
            }
        )

    expense_items = _category_items(db, user_id, start, end, "expense", expense)
    income_items = _category_items(db, user_id, start, end, "income", income)
    busiest = max(months, key=lambda item: item["expense"]) if months else None

    return {
        "year": target_year,
        "income": income,
        "expense": expense,
        "balance": income - expense,
        "transaction_count": count,
        "monthly_avg_expense": int(round(expense / 12)) if expense else 0,
        "months": months,
        "expense_categories": expense_items[:detail_limit],
        "income_categories": income_items[:detail_limit],
        "top_expense_category": expense_items[0] if expense_items else None,
        "busiest_month": busiest if busiest and busiest["expense"] > 0 else None,
    }
