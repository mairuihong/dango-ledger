"""借入借出（应收应付）：只记债权债务本身，结算金额不自动进流水。

用户真正掏钱/收钱时仍去记账页记一笔，这样余额与账本口径不被隐式改动。
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status

from ...db import Database, local_now_iso, now_iso
from ...deps import get_current_user, get_db, get_ledger_id
from ...errors import AppError
from ..._legacy.notify import push_ledger_notification
from ..._legacy.schemas import DebtCreate, DebtPatch, DebtSettlement

router = APIRouter(prefix="/debts", tags=["借入借出"])

MAX_DEBTS = 500

_DEBT_COLUMNS = """
    d.id, d.direction, d.counterparty, d.principal, d.settled_amount,
    d.account_id, d.occurred_at, d.due_date, d.note,
    d.created_at, d.updated_at,
    a.name AS account_name
"""

_DEBT_FROM = """
FROM debts d
LEFT JOIN accounts a ON a.id = d.account_id AND a.user_id = d.user_id
"""


def _today() -> date:
    return date.today()


def debt_public(row: Any) -> dict[str, Any]:
    principal = int(row["principal"])
    settled = int(row["settled_amount"])
    remaining = max(0, principal - settled)
    due_date = row["due_date"]
    days_left: int | None = None
    if due_date:
        try:
            days_left = (date.fromisoformat(str(due_date)) - _today()).days
        except ValueError:
            days_left = None

    if remaining <= 0:
        state = "settled"
    elif days_left is not None and days_left < 0:
        state = "overdue"
    else:
        state = "open"

    return {
        "id": row["id"],
        "direction": row["direction"],
        "counterparty": row["counterparty"],
        "principal": principal,
        "settled_amount": settled,
        "remaining": remaining,
        "status": state,
        "days_left": days_left,
        "account_id": row["account_id"],
        "account_name": row["account_name"],
        "occurred_at": row["occurred_at"],
        "due_date": due_date,
        "note": row["note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch_debt(db: Database, user_id: str, debt_id: str) -> dict[str, Any]:
    row = db.fetchone(
        f"""
        SELECT {_DEBT_COLUMNS}
        {_DEBT_FROM}
        WHERE d.id = ? AND d.ledger_id = ? AND d.deleted_at IS NULL
        """,
        (debt_id, user_id),
    )
    if row is None:
        raise AppError("debt.not_found", status.HTTP_404_NOT_FOUND, "这条借还记录不存在")
    return debt_public(row)


@router.get("", summary="借还列表（可按方向 / 状态筛选）")
def list_debts(
    direction: Literal["all", "lending", "borrowing"] = Query(default="all"),
    status_filter: str = Query(default="all", alias="status"),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    clauses = ["d.ledger_id = ?", "d.deleted_at IS NULL"]
    params: list[Any] = [user_id]
    if direction in ("lending", "borrowing"):
        clauses.append("d.direction = ?")
        params.append(direction)

    rows = db.fetchall(
        f"""
        SELECT {_DEBT_COLUMNS}
        {_DEBT_FROM}
        WHERE {" AND ".join(clauses)}
        ORDER BY CASE WHEN d.due_date IS NULL THEN 1 ELSE 0 END,
                 d.due_date ASC, d.occurred_at DESC
        """,
        params,
    )
    items = [debt_public(row) for row in rows]
    if status_filter in ("open", "settled", "overdue"):
        items = [item for item in items if item["status"] == status_filter]

    # 逾期提醒是惰性的：打开列表时才落通知，不额外养一个定时任务
    overdue = [item for item in items if item["status"] == "overdue"]
    if overdue:
        timestamp = now_iso()
        with db.transaction() as conn:
            for item in overdue:
                push_ledger_notification(
                    conn,
                    ledger_id=ledger_id,
                    kind="debt.overdue",
                    title="借还有一笔已逾期",
                    body=f"{item['counterparty']} 的 {item['remaining']} 分已逾期",
                    payload={
                        "debt_id": item["id"],
                        "direction": item["direction"],
                        "counterparty": item["counterparty"],
                        "remaining": item["remaining"],
                        "due_date": item["due_date"],
                    },
                    timestamp=timestamp,
                    dedupe_key=f"debt.overdue:{item['id']}:{item['due_date']}",
                )

    receivable = sum(item["remaining"] for item in items if item["direction"] == "lending")
    payable = sum(item["remaining"] for item in items if item["direction"] == "borrowing")
    return {
        "items": items,
        "total": len(items),
        "receivable": receivable,
        "payable": payable,
    }


@router.post("", summary="新增一笔借出 / 借入")
def create_debt(
    payload: DebtCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    debt_id = str(uuid.uuid4())
    timestamp = now_iso()
    occurred_at = payload.occurred_at or local_now_iso()

    with db.transaction() as conn:
        count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM debts WHERE ledger_id = ? AND deleted_at IS NULL",
            (user_id,),
        ).fetchone()["cnt"]
        if int(count) >= MAX_DEBTS:
            raise AppError(
                "debt.limit", status.HTTP_400_BAD_REQUEST, f"借还记录最多 {MAX_DEBTS} 条"
            )
        if payload.account_id:
            account = conn.execute(
                """
                SELECT id FROM accounts
                WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
                """,
                (payload.account_id, user_id),
            ).fetchone()
            if account is None:
                raise AppError("account.not_found", status.HTTP_404_NOT_FOUND, "账户不存在")

        conn.execute(
            """
            INSERT INTO debts (
                id, user_id, ledger_id, direction, counterparty, principal, settled_amount,
                account_id, occurred_at, due_date, note,
                created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                debt_id,
                user_id,
                user_id,
                payload.direction,
                payload.counterparty,
                payload.principal,
                payload.account_id,
                occurred_at,
                payload.due_date,
                payload.note,
                timestamp,
                timestamp,
            ),
        )

    return _fetch_debt(db, user_id, debt_id)


