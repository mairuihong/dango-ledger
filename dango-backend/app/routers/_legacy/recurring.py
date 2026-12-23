"""周期账单：规则 CRUD + 按月幂等补齐流水。

补齐逻辑在 app/recurring_service.py：接口 POST /recurring/apply 主动触发，
后台调度（main.py 的 lifespan 协程）也会定时跑，指纹 recur:<rule_id>:<month>
保证重复调用不会重复记账。
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from fastapi import APIRouter, Depends, status

from ...db import Database, current_month, now_iso
from ...deps import get_current_user, get_db, get_ledger_id
from ...errors import AppError
from ..._legacy.recurring_service import apply_for_user
from ..._legacy.schemas import RecurringApplyRequest, RecurringCreate, RecurringPatch

router = APIRouter(prefix="/recurring", tags=["周期账单"])

_RULE_COLUMNS = """
    r.id, r.name, r.type, r.amount, r.account_id, r.category_id, r.note,
    r.frequency, r.day_of_month, r.start_month, r.end_month, r.last_run_month,
    r.created_at, r.updated_at,
    a.name AS account_name,
    c.name AS category_name,
    c.i18n_key AS category_i18n_key
"""

_RULE_FROM = """
FROM recurring_rules r
LEFT JOIN accounts a ON a.id = r.account_id
LEFT JOIN categories c
       ON c.id = r.category_id
      AND (c.user_id = r.user_id OR c.user_id = '__system__')
"""


def _rule_public(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "type": row["type"],
        "amount": row["amount"],
        "account_id": row["account_id"],
        "account_name": row["account_name"],
        "category_id": row["category_id"],
        "category_name": row["category_name"],
        "category_i18n_key": row["category_i18n_key"] or "",
        "note": row["note"],
        "frequency": row["frequency"],
        "day_of_month": row["day_of_month"],
        "start_month": row["start_month"],
        "end_month": row["end_month"],
        "last_run_month": row["last_run_month"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch_rule(db: Database, user_id: str, rule_id: str) -> dict[str, Any]:
    row = db.fetchone(
        f"""
        SELECT {_RULE_COLUMNS}
        {_RULE_FROM}
        WHERE r.id = ? AND r.ledger_id = ? AND r.deleted_at IS NULL
        """,
        (rule_id, user_id),
    )
    if row is None:
        raise AppError("recurring.not_found", status.HTTP_404_NOT_FOUND, "周期规则不存在")
    return _rule_public(row)


def _validate_refs(
    conn: sqlite3.Connection, user_id: str, account_id: str | None, category_id: str | None
) -> None:
    if account_id:
        row = conn.execute(
            "SELECT id FROM accounts WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL",
            (account_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("recurring.account_not_found", status.HTTP_404_NOT_FOUND, "账户不存在")
    if category_id:
        row = conn.execute(
            """
            SELECT id FROM categories
            WHERE id = ? AND deleted_at IS NULL AND (ledger_id = ? OR user_id = '__system__')
            """,
            (category_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("recurring.category_not_found", status.HTTP_404_NOT_FOUND, "分类不存在")


@router.get("", summary="周期规则列表")
def list_rules(
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    rows = db.fetchall(
        f"""
        SELECT {_RULE_COLUMNS}
        {_RULE_FROM}
        WHERE r.ledger_id = ? AND r.deleted_at IS NULL
        ORDER BY r.start_month DESC, r.created_at DESC
        """,
        (user_id,),
    )
    return {"items": [_rule_public(row) for row in rows]}


@router.post("", summary="新建周期规则")
def create_rule(
    payload: RecurringCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    actor_id = str(user["id"])
    if payload.end_month and payload.end_month < payload.start_month:
        raise AppError(
            "recurring.end_month_invalid",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "结束月份不能早于开始月份",
        )
    rule_id = str(uuid.uuid4())
    timestamp = now_iso()
    with db.transaction() as conn:
        _validate_refs(conn, user_id, payload.account_id, payload.category_id)
        conn.execute(
            """
            INSERT INTO recurring_rules (
                id, user_id, ledger_id, name, type, amount, account_id, to_account_id,
                category_id, note, frequency, day_of_month, start_month, end_month,
                last_run_month, created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, NULL, ?, ?, NULL)
            """,
            (
                rule_id,
                actor_id,
                user_id,
                payload.name,
                payload.type,
                payload.amount,
                payload.account_id,
                payload.category_id,
                payload.note,
                payload.frequency,
                payload.day_of_month,
                payload.start_month,
                payload.end_month,
                timestamp,
                timestamp,
            ),
        )
    return _fetch_rule(db, user_id, rule_id)


@router.put("/{rule_id}", summary="修改周期规则")
def update_rule(
    rule_id: str,
    payload: RecurringPatch,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    fields = payload.model_dump(exclude_unset=True)
    timestamp = now_iso()
    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT * FROM recurring_rules
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (rule_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("recurring.not_found", status.HTTP_404_NOT_FOUND, "周期规则不存在")
        if "category_id" in fields:
            _validate_refs(conn, user_id, None, fields["category_id"])
        assignments: list[str] = []
        params: list[Any] = []
        if "amount" in fields and fields["amount"] is not None:
            assignments.append("amount = ?")
            params.append(int(fields["amount"]))
        if "name" in fields and fields["name"] is not None:
            assignments.append("name = ?")
            params.append(fields["name"])
        if "category_id" in fields:
            assignments.append("category_id = ?")
            params.append(fields["category_id"])
        if "note" in fields and fields["note"] is not None:
            assignments.append("note = ?")
            params.append(fields["note"])
        if "day_of_month" in fields and fields["day_of_month"] is not None:
            assignments.append("day_of_month = ?")
            params.append(int(fields["day_of_month"]))
        if "end_month" in fields:
            assignments.append("end_month = ?")
            params.append(fields["end_month"])
        if "active" in fields and fields["active"] is not None:
            assignments.append("deleted_at = ?")
            params.append(None if fields["active"] else timestamp)
        assignments.append("updated_at = ?")
        params.append(timestamp)
        params.extend([rule_id, user_id])
        conn.execute(
            f"UPDATE recurring_rules SET {', '.join(assignments)} WHERE id = ? AND ledger_id = ?",
            params,
        )
    return _fetch_rule(db, user_id, rule_id)


@router.delete("/{rule_id}", summary="停用周期规则（墓碑）")
def delete_rule(
    rule_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    with db.transaction() as conn:
        cursor = conn.execute(
            """
            UPDATE recurring_rules
            SET deleted_at = ?, updated_at = ?
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (timestamp, timestamp, rule_id, user_id),
        )
        if cursor.rowcount == 0:
            raise AppError("recurring.not_found", status.HTTP_404_NOT_FOUND, "周期规则不存在")
    return {"ok": True, "id": rule_id}


@router.post("/apply", summary="补齐到指定月份（幂等）")
def apply_rules(
    payload: RecurringApplyRequest | None = None,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    target = (payload.until_month if payload else None) or current_month()
    with db.transaction() as conn:
        return apply_for_user(conn, user_id, target)
