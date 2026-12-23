"""记账模板：常用收支存成模板，记账页一点套用。

模板只是参数快照，不参与统计；套用动作（use_count+1）由前端触发。
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, status

from ...db import Database, now_iso
from ...deps import get_current_user, get_db, get_ledger_id
from ...errors import AppError
from ..._legacy.schemas import TemplateCreate, TemplatePatch

router = APIRouter(prefix="/templates", tags=["记账模板"])

MAX_TEMPLATES = 100

_TEMPLATE_COLUMNS = """
    t.id, t.name, t.type, t.amount, t.account_id, t.to_account_id, t.category_id,
    t.note, t.tags, t.sort, t.use_count, t.created_at, t.updated_at,
    a.name AS account_name,
    ta.name AS to_account_name,
    c.name AS category_name,
    c.i18n_key AS category_i18n_key
"""

_TEMPLATE_FROM = """
FROM templates t
LEFT JOIN accounts a ON a.id = t.account_id AND a.user_id = t.user_id
LEFT JOIN accounts ta ON ta.id = t.to_account_id AND ta.user_id = t.user_id
LEFT JOIN categories c
       ON c.id = t.category_id
      AND (c.user_id = t.user_id OR c.user_id = '__system__')
"""


def _split_tags(value: str) -> list[str]:
    return [part for part in (value or "").split(",") if part]


def template_public(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "type": row["type"],
        "amount": int(row["amount"]),
        "account_id": row["account_id"],
        "account_name": row["account_name"],
        "to_account_id": row["to_account_id"],
        "to_account_name": row["to_account_name"],
        "category_id": row["category_id"],
        "category_name": row["category_name"],
        "category_i18n_key": row["category_i18n_key"] or "",
        "note": row["note"],
        "tags": _split_tags(row["tags"]),
        "use_count": int(row["use_count"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch_template(db: Database, user_id: str, template_id: str) -> dict[str, Any]:
    row = db.fetchone(
        f"""
        SELECT {_TEMPLATE_COLUMNS}
        {_TEMPLATE_FROM}
        WHERE t.id = ? AND t.ledger_id = ? AND t.deleted_at IS NULL
        """,
        (template_id, user_id),
    )
    if row is None:
        raise AppError("template.not_found", status.HTTP_404_NOT_FOUND, "模板不存在")
    return template_public(row)


@router.get("", summary="模板列表")
def list_templates(
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    rows = db.fetchall(
        f"""
        SELECT {_TEMPLATE_COLUMNS}
        {_TEMPLATE_FROM}
        WHERE t.ledger_id = ? AND t.deleted_at IS NULL
        ORDER BY t.sort ASC, t.use_count DESC, t.rowid ASC
        """,
        (user_id,),
    )
    return {"items": [template_public(row) for row in rows], "total": len(rows)}


@router.post("", summary="新增模板（同名墓碑会被复活）")
def create_template(
    payload: TemplateCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    tags = ",".join(payload.tags)

    with db.transaction() as conn:
        active = conn.execute(
            """
            SELECT id FROM templates
            WHERE ledger_id = ? AND name = ? AND deleted_at IS NULL
            """,
            (user_id, payload.name),
        ).fetchone()
        if active is not None:
            raise AppError("template.name_exists", status.HTTP_409_CONFLICT, "已有同名模板")

        count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM templates WHERE ledger_id = ? AND deleted_at IS NULL",
            (user_id,),
        ).fetchone()["cnt"]
        if int(count) >= MAX_TEMPLATES:
            raise AppError(
                "template.limit", status.HTTP_400_BAD_REQUEST, f"模板最多 {MAX_TEMPLATES} 个"
            )

        tombstone = conn.execute(
            """
            SELECT id FROM templates
            WHERE ledger_id = ? AND name = ? AND deleted_at IS NOT NULL
            ORDER BY updated_at DESC LIMIT 1
            """,
            (user_id, payload.name),
        ).fetchone()
        next_sort = int(
            conn.execute(
                """
                SELECT COALESCE(MAX(sort), -1) + 1 AS next_sort
                FROM templates WHERE ledger_id = ? AND deleted_at IS NULL
                """,
                (user_id,),
            ).fetchone()["next_sort"]
        )

        if tombstone is not None:
            template_id = str(tombstone["id"])
            conn.execute(
                """
                UPDATE templates
                SET type = ?, amount = ?, account_id = ?, to_account_id = ?,
                    category_id = ?, note = ?, tags = ?, sort = ?, use_count = 0,
                    deleted_at = NULL, updated_at = ?
                WHERE id = ? AND ledger_id = ?
                """,
                (
                    payload.type,
                    payload.amount,
                    payload.account_id,
                    payload.to_account_id,
                    payload.category_id,
                    payload.note,
                    tags,
                    next_sort,
                    timestamp,
                    template_id,
                    user_id,
                ),
            )
        else:
            template_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO templates (
                    id, user_id, ledger_id, name, type, amount, account_id, to_account_id,
                    category_id, note, tags, sort, use_count,
                    created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, NULL)
                """,
                (
                    template_id,
                    user_id,
                    user_id,
                    payload.name,
                    payload.type,
                    payload.amount,
                    payload.account_id,
                    payload.to_account_id,
                    payload.category_id,
                    payload.note,
                    tags,
                    next_sort,
                    timestamp,
                    timestamp,
                ),
            )

    return _fetch_template(db, user_id, template_id)


