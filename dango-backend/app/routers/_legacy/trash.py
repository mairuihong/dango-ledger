"""统一回收站：流水 / 账户 / 分类 / 周期规则。

删除接口早就都是墓碑（deleted_at），但恢复入口原先只给了流水。这里把四类软删
数据集中列出来，并给一个统一的恢复 / 彻底删除入口，前端回收站页按 tab 切换。

约定：
- 列表只返回 deleted_at 非空的行；
- 恢复时检查同名冲突（账户/分类）与父分类是否还在，避免恢复出一个坏数据；
- 彻底删除只允许对已软删的行动手；被流水引用的账户/分类仍然拒绝删除。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status

from ...db import SYSTEM_USER_ID, Database, now_iso
from ...deps import get_current_user, get_db, get_ledger_id
from ...errors import AppError
from ..transactions import restore_transaction_rows

router = APIRouter(prefix="/trash", tags=["回收站"])

_KINDS = ("transaction", "account", "category", "recurring")


def _sorted_kind(kind: str | None) -> str:
    cleaned = (kind or "all").strip().lower()
    if cleaned == "all":
        return "all"
    if cleaned not in _KINDS:
        raise AppError("trash.invalid_kind", status.HTTP_400_BAD_REQUEST, "不支持的回收站类型")
    return cleaned


def _list_transactions(db: Database, user_id: str) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT t.id, t.type, t.amount, t.occurred_at, t.note, t.deleted_at,
               c.name AS category_name, c.i18n_key AS category_i18n_key,
               a.name AS account_name
        FROM transactions t
        LEFT JOIN categories c
               ON c.id = t.category_id
              AND (c.user_id = t.user_id OR c.ledger_id = ?)
        LEFT JOIN accounts a ON a.id = t.account_id
        WHERE t.ledger_id = ? AND t.deleted_at IS NOT NULL AND t.type <> 'transfer_in'
        ORDER BY t.deleted_at DESC
        LIMIT 100
        """,
        (SYSTEM_USER_ID, user_id),
    )
    return [
        {
            "id": row["id"],
            "kind": "transaction",
            "type": row["type"],
            "amount": int(row["amount"]),
            "occurred_at": row["occurred_at"],
            "note": row["note"],
            "category_name": row["category_name"],
            "category_i18n_key": row["category_i18n_key"] or "",
            "account_name": row["account_name"],
            "deleted_at": row["deleted_at"],
        }
        for row in rows
    ]


def _list_accounts(db: Database, user_id: str) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT id, name, type, balance, deleted_at, updated_at
        FROM accounts
        WHERE ledger_id = ? AND deleted_at IS NOT NULL
        ORDER BY deleted_at DESC
        LIMIT 100
        """,
        (user_id,),
    )
    return [
        {
            "id": row["id"],
            "kind": "account",
            "name": row["name"],
            "type": row["type"],
            "balance": int(row["balance"]),
            "deleted_at": row["deleted_at"],
        }
        for row in rows
    ]


def _list_categories(db: Database, user_id: str) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT id, name, i18n_key, kind, icon, color, parent_id, deleted_at
        FROM categories
        WHERE ledger_id = ? AND deleted_at IS NOT NULL
        ORDER BY deleted_at DESC
        LIMIT 100
        """,
        (user_id,),
    )
    # 父分类可能自己也在回收站里，所以这里不带 deleted_at 过滤，只为显示名字
    parents = {
        str(row["id"]): str(row["name"]) for row in db.fetchall("SELECT id, name FROM categories")
    }
    return [
        {
            "id": row["id"],
            "kind": "category",
            "name": row["name"],
            "i18n_key": row["i18n_key"] or "",
            "tx_kind": row["kind"],
            "icon": row["icon"],
            "color": row["color"],
            "parent_name": parents.get(str(row["parent_id"]), "") if row["parent_id"] else "",
            "deleted_at": row["deleted_at"],
        }
        for row in rows
    ]