@router.put("/{debt_id}", summary="修改借还记录")
def update_debt(
    debt_id: str,
    payload: DebtPatch,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    fields = payload.model_dump(exclude_unset=True)

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id, principal, settled_amount FROM debts
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (debt_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("debt.not_found", status.HTTP_404_NOT_FOUND, "这条借还记录不存在")

        if fields.get("principal") is not None and int(fields["principal"]) < int(
            row["settled_amount"]
        ):
            raise AppError(
                "debt.principal_too_small",
                status.HTTP_400_BAD_REQUEST,
                "本金不能小于已经结算的金额",
            )

        updates: list[str] = []
        params: list[Any] = []
        for column in (
            "counterparty",
            "principal",
            "account_id",
            "occurred_at",
            "due_date",
            "note",
        ):
            if column in fields:
                updates.append(f"{column} = ?")
                params.append(fields[column])
        if not updates:
            return _fetch_debt(db, user_id, debt_id)
        updates.append("updated_at = ?")
        params.append(now_iso())
        params.extend([debt_id, user_id])
        conn.execute(
            f"UPDATE debts SET {', '.join(updates)} "
            "WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL",
            params,
        )

    return _fetch_debt(db, user_id, debt_id)


@router.post("/{debt_id}/settlements", summary="还款 / 收回一笔（累计已结算金额）")
def settle_debt(
    debt_id: str,
    payload: DebtSettlement,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id, principal, settled_amount FROM debts
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (debt_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("debt.not_found", status.HTTP_404_NOT_FOUND, "这条借还记录不存在")

        principal = int(row["principal"])
        settled = int(row["settled_amount"])
        remaining = max(0, principal - settled)
        if payload.amount > remaining:
            raise AppError(
                "debt.over_settle",
                status.HTTP_400_BAD_REQUEST,
                "结算金额超过剩余未还金额",
            )
        conn.execute(
            "UPDATE debts SET settled_amount = ?, updated_at = ? WHERE id = ? AND ledger_id = ?",
            (settled + payload.amount, timestamp, debt_id, user_id),
        )

    return _fetch_debt(db, user_id, debt_id)


@router.delete("/{debt_id}", summary="删除借还记录（墓碑）")
def delete_debt(
    debt_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id FROM debts
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (debt_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("debt.not_found", status.HTTP_404_NOT_FOUND, "这条借还记录不存在")
        conn.execute(
            "UPDATE debts SET deleted_at = ?, updated_at = ? WHERE id = ? AND ledger_id = ?",
            (timestamp, timestamp, debt_id, user_id),
        )
    return {"ok": True, "id": debt_id}
