"""储蓄目标：给「旅行基金」「应急金」这类目标记进度。

存入/取出只动目标进度，不自动建流水；需要联动账户余额时用户自己记一笔。
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, status

from ...db import Database, now_iso
from ...deps import get_current_user, get_db, get_ledger_id
from ...errors import AppError
from ..._legacy.notify import push_ledger_notification
from ..._legacy.schemas import GoalCreate, GoalDeposit, GoalPatch

router = APIRouter(prefix="/goals", tags=["储蓄目标"])

MAX_GOALS = 100


def goal_public(row: Any) -> dict[str, Any]:
    target = int(row["target_amount"])
    saved = int(row["saved_amount"])
    progress = round(saved * 100 / target, 2) if target > 0 else 0.0
    remaining = max(0, target - saved)
    due_date = row["due_date"]
    days_left: int | None = None
    if due_date:
        try:
            days_left = (date.fromisoformat(str(due_date)) - date.today()).days
        except ValueError:
            days_left = None

    if saved >= target:
        state = "achieved"
    elif days_left is not None and days_left < 0:
        state = "overdue"
    else:
        state = "open"

    return {
        "id": row["id"],
        "name": row["name"],
        "target_amount": target,
        "saved_amount": saved,
        "remaining": remaining,
        "progress": progress,
        "status": state,
        "days_left": days_left,
        "account_id": row["account_id"],
        "account_name": row["account_name"],
        "due_date": due_date,
        "note": row["note"],
        "archived": bool(row["archived"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


_GOAL_COLUMNS = """
    g.id, g.name, g.target_amount, g.saved_amount, g.account_id,
    g.due_date, g.note, g.archived, g.created_at, g.updated_at,
    a.name AS account_name
"""

_GOAL_FROM = """
FROM goals g
LEFT JOIN accounts a ON a.id = g.account_id AND a.user_id = g.user_id
"""


def _fetch_goal(db: Database, user_id: str, goal_id: str) -> dict[str, Any]:
    row = db.fetchone(
        f"""
        SELECT {_GOAL_COLUMNS}
        {_GOAL_FROM}
        WHERE g.id = ? AND g.ledger_id = ? AND g.deleted_at IS NULL
        """,
        (goal_id, user_id),
    )
    if row is None:
        raise AppError("goal.not_found", status.HTTP_404_NOT_FOUND, "目标不存在")
    return goal_public(row)


@router.get("", summary="目标列表（默认隐藏已归档）")
def list_goals(
    include_archived: bool = False,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    clauses = ["g.ledger_id = ?", "g.deleted_at IS NULL"]
    if not include_archived:
        clauses.append("g.archived = 0")
    rows = db.fetchall(
        f"""
        SELECT {_GOAL_COLUMNS}
        {_GOAL_FROM}
        WHERE {" AND ".join(clauses)}
        ORDER BY g.archived ASC, g.due_date IS NULL, g.due_date ASC, g.created_at DESC
        """,
        (user_id,),
    )
    items = [goal_public(row) for row in rows]
    return {
        "items": items,
        "total": len(items),
        "target_total": sum(item["target_amount"] for item in items),
        "saved_total": sum(item["saved_amount"] for item in items),
    }


@router.post("", summary="新增储蓄目标")
def create_goal(
    payload: GoalCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    goal_id = str(uuid.uuid4())
    timestamp = now_iso()

    with db.transaction() as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM goals WHERE ledger_id = ? AND deleted_at IS NULL",
            (user_id,),
        ).fetchone()["cnt"]
        if int(count) >= MAX_GOALS:
            raise AppError("goal.limit", status.HTTP_400_BAD_REQUEST, f"目标最多 {MAX_GOALS} 个")
        if payload.account_id:
            account = conn.execute(
                "SELECT id FROM accounts WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL",
                (payload.account_id, user_id),
            ).fetchone()
            if account is None:
                raise AppError("account.not_found", status.HTTP_404_NOT_FOUND, "账户不存在")

        conn.execute(
            """
            INSERT INTO goals (
                id, user_id, ledger_id, name, target_amount, saved_amount, account_id,
                due_date, note, archived, created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, NULL)
            """,
            (
                goal_id,
                user_id,
                user_id,
                payload.name,
                payload.target_amount,
                payload.saved_amount,
                payload.account_id,
                payload.due_date,
                payload.note,
                timestamp,
                timestamp,
            ),
        )

    return _fetch_goal(db, user_id, goal_id)


@router.put("/{goal_id}", summary="修改目标")
def update_goal(
    goal_id: str,
    payload: GoalPatch,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    fields = payload.model_dump(exclude_unset=True)

    with db.transaction() as conn:
        row = conn.execute(
            "SELECT id FROM goals WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL",
            (goal_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("goal.not_found", status.HTTP_404_NOT_FOUND, "目标不存在")

        updates: list[str] = []
        params: list[Any] = []
        for column in ("name", "target_amount", "account_id", "due_date", "note"):
            if column in fields:
                updates.append(f"{column} = ?")
                params.append(fields[column])
        if fields.get("archived") is not None:
            updates.append("archived = ?")
            params.append(1 if fields["archived"] else 0)
        if not updates:
            return _fetch_goal(db, user_id, goal_id)
        updates.append("updated_at = ?")
        params.append(now_iso())
        params.extend([goal_id, user_id])
        conn.execute(
            f"UPDATE goals SET {', '.join(updates)} "
            "WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL",
            params,
        )

    return _fetch_goal(db, user_id, goal_id)


@router.post("/{goal_id}/deposit", summary="存入 / 取出（取出后最低为 0）")
def deposit_goal(
    goal_id: str,
    payload: GoalDeposit,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id, name, saved_amount, target_amount
            FROM goals WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (goal_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("goal.not_found", status.HTTP_404_NOT_FOUND, "目标不存在")
        saved = int(row["saved_amount"])
        target = int(row["target_amount"])
        next_saved = max(0, saved + payload.amount)
        conn.execute(
            "UPDATE goals SET saved_amount = ?, updated_at = ? WHERE id = ? AND ledger_id = ?",
            (next_saved, timestamp, goal_id, user_id),
        )
        if saved < target <= next_saved:
            push_ledger_notification(
                conn,
                ledger_id=user_id,
                kind="goal.achieved",
                title="储蓄目标已达成",
                body=f"「{row['name']}」已经存满 {target} 分",
                payload={
                    "goal_id": goal_id,
                    "name": row["name"],
                    "target_amount": target,
                },
                timestamp=timestamp,
                dedupe_key=f"goal.achieved:{goal_id}",
            )

    return _fetch_goal(db, user_id, goal_id)


@router.delete("/{goal_id}", summary="删除目标（墓碑）")
def delete_goal(
    goal_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT id FROM goals WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL",
            (goal_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("goal.not_found", status.HTTP_404_NOT_FOUND, "目标不存在")
        conn.execute(
            "UPDATE goals SET deleted_at = ?, updated_at = ? WHERE id = ? AND ledger_id = ?",
            (timestamp, timestamp, goal_id, user_id),
        )
    return {"ok": True, "id": goal_id}
