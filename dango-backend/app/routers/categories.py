"""分类接口：系统分类只读，自定义分类可增删。"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, status

from ..db import SYSTEM_USER_ID, Database, now_iso
from ..deps import get_current_user, get_db, get_ledger_id
from ..errors import AppError
from ..schemas import CategoryCreate, CategoryUpdate

router = APIRouter(prefix="/categories", tags=["分类"])


def category_public(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        # 系统分类的稳定翻译键；自定义分类为空串，前端直接用 name
        "i18n_key": row["i18n_key"],
        "kind": row["kind"],
        "icon": row["icon"],
        "color": row["color"],
        # 为空表示一级分类；非空表示挂在某个父分类下的二级分类
        "parent_id": row["parent_id"],
        "sort": row["sort"],
        "is_system": row["user_id"] == SYSTEM_USER_ID,
    }


@router.get("", summary="分类列表（系统分类 + 当前用户分类）")
def list_categories(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
    ledger_id: str = Depends(get_ledger_id),
) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT id, user_id, name, i18n_key, kind, icon, color, parent_id, sort
        FROM categories
        WHERE deleted_at IS NULL
          AND (ledger_id = ? OR user_id = ?)
        ORDER BY kind ASC, sort ASC, rowid ASC
        """,
        (ledger_id, SYSTEM_USER_ID),
    )
    return [category_public(row) for row in rows]


@router.post("", summary="新增自定义分类")
def create_category(
    payload: CategoryCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    category_id = str(uuid.uuid4())
    timestamp = now_iso()

    with db.transaction() as conn:
        if payload.parent_id:
            # 父分类必须存在、同收支方向，并且自己不能是子分类（只允许两级）
            parent = conn.execute(
                """
                SELECT id, user_id, ledger_id, kind, parent_id
                FROM categories
                WHERE id = ? AND deleted_at IS NULL
                """,
                (payload.parent_id,),
            ).fetchone()
            parent_in_scope = parent is not None and (
                parent["user_id"] == SYSTEM_USER_ID or parent["ledger_id"] == ledger_id
            )
            if not parent_in_scope:
                raise AppError(
                    "category.parent_not_found", status.HTTP_404_NOT_FOUND, "父分类不存在"
                )
            if parent["kind"] != payload.kind:
                raise AppError(
                    "category.parent_kind_mismatch",
                    status.HTTP_400_BAD_REQUEST,
                    "子分类的收支方向必须和父分类一致",
                )
            if parent["parent_id"] is not None:
                raise AppError(
                    "category.too_deep",
                    status.HTTP_400_BAD_REQUEST,
                    "分类最多两级，不能挂到子分类下面",
                )

        existing = conn.execute(
            """
            SELECT id
            FROM categories
            WHERE ledger_id = ?
              AND kind = ?
              AND name = ?
              AND parent_id IS ?
              AND deleted_at IS NULL
            """,
            (ledger_id, payload.kind, payload.name, payload.parent_id),
        ).fetchone()
        if existing is not None:
            raise AppError(
                "category.name_taken", status.HTTP_409_CONFLICT, "同类型下已存在同名分类"
            )

        row = conn.execute(
            """
            SELECT COALESCE(MAX(sort), -1) + 10 AS next_sort
            FROM categories
            WHERE deleted_at IS NULL
              AND (ledger_id = ? OR user_id = ?)
              AND kind = ?
              AND parent_id IS ?
            """,
            (ledger_id, SYSTEM_USER_ID, payload.kind, payload.parent_id),
        ).fetchone()
        next_sort = int(row["next_sort"])

        conn.execute(
            """
            INSERT INTO categories (
                id, user_id, ledger_id, name, kind, icon, color, parent_id, sort,
                created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                category_id,
                user_id,
                ledger_id,
                payload.name,
                payload.kind,
                payload.icon,
                payload.color,
                payload.parent_id,
                next_sort,
                timestamp,
                timestamp,
            ),
        )
        created = conn.execute(
            """
            SELECT id, user_id, name, i18n_key, kind, icon, color, parent_id, sort
            FROM categories
            WHERE id = ?
            """,
            (category_id,),
        ).fetchone()

    assert created is not None
    return category_public(created)


@router.put("/{category_id}", summary="修改自定义分类名称/图标/颜色")
def update_category(
    category_id: str,
    payload: CategoryUpdate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id, user_id, ledger_id, name, kind, icon, color, parent_id, sort
            FROM categories
            WHERE id = ? AND deleted_at IS NULL
            """,
            (category_id,),
        ).fetchone()
        if row is None:
            raise AppError("category.not_found", status.HTTP_404_NOT_FOUND, "分类不存在")
        if row["user_id"] == SYSTEM_USER_ID:
            raise AppError(
                "category.system_readonly",
                status.HTTP_403_FORBIDDEN,
                "系统分类只读，不能修改",
            )
        if row["ledger_id"] != ledger_id:
            raise AppError("category.not_found", status.HTTP_404_NOT_FOUND, "分类不存在")

        new_name = changes.get("name", row["name"])
        if new_name != row["name"]:
            duplicate = conn.execute(
                """
                SELECT id
                FROM categories
                WHERE ledger_id = ?
                  AND kind = ?
                  AND name = ?
                  AND parent_id IS ?
                  AND id != ?
                  AND deleted_at IS NULL
                """,
                (ledger_id, row["kind"], new_name, row["parent_id"], category_id),
            ).fetchone()
            if duplicate is not None:
                raise AppError(
                    "category.name_taken",
                    status.HTTP_409_CONFLICT,
                    "同类型下已存在同名分类",
                )

        new_icon = changes.get("icon", row["icon"])
        new_color = changes.get("color", row["color"])
        conn.execute(
            """
            UPDATE categories
            SET name = ?, icon = ?, color = ?, updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (new_name, new_icon, new_color, now_iso(), category_id, ledger_id),
        )
        updated = conn.execute(
            """
            SELECT id, user_id, name, i18n_key, kind, icon, color, parent_id, sort
            FROM categories
            WHERE id = ?
            """,
            (category_id,),
        ).fetchone()

    assert updated is not None
    return category_public(updated)


@router.delete("/{category_id}", summary="删除自定义分类（系统分类 403）")
def delete_category(
    category_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT id, user_id, ledger_id
            FROM categories
            WHERE id = ? AND deleted_at IS NULL
            """,
            (category_id,),
        ).fetchone()
        if row is None:
            raise AppError("category.not_found", status.HTTP_404_NOT_FOUND, "分类不存在")
        if row["user_id"] == SYSTEM_USER_ID:
            raise AppError(
                "category.system_readonly", status.HTTP_403_FORBIDDEN, "系统分类只读，不能删除"
            )
        if row["ledger_id"] != ledger_id:
            # 不向其他用户暴露该分类是否存在
            raise AppError("category.not_found", status.HTTP_404_NOT_FOUND, "分类不存在")

        timestamp = now_iso()
        conn.execute(
            """
            UPDATE categories
            SET deleted_at = ?, updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (timestamp, timestamp, category_id, ledger_id),
        )
        # 父分类删了，挂在它下面的自定义子分类一起删，避免孤儿
        conn.execute(
            """
            UPDATE categories
            SET deleted_at = ?, updated_at = ?
            WHERE parent_id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (timestamp, timestamp, category_id, ledger_id),
        )

    return {"ok": True, "id": category_id}
