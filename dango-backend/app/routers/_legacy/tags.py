"""标签接口。

三条线：

1. `GET /api/tags`：真实用过的标签（按使用次数排序）+ 预设建议，前端旧逻辑用；
2. `GET /api/tags/library`：用户标签库（预设已灌库，可增删改名），记账页 chips 用；
3. `POST/PATCH/DELETE /api/tags`：维护标签库。

标签库是「候选清单」，账单上的标签存在 transaction_tags 里：删标签只让它从候选消失，
历史账单的标签仍在，改名则把旧名整体迁移到新名。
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
from ..._legacy.seed_tags import SYSTEM_TAGS, ensure_user_tags

router = APIRouter(prefix="/tags", tags=["标签"])

MAX_TAG_LENGTH = 24
MAX_USER_TAGS = 200


class TagCreate(BaseModel):
    tag: str = Field(min_length=1, max_length=MAX_TAG_LENGTH)

    @field_validator("tag")
    @classmethod
    def _clean_tag(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("标签不能为空")
        return cleaned


class TagRename(BaseModel):
    tag: str = Field(min_length=1, max_length=MAX_TAG_LENGTH)

    @field_validator("tag")
    @classmethod
    def _clean_tag(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("标签不能为空")
        return cleaned


def _public(row: Any, count: int = 0) -> dict[str, Any]:
    return {
        "id": row["id"],
        "tag": row["tag"],
        "i18n_key": row["i18n_key"] or "",
        "count": count,
    }


def _ensure_library(conn: sqlite3.Connection, user_id: str, timestamp: str) -> None:
    ensure_user_tags(conn, user_id, timestamp)


def _tag_counts(conn: sqlite3.Connection, user_id: str) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT tt.tag AS tag, COUNT(*) AS count
        FROM transaction_tags tt
        JOIN transactions t ON t.id = tt.transaction_id
        WHERE tt.ledger_id = ? AND t.ledger_id = ? AND t.deleted_at IS NULL
        GROUP BY tt.tag
        """,
        (user_id, user_id),
    ).fetchall()
    return {str(row["tag"]): int(row["count"]) for row in rows}


