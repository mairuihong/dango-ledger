"""统计接口：月度概览、分类占比、每日趋势、近 N 月趋势、年度报告、多维度汇总。

口径：只统计 type in ('income', 'expense') 且 deleted_at is null 的流水；
转账（transfer / transfer_in）不计入收入或支出。
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status

from ..db import Database, current_month, month_range, shift_month
from ..deps import get_current_user, get_db, get_ledger_id
from ..errors import AppError
from ..schemas import DATE_PATTERN, MONTH_PATTERN
from .budgets import _carry_in

router = APIRouter(prefix="/stats", tags=["统计"])

_STATS_FILTER = """
    t.ledger_id = ?
    AND t.deleted_at IS NULL
    AND t.type IN ('income', 'expense')
    AND t.occurred_at >= ?
    AND t.occurred_at < ?
"""


def _percent(part: int, total: int) -> int:
    """整数百分比，四舍五入；分母为 0 时返回 0。"""

    if total <= 0:
        return 0
    return int(round(part * 100 / total))


def _change(current: int, previous: int) -> float | None:
    """相对上月的百分比变化；上月没有数据时返回 None。"""

    if previous == 0:
        return None
    return round((current - previous) * 100 / previous, 1)


def _category_items(
    db: Database,
    user_id: str,
    start: str,
    end: str,
    kind: str,
    total: int,
    group: Literal["parent", "sub"] = "parent",
) -> list[dict[str, Any]]:
    """按分类汇总某一收支方向，返回前端图表直接可用的结构。

    group="parent"（默认）把二级分类上卷到一级分类，报表粒度停在「餐饮」「交通」；
    group="sub" 保持记账时选中的具体分类（「奶茶」单独一行），并带上 parent_id，
    前端可以据此再点回大类。
    """

    if group == "sub":
        rows = db.fetchall(
            f"""
            SELECT
                c.id AS category_id,
                c.name AS name,
                c.i18n_key AS i18n_key,
                c.icon AS icon,
                c.color AS color,
                c.parent_id AS parent_id,
                pc.name AS parent_name,
                pc.i18n_key AS parent_i18n_key,
                SUM(t.amount) AS amount,
                COUNT(*) AS count
            FROM transactions t
            LEFT JOIN categories c
                   ON c.id = t.category_id
                  AND (c.user_id = t.user_id OR c.user_id = '__system__')
            LEFT JOIN categories pc
                   ON pc.id = c.parent_id
                  AND pc.deleted_at IS NULL
            WHERE {_STATS_FILTER}
              AND t.type = ?
            GROUP BY t.category_id
            ORDER BY amount DESC, name ASC
            """,
            (user_id, start, end, kind),
        )
        return _build_items(rows, total, with_parent=True)

    rows = db.fetchall(
        f"""
        SELECT
            COALESCE(pc.id, t.category_id) AS category_id,
            COALESCE(pc.name, c.name) AS name,
            COALESCE(pc.i18n_key, c.i18n_key) AS i18n_key,
            COALESCE(pc.icon, c.icon) AS icon,
            COALESCE(pc.color, c.color) AS color,
            SUM(t.amount) AS amount,
            COUNT(*) AS count
        FROM transactions t
        LEFT JOIN categories c
               ON c.id = t.category_id
              AND (c.user_id = t.user_id OR c.user_id = '__system__')
        LEFT JOIN categories pc
               ON pc.id = c.parent_id
              AND pc.deleted_at IS NULL
        WHERE {_STATS_FILTER}
          AND t.type = ?
        GROUP BY COALESCE(pc.id, t.category_id)
        ORDER BY amount DESC, name ASC
        """,
        (user_id, start, end, kind),
    )

    return _build_items(rows, total, with_parent=False)


def _build_items(rows: list[Any], total: int, with_parent: bool) -> list[dict[str, Any]]:
    """把聚合行转成前端直接可渲染的分类条目（含占比与父子信息）。"""

    items: list[dict[str, Any]] = []
    for row in rows:
        amount = int(row["amount"])
        percent = round(amount * 100 / total, 2) if total > 0 else 0.0
        # 没有分类（或分类已删除）的流水归到「未分类」，前端按 uncategorized 翻译
        i18n_key = row["i18n_key"] or ("uncategorized" if row["category_id"] is None else "")
        item: dict[str, Any] = {
            "category_id": row["category_id"],
            "name": row["name"] or "未分类",
            "i18n_key": i18n_key,
            "icon": row["icon"] or "❓",
            "color": row["color"] or "#9E9E9E",
            "amount": amount,
            "percent": percent,
            "count": int(row["count"]),
        }
        if with_parent:
            parent_id = row["parent_id"]
            item["parent_id"] = parent_id
            item["parent_name"] = row["parent_name"] or ""
            item["parent_i18n_key"] = row["parent_i18n_key"] or ""
            item["is_sub"] = parent_id is not None and str(parent_id) != ""
        items.append(item)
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
        SELECT amount, rollover FROM budgets
        WHERE ledger_id = ? AND month = ? AND category_id IS NULL
        """,
        (user_id, month),
    )
    category_rows = db.fetchall(
        """
        SELECT category_id, amount FROM budgets
        WHERE ledger_id = ? AND month = ? AND category_id IS NOT NULL
        """,
        (user_id, month),
    )
    category_budget = {row["category_id"]: int(row["amount"]) for row in category_rows}

    total_budget = int(total_row["amount"]) if total_row is not None else 0
    rollover = bool(int(total_row["rollover"] or 0)) if total_row is not None else False
    carry_in = _carry_in(db, user_id, month)
    total_available = total_budget + carry_in
    total_ratio = round(expense * 100 / total_available, 2) if total_available > 0 else 0.0
    if total_available <= 0:
        alert = "none"
    elif expense > total_available:
        alert = "over"
    elif total_ratio >= 80:
        alert = "near"
    else:
        alert = "ok"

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
        "rollover": rollover,
        "carry_in": carry_in,
        # 可用额度 = 本月预算 + 上月结转；前端显示进度用这个
        "available": total_available,
        "remaining": total_available - expense,
        "ratio": total_ratio,
        "overspent": total_budget > 0 and expense > total_budget,
        "alert": alert,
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
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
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

    # 环比与储蓄率：上月同期同口径，给「这个月花得比上月多还是少」一个直接答案。
    previous_month = shift_month(target_month, -1)
    previous_start, previous_end = month_range(previous_month)
    previous_row = db.fetchone(
        f"""
        SELECT
            COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount ELSE 0 END), 0)
                AS income,
            COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount ELSE 0 END), 0)
                AS expense
        FROM transactions t
        WHERE {_STATS_FILTER}
        """,
        (user_id, previous_start, previous_end),
    )
    previous_income = int(previous_row["income"]) if previous_row is not None else 0
    previous_expense = int(previous_row["expense"]) if previous_row is not None else 0

    today = datetime.now(timezone.utc).date()
    month_year, month_number = (int(part) for part in target_month.split("-"))
    days_in_month = calendar.monthrange(month_year, month_number)[1]
    is_current = (month_year, month_number) == (today.year, today.month)
    elapsed_days = today.day if is_current else days_in_month
    elapsed_days = max(1, min(elapsed_days, days_in_month))

    return {
        "month": target_month,
        "income": income,
        "expense": expense,
        "balance": income - expense,
        "transaction_count": transaction_count,
        "savings_rate": _percent(income - expense, income),
        "previous": {
            "month": previous_month,
            "income": previous_income,
            "expense": previous_expense,
            "balance": previous_income - previous_expense,
        },
        # 相对上月的百分比变化；上月为 0 时给 None，前端显示「—」而不是 100%。
        "expense_change": _change(expense, previous_expense),
        "income_change": _change(income, previous_income),
        # 当月按「已过天数」线性外推；历史月份不预测，直接等于实际值。
        "forecast_expense": (
            int(round(expense / elapsed_days * days_in_month)) if is_current else expense
        ),
        "elapsed_days": elapsed_days,
        "days_in_month": days_in_month,
        "categories": categories,
        "budget": budget,
        "daily": daily,
    }


