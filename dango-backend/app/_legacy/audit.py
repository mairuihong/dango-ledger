"""操作审计：账本内关键写操作留痕。

- 不记录每一笔记账（流水本身就是记录），只记录「会影响别人」的协作类写操作；
- detail 存 JSON 字符串，前端按 action 取 i18n 文案再填参数；
- 保留 AUDIT_RETENTION_DAYS 天，由 maintenance 定期清理。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from ..db import Database, now_iso

AUDIT_RETENTION_DAYS = 90


def record(
    conn: Any,
    *,
    ledger_id: str,
    user_id: str,
    action: str,
    target: str = "",
    detail: dict[str, Any] | None = None,
    timestamp: str | None = None,
) -> None:
    """写一条审计。传 conn 是为了跟业务写操作同事务，失败一起回滚。"""

    conn.execute(
        """
        INSERT INTO audit_logs (id, ledger_id, user_id, action, target, detail, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            uuid.uuid4().hex,
            ledger_id,
            user_id,
            action,
            target,
            json.dumps(detail or {}, ensure_ascii=False),
            timestamp or now_iso(),
        ),
    )


def list_logs(
    db: Database, ledger_id: str, *, limit: int = 50, before: str | None = None
) -> list[dict[str, Any]]:
    """按时间倒序取审计；before 传上一页最后一条的 created_at 做游标。"""

    params: list[Any] = [ledger_id]
    clause = ""
    if before:
        clause = "AND a.created_at < ?"
        params.append(before)
    params.append(limit)
    rows = db.fetchall(
        f"""
        SELECT a.id, a.user_id, a.action, a.target, a.detail, a.created_at,
               COALESCE(u.username, '') AS username
        FROM audit_logs a
        LEFT JOIN users u ON u.id = a.user_id
        WHERE a.ledger_id = ? {clause}
        ORDER BY a.created_at DESC, a.rowid DESC
        LIMIT ?
        """,
        params,
    )
    items: list[dict[str, Any]] = []
    for row in rows:
        try:
            detail = json.loads(row["detail"] or "{}")
        except ValueError:
            detail = {}
        items.append(
            {
                "id": row["id"],
                "user_id": row["user_id"],
                "username": row["username"],
                "action": row["action"],
                "target": row["target"],
                "detail": detail if isinstance(detail, dict) else {},
                "created_at": row["created_at"],
            }
        )
    return items


def purge_old(
    conn: Any,
    retention_days: int = AUDIT_RETENTION_DAYS,
    *,
    now: datetime | None = None,
) -> int:
    """清掉过期审计，返回删除条数。"""

    if retention_days <= 0:
        return 0
    moment = now or datetime.now(timezone.utc)
    cutoff = (moment - timedelta(days=retention_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cursor = conn.execute("DELETE FROM audit_logs WHERE created_at < ?", (cutoff,))
    return int(cursor.rowcount or 0)
