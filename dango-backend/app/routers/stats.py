"""统计接口：月度概览、分类占比、每日趋势、近 N 月趋势、年度报告、多维度汇总。

口径：只统计 type in ('income', 'expense') 且 deleted_at is null 的流水；
转账（transfer / transfer_in）不计入收入或支出。
"""

from __future__ import annotations

import calendar
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query

from ..db import Database, current_month, month_range, shift_month
from ..deps import get_current_user, get_db, get_ledger_id
from ..schemas import MONTH_PATTERN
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
) -> list[dict[str, Any]]:
    """按分类汇总某一收支方向，返回前端图表直接可用的结构。"""

    # 二级分类按父分类汇总：报表和图表的粒度保持在一级分类，
    # 记账时选「奶茶」仍然归到「餐饮」那一栏。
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
        "items": _category_items(db, user_id, start, end, kind, total),
    }


# 维度汇总：把同一段区间内的流水按账户 / 标签 / 周 / 星期几之类的口径拆开。
# 不同维度的「占比」基数算得不一样：账户维度不会重复计（一笔流水只有一账户，未绑定单独一栏），
# 标签维度一笔流水挂多个标签时会各计一次，所以总额可能大于区间支出总额，前端只拿它排序与占比。
_DIMENSION_SQL: dict[str, str] = {
    "account": """
        SELECT COALESCE(a.id, 'unbound') AS key,
               COALESCE(a.name, '') AS label,
               SUM(t.amount) AS amount,
               COUNT(*) AS count
        FROM transactions t
        LEFT JOIN accounts a ON a.id = t.account_id
        WHERE {filters} AND t.type = ?
        GROUP BY COALESCE(a.id, 'unbound')
        ORDER BY amount DESC
    """,
    "tag": """
        SELECT tt.tag AS key,
               tt.tag AS label,
               SUM(t.amount) AS amount,
               COUNT(*) AS count
        FROM transactions t
        JOIN transaction_tags tt
          ON tt.transaction_id = t.id AND tt.user_id = t.user_id
        WHERE {filters} AND t.type = ?
        GROUP BY tt.tag
        ORDER BY amount DESC
    """,
    "week": """
        SELECT strftime('%W', t.occurred_at) AS key,
               strftime('%W', t.occurred_at) AS label,
               SUM(t.amount) AS amount,
               COUNT(*) AS count
        FROM transactions t
        WHERE {filters} AND t.type = ?
        GROUP BY key
        ORDER BY key ASC
    """,
    "weekday": """
        SELECT strftime('%w', t.occurred_at) AS key,
               strftime('%w', t.occurred_at) AS label,
               SUM(t.amount) AS amount,
               COUNT(*) AS count
        FROM transactions t
        WHERE {filters} AND t.type = ?
        GROUP BY key
        ORDER BY key ASC
    """,
}


@router.get("/dimensions", summary="按账户 / 标签 / 周 / 星期几拆解收支")
def dimension_breakdown(
    dimension: Literal["account", "tag", "week", "weekday"] = Query(default="account"),
    kind: Literal["expense", "income"] = Query(default="expense"),
    month: str | None = Query(default=None, pattern=MONTH_PATTERN),
    months: int | None = Query(default=None, ge=1, le=36),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """维度汇总：默认按当月，传 months=N 会覆盖 month，取最近 N 个月。"""

    user_id = ledger_id
    if months:
        end_month = current_month()
        start_month = shift_month(end_month, -(months - 1))
        start = f"{start_month}-01"
        end = f"{shift_month(end_month, 1)}-01"
        label = f"{start_month}~{end_month}"
    else:
        target_month = month or current_month()
        start, end = month_range(target_month)
        label = target_month

    filters = """t.ledger_id = ? AND t.deleted_at IS NULL
        AND t.type IN ('income', 'expense')
        AND t.occurred_at >= ? AND t.occurred_at < ?"""
    rows = db.fetchall(
        _DIMENSION_SQL[dimension].format(filters=filters),
        (user_id, start, end, kind),
    )

    total = sum(int(row["amount"]) for row in rows)
    items: list[dict[str, Any]] = []
    for row in rows:
        amount = int(row["amount"])
        key = str(row["key"] or "")
        raw_label = str(row["label"] or "")
        i18n_key = "unbound_account" if dimension == "account" and key == "unbound" else ""
        items.append(
            {
                "key": key,
                "label": "" if i18n_key else (raw_label or key),
                "i18n_key": i18n_key,
                "amount": amount,
                "percent": round(amount * 100 / total, 2) if total > 0 else 0.0,
                "count": int(row["count"]),
            }
        )
    return {
        "dimension": dimension,
        "kind": kind,
        "range": label,
        "total": total,
        "items": items,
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


@router.get("/annual", summary="年度报告")
def annual_report(
    year: int | None = Query(default=None, ge=1970, le=2999),
    detail_limit: int = Query(default=8, ge=1, le=30),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """整年汇总：12 个月收支、分类排行、笔数与最大月份。"""

    user_id = ledger_id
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
