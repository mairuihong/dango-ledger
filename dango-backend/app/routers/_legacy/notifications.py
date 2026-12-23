"""通知中心：读取、标记已读、删除。

写入口在 app/notify.py（预算超支、债务逾期、目标达成、成员加入、分账结清都会落一条），
这里只负责把记录交给客户端。文案由前端按 kind + payload 渲染，title/body 只是中文兜底。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Query, status

from ...db import Database, now_iso
from ...deps import get_current_user, get_db
from ...errors import AppError

router = APIRouter(prefix="/notifications", tags=["通知中心"])

MAX_PAGE_SIZE = 50


def notification_public(row: Any) -> dict[str, Any]:
    """把一行通知转成接口结构；payload 解成对象，坏数据退化成空对象。"""

    try:
        payload = json.loads(row["payload"] or "{}")
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    read_at = row["read_at"]
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "payload": payload,
        "read": read_at is not None,
        "read_at": read_at,
        "ledger_id": row["ledger_id"],
        "created_at": row["created_at"],
    }


def _unread_count(db: Database, user_id: str) -> int:
    total = db.scalar(
        """
        SELECT COUNT(*) AS total FROM notifications
        WHERE user_id = ? AND read_at IS NULL AND deleted_at IS NULL
        """,
        (user_id,),
    )
    return int(total or 0)


def _fetch_note(db: Database, user_id: str, note_id: str) -> Any:
    row = db.fetchone(
        """
        SELECT id, user_id, ledger_id, kind, title, body, payload, read_at, created_at
        FROM notifications
        WHERE id = ? AND user_id = ? AND deleted_at IS NULL
        """,
        (note_id, user_id),
    )
    if row is None:
        raise AppError("notification.not_found", status.HTTP_404_NOT_FOUND, "通知不存在")
    return row


@router.get("/unread", summary="未读数（底栏红点用）")
def unread_count(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    return {"unread": _unread_count(db, str(user["id"]))}


@router.post("/read-all", summary="全部标记已读")
def read_all(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    timestamp = now_iso()
    with db.transaction() as conn:
        cursor = conn.execute(
            """
            UPDATE notifications SET read_at = ?
            WHERE user_id = ? AND read_at IS NULL AND deleted_at IS NULL
            """,
            (timestamp, str(user["id"])),
        )
        updated = cursor.rowcount
    return {"updated": int(updated or 0), "unread": 0}


@router.get("", summary="通知列表（默认最新在前）")
def list_notifications(
    unread_only: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=MAX_PAGE_SIZE),
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    clauses = ["user_id = ?", "deleted_at IS NULL"]
    params: list[Any] = [user_id]
    if unread_only:
        clauses.append("read_at IS NULL")
    where = " AND ".join(clauses)
    total = int(
        db.scalar(f"SELECT COUNT(*) AS total FROM notifications WHERE {where}", tuple(params)) or 0
    )
    rows = db.fetchall(
        f"""
        SELECT id, ledger_id, kind, title, body, payload, read_at, created_at
        FROM notifications
        WHERE {where}
        ORDER BY created_at DESC, rowid DESC
        LIMIT ? OFFSET ?
        """,
        (*params, page_size, (page - 1) * page_size),
    )
    return {
        "items": [notification_public(row) for row in rows],
        "total": total,
        "unread": _unread_count(db, user_id),
        "page": page,
        "page_size": page_size,
        "has_more": page * page_size < total,
    }


@router.post("/{note_id}/read", summary="标记单条已读 / 未读")
def mark_read(
    note_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    with db.transaction() as conn:
        row = _fetch_note_conn(conn, user_id, note_id)
        timestamp = now_iso()
        conn.execute(
            "UPDATE notifications SET read_at = ? WHERE id = ?",
            (None if row["read_at"] is not None else timestamp, note_id),
        )
    return {"id": note_id, "read": row["read_at"] is None, "unread": _unread_count(db, user_id)}


def _fetch_note_conn(conn: Any, user_id: str, note_id: str) -> Any:
    row = conn.execute(
        """
        SELECT id, read_at FROM notifications
        WHERE id = ? AND user_id = ? AND deleted_at IS NULL
        """,
        (note_id, user_id),
    ).fetchone()
    if row is None:
        raise AppError("notification.not_found", status.HTTP_404_NOT_FOUND, "通知不存在")
    return row


@router.delete("/{note_id}", summary="删除一条通知（墓碑）")
def delete_notification(
    note_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    with db.transaction() as conn:
        _fetch_note_conn(conn, user_id, note_id)
        conn.execute(
            "UPDATE notifications SET deleted_at = ? WHERE id = ?",
            (now_iso(), note_id),
        )
    return {"deleted": True, "unread": _unread_count(db, user_id)}