def _list_recurring(db: Database, user_id: str) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT r.id, r.name, r.type, r.amount, r.frequency, r.day_of_month,
               r.start_month, r.end_month, r.deleted_at,
               c.name AS category_name, c.i18n_key AS category_i18n_key,
               a.name AS account_name
        FROM recurring_rules r
        LEFT JOIN categories c
               ON c.id = r.category_id
              AND (c.user_id = r.user_id OR c.ledger_id = ?)
        LEFT JOIN accounts a ON a.id = r.account_id
        WHERE r.ledger_id = ? AND r.deleted_at IS NOT NULL
        ORDER BY r.deleted_at DESC
        LIMIT 100
        """,
        (SYSTEM_USER_ID, user_id),
    )
    return [
        {
            "id": row["id"],
            "kind": "recurring",
            "name": row["name"],
            "type": row["type"],
            "amount": int(row["amount"]),
            "frequency": row["frequency"],
            "day_of_month": int(row["day_of_month"]),
            "start_month": row["start_month"],
            "end_month": row["end_month"],
            "category_name": row["category_name"],
            "category_i18n_key": row["category_i18n_key"] or "",
            "account_name": row["account_name"],
            "deleted_at": row["deleted_at"],
        }
        for row in rows
    ]


@router.get("", summary="回收站列表（四类软删数据）")
def list_trash(
    kind: str | None = None,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    target = _sorted_kind(kind)
    builders = {
        "transaction": _list_transactions,
        "account": _list_accounts,
        "category": _list_categories,
        "recurring": _list_recurring,
    }
    result: dict[str, Any] = {}
    for name, builder in builders.items():
        if target != "all" and target != name:
            result[name] = {"items": [], "total": 0}
            continue
        items = builder(db, user_id)
        result[name] = {"items": items, "total": len(items)}
    return result


@router.post("/{kind}/{item_id}/restore", summary="从回收站恢复")
def restore_item(
    kind: str,
    item_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    target = _sorted_kind(kind)

    with db.transaction() as conn:
        if target == "transaction":
            restored_id = restore_transaction_rows(conn, user_id, item_id, timestamp)
            return {"ok": True, "kind": "transaction", "id": restored_id}

        if target == "account":
            row = conn.execute(
                """
                SELECT id, name FROM accounts
                WHERE id = ? AND ledger_id = ? AND deleted_at IS NOT NULL
                """,
                (item_id, user_id),
            ).fetchone()
            if row is None:
                raise AppError("trash.not_found", status.HTTP_404_NOT_FOUND, "账户不在回收站")
            clash = conn.execute(
                """
                SELECT id FROM accounts
                WHERE ledger_id = ? AND name = ? AND deleted_at IS NULL AND id <> ?
                """,
                (user_id, row["name"], item_id),
            ).fetchone()
            if clash is not None:
                raise AppError("account.name_taken", status.HTTP_409_CONFLICT, "已存在同名账户")
            conn.execute(
                "UPDATE accounts SET deleted_at = NULL, updated_at = ? WHERE id = ? AND ledger_id = ?",
                (timestamp, item_id, user_id),
            )
            return {"ok": True, "kind": "account", "id": item_id}

        if target == "category":
            row = conn.execute(
                """
                SELECT id, name, kind, parent_id FROM categories
                WHERE id = ? AND ledger_id = ? AND deleted_at IS NOT NULL
                """,
                (item_id, user_id),
            ).fetchone()
            if row is None:
                raise AppError("trash.not_found", status.HTTP_404_NOT_FOUND, "分类不在回收站")
            clash = conn.execute(
                """
                SELECT id FROM categories
                WHERE ledger_id = ? AND kind = ? AND name = ? AND parent_id IS ?
                  AND deleted_at IS NULL AND id <> ?
                """,
                (user_id, row["kind"], row["name"], row["parent_id"], item_id),
            ).fetchone()
            if clash is not None:
                raise AppError(
                    "category.name_taken", status.HTTP_409_CONFLICT, "同类型下已存在同名分类"
                )
            parent_id = row["parent_id"]
            if parent_id:
                parent = conn.execute(
                    """
                    SELECT id FROM categories
                    WHERE id = ? AND deleted_at IS NULL
                      AND (ledger_id = ? OR user_id = ?)
                    """,
                    (parent_id, user_id, SYSTEM_USER_ID),
                ).fetchone()
                if parent is None:
                    # 父分类也删了：恢复成一级分类，别让子分类挂空
                    parent_id = None
            conn.execute(
                """
                UPDATE categories SET deleted_at = NULL, parent_id = ?, updated_at = ?
                WHERE id = ? AND ledger_id = ?
                """,
                (parent_id, timestamp, item_id, user_id),
            )
            return {"ok": True, "kind": "category", "id": item_id}

        row = conn.execute(
            """
            SELECT id FROM recurring_rules
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NOT NULL
            """,
            (item_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("trash.not_found", status.HTTP_404_NOT_FOUND, "周期规则不在回收站")
        conn.execute(
            """
            UPDATE recurring_rules SET deleted_at = NULL, updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (timestamp, item_id, user_id),
        )
        return {"ok": True, "kind": "recurring", "id": item_id}