@router.get("/categories", summary="分类占比（支出 / 收入）")
def category_breakdown(
    month: str | None = Query(default=None, pattern=MONTH_PATTERN),
    kind: Literal["expense", "income"] = Query(default="expense"),
    group: Literal["parent", "sub"] = Query(default="parent"),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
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
        "group": group,
        "items": _category_items(db, user_id, start, end, kind, total, group),
    }


@router.get("/daily", summary="区间每日收支（周 / 月 / 年共用）")
def daily_range(
    start_date: str = Query(pattern=DATE_PATTERN),
    end_date: str = Query(pattern=DATE_PATTERN),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """返回 [start_date, end_date] 闭区间内每一天的收支，缺失的日期补 0。

    日历页的「周 / 月 / 年」三种视图都吃这一个接口，避免前端按视图各写一套聚合。
    """

    user_id = ledger_id
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError as exc:
        raise AppError(
            "stats.date_invalid",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "日期格式必须是 YYYY-MM-DD",
        ) from exc
    if start > end:
        raise AppError(
            "stats.date_range_invalid",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "start_date 不能晚于 end_date",
        )
    if (end - start).days > 366:
        raise AppError(
            "stats.date_range_too_long",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "区间最长一年",
        )

    end_exclusive = (end + timedelta(days=1)).isoformat()
    rows = db.fetchall(
        f"""
        SELECT
            substr(t.occurred_at, 1, 10) AS date,
            COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount ELSE 0 END), 0)
                AS income,
            COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount ELSE 0 END), 0)
                AS expense,
            COUNT(*) AS count
        FROM transactions t
        WHERE {_STATS_FILTER}
        GROUP BY substr(t.occurred_at, 1, 10)
        ORDER BY date ASC
        """,
        (user_id, start_date, end_exclusive),
    )
    by_day = {row["date"]: row for row in rows}

    daily: list[dict[str, Any]] = []
    total_income = 0
    total_expense = 0
    total_count = 0
    cursor = start
    while cursor <= end:
        key = cursor.isoformat()
        row = by_day.get(key)
        day_income = int(row["income"]) if row is not None else 0
        day_expense = int(row["expense"]) if row is not None else 0
        day_count = int(row["count"]) if row is not None else 0
        total_income += day_income
        total_expense += day_expense
        total_count += day_count
        daily.append(
            {
                "date": key,
                "income": day_income,
                "expense": day_expense,
                "balance": day_income - day_expense,
                "count": day_count,
            }
        )
        cursor += timedelta(days=1)

    return {
        "start_date": start_date,
        "end_date": end_date,
        "income": total_income,
        "expense": total_expense,
        "balance": total_income - total_expense,
        "count": total_count,
        "daily": daily,
    }


@router.get("/monthly-trend", summary="近 N 月收支趋势")
def monthly_trend(
    months: int = Query(default=6, ge=1, le=36),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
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