@router.put("/{template_id}", summary="修改模板")
def update_template(
    template_id: str,
    payload: TemplatePatch,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    fields = payload.model_dump(exclude_unset=True)

    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id FROM templates
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (template_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("template.not_found", status.HTTP_404_NOT_FOUND, "模板不存在")

        if "name" in fields and fields["name"] is not None:
            clash = conn.execute(
                """
                SELECT id FROM templates
                WHERE ledger_id = ? AND name = ? AND id <> ? AND deleted_at IS NULL
                """,
                (user_id, fields["name"], template_id),
            ).fetchone()
            if clash is not None:
                raise AppError("template.name_exists", status.HTTP_409_CONFLICT, "已有同名模板")

        updates: list[str] = []
        params: list[Any] = []
        for column in (
            "name",
            "type",
            "amount",
            "account_id",
            "to_account_id",
            "category_id",
            "note",
        ):
            if column in fields:
                updates.append(f"{column} = ?")
                params.append(fields[column])
        if "tags" in fields and fields["tags"] is not None:
            updates.append("tags = ?")
            params.append(",".join(fields["tags"]))
        if not updates:
            return _fetch_template(db, user_id, template_id)

        updates.append("updated_at = ?")
        params.append(now_iso())
        params.extend([template_id, user_id])
        conn.execute(
            f"UPDATE templates SET {', '.join(updates)} "
            "WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL",
            params,
        )

    return _fetch_template(db, user_id, template_id)


@router.post("/{template_id}/use", summary="套用一次（只累计次数，不建流水）")
def use_template(
    template_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id FROM templates
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (template_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("template.not_found", status.HTTP_404_NOT_FOUND, "模板不存在")
        conn.execute(
            "UPDATE templates SET use_count = use_count + 1, updated_at = ? WHERE id = ?",
            (now_iso(), template_id),
        )
    return _fetch_template(db, user_id, template_id)


@router.delete("/{template_id}", summary="删除模板（墓碑）")
def delete_template(
    template_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id FROM templates
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (template_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("template.not_found", status.HTTP_404_NOT_FOUND, "模板不存在")
        conn.execute(
            "UPDATE templates SET deleted_at = ?, updated_at = ? WHERE id = ? AND ledger_id = ?",
            (timestamp, timestamp, template_id, user_id),
        )
    return {"ok": True, "id": template_id}
