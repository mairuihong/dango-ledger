"""AA 分账：把一笔消费按参与方拆开，记录每人应承担多少、有没有结清。

口径：
- 一条分账 = 某位参与方「应承担」的金额（分），不是流水本身；
- 同一笔流水的分账合计必须等于流水金额，否则拒绝保存；
- 分账挂在账本上（ledger_id），参与者可以是账本成员（member_id），也可以是临时外部人（只有名字）。
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status

from ...db import Database, now_iso
from ...deps import get_current_user, get_db, get_ledger_id
from ...errors import AppError
from ..._legacy.notify import push_notification
from ..._legacy.schemas import SplitReplace, SplitSettle

router = APIRouter(prefix="/splits", tags=["AA 分账"])

MAX_SPLITS_LIST = 500

_SPLIT_COLUMNS = """
    s.id, s.transaction_id, s.participant, s.member_id, s.amount,
    s.settled_at, s.created_at, s.updated_at,
    t.amount AS tx_amount, t.occurred_at, t.note AS tx_note
"""

_SPLIT_FROM = """
FROM transaction_splits s
JOIN transactions t ON t.id = s.transaction_id AND t.deleted_at IS NULL
"""


def split_public(row: Any) -> dict[str, Any]:
    settled_at = row["settled_at"]
    return {
        "id": row["id"],
        "transaction_id": row["transaction_id"],
        "participant": row["participant"],
        "member_id": row["member_id"] or "",
        "amount": int(row["amount"]),
        "settled": settled_at is not None,
        "settled_at": settled_at,
        "tx_amount": int(row["tx_amount"]),
        "occurred_at": row["occurred_at"],
        "tx_note": row["tx_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch_transaction(
    conn: sqlite3.Connection, ledger_id: str, transaction_id: str
) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT id, type, amount, occurred_at, note
        FROM transactions
        WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
        """,
        (transaction_id, ledger_id),
    ).fetchone()
    if row is None:
        raise AppError("split.tx_not_found", status.HTTP_404_NOT_FOUND, "这笔流水不存在")
    return row


def _fetch_split(conn: sqlite3.Connection, ledger_id: str, split_id: str) -> Any:
    row = conn.execute(
        f"""
        SELECT {_SPLIT_COLUMNS}
        {_SPLIT_FROM}
        WHERE s.id = ? AND s.ledger_id = ? AND s.deleted_at IS NULL
        """,
        (split_id, ledger_id),
    ).fetchone()
    if row is None:
        raise AppError("split.not_found", status.HTTP_404_NOT_FOUND, "这条分账不存在")
    return row


def _list_for_transaction(
    conn: sqlite3.Connection, ledger_id: str, transaction_id: str
) -> list[Any]:
    return conn.execute(
        f"""
        SELECT {_SPLIT_COLUMNS}
        {_SPLIT_FROM}
        WHERE s.transaction_id = ? AND s.ledger_id = ? AND s.deleted_at IS NULL
        ORDER BY s.created_at ASC, s.rowid ASC
        """,
        (transaction_id, ledger_id),
    ).fetchall()


def _member_ids(conn: sqlite3.Connection, ledger_id: str) -> set[str]:
    ids: set[str] = set()
    owner = conn.execute(
        "SELECT owner_id FROM ledgers WHERE id = ? AND deleted_at IS NULL",
        (ledger_id,),
    ).fetchone()
    if owner is not None and owner["owner_id"]:
        ids.add(str(owner["owner_id"]))
    for row in conn.execute(
        "SELECT user_id FROM ledger_members WHERE ledger_id = ? AND deleted_at IS NULL",
        (ledger_id,),
    ).fetchall():
        if row["user_id"]:
            ids.add(str(row["user_id"]))
    return ids


