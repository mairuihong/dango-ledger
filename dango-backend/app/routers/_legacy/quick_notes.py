"""常用备注接口。

记账时写过的备注会自动进这里（use_count 累加），记账页把它当 chips 直接选；
也可以手动新增、删除。删除是墓碑，删掉的备注不会再被自动积累「复活」。
"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, field_validator

from ...db import Database, now_iso
from ...deps import get_current_user, get_db, get_ledger_id
from ...errors import AppError

router = APIRouter(prefix="/quick-notes", tags=["常用备注"])

# 一次记账写下的备注如果长于这个长度，就不适合当 chips
MAX_QUICK_NOTE_LENGTH = 100
MAX_QUICK_NOTES = 30
# 置顶备注最多这么多个，避免整页都是置顶
MAX_PINNED_NOTES = 5


class QuickNotePin(BaseModel):
    pinned: bool = True


class QuickNoteCreate(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_QUICK_NOTE_LENGTH)

    @field_validator("text")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("备注不能为空")
        return cleaned


def _public(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "text": row["text"],
        "use_count": int(row["use_count"]),
        "pinned": int(row["pinned"] or 0) == 1,
        "created_at": row["created_at"],
    }


def remember_note(
    conn: sqlite3.Connection, user_id: str, ledger_id: str, text: str, timestamp: str
) -> None:
    """记账成功后积累常用备注。

    - 已有有效行：use_count + 1；
    - 只有墓碑行（用户手动删过）：不动，尊重用户的删除；
    - 都没有：插入一条。
    """

    cleaned = " ".join(text.split())[:MAX_QUICK_NOTE_LENGTH]
    if not cleaned:
        return
    tombstone = conn.execute(
        """
        SELECT id FROM quick_notes
        WHERE ledger_id = ? AND text = ? AND deleted_at IS NOT NULL
        LIMIT 1
        """,
        (ledger_id, cleaned),
    ).fetchone()
    if tombstone is not None:
        return
    updated = conn.execute(
        """
        UPDATE quick_notes
        SET use_count = use_count + 1, updated_at = ?
        WHERE ledger_id = ? AND text = ? AND deleted_at IS NULL
        """,
        (timestamp, ledger_id, cleaned),
    )
    if updated.rowcount:
        return
    conn.execute(
        """
        INSERT INTO quick_notes (
            id, user_id, ledger_id, text, use_count, sort, created_at, updated_at, deleted_at
        ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, NULL)
        """,
        (str(uuid.uuid4()), user_id, ledger_id, cleaned, 0, timestamp, timestamp),
    )


@router.get("", summary="常用备注列表（用得多的在前）")
def list_quick_notes(
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    # 置顶的始终在前；其余按最近使用排序（每次记账命中都会刷新 updated_at），
    # 记账页只有一行胶囊，靠前的必须是最可能被再点一次的那条。
    # 同一秒内新增的多条备注时间戳相同，用 rowid 兜底，避免返回顺序漂移。
    # 兜底方向必须与 updated_at DESC 一致（都是新的在前），否则同一秒内新增的两条
    # 会按旧的在前面返回，接入时间粒度一变就表现为顺序漂移。
    rows = db.fetchall(
        """
        SELECT id, text, use_count, pinned, created_at
        FROM quick_notes
        WHERE ledger_id = ? AND deleted_at IS NULL
        ORDER BY pinned DESC, updated_at DESC, rowid DESC
        LIMIT ?
        """,
        (user_id, MAX_QUICK_NOTES),
    )
    return {"items": [_public(row) for row in rows]}


@router.post("", summary="新增常用备注")
def create_quick_note(
    payload: QuickNoteCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    actor_id = str(user["id"])
    timestamp = now_iso()

    with db.transaction() as conn:
        existing = conn.execute(
            """
            SELECT id, text, use_count, created_at, deleted_at
            FROM quick_notes
            WHERE ledger_id = ? AND text = ?
            """,
            (user_id, payload.text),
        ).fetchone()
        if existing is not None:
            if existing["deleted_at"] is not None:
                # 用户又主动加回来了，就把墓碑复活
                conn.execute(
                    """
                    UPDATE quick_notes
                    SET deleted_at = NULL, use_count = 1, pinned = 0, updated_at = ?
                    WHERE id = ?
                    """,
                    (timestamp, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    UPDATE quick_notes
                    SET use_count = use_count + 1, updated_at = ?
                    WHERE id = ?
                    """,
                    (timestamp, existing["id"]),
                )
            row = conn.execute(
                """
                SELECT id, text, use_count, pinned, created_at
                FROM quick_notes
                WHERE id = ?
                """,
                (existing["id"],),
            ).fetchone()
            assert row is not None
            return _public(row)

        note_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO quick_notes (
                id, user_id, ledger_id, text, use_count, sort, created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, 1, 0, ?, ?, NULL)
            """,
            (note_id, actor_id, user_id, payload.text, timestamp, timestamp),
        )
        row = conn.execute(
            """
            SELECT id, text, use_count, pinned, created_at
            FROM quick_notes
            WHERE id = ?
            """,
            (note_id,),
        ).fetchone()

    assert row is not None
    return _public(row)


@router.patch("/{note_id}/pin", summary="置顶 / 取消置顶常用备注")
def pin_quick_note(
    note_id: str,
    payload: QuickNotePin,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    pinned = 1 if payload.pinned else 0

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id FROM quick_notes
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (note_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("quick_note.not_found", status.HTTP_404_NOT_FOUND, "常用备注不存在")
        if pinned:
            pinned_count = conn.execute(
                "SELECT COUNT(*) AS n FROM quick_notes WHERE ledger_id = ? AND pinned = 1 AND deleted_at IS NULL",
                (user_id,),
            ).fetchone()
            if pinned_count is not None and int(pinned_count["n"] or 0) >= MAX_PINNED_NOTES:
                raise AppError(
                    "quick_note.pin_limit", status.HTTP_400_BAD_REQUEST, "置顶备注已达上限"
                )
        conn.execute(
            "UPDATE quick_notes SET pinned = ?, updated_at = ? WHERE id = ? AND ledger_id = ?",
            (pinned, timestamp, note_id, user_id),
        )
        full = conn.execute(
            """
            SELECT id, text, use_count, pinned, created_at
            FROM quick_notes
            WHERE id = ?
            """,
            (note_id,),
        ).fetchone()
    assert full is not None
    return _public(full)


@router.put("/{note_id}", summary="重命名常用备注")
def rename_quick_note(
    note_id: str,
    payload: QuickNoteCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id FROM quick_notes
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (note_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("quick_note.not_found", status.HTTP_404_NOT_FOUND, "常用备注不存在")
        # 改名撞上已有备注就不合并不覆盖，交给用户自己决定删哪条。
        duplicate = conn.execute(
            """
            SELECT id FROM quick_notes
            WHERE ledger_id = ? AND text = ? AND deleted_at IS NULL AND id != ?
            """,
            (user_id, payload.text, note_id),
        ).fetchone()
        if duplicate is not None:
            raise AppError("quick_note.duplicate", status.HTTP_409_CONFLICT, "已存在同名常用备注")
        conn.execute(
            "UPDATE quick_notes SET text = ?, updated_at = ? WHERE id = ? AND ledger_id = ?",
            (payload.text, timestamp, note_id, user_id),
        )
        full = conn.execute(
            """
            SELECT id, text, use_count, pinned, created_at
            FROM quick_notes
            WHERE id = ?
            """,
            (note_id,),
        ).fetchone()
    assert full is not None
    return _public(full)


@router.delete("/{note_id}", summary="删除常用备注")
def delete_quick_note(
    note_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id FROM quick_notes
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (note_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("quick_note.not_found", status.HTTP_404_NOT_FOUND, "常用备注不存在")
        conn.execute(
            """
            UPDATE quick_notes
            SET deleted_at = ?, updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (timestamp, timestamp, note_id, user_id),
        )
    return {"ok": True, "id": note_id}