@router.delete("/{kind}/{item_id}", summary="彻底删除回收站条目")
def purge_item(
    kind: str,
    item_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    target = _sorted_kind(kind)

    with db.transaction() as conn:
        if target == "transaction":
            row = conn.execute(
                """
                SELECT * FROM transactions
                WHERE id = ? AND ledger_id = ? AND deleted_at IS NOT NULL
                """,
                (item_id, user_id),
            ).fetchone()
            if row is None:
                raise AppError("trash.not_found", status.HTTP_404_NOT_FOUND, "流水不在回收站")
            ids = [item_id]
            if row["type"] in ("transfer", "transfer_in"):
                pair = conn.execute(
                    """
                    SELECT id FROM transactions
                    WHERE ledger_id = ? AND deleted_at IS NOT NULL
                      AND type IN ('transfer', 'transfer_in')
                      AND (id = ? OR (account_id = ? AND to_account_id = ?))
                    """,
                    (user_id, item_id, row["to_account_id"], row["account_id"]),
                ).fetchall()
                ids = [str(found["id"]) for found in pair] or ids
            placeholders = ",".join("?" * len(ids))
            conn.execute(
                f"DELETE FROM transaction_tags WHERE ledger_id = ? AND transaction_id IN ({placeholders})",
                (user_id, *ids),
            )
            conn.execute(
                f"DELETE FROM transactions WHERE ledger_id = ? AND id IN ({placeholders})",
                (user_id, *ids),
            )
            return {"ok": True, "kind": "transaction", "ids": ids}

        if target == "account":
            row = conn.execute(
                """
                SELECT id FROM accounts
                WHERE id = ? AND ledger_id = ? AND deleted_at IS NOT NULL
                """,
                (item_id, user_id),
            ).fetchone()
            if row is None:
                raise AppError("trash.not_found", status.HTTP_404_NOT_FOUND, "账户不在回收站")
            used = conn.execute(
                """
                SELECT COUNT(*) AS n FROM transactions
                WHERE ledger_id = ? AND deleted_at IS NULL
                  AND (account_id = ? OR to_account_id = ?)
                """,
                (user_id, item_id, item_id),
            ).fetchone()
            if used is not None and int(used["n"] or 0) > 0:
                raise AppError(
                    "trash.account_in_use",
                    status.HTTP_409_CONFLICT,
                    "仍有账单引用这个账户，先恢复账户再处理",
                )
            # 回收站里的账单仍然外键引用这个账户，先解开再删（历史明细退化成"未绑定账户"）
            conn.execute(
                "UPDATE transactions SET account_id = NULL WHERE ledger_id = ? AND account_id = ?",
                (user_id, item_id),
            )
            conn.execute(
                "UPDATE transactions SET to_account_id = NULL WHERE ledger_id = ? AND to_account_id = ?",
                (user_id, item_id),
            )
            conn.execute(
                "UPDATE recurring_rules SET account_id = NULL WHERE ledger_id = ? AND account_id = ?",
                (user_id, item_id),
            )
            conn.execute("DELETE FROM accounts WHERE id = ? AND ledger_id = ?", (item_id, user_id))
            return {"ok": True, "kind": "account", "ids": [item_id]}

        if target == "category":
            row = conn.execute(
                """
                SELECT id FROM categories
                WHERE id = ? AND ledger_id = ? AND deleted_at IS NOT NULL
                """,
                (item_id, user_id),
            ).fetchone()
            if row is None:
                raise AppError("trash.not_found", status.HTTP_404_NOT_FOUND, "分类不在回收站")
            used = conn.execute(
                """
                SELECT COUNT(*) AS n FROM transactions
                WHERE ledger_id = ? AND deleted_at IS NULL AND category_id = ?
                """,
                (user_id, item_id),
            ).fetchone()
            if used is not None and int(used["n"] or 0) > 0:
                raise AppError(
                    "trash.category_in_use",
                    status.HTTP_409_CONFLICT,
                    "仍有账单引用这个分类，先恢复分类再处理",
                )
            child = conn.execute(
                """
                SELECT COUNT(*) AS n FROM categories
                WHERE ledger_id = ? AND parent_id = ?
                """,
                (user_id, item_id),
            ).fetchone()
            if child is not None and int(child["n"] or 0) > 0:
                raise AppError(
                    "trash.category_has_children",
                    status.HTTP_409_CONFLICT,
                    "这个分类下还有子分类，先删除子分类",
                )
            # 同上：软删的账单/规则还引用这个分类，先解开再彻底删除
            conn.execute(
                "UPDATE transactions SET category_id = NULL WHERE ledger_id = ? AND category_id = ?",
                (user_id, item_id),
            )
            conn.execute(
                "UPDATE recurring_rules SET category_id = NULL WHERE ledger_id = ? AND category_id = ?",
                (user_id, item_id),
            )
            conn.execute(
                "DELETE FROM categories WHERE id = ? AND ledger_id = ?", (item_id, user_id)
            )
            return {"ok": True, "kind": "category", "ids": [item_id]}

        row = conn.execute(
            """
            SELECT id FROM recurring_rules
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NOT NULL
            """,
            (item_id, user_id),
        ).fetchone()
        if row is None:
            raise AppError("trash.not_found", status.HTTP_404_NOT_FOUND, "周期规则不在回收站")
        conn.execute(
            "DELETE FROM recurring_rules WHERE id = ? AND ledger_id = ?", (item_id, user_id)
        )
        return {"ok": True, "kind": "recurring", "ids": [item_id]}