@router.get("", summary="标签列表（已用标签 + 预设标签）")
def list_tags(
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    rows = db.fetchall(
        """
        SELECT tt.tag AS tag, COUNT(*) AS count
        FROM transaction_tags tt
        JOIN transactions t ON t.id = tt.transaction_id
        WHERE tt.ledger_id = ?
          AND t.ledger_id = ?
          AND t.deleted_at IS NULL
        GROUP BY tt.tag
        ORDER BY count DESC, tag ASC
        """,
        (user_id, user_id),
    )
    return {
        "items": [{"tag": row["tag"], "count": int(row["count"])} for row in rows],
        "presets": [
            {"tag": tag, "i18n_key": i18n_key}
            for tag, i18n_key, _sort in sorted(SYSTEM_TAGS, key=lambda item: item[2])
        ],
    }


@router.get("/library", summary="标签库（可增删改的候选标签）")
def list_library(
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    with db.transaction() as conn:
        _ensure_library(conn, user_id, timestamp)
        # 记账页标签只占一行，顺序按“最近用过”给：先从没在账单里出现过的标签里排除，
        # 再按 transaction_tags 里该标签最近一次挂上的时间倒序，没用过的落回种子 sort。
        rows = conn.execute(
            """
            SELECT ut.id AS id, ut.tag AS tag, ut.i18n_key AS i18n_key,
                   MAX(CASE WHEN t.id IS NOT NULL THEN tt.created_at END) AS last_used
            FROM user_tags ut
            LEFT JOIN transaction_tags tt
                   ON tt.tag = ut.tag AND tt.ledger_id = ut.ledger_id
            LEFT JOIN transactions t
                   ON t.id = tt.transaction_id
                  AND t.ledger_id = ut.ledger_id
                  AND t.deleted_at IS NULL
            WHERE ut.ledger_id = ? AND ut.deleted_at IS NULL
            GROUP BY ut.id, ut.tag, ut.i18n_key, ut.sort
            ORDER BY (last_used IS NULL) ASC, last_used DESC, ut.sort ASC, ut.tag ASC
            """,
            (user_id,),
        ).fetchall()
        counts = _tag_counts(conn, user_id)
    return {"items": [_public(row, counts.get(str(row["tag"]), 0)) for row in rows]}


@router.post("", summary="新增标签")
def create_tag(
    payload: TagCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    tag = payload.tag

    with db.transaction() as conn:
        _ensure_library(conn, user_id, timestamp)
        existing = conn.execute(
            """
            SELECT id, tag, i18n_key, deleted_at FROM user_tags
            WHERE ledger_id = ? AND tag = ?
            """,
            (user_id, tag),
        ).fetchone()
        if existing is not None:
            if existing["deleted_at"] is None:
                raise AppError("tag.exists", status.HTTP_409_CONFLICT, "标签已存在")
            # 用户手动加回已删的标签：复活，保留原排序
            conn.execute(
                "UPDATE user_tags SET deleted_at = NULL, updated_at = ? WHERE id = ?",
                (timestamp, existing["id"]),
            )
            row = conn.execute(
                "SELECT id, tag, i18n_key, sort FROM user_tags WHERE id = ?",
                (existing["id"],),
            ).fetchone()
        else:
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM user_tags WHERE ledger_id = ? AND deleted_at IS NULL",
                (user_id,),
            ).fetchone()
            if total is not None and int(total["n"] or 0) >= MAX_USER_TAGS:
                raise AppError("tag.limit", status.HTTP_400_BAD_REQUEST, "标签数量已达上限")
            tag_id = str(uuid.uuid4())
            max_sort = conn.execute(
                "SELECT COALESCE(MAX(sort), 0) AS s FROM user_tags WHERE ledger_id = ?",
                (user_id,),
            ).fetchone()
            next_sort = int(max_sort["s"] or 0) + 10 if max_sort is not None else 10
            conn.execute(
                """
                INSERT INTO user_tags (
                    id, user_id, ledger_id, tag, i18n_key, sort, created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, '', ?, ?, ?, NULL)
                """,
                (tag_id, user_id, user_id, tag, next_sort, timestamp, timestamp),
            )
            row = conn.execute(
                "SELECT id, tag, i18n_key, sort FROM user_tags WHERE id = ?",
                (tag_id,),
            ).fetchone()
    assert row is not None
    return _public(row, 0)


@router.patch("/{tag_id}", summary="重命名标签（账单上的旧标签一起迁移）")
def rename_tag(
    tag_id: str,
    payload: TagRename,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    new_tag = payload.tag

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id, tag, i18n_key FROM user_tags
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (tag_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("tag.not_found", status.HTTP_404_NOT_FOUND, "标签不存在")
        old_tag = str(row["tag"])
        if new_tag == old_tag:
            return _public(row)
        clash = conn.execute(
            """
            SELECT id FROM user_tags
            WHERE ledger_id = ? AND tag = ? AND deleted_at IS NULL AND id <> ?
            """,
            (user_id, new_tag, tag_id),
        ).fetchone()
        if clash is not None:
            raise AppError("tag.exists", status.HTTP_409_CONFLICT, "标签已存在")
        conn.execute(
            """
            UPDATE user_tags SET tag = ?, i18n_key = '', updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (new_tag, timestamp, tag_id, user_id),
        )
        # 账单上的旧标签整体改名，历史数据跟着走
        conn.execute(
            """
            UPDATE transaction_tags SET tag = ?
            WHERE ledger_id = ? AND tag = ?
            """,
            (new_tag, user_id, old_tag),
        )
        full = conn.execute(
            "SELECT id, tag, i18n_key FROM user_tags WHERE id = ?",
            (tag_id,),
        ).fetchone()
    assert full is not None
    return _public(full)


@router.delete("/{tag_id}", summary="删除标签（历史账单上的标签保留）")
def delete_tag(
    tag_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id, tag FROM user_tags
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (tag_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("tag.not_found", status.HTTP_404_NOT_FOUND, "标签不存在")
        conn.execute(
            "UPDATE user_tags SET deleted_at = ?, updated_at = ? WHERE id = ? AND ledger_id = ?",
            (timestamp, timestamp, tag_id, user_id),
        )
    return {"ok": True, "id": tag_id}
