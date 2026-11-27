"""标签接口：列出当前用户用过的标签及使用次数。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from ..db import Database
from ..deps import get_current_user, get_db

router = APIRouter(prefix="/tags", tags=["标签"])


@router.get("", summary="标签列表（按使用次数排序）")
def list_tags(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    rows = db.fetchall(
        """
        SELECT tt.tag AS tag, COUNT(*) AS count
        FROM transaction_tags tt
        JOIN transactions t ON t.id = tt.transaction_id
        WHERE tt.user_id = ?
          AND t.user_id = ?
          AND t.deleted_at IS NULL
        GROUP BY tt.tag
        ORDER BY count DESC, tag ASC
        """,
        (user_id, user_id),
    )
    return {"items": [{"tag": row["tag"], "count": int(row["count"])} for row in rows]}
