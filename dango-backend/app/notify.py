"""通知中心：把预算、账单、成员、分账等事件落成一条记录，前端按需拉取。

设计要点：
- 后端只负责「发生了什么」（kind + 参数），文案由前端按语言包渲染；
- title/body 保留一段中文兜底，方便日志与老客户端；
- dedupe_key 相同的未读通知不重复堆积（例如同一条预算超支每天触发）。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from .db import now_iso


def push_notification(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    ledger_id: str,
    kind: str,
    title: str = "",
    body: str = "",
    payload: dict[str, Any] | None = None,
    timestamp: str | None = None,
    dedupe_key: str | None = None,
) -> str | None:
    """写入一条通知；命中未读去重键时返回 None。"""

    created_at = timestamp or now_iso()
    payload_text = json.dumps(payload or {}, ensure_ascii=False, sort_keys=True)
    if dedupe_key:
        existing = conn.execute(
            """
            SELECT id
            FROM notifications
            WHERE user_id = ? AND ledger_id = ? AND kind = ? AND payload = ?
              AND read_at IS NULL AND deleted_at IS NULL
            """,
            (user_id, ledger_id, kind, payload_text),
        ).fetchone()
        if existing is not None:
            return None

    note_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO notifications (
            id, user_id, ledger_id, kind, title, body, payload, read_at, created_at, deleted_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL)
        """,
        (note_id, user_id, ledger_id, kind, title, body, payload_text, created_at),
    )
    return note_id
