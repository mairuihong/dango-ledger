"""账号注销：软删用户与其全部数据（墓碑保留，便于审计与误删恢复窗口）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from ...db import Database, now_iso
from ...deps import get_current_user, get_db
from ..._legacy.schemas import DeleteAccountRequest

router = APIRouter(tags=["账号"])

_USER_TABLES = (
    "transactions",
    "transaction_tags",
    "accounts",
    "categories",
    "budgets",
    "recurring_rules",
)


@router.delete("/me", summary="注销当前账号（需 confirm=delete）")
def delete_account(
    payload: DeleteAccountRequest,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    timestamp = now_iso()
    with db.transaction() as conn:
        for table in _USER_TABLES:
            columns = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if "deleted_at" in columns:
                conn.execute(
                    f"UPDATE {table} SET deleted_at = ? WHERE user_id = ? AND deleted_at IS NULL",
                    (timestamp, user_id),
                )
            else:
                conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        conn.execute(
            "UPDATE budgets SET amount = 0, updated_at = ? WHERE user_id = ?",
            (timestamp, user_id),
        )
        conn.execute(
            "UPDATE users SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (timestamp, timestamp, user_id),
        )
    return {"ok": True, "id": user_id}