@router.get("", summary="分账流水列表（可按结清状态 / 参与方筛选）")
def list_splits(
    settled: Literal["all", "open", "done"] = Query(default="all"),
    participant: str = Query(default="", max_length=32),
    limit: int = Query(default=100, ge=1, le=MAX_SPLITS_LIST),
    offset: int = Query(default=0, ge=0),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    clauses = ["s.ledger_id = ?", "s.deleted_at IS NULL"]
    params: list[Any] = [ledger_id]
    if settled == "open":
        clauses.append("s.settled_at IS NULL")
    elif settled == "done":
        clauses.append("s.settled_at IS NOT NULL")
    keyword = participant.strip()
    if keyword:
        clauses.append("s.participant LIKE ?")
        params.append(f"%{keyword}%")

    where = " AND ".join(clauses)
    total_row = db.fetchone(
        f"SELECT COUNT(*) AS total FROM transaction_splits s WHERE {where}", tuple(params)
    )
    rows = db.fetchall(
        f"""
        SELECT {_SPLIT_COLUMNS}
        {_SPLIT_FROM}
        WHERE {where}
        ORDER BY s.created_at DESC, s.rowid DESC
        LIMIT ? OFFSET ?
        """,
        tuple(params + [limit, offset]),
    )
    return {
        "items": [split_public(row) for row in rows],
        "total": int(total_row["total"]) if total_row is not None else 0,
        "limit": limit,
        "offset": offset,
    }


@router.get("/summary", summary="按参与方汇总未结清金额")
def split_summary(
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    rows = db.fetchall(
        """
        SELECT s.participant AS participant,
               s.member_id AS member_id,
               SUM(CASE WHEN s.settled_at IS NULL THEN s.amount ELSE 0 END) AS open_amount,
               SUM(CASE WHEN s.settled_at IS NULL THEN 0 ELSE s.amount END) AS settled_amount,
               COUNT(*) AS total_count
        FROM transaction_splits s
        WHERE s.ledger_id = ? AND s.deleted_at IS NULL
        GROUP BY s.participant, s.member_id
        ORDER BY open_amount DESC, s.participant ASC
        """,
        (ledger_id,),
    )
    items = [
        {
            "participant": row["participant"],
            "member_id": row["member_id"] or "",
            "open_amount": int(row["open_amount"] or 0),
            "settled_amount": int(row["settled_amount"] or 0),
            "total_count": int(row["total_count"] or 0),
        }
        for row in rows
    ]
    return {
        "items": items,
        "total": len(items),
        "total_open": sum(item["open_amount"] for item in items),
    }


@router.get("/transaction/{transaction_id}", summary="某笔流水的分账明细")
def get_transaction_splits(
    transaction_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    with db.connection() as conn:
        tx = _fetch_transaction(conn, ledger_id, transaction_id)
        rows = _list_for_transaction(conn, ledger_id, transaction_id)
    items = [split_public(row) for row in rows]
    return {
        "transaction_id": transaction_id,
        "tx_amount": int(tx["amount"]),
        "tx_type": tx["type"],
        "items": items,
        "total": len(items),
        "split_total": sum(item["amount"] for item in items),
    }


@router.put("/transaction/{transaction_id}", summary="整体替换某笔流水的分账方案")
def replace_transaction_splits(
    transaction_id: str,
    payload: SplitReplace,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    actor_id = str(user["id"])
    timestamp = now_iso()

    with db.transaction() as conn:
        tx = _fetch_transaction(conn, ledger_id, transaction_id)
        if tx["type"] != "expense":
            raise AppError(
                "split.tx_type_invalid",
                status.HTTP_409_CONFLICT,
                "只有支出可以分账",
            )

        existing = _list_for_transaction(conn, ledger_id, transaction_id)
        if any(row["settled_at"] is not None for row in existing):
            raise AppError(
                "split.locked",
                status.HTTP_409_CONFLICT,
                "已有参与方结清，不能再改分账",
            )

        items = payload.items
        if not items:
            conn.execute(
                "DELETE FROM transaction_splits WHERE transaction_id = ? AND ledger_id = ?",
                (transaction_id, ledger_id),
            )
            return {
                "transaction_id": transaction_id,
                "tx_amount": int(tx["amount"]),
                "tx_type": tx["type"],
                "items": [],
                "total": 0,
                "split_total": 0,
            }

        seen_names: set[str] = set()
        seen_members: set[str] = set()
        for item in items:
            key = item.participant.casefold()
            if key in seen_names:
                raise AppError(
                    "split.duplicate_participant",
                    status.HTTP_409_CONFLICT,
                    "参与方不能重复",
                    {"participant": item.participant},
                )
            seen_names.add(key)
            if item.member_id:
                if item.member_id in seen_members:
                    raise AppError(
                        "split.duplicate_participant",
                        status.HTTP_409_CONFLICT,
                        "参与方不能重复",
                        {"participant": item.participant},
                    )
                seen_members.add(item.member_id)

        members = _member_ids(conn, ledger_id)
        for item in items:
            if item.member_id and item.member_id not in members:
                raise AppError(
                    "split.member_not_found",
                    status.HTTP_404_NOT_FOUND,
                    "该成员不在当前账本里",
                    {"participant": item.participant},
                )

        total_amount = sum(int(item.amount) for item in items)
        expected = int(tx["amount"])
        if total_amount != expected:
            raise AppError(
                "split.amount_mismatch",
                status.HTTP_409_CONFLICT,
                "分账合计与流水金额不一致",
                {"expected": expected, "actual": total_amount},
            )

        conn.execute(
            "DELETE FROM transaction_splits WHERE transaction_id = ? AND ledger_id = ?",
            (transaction_id, ledger_id),
        )
        for item in items:
            conn.execute(
                """
                INSERT INTO transaction_splits (
                    id, user_id, ledger_id, transaction_id, participant, member_id,
                    amount, settled_at, created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, NULL)
                """,
                (
                    str(uuid.uuid4()),
                    actor_id,
                    ledger_id,
                    transaction_id,
                    item.participant,
                    item.member_id,
                    int(item.amount),
                    timestamp,
                    timestamp,
                ),
            )
        rows = _list_for_transaction(conn, ledger_id, transaction_id)

    result = [split_public(row) for row in rows]
    return {
        "transaction_id": transaction_id,
        "tx_amount": int(tx["amount"]),
        "tx_type": tx["type"],
        "items": result,
        "total": len(result),
        "split_total": sum(item["amount"] for item in result),
    }


@router.post("/{split_id}/settle", summary="标记结清 / 撤销结清")
def settle_split(
    split_id: str,
    payload: SplitSettle | None = None,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    actor_id = str(user["id"])
    settled = True if payload is None else payload.settled
    timestamp = now_iso()

    with db.transaction() as conn:
        row = _fetch_split(conn, ledger_id, split_id)
        new_value = timestamp if settled else None
        conn.execute(
            "UPDATE transaction_splits SET settled_at = ?, updated_at = ? WHERE id = ?",
            (new_value, timestamp, split_id),
        )
        if settled and row["member_id"] and str(row["member_id"]) != actor_id:
            push_notification(
                conn,
                user_id=str(row["member_id"]),
                ledger_id=ledger_id,
                kind="split.settled",
                title="分账已结清",
                body=f"{row['participant']} 的 {int(row['amount'])} 分已结清",
                payload={
                    "split_id": split_id,
                    "transaction_id": row["transaction_id"],
                    "amount": int(row["amount"]),
                    "participant": row["participant"],
                },
                timestamp=timestamp,
            )
        fresh = conn.execute(
            f"""
            SELECT {_SPLIT_COLUMNS}
            {_SPLIT_FROM}
            WHERE s.id = ? AND s.ledger_id = ?
            """,
            (split_id, ledger_id),
        ).fetchone()

    return split_public(fresh)


@router.delete("/{split_id}", summary="删除一条分账")
def delete_split(
    split_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    timestamp = now_iso()
    with db.transaction() as conn:
        _fetch_split(conn, ledger_id, split_id)
        conn.execute(
            "UPDATE transaction_splits SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (timestamp, timestamp, split_id),
        )
    return {"deleted": True, "id": split_id}
